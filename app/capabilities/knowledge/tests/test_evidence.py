"""The evidence row writer: versions, runs, their links and their spans.

Mirrors the suite's shape: one `Session` per test, the caller's transaction —
nothing in `evidence.py` commits. The writer's contract (design §8.1): values
in, rows out; the dedup answers the existing row on unchanged text; one run
per job; a deterministic run carries no prompt or provider facts; the prompt
fingerprint follows the effective chain, includes included.

The span half (PR 2, design §6.5): a finding's quote is attached to the
version it resolves in, and every `materialise_scenes` call re-checks the
spans that cite the scene — `current` at the cited offsets, `shifted`
elsewhere, `ambiguous` when the context cannot decide, `stale` when the
text no longer carries the quote. The cited half of the row never moves.
"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002  the helpers' parameter

from app.capabilities.knowledge.evidence import (
    PromptIdentity,
    SceneSource,
    attach_evidence,
    finish_run,
    live_scene_ids,
    materialise_scenes,
    run_for_job,
    spans_with_sources,
    start_run,
)
from app.capabilities.knowledge.models import (
    AnalysisRun,
    EvidenceSpan,
    RunSource,
    SourceVersion,
)
from app.capabilities.knowledge.prompts import CONSISTENCY_KEY, EXTRACTION_KEY
from app.capabilities.knowledge.usage_snapshot import RunUsageSnapshot
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.content import project_text
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import Chapter, Novel, Scene
from app.kernel.db.session import Session
from app.kernel.evidence import Resolved, content_hash, model_configuration, resolve_quote
from app.kernel.jobs.models import Job
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.prompts import prompt_fingerprint, prompt_sources
from app.kernel.prompts.models import PromptTemplateRepository


def _resolved(**changes: object) -> ResolvedProvider:
    """The resolved provider a check runs under, the kernel test's shape."""
    fields: dict[str, object] = {
        "provider": FakeProvider(),
        "profile_id": None,
        "kind": "fake",
        "model": "fake",
        "context_window": None,
        "max_output_tokens": None,
        "temperature": 0.2,
        "request_timeout": 30.0,
        "base_url": "http://localhost:11434",
        "api_key": "sk-test",
        "output_profile": "balanced",
        "resolved_output_tokens": 4096,
    }
    return ResolvedProvider(**{**fields, **changes})  # pyright: ignore[reportArgumentType]


async def _seed_novel(session: AsyncSession) -> Novel:
    """One novel of the local user, flushed so its id exists."""
    novel = Novel(user_id=LOCAL_USER_ID, title="Buch")
    session.add(novel)
    await session.flush()
    return novel


async def _seed_job(session: AsyncSession) -> Job:
    """One job of the local user, flushed so its id exists — the lane's row."""
    job = Job(user_id=LOCAL_USER_ID, kind="check-consistency", payload={})
    session.add(job)
    await session.flush()
    return job


async def _versions(session: AsyncSession, novel: Novel) -> list[SourceVersion]:
    """The two scene sources a check would read, materialised."""
    return list(
        await materialise_scenes(
            session,
            LOCAL_USER_ID,
            [
                SceneSource(novel.id, uuid4(), "Mira ist 34."),
                SceneSource(novel.id, uuid4(), "Mira ist 37."),
            ],
        )
    )


async def _run(
    session: AsyncSession,
    novel: Novel,
    job: Job | None,
    *,
    prompt: PromptIdentity | None,
    resolved: ResolvedProvider | None,
) -> AnalysisRun:
    """One run over the novel's scene sources, in the writer's argument shape."""
    return await start_run(
        session,
        LOCAL_USER_ID,
        job=job,
        analysis=CONSISTENCY_KEY,
        novel_id=novel.id,
        versions=await _versions(session, novel),
        prompt=prompt,
        schema={"type": "object"},
        resolved=resolved,
    )


async def _check_fingerprint(session: AsyncSession, novel_id: UUID) -> str:
    """The check prompt's fingerprint at the novel's scope."""
    return await prompt_fingerprint(session, LOCAL_USER_ID, CONSISTENCY_KEY, novel_id)


