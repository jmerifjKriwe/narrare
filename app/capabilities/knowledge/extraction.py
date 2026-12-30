"""The extract-entities job handler, split out of jobs.py: one function,
one terminal transaction (spec section 9 D10), plus the separate short
partial-run transaction a terminal call failure commits before re-raising.

The chapter is segmented into the profile-derived prompt budget: pure
`segment_text` packs paragraphs at their blank-line seams and splits one
oversized paragraph at code-point boundaries, and `build_extraction_plan`
turns the effective prompt's rendered overhead into the remaining text budget.
One provider call per span carries the exact slice; entities from all calls
are collected in order and filed once. The plan is pure arithmetic and the
same builder a read-only preview uses.
"""

import json
import math
import re
from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.audit_booking import book_audited_call
from app.capabilities.knowledge.evidence import (
    PromptIdentity,
    SceneSource,
    finish_run,
    materialise_scenes,
    record_partial_run,
    run_for_job,
    start_run,
)
from app.capabilities.knowledge.parsing import parse_entities
from app.capabilities.knowledge.prompts import EXTRACTION_KEY, extraction_variables
from app.capabilities.knowledge.prose import owner, projected_prose
from app.capabilities.knowledge.repository import EntitySuggestionRepository, scenes_for_chapter
from app.capabilities.knowledge.usage_snapshot import RunUsageAccumulator
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.context import CHARS_PER_TOKEN, BudgetImpossibleError, text_budget
from app.kernel.contracts.models import ENTITY_TYPES, Chapter
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.jobs import JobFailed
from app.kernel.jobs.worker import MAX_ATTEMPTS
from app.kernel.llm.catalog import compute_cost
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

    from app.capabilities.knowledge.prompts import ParsedEntity
    from app.kernel.jobs.models import Job
    from app.kernel.jobs.worker import ProgressReport
    from app.kernel.llm.resolution import ResolvedProvider


