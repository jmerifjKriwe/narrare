"""Knowledge's evidence writer: versions, runs, their links and their spans.

The row-writing half of the foundation (design §8.1): this module is the one
way a ``source_versions`` row comes to exist, and the one writer of
``analysis_runs`` and ``run_sources``. Every function takes the caller's
session and user id and never commits — the job handler's terminal commit is
the only commit the work rides, so a raise leaves no version, no run, no
link — except :func:`record_partial_run`, the failed-segment exception that
opens its own short session and commits the partial run before the handler
re-raises. The kernel holds the pure pieces these write
(:mod:`app.kernel.evidence`); knowledge imports the kernel, never the other
way around.

The span half (design §6.5): :func:`attach_evidence` writes a finding's
quote onto the version it resolved in, and every :func:`materialise_scenes`
call re-checks the spans that cite the scene it just read — the scene's
normal form through the formatting reader, the kernel resolver's verdict
written onto the checked half of the row. The cited half never moves.

The check's contract for its run (design §9.1-9.2): one job drives at most
one run (``analysis_runs.job_id`` is unique, and the handler's first act is
the look :func:`run_for_job`); a provider run always names its prompt
identity and its schema; a deterministic analysis carries no prompt and no
provider facts. The run is flushed before its caller asks the provider and
committed with its aggregated usage snapshot.
"""

from typing import TYPE_CHECKING, NamedTuple
from uuid import UUID  # noqa: TC003  signatures evaluate — the NamedTuples' field types are data

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002  every function's parameter