async def test_materialise_answers_one_row_for_one_content() -> None:
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Buch")
        session.add(novel)
        await session.flush()
        source = SceneSource(novel.id, uuid4(), "Mira ist 34.")
        [version] = await materialise_scenes(session, LOCAL_USER_ID, [source])
        await session.commit()
        assert version.content_hash == content_hash("Mira ist 34.")
        assert version.char_count == len("Mira ist 34.")
        assert version.text == "Mira ist 34."


async def test_the_same_content_answers_the_same_row() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        source = SceneSource(novel.id, uuid4(), "Mira ist 34.")
        [first] = await materialise_scenes(session, LOCAL_USER_ID, [source])
        [second] = await materialise_scenes(session, LOCAL_USER_ID, [source])
        await session.commit()
        assert second.id == first.id
        count = await session.scalar(select(func.count()).select_from(SourceVersion))
    assert count == 1


async def test_changed_content_adds_a_row() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        scene_id = uuid4()
        [older] = await materialise_scenes(
            session, LOCAL_USER_ID, [SceneSource(novel.id, scene_id, "Mira ist 34.")]
        )
        [newer] = await materialise_scenes(
            session, LOCAL_USER_ID, [SceneSource(novel.id, scene_id, "Mira ist 37.")]
        )
        # A→B→A: the scene returns to its first text — the dedup answers the
        # first row again, and no third row appears.
        [returned] = await materialise_scenes(
            session, LOCAL_USER_ID, [SceneSource(novel.id, scene_id, "Mira ist 34.")]
        )
        await session.commit()
        assert older.id != newer.id
        assert older.content_hash != newer.content_hash
        assert older.scene_id == scene_id
        assert newer.scene_id == scene_id
        assert returned.id == older.id
        # The second is the newest: a clock tie answers ">=" and stays honest —
        # the run's own reads order versions newest-first only beside a live text.
        assert newer.created_at >= older.created_at
        count = await session.scalar(
            select(func.count())
            .select_from(SourceVersion)
            .where(SourceVersion.scene_id == scene_id)
        )
    assert count == 2


async def test_a_rolled_back_transaction_leaves_no_version() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        await materialise_scenes(
            session, LOCAL_USER_ID, [SceneSource(novel.id, uuid4(), "Mira ist 34.")]
        )
        await session.rollback()
        count = await session.scalar(select(func.count()).select_from(SourceVersion))
    assert count == 0


async def test_scenes_are_materialised_in_input_order() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        sources = [
            SceneSource(novel.id, uuid4(), "Erster."),
            SceneSource(novel.id, uuid4(), "Zweiter."),
            SceneSource(novel.id, uuid4(), "Dritter."),
        ]
        versions = await materialise_scenes(session, LOCAL_USER_ID, sources)
        await session.commit()
        # One row per source, in the caller's order — Task 2 maps them back by
        # position, so the order is the contract, not an implementation detail.
        assert [version.scene_id for version in versions] == [source.scene_id for source in sources]
        assert [version.text for version in versions] == [source.body for source in sources]


async def test_start_run_writes_the_run_and_its_sources() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        job = await _seed_job(session)
        resolved = _resolved()
        run = await _run(
            session, novel, job, prompt=PromptIdentity(CONSISTENCY_KEY, "a" * 64), resolved=resolved
        )
        await session.commit()
        assert run.job_id == job.id
        assert run.analysis == CONSISTENCY_KEY
        assert run.prompt_key == CONSISTENCY_KEY
        assert run.prompt_version == "a" * 64
        assert run.schema_version is not None
        assert len(run.schema_version) == 64
        assert run.provider_kind == "fake"
        assert run.model == "fake"
        assert run.model_revision is None
        assert run.model_config == model_configuration(resolved)
        assert run.model_config_hash is not None
        assert len(run.model_config_hash) == 64
        count = await session.scalar(select(func.count()).select_from(RunSource))
    assert count == 2


async def test_a_deterministic_run_records_its_schema_and_leaves_the_prompt_fields_null() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        job = await _seed_job(session)
        run = await _run(session, novel, job, prompt=None, resolved=None)
        await session.commit()
        assert run.schema_version is not None
        assert len(run.schema_version) == 64
        assert run.job_id == job.id
        assert run.prompt_key is None
        assert run.prompt_version is None
        assert run.provider_kind is None
        assert run.model is None
        assert run.model_revision is None
        assert run.model_config is None
        assert run.model_config_hash is None


