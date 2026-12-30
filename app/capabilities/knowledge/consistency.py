"""The check-consistency job handler, split out of jobs.py: quote
resolution and the consistency pass, one terminal transaction (spec section 9 D10),
plus the separate short partial-run transaction a terminal call failure commits
before re-raising.

Chapters are packed into consistency calls by the profile-derived prompt
budget: pure `plan_consistency_calls` covers every chapter gap-free (a long
chapter is split across calls instead of skipped) and the same plan builder
feeds the read-only preview. Findings merge across calls and dedupe by
summary; quote resolution stays inside the producing call's segment slices
against the projected scene ranges, translating hits to full-scene offsets.
"""

from hashlib import sha256
from typing import TYPE_CHECKING, NamedTuple
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.audit_booking import book_audited_call
from app.capabilities.knowledge.evidence import (
    PromptIdentity,
    SceneSource,
    attach_evidence,
    finish_run,
    materialise_scenes,
    record_partial_run,
    run_for_job,
    start_run,
)
from app.capabilities.knowledge.extraction import (
    STALE_PLAN_MESSAGE,
    AnalysisPlan,
    PlanSegment,
    analysis_plan_digest,
    estimate_plan_cost,
    segment_text,
)
from app.capabilities.knowledge.models import (  # noqa: TC001  the NamedTuples' field types evaluate
    SourceVersion,
)
from app.capabilities.knowledge.parsing import parse_findings
from app.capabilities.knowledge.prompts import (
    CANON_GROUNDING_LIMIT,
    CONSISTENCY_KEY,
    ParsedFinding,
    consistency_variables,
)
from app.capabilities.knowledge.prose import owner, projected_prose
from app.capabilities.knowledge.repository import ConsistencyFindingRepository
from app.capabilities.knowledge.usage_snapshot import RunUsageAccumulator
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.content import project_text
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.context import BudgetImpossibleError, input_char_budget, text_budget
from app.kernel.contracts.models import Chapter, Novel, Scene
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.evidence import Resolved, resolve_quote
from app.kernel.jobs import JobFailed
from app.kernel.jobs.worker import MAX_ATTEMPTS
from app.kernel.llm.contract import SOURCE_PREFIX
from app.kernel.llm.execution.policy import RETRY_POLICY
from app.kernel.llm.resolution import require_provider
from app.kernel.llm.structured import (
    CORRECTION_MESSAGE_ALLOWANCE,
    AuditedCall,
    ask_structured,
)
from app.kernel.prompts import prompt_fingerprint, prompt_sources, render

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from app.kernel.jobs.models import Job
    from app.kernel.jobs.worker import ProgressReport
    from app.kernel.llm.resolution import ResolvedProvider