from app.capabilities.knowledge.models import (
    AnalysisRun,
    EvidenceSpan,
    RunSource,
    SourceVersion,
)
from app.kernel.content import project_text
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import Chapter, Scene
from app.kernel.db.session import Session
from app.kernel.evidence import (
    CONTEXT_CHARACTERS,
    Ambiguous,
    Resolved,
    configuration_hash,
    content_hash,
    model_configuration,
    resolve_quote,
    schema_fingerprint,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from app.capabilities.knowledge.usage_snapshot import RunUsageSnapshot
    from app.kernel.jobs.models import Job
    from app.kernel.llm.resolution import ResolvedProvider


class SceneSource(NamedTuple):
    """One scene's stored text, as the caller read it under its own scope.

    ``body`` is the stored body — markers and all, never a projection. The
    version made from it is the Q1 input version: its hash is the writing
    read's own ``body_version`` of the same text."""

    novel_id: UUID
    scene_id: UUID
    body: str


class PromptIdentity(NamedTuple):
    """The prompt a run asked under: its registry key and its fingerprint."""

    key: str
    fingerprint: str


class SourceFacts(NamedTuple):
    """The facts a span's read needs about its source: the content stamp the
    version carries and the scene the text came from — never the text."""

    content_hash: str
    scene_id: UUID


async def _recheck_scene_spans(
    session: AsyncSession, user_id: UUID, scene_id: UUID, body: str
) -> None:
    """Refresh every span that cites any version of this scene, in place.

    The re-check (design §6.5): the scene's normal form is projected once,
    every citing span is re-resolved against it with the stored context,
    and the verdict lands on the checked half of the row — ``current`` when
    the hit equals the cited offsets, ``shifted`` when the quote moved,
    ``ambiguous`` when the context cannot decide, ``stale`` when the text
    no longer carries the quote. The cited half of the row never moves: a
    span keeps its version and the offsets it first resolved at.
    """
    spans = (
        await session.scalars(
            select(EvidenceSpan)
            .join(SourceVersion, EvidenceSpan.source_version_id == SourceVersion.id)
            .where(
                EvidenceSpan.user_id == user_id,
                SourceVersion.user_id == user_id,
                SourceVersion.scene_id == scene_id,
            )
            .order_by(EvidenceSpan.created_at, EvidenceSpan.id)
        )
    ).all()
    if not spans:
        return
    normal = project_text(body, SCENE_PROFILE_ID)
    for span in spans:
        hit = resolve_quote(normal, span.quote, span.prefix, span.suffix)
        if isinstance(hit, Resolved):
            span.resolution = (
                "current" if (hit.start_n, hit.end_n) == (span.start_n, span.end_n) else "shifted"
            )
            span.checked_start_n = hit.start_n
            span.checked_end_n = hit.end_n
        elif isinstance(hit, Ambiguous):
            span.resolution = "ambiguous"
            span.checked_start_n = None
            span.checked_end_n = None
        else:
            span.resolution = "stale"
            span.checked_start_n = None
            span.checked_end_n = None
    await session.flush()


async def materialise_scenes(
    session: AsyncSession, user_id: UUID, sources: Sequence[SceneSource]
) -> Sequence[SourceVersion]:
    """One version per source, in input order; the caller's transaction only.

    The dedup is the unique key ``(user_id, scene_id, content_hash)``: the
    insert is ``ON CONFLICT DO NOTHING`` followed by the read, the tree's own
    upsert path — a second writer serializes at the constraint instead of
    drawing an ``IntegrityError``, so two concurrent references answer one
    row. Unchanged text and an A→B→A return both answer the row that already
    exists; changed text adds one.

    Every call is also the scene's re-check (design §6.5): after the upsert,
    the spans citing the scene re-resolve against the text just read, in
    place — so the check's own pass refreshes the verdicts it can refresh.

    The caller read the scene under its own scope; a version is never made
    from a scene the transaction did not read — this function takes the
    facts as values and writes them, it never queries the manuscript.
    """
    versions: list[SourceVersion] = []
    for source in sources:
        content = content_hash(source.body)
        statement = (
            pg_insert(SourceVersion)
            .values(
                user_id=user_id,
                novel_id=source.novel_id,
                scene_id=source.scene_id,
                content_hash=content,
                text=source.body,
                char_count=len(source.body),
            )
            .on_conflict_do_nothing(index_elements=["user_id", "scene_id", "content_hash"])
        )
        await session.execute(statement)
        version = await session.scalar(
            select(SourceVersion).where(
                SourceVersion.user_id == user_id,
                SourceVersion.scene_id == source.scene_id,
                SourceVersion.content_hash == content,
            )
        )
        if version is None:  # the insert above wrote it or a peer row exists
            raise RuntimeError(
                f"version {source.scene_id}/{content[:12]} not readable after insert"
            )
        versions.append(version)
        await _recheck_scene_spans(session, user_id, source.scene_id, source.body)
    return versions


async def start_run(
    session: AsyncSession,
    user_id: UUID,
    *,
    job: Job | None,
    analysis: str,
    novel_id: UUID | None,
    versions: Sequence[SourceVersion],
    prompt: PromptIdentity | None,
    schema: Mapping[str, object],
    resolved: ResolvedProvider | None,
) -> AnalysisRun:
    """Write the run and its input links; flush both; return the run.

    The contract (design §14 rule 2, §6.3): a provider run requires its
    prompt identity; a deterministic run refuses one; the response schema is
    always recorded. With a provider, the run stores the prompt key and
    fingerprint, the model facts and ``model_configuration`` with its hash —
    one shaping dict, one hash over it. Without one, every prompt and model
    field stays NULL and only the schema fingerprint is kept. ``job`` is the
    lane's row when the lane drives the run; its id is a value on the run,
    unique, so a second run for one job is the database's refusal.

    No commit: the run is flushed so its id exists for the links and the
    audit, and the caller's terminal commit lands it with its links.
    """
    if resolved is not None and prompt is None:
        raise ValueError("a provider run records its prompt identity (design §14 rule 2)")
    if resolved is None and prompt is not None:
        raise ValueError("a deterministic run carries no prompt identity")
    run = AnalysisRun(
        user_id=user_id,
        job_id=job.id if job is not None else None,
        novel_id=novel_id,
        analysis=analysis,
        prompt_key=prompt.key if prompt is not None else None,
        prompt_version=prompt.fingerprint if prompt is not None else None,
        schema_version=schema_fingerprint(schema),
        provider_kind=resolved.kind if resolved is not None else None,
        model=resolved.model if resolved is not None else None,
        model_revision=None,
        model_config=model_configuration(resolved) if resolved is not None else None,
        model_config_hash=configuration_hash(resolved) if resolved is not None else None,
    )
    session.add(run)
    await session.flush()  # the id exists before the links and the audit name it
    for version in versions:
        session.add(RunSource(user_id=user_id, run_id=run.id, source_version_id=version.id))
    await session.flush()
    return run


async def run_for_job(session: AsyncSession, user_id: UUID, job_id: UUID) -> AnalysisRun | None:
    """The run the job drove, scoped to the caller; ``None`` when none exists.

    The idempotency look (design §9.1): the check's first act. A committed
    run means the terminal commit landed and only the lane's outcome write
    died — the caller returns the stored outcome instead of running again.
    """
    return await session.scalar(
        select(AnalysisRun).where(AnalysisRun.user_id == user_id, AnalysisRun.job_id == job_id)
    )


async def finish_run(
    session: AsyncSession,
    run: AnalysisRun,
    outcome: dict[str, object],
    *,
    usage: RunUsageSnapshot,
) -> None:
    """Write the run's outcome and its aggregated usage snapshot, once.

    The caller's terminal commit lands both. A second write is refused: the
    outcome is the run's finished truth, and the snapshot rides it.
    """
    if run.outcome is not None:
        raise ValueError("the run's outcome is already written")
    run.outcome = outcome
    run.usage_calls = usage.calls
    run.usage_errors = usage.errors
    run.usage_input_tokens = usage.input_tokens
    run.usage_output_tokens = usage.output_tokens
    run.usage_cost_usd = usage.cost_usd
    run.usage_latency_ms = usage.latency_ms
    await session.flush()


async def record_partial_run(
    *,
    user_id: UUID,
    job: Job,
    analysis: str,
    novel_id: UUID,
    sources: Sequence[SceneSource],
    prompt: PromptIdentity,
    schema: Mapping[str, object],
    resolved: ResolvedProvider,
    outcome: dict[str, object],
    usage: RunUsageSnapshot,
) -> AnalysisRun:
    """Write a failed segment's partial run in its own short transaction.

    Called only after the handler's own session rolled back, on the terminal
    attempt: the run keeps the prompt/schema/model identity, the scene
    versions it read and the usage snapshot, and its outcome is the partial
    record the history renders. The fresh session commits before the original
    provider/answer error is re-raised, so no incomplete finding or suggestion
    lands from the failed attempt. ``run_id`` is stamped from the run written.
    """
    async with Session() as session:
        versions = await materialise_scenes(session, user_id, sources)
        run = await start_run(
            session,
            user_id,
            job=job,
            analysis=analysis,
            novel_id=novel_id,
            versions=versions,
            prompt=prompt,
            schema=schema,
            resolved=resolved,
        )
        stored = {**outcome, "run_id": str(run.id)}
        await finish_run(session, run, stored, usage=usage)
        await session.commit()
        return run


async def attach_evidence(
    session: AsyncSession, user_id: UUID, version: SourceVersion, resolved: Resolved
) -> EvidenceSpan:
    """Write one span for a resolved quote on ``version``; flush; return it.

    The span stores the source's own characters (design §6.5): the quote cut
    from the version's normal form at the resolved offsets, the context cut
    ``CONTEXT_CHARACTERS`` either side, ``current`` with the offsets already
    checked — the attachment is itself the first re-check. The caller links
    the span to its finding in the same transaction.
    """
    normal = project_text(version.text, SCENE_PROFILE_ID)
    start, end = resolved.start_n, resolved.end_n
    span = EvidenceSpan(
        user_id=user_id,
        source_version_id=version.id,
        quote=normal[start:end],
        prefix=normal[max(0, start - CONTEXT_CHARACTERS) : start],
        suffix=normal[end : end + CONTEXT_CHARACTERS],
        start_n=start,
        end_n=end,
        resolution="current",
        checked_start_n=start,
        checked_end_n=end,
    )
    session.add(span)
    await session.flush()
    return span


async def spans_with_sources(
    session: AsyncSession, user_id: UUID, span_ids: Sequence[UUID]
) -> tuple[tuple[EvidenceSpan, SourceFacts], ...]:
    """The caller's spans with their sources' facts, oldest first.

    Scoped to the caller — another user's span id answers nothing (the
    scoped absence, ``()``) — and paired with the facts the read model
    needs (the content stamp and the scene id), never the manuscript text.

    The order rides ``created_at``: every span is flushed as it is attached
    (:func:`attach_evidence`), so the column differs between one finding's
    spans and the evidence lists read back in attachment order. ``id`` is a
    random uuid4 — a tie-break for a clock collision, never an order.
    """
    if not span_ids:
        return ()
    rows = (
        await session.execute(
            select(EvidenceSpan, SourceVersion.content_hash, SourceVersion.scene_id)
            .join(SourceVersion, EvidenceSpan.source_version_id == SourceVersion.id)
            .where(
                EvidenceSpan.user_id == user_id,
                SourceVersion.user_id == user_id,
                EvidenceSpan.id.in_(span_ids),
            )
            .order_by(EvidenceSpan.created_at, EvidenceSpan.id)
        )
    ).all()
    return tuple(
        (span, SourceFacts(content_hash, scene_id)) for span, content_hash, scene_id in rows
    )


async def live_scene_ids(session: AsyncSession, user_id: UUID, novel_id: UUID) -> set[UUID]:
    """The novel's current scene ids, scoped — a scene carries no novel
    column, so the read goes through its chapter (both kernel contracts).
    The ids only: never the manuscript text."""
    return set(
        (
            await session.scalars(
                select(Scene.id)
                .join(Chapter, Scene.chapter_id == Chapter.id)
                .where(
                    Scene.user_id == user_id,
                    Chapter.user_id == user_id,
                    Chapter.novel_id == novel_id,
                )
            )
        ).all()
    )