async def test_a_second_run_for_one_job_is_refused() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        job = await _seed_job(session)
        await _run(session, novel, job, prompt=None, resolved=None)
        with pytest.raises(IntegrityError):
            await _run(session, novel, job, prompt=None, resolved=None)


async def test_a_provider_run_without_a_prompt_is_refused() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        with pytest.raises(ValueError):
            await _run(session, novel, None, prompt=None, resolved=_resolved())


async def test_a_deterministic_run_refuses_a_prompt() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        identity = PromptIdentity(CONSISTENCY_KEY, "a" * 64)
        with pytest.raises(ValueError):
            await _run(session, novel, None, prompt=identity, resolved=None)


async def test_run_for_job_answers_the_runs_row_and_is_scoped() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        job = await _seed_job(session)
        run = await _run(session, novel, job, prompt=None, resolved=None)
        await session.commit()
        found = await run_for_job(session, LOCAL_USER_ID, job.id)
        foreign = await run_for_job(session, uuid4(), job.id)
        assert found is not None
        assert found.id == run.id
        assert foreign is None


async def test_finish_run_writes_the_outcome_and_usage_snapshot_once() -> None:
    usage = RunUsageSnapshot(
        calls=2,
        errors=1,
        input_tokens=None,
        output_tokens=None,
        cost_usd=None,
        latency_ms=15,
    )
    async with Session() as session:
        novel = await _seed_novel(session)
        job = await _seed_job(session)
        run = await _run(session, novel, job, prompt=None, resolved=None)
        await finish_run(session, run, {"findings": 1, "skipped_chapters": []}, usage=usage)
        await session.commit()
        assert run.outcome == {"findings": 1, "skipped_chapters": []}
        assert (run.usage_calls, run.usage_errors) == (2, 1)
        assert run.usage_input_tokens is None
        assert run.usage_cost_usd is None
        assert run.usage_latency_ms == 15
        with pytest.raises(ValueError):
            await finish_run(
                session,
                run,
                {"findings": 2, "skipped_chapters": []},
                usage=usage,
            )


async def test_a_global_override_changes_the_prompt_version() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        before = await _check_fingerprint(session, novel.id)
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            CONSISTENCY_KEY, "Override {{ purpose_line }}", None
        )
        after = await _check_fingerprint(session, novel.id)
        await session.commit()
    assert after != before


async def test_a_novel_override_changes_the_version_at_the_novels_scope_only() -> None:
    async with Session() as session:
        novel_a = await _seed_novel(session)
        novel_b = await _seed_novel(session)
        a_before = await _check_fingerprint(session, novel_a.id)
        b_before = await _check_fingerprint(session, novel_b.id)
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            CONSISTENCY_KEY, "Override {{ purpose_line }}", novel_a.id
        )
        a_after = await _check_fingerprint(session, novel_a.id)
        b_after = await _check_fingerprint(session, novel_b.id)
        await session.commit()
    assert a_after != a_before
    assert b_after == b_before


async def test_an_included_keys_override_changes_the_version() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        repository = PromptTemplateRepository(session, LOCAL_USER_ID)
        before = await _check_fingerprint(session, novel.id)
        await repository.save(CONSISTENCY_KEY, "{% include 'knowledge.extract-entities' %}", None)
        with_include = await _check_fingerprint(session, novel.id)
        await repository.save(EXTRACTION_KEY, "Override {{ purpose_line }}", None)
        after = await _check_fingerprint(session, novel.id)
        await session.commit()
    assert with_include != before  # the override itself is a different source
    assert after != with_include  # the included key's own override is inside the closure


async def test_an_unknown_include_is_the_refusal_the_render_names() -> None:
    """The walk raises the render's own ``include-missing``, named for the
    unknown key — never a bare ``KeyError`` a caller would have to decode."""
    from app.kernel.prompts import PromptRenderError

    async with Session() as session:
        novel = await _seed_novel(session)
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            CONSISTENCY_KEY, "{% include 'knowledge.no-such-prompt' %}", None
        )
        with pytest.raises(PromptRenderError) as refused:
            await _check_fingerprint(session, novel.id)
    assert refused.value.reason == "include-missing"
    assert refused.value.name == "knowledge.no-such-prompt"