FINDINGS_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string"},
                    "detail": {"type": ["string", "null"]},
                    "quotes": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"quote": {"type": "string"}},
                            "required": ["quote"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["summary", "detail", "quotes"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}


class ResolvedQuote(NamedTuple):
    """One offered reading, resolved: the version whose text answered and
    the hit's offsets into that text's normal form."""

    version: SourceVersion
    hit: Resolved


class EvidenceFinding(NamedTuple):
    """One parsed finding with the resolutions its quotes earned — the
    concrete shape the dedup rides and the filing walks."""

    parsed: ParsedFinding
    evidence: tuple[ResolvedQuote, ...]


_CHAPTER_BLOCK_SEPARATOR = "\n\n"
"""The seam consistency_variables joins chapter entries with."""


def _chapter_heading(title: str) -> str:
    """The chapter entry's fixed heading and marker, before its slice body.

    The same shape ``consistency_variables`` renders for each chapter entry;
    keeping it here lets the pure call planner reserve every heading without
    importing the registry.
    """
    return f"Chapter: {title}\nText:\n{SOURCE_PREFIX}"


def plan_consistency_calls(
    chapters: Sequence[tuple[UUID, int, str]],
    prose: Mapping[UUID, str],
    *,
    context_window: int | None,
    max_output_tokens: int | None,
    base_overhead_chars: int,
    model: str | None = None,
) -> tuple[tuple[tuple[UUID, int, str, int, int], ...], ...]:
    """Pack chapter spans into consistency calls under the profile budget.

    Pure: no database and no registry read. ``base_overhead_chars`` is the
    rendered prompt without chapters (template, purpose line, grounding
    bound); ``text_budget`` turns it into the remaining chapter-block room.
    Each chapter's heading plus its span body must fit; a chapter whose
    heading alone leaves no room raises ``BudgetImpossibleError``. Consecutive
    spans and whole chapters share a call whenever they fit; a long chapter
    splits across calls in reading order and no chapter is skipped. Each call
    entry is ``(chapter_id, position, title, start, end)``.
    """
    budget = text_budget(
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        overhead_chars=base_overhead_chars,
        model=model,
    ).text_chars
    calls: list[list[tuple[UUID, int, str, int, int]]] = []
    current: list[tuple[UUID, int, str, int, int]] = []
    current_chars = 0
    for chapter_id, position, title in chapters:
        heading_chars = len(_chapter_heading(title))
        if heading_chars >= budget:
            raise BudgetImpossibleError(
                f"chapter {title!r} heading needs {heading_chars} characters, leaving no"
                f" user-text room in the {budget}-character chapter budget"
            )
        body = prose.get(chapter_id, "")
        spans = segment_text(body, budget - heading_chars)
        for span in spans:
            block_chars = heading_chars + (span.end - span.start)
            separator_chars = len(_CHAPTER_BLOCK_SEPARATOR) if current else 0
            if current and current_chars + separator_chars + block_chars > budget:
                calls.append(current)
                current = []
                current_chars = 0
                separator_chars = 0
            current.append((chapter_id, position, title, span.start, span.end))
            current_chars += separator_chars + block_chars
    if current:
        calls.append(current)
    return tuple(tuple(call) for call in calls)


def _segment_payload(plan: AnalysisPlan) -> list[dict[str, object]]:
    """The outcome's segment list for consistency: source intervals and title."""
    return [
        {
            "chapter_id": str(segment.chapter_id),
            "position": segment.position,
            "title": segment.title,
            "start": segment.start,
            "end": segment.end,
            "call": segment.call,
        }
        for segment in plan.segments
    ]


async def build_consistency_plan(
    session: AsyncSession,
    user_id: UUID,
    novel: Novel,
    chapters: Sequence[Chapter],
    prose: Mapping[UUID, str],
    canon: Sequence[tuple[str, str, str]],
    resolved: ResolvedProvider,
    *,
    prompt_map: Mapping[str, str],
    prompt_version: str,
) -> AnalysisPlan:
    """Compute the consistency plan through the recorded prompt snapshot.

    The empty-chapters render measures the effective prompt overhead with the
    grounding variable held at the conservative capped-grounding bound, and
    reserves the bounded malformed-answer correction allowance; each call's
    actual rendered prompt is then validated against the profile's input room
    (a duplicated chapters variable refuses deterministically before
    confirmation) and priced from its real length. The pure planner covers
    every chapter. The digest covers every scope-moving fact, including canon.
    """
    grounding_bound = "x" * max(CANON_GROUNDING_LIMIT, len("None accepted yet."))
    variables = consistency_variables(entities=canon, chapters=[])
    variables["grounding"] = grounding_bound
    empty_prompt = await render(
        session,
        user_id,
        CONSISTENCY_KEY,
        variables,
        novel_id=novel.id,
        source=prompt_map[CONSISTENCY_KEY],
        sources=prompt_map,
    )
    calls = plan_consistency_calls(
        [(chapter.id, chapter.position, chapter.title) for chapter in chapters],
        prose,
        context_window=resolved.context_window,
        max_output_tokens=resolved.resolved_output_tokens,
        base_overhead_chars=len(empty_prompt) + CORRECTION_MESSAGE_ALLOWANCE,
        model=resolved.model,
    )
    input_chars = input_char_budget(
        context_window=resolved.context_window,
        max_output_tokens=resolved.resolved_output_tokens,
        model=resolved.model,
    )
    segments_list: list[PlanSegment] = []
    for call_index, call in enumerate(calls):
        for chapter_id, position, title, start, end in call:
            segments_list.append(
                PlanSegment(
                    chapter_id=chapter_id,
                    position=position,
                    title=title,
                    start=start,
                    end=end,
                    call=call_index,
                )
            )
    segments = tuple(segments_list)
    prompt_chars: list[int] = []
    for call in calls:
        rendered = await render(
            session,
            user_id,
            CONSISTENCY_KEY,
            consistency_variables(
                entities=canon,
                chapters=[
                    (title, prose.get(chapter_id, "")[start:end])
                    for chapter_id, _position, title, start, end in call
                ],
            ),
            novel_id=novel.id,
            source=prompt_map[CONSISTENCY_KEY],
            sources=prompt_map,
        )
        if len(rendered) + CORRECTION_MESSAGE_ALLOWANCE > input_chars:
            raise BudgetImpossibleError(
                f"a rendered prompt needs {len(rendered)} characters plus"
                f" {CORRECTION_MESSAGE_ALLOWANCE} for a retry, over the"
                f" {input_chars}-character input budget"
            )
        prompt_chars.append(len(rendered))
    planned_calls = len(calls)
    digest_payload: dict[str, object] = {
        "analysis": CONSISTENCY_KEY,
        "prompt_version": prompt_version,
        "model": resolved.model,
        "kind": resolved.kind,
        "base_url": resolved.base_url,
        "context_window": resolved.context_window,
        "output_tokens": resolved.resolved_output_tokens,
        "chapters": [
            {
                "id": str(chapter.id),
                "position": chapter.position,
                "title": chapter.title,
                "prose_sha256": sha256(prose.get(chapter.id, "").encode("utf-8")).hexdigest(),
            }
            for chapter in chapters
        ],
        "canon": [list(entry) for entry in canon],
        "calls": planned_calls,
        "segments": [
            {
                "chapter_id": str(segment.chapter_id),
                "position": segment.position,
                "title": segment.title,
                "start": segment.start,
                "end": segment.end,
                "call": segment.call,
            }
            for segment in segments
        ],
    }
    return AnalysisPlan(
        analysis=CONSISTENCY_KEY,
        segments=segments,
        planned_calls=planned_calls,
        max_calls=planned_calls
        * (1 + RETRY_POLICY.output_retries)
        * RETRY_POLICY.job_attempts
        * RETRY_POLICY.sdk_dispatches_per_call,
        answer_retries=RETRY_POLICY.output_retries,
        job_attempts=RETRY_POLICY.job_attempts,
        estimated_cost_usd=estimate_plan_cost(prompt_chars, resolved),
        plan_digest=analysis_plan_digest(digest_payload),
    )


class _SceneWindow(NamedTuple):
    """One scene's normal form placed in its chapter's projected prose offsets."""

    version: SourceVersion
    start: int
    normal: str


_SCENE_SEPARATOR = "\n\n"
"""The seam `projected_prose` joins a chapter's scene projections with."""


def _scene_windows_by_chapter(
    chapters: Sequence[Chapter],
    sources_by_chapter: Mapping[UUID, list[SceneSource]],
    version_by_scene: Mapping[UUID, SourceVersion],
) -> dict[UUID, tuple[_SceneWindow, ...]]:
    """Each chapter's scene versions with the chapter-prose offset they start at.

    The offsets mirror `projected_prose`: projected scene normal forms joined
    in position order by the blank-line seam. A scene not materialised in this
    run is absent from the answer but still advances the cursor, so the
    remaining scenes stay at their true prose offsets.
    """
    windows_by_chapter: dict[UUID, tuple[_SceneWindow, ...]] = {}
    for chapter in chapters:
        cursor = 0
        windows: list[_SceneWindow] = []
        for source in sources_by_chapter.get(chapter.id, []):
            version = version_by_scene.get(source.scene_id)
            normal = project_text(
                version.text if version is not None else source.body, SCENE_PROFILE_ID
            )
            if version is not None:
                windows.append(_SceneWindow(version, cursor, normal))
            cursor += len(normal) + len(_SCENE_SEPARATOR)
        windows_by_chapter[chapter.id] = tuple(windows)
    return windows_by_chapter


def _resolve_quotes(
    finding: ParsedFinding,
    call_segments: Sequence[PlanSegment],
    windows_by_chapter: Mapping[UUID, tuple[_SceneWindow, ...]],
) -> tuple[ResolvedQuote, ...]:
    """Each offered reading resolved inside the slices the call actually saw.

    Every producing segment's chapter-prose interval is intersected with the
    chapter's projected scene ranges; the quote is searched only in those
    intersection slices (never in an earlier scene the model did not see),
    and a hit translates back to the full scene's normal-form offsets before
    evidence is attached. A quote resolving nowhere rides the finding
    unresolved; a repeated quote resolves to the occurrence in the producing
    slice.
    """
    resolved: list[ResolvedQuote] = []
    for quote in finding.quotes:
        hit: ResolvedQuote | None = None
        for segment in call_segments:
            for window in windows_by_chapter.get(segment.chapter_id, ()):
                scene_start = window.start
                scene_end = scene_start + len(window.normal)
                overlap_start = max(segment.start, scene_start)
                overlap_end = min(segment.end, scene_end)
                if overlap_start >= overlap_end:
                    continue
                local_start = overlap_start - scene_start
                local_end = overlap_end - scene_start
                found = resolve_quote(window.normal[local_start:local_end], quote)
                if isinstance(found, Resolved):
                    hit = ResolvedQuote(
                        window.version,
                        Resolved(found.start_n + local_start, found.end_n + local_start),
                    )
                    break
            if hit is not None:
                break
        if hit is not None:
            resolved.append(hit)
    return tuple(resolved)


async def check_consistency(
    session: AsyncSession, job: Job, report: ProgressReport
) -> dict[str, object]:
    """Read the novel in budgeted calls and file pending findings.

    Every chapter is covered: the pure planner packs chapter spans into calls
    under the resolved profile's prompt budget, splitting a long chapter
    across calls instead of skipping it. Findings are merged across calls and
    deduplicated by summary. A novel whose chapters all fit makes exactly one
    pass, which is what the check always did.

    The handler's first act is the idempotency look (design §9.1): a committed
    run for this job means the terminal commit landed and only the lane's
    outcome write died — the stored outcome is returned, and no second
    provider pass, run row or finding set is made. A first attempt that fails
    before its commit leaves nothing, so the retry starts clean. Before any
    provider call the plan is recomputed; a multi-call plan whose payload
    digest is missing or different fails deterministically (no retry, zero
    calls).

    The check also writes the run record (design §9.2): the stored scene
    bodies it reads are materialised as versions (``source_versions``, deduped
    by content), the run row (``analysis_runs``) names the job, the novel, the
    prompt and schema fingerprints and the resolved model configuration, and
    ``run_sources`` links the run to the exact versions it read. Each filed
    finding's offered readings are resolved against those versions (PR 2):
    one span per resolved quote, linked to the finding in the same
    transaction, and the two outcome counters — ``unresolved_quotes`` and
    ``deduplicated_quotes`` — name the quotes that never became evidence. The
    outcome and usage snapshot are written once onto the run
    (:func:`finish_run`) and everything that lands rides the handler's one
    terminal commit: a raise leaves no run, as it leaves no findings, while
    each real provider attempt is booked anonymously in its own short
    transaction via ``book_audited_call``. On a terminal call failure the
    handler rolls its session back and writes the partial failed run through
    :func:`record_partial_run` before re-raising; non-terminal attempts leave
    no run and the worker retries once.

    The novel's chapters and entities are read scoped to the job's owner.
    The provider calls happen here, in the worker, never in a request (D14).
    A novel without chapters makes no provider call and files no findings —
    and still leaves its run row, written before the call loop.

    ``job.payload['novel_id']`` identifies the novel as a UUID. Missing or invalid IDs,
    or a novel missing from the owner's rows, raise ValueError. Invalid answers
    raise MalformedAnswerError; a prompt render the chain refuses raises
    PromptRenderError the same way — a failed, named row; provider and
    database errors propagate. Progress is reported through the lane's
    callback after each call; success commits findings and returns
    ``findings``, ``run_id``, the quote counters, ``calls`` and ``segments``.
    """
    # The idempotency look: the run's committed outcome is the answer (§9.1).
    # A committed run always carries its outcome — ``finish_run`` wrote it in
    # the same transaction; a run without one is a defect that fails loudly.
    existing = await run_for_job(session, owner(job), job.id)
    if existing is not None:
        stored = existing.outcome
        if stored is None:
            raise ValueError(f"the run of job {job.id} committed without an outcome")
        if stored.get("partial") is True:
            # A committed partial run is a failed attempt, never a successful
            # outcome to replay: a requeued lane invocation must end failed.
            raise JobFailed(
                "the previous analysis attempt only partially completed; start the analysis again"
            )
        return stored
    try:
        novel_id = UUID(str(job.payload["novel_id"]))
    except KeyError as error:
        raise ValueError(f"job {job.id} carries no novel_id") from error
    novel = await session.scalar(
        select(Novel).where(Novel.id == novel_id, Novel.user_id == owner(job))
    )
    if novel is None:
        # Loud, not skipped: a queued job whose novel vanished must surface
        # as a failed row the user can see, not disappear from the lane.
        raise ValueError(f"novel {novel_id} is gone or not the job owner's")
    chapters = (
        await session.scalars(
            select(Chapter)
            .where(Chapter.novel_id == novel_id, Chapter.user_id == owner(job))
            .order_by(Chapter.position)
        )
    ).all()
    effective = await EffectiveCanonRepository(session, owner(job)).list_for_novel(novel_id)

    canon = [(item.entity.name, item.entity.type, item.scope) for item in effective]

    # The scenes are read ONCE, scoped and in reading order, and both views
    # derive from that one result: the projected join the prompt carries (the
    # reading) and the stored bodies the versions keep (the Q1 input, whose
    # hash is the scene read's own ``body_version``). Two separate reads could
    # straddle a concurrent save under READ COMMITTED and make the version
    # newer than the text the prompt carried — one read is the fix.
    scenes = (
        await session.scalars(
            select(Scene)
            .where(
                Scene.chapter_id.in_([chapter.id for chapter in chapters]),
                Scene.user_id == owner(job),
            )
            .order_by(Scene.chapter_id, Scene.position)
        )
    ).all()
    prose = projected_prose(scenes)
    sources_by_chapter: dict[UUID, list[SceneSource]] = {}
    for scene in scenes:
        sources_by_chapter.setdefault(scene.chapter_id, []).append(
            SceneSource(novel_id=novel.id, scene_id=scene.id, body=scene.body)
        )
    # Every chapter is covered; all scenes read are materialised.
    scene_sources = [
        source for chapter in chapters for source in sources_by_chapter.get(chapter.id, [])
    ]
    # One snapshot for the fingerprint and every call's render: an override
    # saved between calls cannot move the provider prompt away from the
    # recorded ``prompt_version`` (READ COMMITTED — the re-read would land on
    # the newer row). The hash is computed over the same map the renders use.
    prompt_map = await prompt_sources(
        session, owner(job), CONSISTENCY_KEY, novel_id, series_id=novel.series_id
    )
    identity = PromptIdentity(
        CONSISTENCY_KEY,
        await prompt_fingerprint(
            session,
            owner(job),
            CONSISTENCY_KEY,
            novel_id,
            series_id=novel.series_id,
            sources=prompt_map,
        ),
    )
    try:
        resolved = await require_provider(session, owner(job), "knowledge.check-consistency")
    except NotConfiguredError as error:
        if error.code is not ErrorCode.AI_DISABLED:
            # A provider removed between enqueue and run: the race the lane's
            # re-run exists for — the generic path keeps it, as pinned.
            raise
        # Deterministic and chosen: the extraction runner's twin — the
        # switch stands at run time, the job ends terminally naming it, and
        # the lane's re-run stays unspent.
        raise JobFailed("the consistency check cannot run: AI is switched off") from None

    try:
        plan = await build_consistency_plan(
            session,
            owner(job),
            novel,
            chapters,
            prose,
            canon,
            resolved,
            prompt_map=prompt_map,
            prompt_version=identity.fingerprint,
        )
    except BudgetImpossibleError as error:
        raise JobFailed(f"the novel does not fit the model's context window: {error}") from None
    # The extraction runner's twin: the binding is checked before any provider
    # call, at any pass count, and a missing binding counts as a differing one.
    if (
        job.payload.get("plan_digest") != plan.plan_digest
        or job.payload.get("planned_calls") != plan.planned_calls
    ):
        raise JobFailed(STALE_PLAN_MESSAGE)

    versions = await materialise_scenes(session, owner(job), scene_sources)
    # The scene a finding's quote resolved in: versions and sources share the
    # order, so the map answers the walk's lookups once, before the loop.
    version_by_scene = dict(
        zip([source.scene_id for source in scene_sources], versions, strict=True)
    )
    windows_by_chapter = _scene_windows_by_chapter(chapters, sources_by_chapter, version_by_scene)
    run = await start_run(
        session,
        owner(job),
        job=job,
        analysis="knowledge.check-consistency",
        novel_id=novel_id,
        versions=versions,
        prompt=identity,
        schema=FINDINGS_SCHEMA,
        resolved=resolved,
    )

    accumulator = RunUsageAccumulator()

    async def audit(call: AuditedCall) -> None:
        # Each real pass — malformed, raising, retried or the final failed
        # job attempt — is booked durably into the anonymous buckets; the
        # committing execution's passes also enter this run's snapshot.
        await book_audited_call(
            call,
            resolved,
            user_id=owner(job),
            task_key="knowledge.check-consistency",
            accumulator=accumulator,
        )

    findings: list[EvidenceFinding] = []
    seen: set[str] = set()
    # The quote counters (design §9.2): every offered reading is either
    # dropped at parse, resolved into a span, or one of the two kinds of
    # evidence-free quote the outcome reports — the dedup-skipped subset and
    # the total that made no span.
    offered_quotes = 0
    dropped_quotes = 0
    deduplicated_quotes = 0
    calls_by_index: dict[int, list[PlanSegment]] = {}
    for segment in plan.segments:
        calls_by_index.setdefault(segment.call, []).append(segment)
    planned_calls = [calls_by_index[index] for index in range(plan.planned_calls)]
    if plan.planned_calls:
        # A re-run must not inherit the previous run's percentage.
        await report(0)
    completed_calls = 0
    current_call = 0
    for call_index, call_segments in enumerate(planned_calls):
        current_call = call_index
        try:
            # Render through the snapshot: the entry source and every include
            # come from the map the run recorded, so each call renders exactly
            # what the fingerprint hashed. (Without the snapshot the chain
            # would re-read the effective rows and could drift mid-run.)
            rendered = await render(
                session,
                owner(job),
                CONSISTENCY_KEY,
                consistency_variables(
                    entities=canon,
                    chapters=[
                        (
                            segment.title,
                            prose.get(segment.chapter_id, "")[segment.start : segment.end],
                        )
                        for segment in call_segments
                    ],
                ),
                novel_id=novel_id,
                source=prompt_map[CONSISTENCY_KEY],
                sources=prompt_map,
            )
            found = await ask_structured(
                resolved.provider,
                rendered,
                schema=FINDINGS_SCHEMA,
                parse=parse_findings,
                audit=audit,
                max_tokens=resolved.resolved_output_tokens,
            )
            offered_quotes += sum(len(finding.quotes) for finding in found)
            dropped_quotes += sum(finding.dropped_quotes for finding in found)
            for finding in found:
                # Resolve inside the producing call's segments before dedup
                # (design §9.2). A duplicate's resolutions are discarded; its
                # quotes count toward deduplicated_quotes and write no spans.
                resolved_quotes = _resolve_quotes(finding, call_segments, windows_by_chapter)
                if finding.summary in seen:
                    deduplicated_quotes += len(finding.quotes)
                    continue
                seen.add(finding.summary)
                findings.append(EvidenceFinding(finding, resolved_quotes))
            completed_calls += 1
        except Exception:
            if job.retry_count + 1 >= MAX_ATTEMPTS:
                await session.rollback()
                await record_partial_run(
                    user_id=owner(job),
                    job=job,
                    analysis="knowledge.check-consistency",
                    novel_id=novel_id,
                    sources=scene_sources,
                    prompt=identity,
                    schema=FINDINGS_SCHEMA,
                    resolved=resolved,
                    outcome={
                        "partial": True,
                        "failed_call": current_call,
                        "completed_calls": completed_calls,
                        "planned_calls": plan.planned_calls,
                        "findings": 0,
                        "segments": _segment_payload(plan),
                    },
                    usage=accumulator.snapshot(),
                )
            raise
        await report(round(completed_calls / plan.planned_calls * 100))

    repository = ConsistencyFindingRepository(session, owner(job))
    filed = await repository.create_many(
        novel_id, [entry.parsed for entry in findings], run_id=run.id
    )
    filed_by_summary = {row.summary: row for row in filed}
    spans_written = 0
    for entry in findings:
        row = filed_by_summary.get(entry.parsed.summary)
        if row is None:
            # Already pending in the database: the summary dedup skipped the
            # finding, and its well-formed quotes wrote no evidence.
            deduplicated_quotes += len(entry.parsed.quotes)
            continue
        spans = [
            await attach_evidence(session, owner(job), quote.version, quote.hit)
            for quote in entry.evidence
        ]
        if spans:
            # No span for an unfiled finding: the links ride the finding
            # that exists, in the transaction the commit lands them in.
            await repository.link_evidence(row.id, [span.id for span in spans])
        spans_written += len(spans)
    unresolved_quotes = dropped_quotes + offered_quotes - spans_written
    outcome: dict[str, object] = {
        "findings": len(filed),
        "run_id": str(run.id),
        "unresolved_quotes": unresolved_quotes,
        "deduplicated_quotes": deduplicated_quotes,
        "calls": plan.planned_calls,
        "segments": _segment_payload(plan),
    }
    await finish_run(session, run, outcome, usage=accumulator.snapshot())
    await report(100)
    await session.commit()
    return outcome