ENTITIES_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "type": {"type": "string", "enum": list(ENTITY_TYPES)},
                    "description": {"type": ["string", "null"]},
                    "relations": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "target": {"type": "string"},
                                "type": {"type": "string"},
                            },
                            "required": ["target", "type"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["name", "type", "description", "relations"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}

# A blank-line seam: two or more line breaks with optional horizontal
# whitespace between them, LF or CRLF — the same seam projected prose joins on.
_PARAGRAPH_SEAM = re.compile(r"(?:\r?\n[ \t]*){2,}")


@dataclass(frozen=True)
class TextSpan:
    """One exact [start, end) slice of a chapter's prose."""

    start: int
    end: int


def segment_text(text: str, budget: int) -> list[TextSpan]:
    """Segment prose into bounded, contiguous, gap-free spans.

    Paragraphs are split at blank-line seams and packed in reading order up to
    ``budget`` characters; one paragraph over the budget is divided at
    Unicode code-point boundaries as the last resort. Empty text yields one
    ``(0, 0)`` span so an empty chapter still makes its one call. Every
    character appears in exactly one span and every span is ``text[start:end]``.
    """
    if budget <= 0:
        raise ValueError("the segmentation budget must be positive")
    if not text:
        return [TextSpan(0, 0)]

    paragraph_ranges: list[tuple[int, int]] = []
    cursor = 0
    for match in _PARAGRAPH_SEAM.finditer(text):
        if match.start() > cursor:
            paragraph_ranges.append((cursor, match.start()))
        cursor = match.end()
    if cursor < len(text):
        paragraph_ranges.append((cursor, len(text)))

    if not paragraph_ranges:
        units: list[tuple[int, int]] = [(0, len(text))]
    else:
        units = []
        previous_end = 0
        for _start, end in paragraph_ranges:
            units.append((previous_end, end))
            previous_end = end
        if previous_end < len(text):
            units.append((previous_end, len(text)))

    spans: list[TextSpan] = []
    current_start: int | None = None
    current_end = 0
    for unit_start, unit_end in units:
        if current_start is not None:
            if unit_end - current_start <= budget:
                current_end = unit_end
                continue
            spans.append(TextSpan(current_start, current_end))
            current_start = None
        pos = unit_start
        while unit_end - pos > budget:
            spans.append(TextSpan(pos, pos + budget))
            pos += budget
        current_start, current_end = pos, unit_end
    if current_start is not None:
        spans.append(TextSpan(current_start, current_end))
    return spans


@dataclass(frozen=True)
class PlanSegment:
    """One planned provider call's slice: which chapter, which span, which call."""

    chapter_id: UUID
    position: int
    title: str
    start: int
    end: int
    call: int


@dataclass(frozen=True)
class AnalysisPlan:
    """The computed scope of one extraction or consistency job.

    ``planned_calls`` is the number of provider passes — the planned work.
    ``max_calls`` is the retry ceiling,
    ``planned_calls * (1 + output_retries) * job_attempts * sdk_dispatches_per_call``
    under ``RETRY_POLICY`` (4 for one pass, 8 for two): the most attempts the
    planned passes can cost with their retries, distinct from the authorized
    maximum a budget grants. The digest binds the preview/confirmation to
    every fact that changes the scope; no policy input enters it.
    """

    analysis: str
    segments: tuple[PlanSegment, ...]
    planned_calls: int
    max_calls: int
    answer_retries: int
    job_attempts: int
    estimated_cost_usd: float | None
    plan_digest: str


STALE_PLAN_MESSAGE = (
    "the plan changed after it was confirmed; review the current plan and start it again"
)
"""The worker's refusal of a job whose saved binding no longer matches the plan.

True for every job that can receive it: a confirmed multi-call plan, a one-call
plan that never showed a dialog, and a job queued before the binding existed.
No re-run; the author's next action is explicit.
"""


def analysis_plan_digest(payload: Mapping[str, object]) -> str:
    """SHA-256 of the payload's canonical sorted JSON, UTF-8 encoded."""
    canonical = json.dumps(
        dict(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return sha256(canonical.encode("utf-8")).hexdigest()


def estimate_plan_cost(prompt_chars: Sequence[int], resolved: ResolvedProvider) -> float | None:
    """Sum the per-call catalog price estimates; ``None`` if any call is unknown.

    Estimated input tokens come from the rendered prompt characters at
    ``CHARS_PER_TOKEN``; output tokens are the resolved profile's reservation.
    Unknown model or price stays ``None`` (never 0); fake/local calls give 0.0.
    """
    total = 0.0
    for chars in prompt_chars:
        cost = compute_cost(
            resolved.info,
            input_tokens=math.ceil(chars / CHARS_PER_TOKEN),
            output_tokens=resolved.resolved_output_tokens,
            base_url=resolved.base_url,
            kind=resolved.kind,
        )
        if cost is None:
            return None
        total += cost
    return round(total, 6)


def _segment_payload(plan: AnalysisPlan) -> list[dict[str, object]]:
    """The outcome's segment list for extraction: exact source intervals."""
    return [
        {
            "chapter_id": str(segment.chapter_id),
            "start": segment.start,
            "end": segment.end,
            "call": segment.call,
        }
        for segment in plan.segments
    ]


async def build_extraction_plan(
    session: AsyncSession,
    user_id: UUID,
    chapter: Chapter,
    prose: str,
    resolved: ResolvedProvider,
    *,
    series_id: UUID | None,
    prompt_map: Mapping[str, str],
    prompt_version: str,
) -> AnalysisPlan:
    """Compute the extraction plan through the recorded prompt snapshot.

    The empty-body render measures the exact effective prompt overhead (an
    override is budgeted too); ``text_budget`` derives the text room, reserving
    the bounded malformed-answer correction allowance, and refuses when
    overhead leaves none. Each span is one call, rendered with its exact slice:
    a rendered prompt over the profile's input room (a duplicated source
    variable, for instance) refuses deterministically before confirmation, and
    the call is priced from its real rendered length. The digest covers every
    scope-moving fact.
    """
    empty_prompt = await render(
        session,
        user_id,
        EXTRACTION_KEY,
        extraction_variables(chapter_title=chapter.title, body=""),
        novel_id=chapter.novel_id,
        series_id=series_id,
        source=prompt_map[EXTRACTION_KEY],
        sources=prompt_map,
    )
    budget = text_budget(
        context_window=resolved.context_window,
        max_output_tokens=resolved.resolved_output_tokens,
        overhead_chars=len(empty_prompt) + CORRECTION_MESSAGE_ALLOWANCE,
        model=resolved.model,
    )
    spans = segment_text(prose, budget.text_chars)
    segments = tuple(
        PlanSegment(
            chapter_id=chapter.id,
            position=chapter.position,
            title=chapter.title,
            start=span.start,
            end=span.end,
            call=call,
        )
        for call, span in enumerate(spans)
    )
    prompt_chars: list[int] = []
    for segment in segments:
        rendered = await render(
            session,
            user_id,
            EXTRACTION_KEY,
            extraction_variables(
                chapter_title=chapter.title,
                body=prose[segment.start : segment.end],
            ),
            novel_id=chapter.novel_id,
            series_id=series_id,
            source=prompt_map[EXTRACTION_KEY],
            sources=prompt_map,
        )
        if len(rendered) + CORRECTION_MESSAGE_ALLOWANCE > budget.input_chars:
            raise BudgetImpossibleError(
                f"a rendered prompt needs {len(rendered)} characters plus"
                f" {CORRECTION_MESSAGE_ALLOWANCE} for a retry, over the"
                f" {budget.input_chars}-character input budget"
            )
        prompt_chars.append(len(rendered))
    planned_calls = len(segments)
    digest_payload: dict[str, object] = {
        "analysis": EXTRACTION_KEY,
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
                "prose_sha256": sha256(prose.encode("utf-8")).hexdigest(),
            }
        ],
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
        analysis=EXTRACTION_KEY,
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


async def extract_entities(
    session: AsyncSession, job: Job, report: ProgressReport
) -> dict[str, object]:
    """Read the chapter, analyse it in budgeted segments, and file suggestions.

    The chapter is read scoped to the job's owner — a job row is user-owned
    and the work must stay inside that owner's rows. The provider call happens
    here, in the worker, never in a request (D14). The plan is recomputed
    before any provider call; a multi-call plan whose payload digest is
    missing or different fails deterministically (no retry, zero calls). The
    whole chapter is covered by the plan's spans; entities from all calls are
    collected in order and filed once in the terminal commit.

    Contract 2.1 (uniform run): the extraction records one run — the chapter's
    scenes as input versions, the prompt identity snapshot, and the outcome —
    in that same terminal commit. On a terminal call failure the handler rolls
    its own session back and writes the partial failed run through
    :func:`record_partial_run` before re-raising; non-terminal attempts leave
    no run and the worker retries once. Missing/invalid IDs or a chapter
    missing from the owner's rows raise ValueError; provider and database
    errors propagate. Success returns ``suggestions``, ``run_id``, ``calls``
    and ``segments``.
    """
    # The idempotency look: the run's committed outcome is the answer
    # (evidence design section 9.1) — a retry after a dead outcome write
    # must not re-ask the provider or re-file suggestions.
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
        chapter_id = UUID(str(job.payload["chapter_id"]))
    except KeyError as error:
        raise ValueError(f"job {job.id} carries no chapter_id") from error
    chapter = await session.scalar(
        select(Chapter).where(Chapter.id == chapter_id, Chapter.user_id == owner(job))
    )
    if chapter is None:
        # Loud, not skipped: a queued job whose chapter vanished must surface
        # as a failed row the user can see, not disappear from the lane.
        raise ValueError(f"chapter {chapter_id} is gone or not the job owner's")

    # One scene read, owner-scoped: the prompt's joined prose and the run's
    # input versions both derive from it (two reads could straddle a
    # concurrent save). Every scene read is materialised on success and on
    # a partial failure.
    novel_id = chapter.novel_id
    scenes = await scenes_for_chapter(session, owner(job), chapter_id)
    body = projected_prose(scenes).get(chapter.id, "")
    novel = await EffectiveCanonRepository(session, owner(job)).owned_novel(novel_id)
    series_id = novel.series_id if novel is not None else None
    scene_sources = [
        SceneSource(novel_id=novel_id, scene_id=scene.id, body=scene.body) for scene in scenes
    ]
    # One prompt snapshot for the fingerprint and every render (the check's
    # discipline): an override saved between two calls cannot move the prompt
    # away from the recorded ``prompt_version``.
    prompt_map = await prompt_sources(
        session, owner(job), EXTRACTION_KEY, chapter.novel_id, series_id=series_id
    )
    identity = PromptIdentity(
        EXTRACTION_KEY,
        await prompt_fingerprint(
            session,
            owner(job),
            EXTRACTION_KEY,
            chapter.novel_id,
            series_id=series_id,
            sources=prompt_map,
        ),
    )
    try:
        resolved = await require_provider(session, owner(job), "knowledge.extract-entities")
    except NotConfiguredError as error:
        if error.code is not ErrorCode.AI_DISABLED:
            # A provider removed between enqueue and run: the race the lane's
            # re-run exists for — the generic path keeps it, as pinned.
            raise
        # Deterministic and chosen: AI switched off between enqueue and run
        # is a choice no retry can fix. The job ends terminally naming it,
        # and the lane's re-run stays unspent (spec §5.2's race guard, for
        # the new code).
        raise JobFailed("extraction cannot run: AI is switched off") from None

    try:
        plan = await build_extraction_plan(
            session,
            owner(job),
            chapter,
            body,
            resolved,
            series_id=series_id,
            prompt_map=prompt_map,
            prompt_version=identity.fingerprint,
        )
    except BudgetImpossibleError as error:
        # The preview refuses this with budget-refused; a race that reaches
        # the worker is deterministic and spends no retry.
        raise JobFailed(f"the chapter does not fit the model's context window: {error}") from None
    # The binding is checked before any provider call, at any pass count: a
    # stored digest or call count that differs from the recomputed plan — or is
    # missing, as on a job queued before the binding existed — ends the job
    # without a re-run. A matching one runs under its original ceiling;
    # nothing in flight is reclassified.
    if (
        job.payload.get("plan_digest") != plan.plan_digest
        or job.payload.get("planned_calls") != plan.planned_calls
    ):
        raise JobFailed(STALE_PLAN_MESSAGE)

    versions = await materialise_scenes(session, owner(job), scene_sources)
    run = await start_run(
        session,
        owner(job),
        job=job,
        analysis="knowledge.extract-entities",
        novel_id=novel_id,
        versions=versions,
        prompt=identity,
        schema=ENTITIES_SCHEMA,
        resolved=resolved,
    )

    accumulator = RunUsageAccumulator()

    async def audit(call: AuditedCall) -> None:
        # Each real attempt — malformed, raising, retried or the final failed
        # job attempt — is booked durably into the anonymous buckets; the
        # committing execution's attempts also enter this run's snapshot.
        await book_audited_call(
            call,
            resolved,
            user_id=owner(job),
            task_key="knowledge.extract-entities",
            accumulator=accumulator,
        )

    collected: list[ParsedEntity] = []
    completed_calls = 0
    current_call = 0
    for index, segment in enumerate(plan.segments):
        current_call = index
        try:
            prompt = await render(
                session,
                owner(job),
                EXTRACTION_KEY,
                extraction_variables(
                    chapter_title=chapter.title,
                    body=body[segment.start : segment.end],
                ),
                novel_id=chapter.novel_id,
                series_id=series_id,
                source=prompt_map[EXTRACTION_KEY],
                sources=prompt_map,
            )
            found = await ask_structured(
                resolved.provider,
                prompt,
                schema=ENTITIES_SCHEMA,
                parse=parse_entities,
                audit=audit,
                max_tokens=resolved.resolved_output_tokens,
            )
            collected.extend(found)
            completed_calls += 1
        except Exception:
            if job.retry_count + 1 >= MAX_ATTEMPTS:
                # Clear the flushed run/versions first so the fresh partial
                # transaction can take the job's one unique run slot.
                await session.rollback()
                await record_partial_run(
                    user_id=owner(job),
                    job=job,
                    analysis="knowledge.extract-entities",
                    novel_id=novel_id,
                    sources=scene_sources,
                    prompt=identity,
                    schema=ENTITIES_SCHEMA,
                    resolved=resolved,
                    outcome={
                        "partial": True,
                        "failed_call": current_call,
                        "completed_calls": completed_calls,
                        "planned_calls": plan.planned_calls,
                        "suggestions": 0,
                        "segments": _segment_payload(plan),
                    },
                    usage=accumulator.snapshot(),
                )
            raise
        await report(round(completed_calls / plan.planned_calls * 100))

    suggestions = EntitySuggestionRepository(session, owner(job))
    filed_suggestions = await suggestions.create_many(chapter.novel_id, chapter_id, collected)
    outcome: dict[str, object] = {
        "suggestions": filed_suggestions,
        "run_id": str(run.id),
        "calls": plan.planned_calls,
        "segments": _segment_payload(plan),
    }
    await finish_run(session, run, outcome, usage=accumulator.snapshot())
    # Progress is the lane's to persist through the report callback — never
    # this session — so the handler's terminal commit stays the only commit
    # the work rides. 100 is the whole job, reported right before returning:
    # the row's status flips only after the handler returns, so 100 never
    # precedes a done row the database lacks.
    await report(100)
    await session.commit()
    return outcome