async def test_an_extends_override_changes_the_version_with_its_parent() -> None:
    """``{% extends %}`` names a load the renderer's loader serves: the parent's
    source is inside the closure, and moving it moves the fingerprint."""
    async with Session() as session:
        novel = await _seed_novel(session)
        repository = PromptTemplateRepository(session, LOCAL_USER_ID)
        before = await _check_fingerprint(session, novel.id)
        await repository.save(CONSISTENCY_KEY, "{% extends 'knowledge.extract-entities' %}", None)
        with_extends = await _check_fingerprint(session, novel.id)
        await repository.save(EXTRACTION_KEY, "Override {{ purpose_line }}", None)
        after = await _check_fingerprint(session, novel.id)
        await session.commit()
    assert with_extends != before
    assert after != with_extends


async def test_an_import_override_changes_the_version_with_its_module() -> None:
    """``{% import %}`` names a module the loader serves: its source is in the
    closure (``{% from %}`` reaches the same node), and moving it moves the
    fingerprint."""
    async with Session() as session:
        novel = await _seed_novel(session)
        repository = PromptTemplateRepository(session, LOCAL_USER_ID)
        before = await _check_fingerprint(session, novel.id)
        await repository.save(
            CONSISTENCY_KEY, "{% import 'knowledge.extract-entities' as helpers %}", None
        )
        with_import = await _check_fingerprint(session, novel.id)
        await repository.save(EXTRACTION_KEY, "Override {{ purpose_line }}", None)
        after = await _check_fingerprint(session, novel.id)
        await session.commit()
    assert with_import != before
    assert after != with_import


async def test_a_list_include_changes_the_version_with_its_winner() -> None:
    """A list-form include puts its FIRST member in the closure — the loader's
    only candidate: ``select_template`` never falls through past our loader's
    refusal, so only the winner's source moving moves the fingerprint."""
    async with Session() as session:
        novel = await _seed_novel(session)
        repository = PromptTemplateRepository(session, LOCAL_USER_ID)
        before = await _check_fingerprint(session, novel.id)
        await repository.save(
            CONSISTENCY_KEY,
            "{% include ['knowledge.extract-entities', 'knowledge.check-consistency'] %}",
            None,
        )
        with_list = await _check_fingerprint(session, novel.id)
        await repository.save(EXTRACTION_KEY, "Override {{ purpose_line }}", None)
        after = await _check_fingerprint(session, novel.id)
        await session.commit()
    assert with_list != before
    assert after != with_list


async def test_a_list_refuses_an_unresolvable_first_member_like_the_loader() -> None:
    """The loader-exact list rule: only ``group[0]`` can load. An unknown
    first member is the named refusal — ``select_template`` never falls
    through to the second member, because our loader raises
    ``PromptRenderError``, not ``TemplateNotFound``, and that is exactly what
    the render does with the same template."""
    from app.kernel.prompts import PromptRenderError

    async with Session() as session:
        novel = await _seed_novel(session)
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            CONSISTENCY_KEY,
            "{% include ['knowledge.no-such-prompt', 'knowledge.extract-entities'] %}",
            None,
        )
        with pytest.raises(PromptRenderError) as refused:
            await _check_fingerprint(session, novel.id)
    assert refused.value.reason == "include-missing"
    assert refused.value.name == "knowledge.no-such-prompt"
    # The construction mirrors rendering._IncludeLoader.get_source exactly:
    # same sentence, the KeyError's own repr in the parentheses.
    assert refused.value.detail == (
        "the include chain has no source for 'knowledge.no-such-prompt' "
        "(\"unknown prompt key: 'knowledge.no-such-prompt'\")"
    )


