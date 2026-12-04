"""The evidence row writer: versions, runs and their links, against real Postgres.

Mirrors the suite's shape: one `Session` per test, the caller's transaction —
nothing in `evidence.py` commits. The writer's contract (design §8.1): values
in, rows out; the dedup answers the existing row on unchanged text; one run
per job; a deterministic run carries no prompt or provider facts; the prompt
fingerprint follows the effective chain, includes included.
"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002  the helpers' parameter

from app.capabilities.knowledge.evidence import (
    PromptIdentity,
    SceneSource,
    finish_run,
    materialise_scenes,
    run_for_job,
    start_run,
)
from app.capabilities.knowledge.models import AnalysisRun, RunSource, SourceVersion
from app.capabilities.knowledge.prompts import CONSISTENCY_KEY, EXTRACTION_KEY
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel
from app.kernel.db.session import Session
from app.kernel.evidence import content_hash, model_configuration
from app.kernel.jobs.models import Job
from app.kernel.llm.audit import record_call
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


async def test_finish_run_writes_the_outcome_once() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        job = await _seed_job(session)
        run = await _run(session, novel, job, prompt=None, resolved=None)
        await finish_run(session, run, {"findings": 1, "skipped_chapters": []})
        await session.commit()
        assert run.outcome == {"findings": 1, "skipped_chapters": []}
        with pytest.raises(ValueError):
            await finish_run(session, run, {"findings": 2, "skipped_chapters": []})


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


async def test_record_call_carries_the_job_and_the_run() -> None:
    async with Session() as session:
        novel = await _seed_novel(session)
        job = await _seed_job(session)
        run = await _run(session, novel, job, prompt=None, resolved=None)
        await record_call(
            session,
            user_id=LOCAL_USER_ID,
            task_key=CONSISTENCY_KEY,
            provider_kind="fake",
            model="fake",
            latency_ms=1,
            status="ok",
            prompt_text="p",
            response_text="a",
            novel_id=novel.id,
            job_id=job.id,
            run_id=run.id,
        )
        await session.commit()
        stored = (await session.execute(text("SELECT job_id, run_id FROM llm_calls"))).one()
        assert stored.job_id == job.id
        assert stored.run_id == run.id