async def test_a_list_tail_change_does_not_move_the_version() -> None:
    """Only ``group[0]`` is in the closure: the winner-first list's tail — a
    resolvable key the loader would never serve — can change its source
    without moving ``prompt_version``. The winner's own source moving does."""
    async with Session() as session:
        novel = await _seed_novel(session)
        repository = PromptTemplateRepository(session, LOCAL_USER_ID)
        await repository.save(
            CONSISTENCY_KEY,
            "{% include ['knowledge.extract-entities', 'writing.continuation'] %}",
            None,
        )
        before = await _check_fingerprint(session, novel.id)
        # The tail's source moves — a member the loader can never serve.
        await repository.save("writing.continuation", "Tail override {{ purpose_line }}", None)
        tail_moved = await _check_fingerprint(session, novel.id)
        # The winner's source moves — the member the closure holds.
        await repository.save(EXTRACTION_KEY, "Override {{ purpose_line }}", None)
        winner_moved = await _check_fingerprint(session, novel.id)
        await session.commit()
    assert tail_moved == before  # the tail is not in the closure
    assert winner_moved != tail_moved  # the winner is


async def test_a_list_stops_at_its_winner_and_never_refuses_its_tail() -> None:
    """The re-review's exact scenario: the winner is the first member and an
    unknown member trails — the loader stops at the winner, the tail is never
    loaded, so the fingerprint must not refuse what the renderer renders."""
    async with Session() as session:
        novel = await _seed_novel(session)
        repository = PromptTemplateRepository(session, LOCAL_USER_ID)
        await repository.save(
            CONSISTENCY_KEY,
            "{% include ['knowledge.extract-entities', 'knowledge.no-such-prompt'] %}",
            None,
        )
        with_list = await _check_fingerprint(session, novel.id)
        await repository.save(EXTRACTION_KEY, "Override {{ purpose_line }}", None)
        after = await _check_fingerprint(session, novel.id)
        await session.commit()
    assert with_list is not None  # no refusal where the render has none
    assert after != with_list


async def test_a_list_where_nothing_resolves_is_the_named_refusal() -> None:
    """A group whose every member fails to resolve is the render's own
    ``include-missing``, named for the group's first member — what the
    loader's refusal names for a list that loads nothing."""
    from app.kernel.prompts import PromptRenderError

    async with Session() as session:
        novel = await _seed_novel(session)
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            CONSISTENCY_KEY,
            "{% include ['knowledge.nope-a', 'knowledge.nope-b'] %}",
            None,
        )
        with pytest.raises(PromptRenderError) as refused:
            await _check_fingerprint(session, novel.id)
    assert refused.value.reason == "include-missing"
    assert refused.value.name == "knowledge.nope-a"
    # The construction mirrors rendering._IncludeLoader.get_source exactly.
    assert refused.value.detail == (
        "the include chain has no source for 'knowledge.nope-a' "
        "(\"unknown prompt key: 'knowledge.nope-a'\")"
    )


async def test_the_fingerprint_hashes_the_snapshot_it_is_given() -> None:
    """The recorded identity covers the snapshot, not a re-read: `prompt_sources`'s
    map in, same hash out — even after the chain moved on."""
    async with Session() as session:
        novel = await _seed_novel(session)
        repository = PromptTemplateRepository(session, LOCAL_USER_ID)
        await repository.save(CONSISTENCY_KEY, "First {{ purpose_line }}", None)
        snapshot = await prompt_sources(session, LOCAL_USER_ID, CONSISTENCY_KEY, novel.id)
        before = await prompt_fingerprint(
            session, LOCAL_USER_ID, CONSISTENCY_KEY, novel.id, sources=snapshot
        )
        # The database moves on; the given snapshot decides the hash, and a
        # fresh walk answers differently — the divergence the snapshot seals.
        await repository.save(CONSISTENCY_KEY, "Second {{ purpose_line }}", None)
        after = await prompt_fingerprint(
            session, LOCAL_USER_ID, CONSISTENCY_KEY, novel.id, sources=snapshot
        )
        re_read = await prompt_fingerprint(session, LOCAL_USER_ID, CONSISTENCY_KEY, novel.id)
        await session.commit()
    assert after == before
    assert re_read != before


async def test_another_users_version_is_the_scoped_absence() -> None:
    """Spec §10.2's scoped absence: a second user materialising the same
    scene id answers their own row — the unique key leads with user_id, so
    the first user's row is untouched, and neither read crosses the boundary."""
    from app.kernel.contracts.models import User

    async with Session() as session:
        novel = await _seed_novel(session)
        other_user = uuid4()
        session.add(User(id=other_user))
        await session.flush()
        scene_id = uuid4()
        [mine] = await materialise_scenes(
            session, LOCAL_USER_ID, [SceneSource(novel.id, scene_id, "Mira ist 34.")]
        )
        [theirs] = await materialise_scenes(
            session, other_user, [SceneSource(novel.id, scene_id, "Mira ist 34.")]
        )
        await session.commit()
        assert mine.id != theirs.id  # separate rows: user_id is inside the unique key
        mine_rows = await session.scalar(
            select(func.count())
            .select_from(SourceVersion)
            .where(SourceVersion.user_id == LOCAL_USER_ID)
        )
        their_rows = await session.scalar(
            select(func.count())
            .select_from(SourceVersion)
            .where(SourceVersion.user_id == other_user)
        )
        assert mine.user_id == LOCAL_USER_ID
        assert theirs.user_id == other_user
    assert mine_rows == 1
    assert their_rows == 1


async def test_a_run_snapshot_carries_no_job_or_call_link() -> None:
    """The run stores aggregated usage only; the booking tables hold no link."""
    usage = RunUsageSnapshot(
        calls=1,
        errors=0,
        input_tokens=7,
        output_tokens=3,
        cost_usd=0.0,
        latency_ms=4,
    )
    async with Session() as session:
        novel = await _seed_novel(session)
        job = await _seed_job(session)
        run = await _run(session, novel, job, prompt=None, resolved=None)
        await finish_run(session, run, {"findings": 0}, usage=usage)
        await session.commit()
        stored = await session.get(AnalysisRun, run.id)
        assert stored is not None
        assert (
            stored.usage_calls,
            stored.usage_errors,
            stored.usage_input_tokens,
            stored.usage_output_tokens,
            stored.usage_cost_usd,
            stored.usage_latency_ms,
        ) == (1, 0, 7, 3, 0.0, 4)
        tables = set(
            (
                await session.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables"
                        " WHERE table_schema = 'public'"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert "llm_calls" not in tables
        assert {"llm_usage_daily", "llm_attempt_keys"} <= tables


async def _seed_scene(session: AsyncSession, novel: Novel, position: int, body: str) -> Scene:
    """One scene of the local user, under its own chapter, flushed so its id exists."""
    chapter = Chapter(
        user_id=LOCAL_USER_ID, novel_id=novel.id, title=f"Kapitel {position}", position=position
    )
    session.add(chapter)
    await session.flush()
    scene = Scene(user_id=LOCAL_USER_ID, chapter_id=chapter.id, position=0, body=body)
    session.add(scene)
    await session.flush()
    return scene


async def _span_for(
    session: AsyncSession,
    novel: Novel,
    scene_id: UUID,
    body: str,
    quote: str,
    *,
    user_id: UUID = LOCAL_USER_ID,
) -> tuple[EvidenceSpan, Resolved, SourceVersion]:
    """One attached span: the version from ``body``, the hit the resolver answers."""
    [version] = await materialise_scenes(session, user_id, [SceneSource(novel.id, scene_id, body)])
    normal = project_text(body, SCENE_PROFILE_ID)
    hit = resolve_quote(normal, quote)
    assert isinstance(hit, Resolved)
    span = await attach_evidence(session, user_id, version, hit)
    return span, hit, version


async def test_attach_evidence_stores_the_sources_cut() -> None:
    """The stored span quotes the source's own characters: the quote exactly as
    the normal form carries it, the context cut `CONTEXT_CHARACTERS` either
    side, `current` with its offsets already checked (design §6.5)."""
    async with Session() as session:
        novel = await _seed_novel(session)
        body = "A" * 40 + " Mira ist 34. " + "B" * 40
        span, hit, _ = await _span_for(session, novel, uuid4(), body, "Mira ist 34")
        await session.commit()
    normal = project_text(body, SCENE_PROFILE_ID)
    assert span.quote == normal[hit.start_n : hit.end_n]
    assert span.prefix == normal[max(0, hit.start_n - 32) : hit.start_n]
    assert span.suffix == normal[hit.end_n : hit.end_n + 32]
    assert span.resolution == "current"
    assert span.checked_start_n == hit.start_n
    assert span.checked_end_n == hit.end_n


async def test_a_recheck_at_the_cited_offsets_is_current() -> None:
    """The scene's text is unchanged: the span stays `current`, its re-check
    read the very offsets it cites."""
    async with Session() as session:
        novel = await _seed_novel(session)
        scene_id = uuid4()
        body = "Am Abend regnet es. Mira ist 34."
        span, hit, version = await _span_for(session, novel, scene_id, body, "Mira ist 34")
        [again] = await materialise_scenes(
            session, LOCAL_USER_ID, [SceneSource(novel.id, scene_id, body)]
        )
        await session.commit()
        await session.refresh(span)
    assert again.id == version.id  # the same version, deduped
    assert span.resolution == "current"
    assert span.checked_start_n == hit.start_n
    assert span.checked_end_n == hit.end_n


async def test_a_recheck_elsewhere_is_shifted() -> None:
    """A sentence moved the quote forward: `shifted`, the new offsets read,
    the cited half of the row untouched."""
    async with Session() as session:
        novel = await _seed_novel(session)
        scene_id = uuid4()
        first = "Mira ist 34. Am Abend regnet es."
        span, hit, version = await _span_for(session, novel, scene_id, first, "Mira ist 34")
        await materialise_scenes(
            session,
            LOCAL_USER_ID,
            [SceneSource(novel.id, scene_id, "Am Morgen. " + first)],
        )
        await session.commit()
        await session.refresh(span)
    moved = project_text("Am Morgen. " + first, SCENE_PROFILE_ID)
    assert span.resolution == "shifted"
    assert span.checked_start_n == hit.start_n + len("Am Morgen. ")
    assert span.checked_end_n == hit.end_n + len("Am Morgen. ")
    assert moved[span.checked_start_n : span.checked_end_n] == "Mira ist 34"
    # The cited half never moves: the span still names the version it was
    # attached to and the offsets it first resolved at.
    assert span.source_version_id == version.id
    assert span.start_n == hit.start_n
    assert span.end_n == hit.end_n


async def test_context_separates_a_repeated_quote() -> None:
    """A second copy appears elsewhere; the stored context leaves exactly one
    candidate, and the span answers `current` at its own offsets."""
    async with Session() as session:
        novel = await _seed_novel(session)
        scene_id = uuid4()
        first = "Am Morgen. Mira ist 34."
        span, hit, _ = await _span_for(session, novel, scene_id, first, "Mira ist 34")
        await materialise_scenes(
            session,
            LOCAL_USER_ID,
            [SceneSource(novel.id, scene_id, first + " Am Abend regnet es. Mira ist 34.")],
        )
        await session.commit()
        await session.refresh(span)
    assert span.resolution == "current"
    assert span.checked_start_n == hit.start_n
    assert span.checked_end_n == hit.end_n


async def test_a_repeated_quote_without_context_is_ambiguous() -> None:
    """The text now carries the quote twice and neither copy sits behind the
    stored context: no surviving candidate, `ambiguous`, nothing checked."""
    async with Session() as session:
        novel = await _seed_novel(session)
        scene_id = uuid4()
        span, _hit, _ = await _span_for(
            session, novel, scene_id, "Am Morgen. Mira ist 34.", "Mira ist 34"
        )
        await materialise_scenes(
            session,
            LOCAL_USER_ID,
            [SceneSource(novel.id, scene_id, "Mira ist 34. Mira ist 34.")],
        )
        await session.commit()
        await session.refresh(span)
    assert span.resolution == "ambiguous"
    assert span.checked_start_n is None
    assert span.checked_end_n is None


async def test_a_vanished_quote_is_stale() -> None:
    """The text no longer carries the quote: `stale`, nothing checked."""
    async with Session() as session:
        novel = await _seed_novel(session)
        scene_id = uuid4()
        span, _hit, _ = await _span_for(
            session, novel, scene_id, "Am Morgen. Mira ist 34.", "Mira ist 34"
        )
        await materialise_scenes(
            session,
            LOCAL_USER_ID,
            [SceneSource(novel.id, scene_id, "Mira trifft Kavic.")],
        )
        await session.commit()
        await session.refresh(span)
    assert span.resolution == "stale"
    assert span.checked_start_n is None
    assert span.checked_end_n is None


async def test_unchanged_content_leaves_every_state_as_it_was() -> None:
    """A second materialise of the same content answers the same version, and
    the span keeps its state — no new version, no moved row."""
    async with Session() as session:
        novel = await _seed_novel(session)
        scene_id = uuid4()
        body = "Mira ist 34."
        span, hit, _ = await _span_for(session, novel, scene_id, body, "Mira ist 34")
        before = await session.scalar(select(func.count()).select_from(SourceVersion))
        await materialise_scenes(session, LOCAL_USER_ID, [SceneSource(novel.id, scene_id, body)])
        await session.commit()
        await session.refresh(span)
        after = await session.scalar(select(func.count()).select_from(SourceVersion))
    assert after == before == 1
    assert span.resolution == "current"
    assert span.checked_start_n == hit.start_n
    assert span.checked_end_n == hit.end_n


async def test_a_scene_that_returns_to_an_earlier_text_is_current_again() -> None:
    """A → span → B → A: the dedup answers A's own row again (no new version),
    and the span re-reads its cited offsets — `current` again."""
    async with Session() as session:
        novel = await _seed_novel(session)
        scene_id = uuid4()
        first = "Am Morgen. Mira ist 34."
        span, hit, version = await _span_for(session, novel, scene_id, first, "Mira ist 34")
        await materialise_scenes(
            session, LOCAL_USER_ID, [SceneSource(novel.id, scene_id, "Mira trifft Kavic.")]
        )
        await session.commit()
        await session.refresh(span)
        assert span.resolution == "stale"  # the detour's verdict, before the return
        returned = await materialise_scenes(
            session, LOCAL_USER_ID, [SceneSource(novel.id, scene_id, first)]
        )
        count = await session.scalar(
            select(func.count())
            .select_from(SourceVersion)
            .where(SourceVersion.scene_id == scene_id)
        )
        await session.commit()
        await session.refresh(span)
    assert len(returned) == 1 and returned[0].id == version.id
    assert count == 2  # A and B — the return added nothing
    assert span.resolution == "current"
    assert span.checked_start_n == hit.start_n
    assert span.checked_end_n == hit.end_n


async def test_spans_with_sources_answers_only_the_owners_spans() -> None:
    """A second user's id answers nothing: the read is scoped to the caller,
    and each answer carries the facts — never the manuscript text."""
    from app.kernel.contracts.models import User

    other_user = uuid4()
    async with Session() as session:
        session.add(User(id=other_user))
        await session.flush()
        novel = await _seed_novel(session)
        span, hit, version = await _span_for(
            session, novel, uuid4(), "Mira ist 34. Am Abend.", "Mira ist 34"
        )
        session.add(
            EvidenceSpan(
                user_id=other_user,
                source_version_id=version.id,
                quote=span.quote,
                prefix=span.prefix,
                suffix=span.suffix,
                start_n=hit.start_n,
                end_n=hit.end_n,
                resolution="current",
            )
        )
        await session.commit()
        mine = await spans_with_sources(session, LOCAL_USER_ID, [span.id])
        foreign = await spans_with_sources(session, other_user, [span.id])
    assert len(mine) == 1
    found, facts = mine[0]
    assert found.id == span.id
    assert facts.content_hash == version.content_hash
    assert facts.scene_id == version.scene_id
    assert not hasattr(facts, "text")  # facts, never the manuscript text
    assert foreign == ()


async def test_live_scene_ids_are_the_novels_scenes_only() -> None:
    """A second novel's scenes are absent: the read follows the novel through
    its chapters and answers that book's scenes alone."""
    async with Session() as session:
        novel = await _seed_novel(session)
        other = await _seed_novel(session)
        mine = await _seed_scene(session, novel, 0, "Mira ist 34.")
        theirs = await _seed_scene(session, other, 0, "Mira ist 37.")
        await session.commit()
        live = await live_scene_ids(session, LOCAL_USER_ID, novel.id)
    assert live == {mine.id}
    assert theirs.id not in live
