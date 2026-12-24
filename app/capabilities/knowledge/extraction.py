"""The extract-entities job handler, split out of jobs.py: one function,
one transaction (spec section 9 D10).
"""

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.evidence import (
    PromptIdentity,
    SceneSource,
    finish_run,
    materialise_scenes,
    run_for_job,
    start_run,
)
from app.capabilities.knowledge.parsing import parse_entities
from app.capabilities.knowledge.prompts import BODY_LIMIT, EXTRACTION_KEY, extraction_variables
from app.capabilities.knowledge.prose import owner, projected_prose
from app.capabilities.knowledge.repository import EntitySuggestionRepository, scenes_for_chapter
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.contracts.models import ENTITY_TYPES, Chapter
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.jobs import JobFailed
from app.kernel.llm.audit import book_call
from app.kernel.llm.contract import error_code
from app.kernel.llm.resolution import require_provider
from app.kernel.llm.structured import AuditedCall, ask_structured
from app.kernel.prompts import prompt_fingerprint, prompt_sources, render

if TYPE_CHECKING:
    from app.kernel.jobs.models import Job
    from app.kernel.jobs.worker import ProgressReport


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


async def extract_entities(
    session: AsyncSession, job: Job, report: ProgressReport
) -> dict[str, object]:
    """Read the chapter, prompt the provider, and file pending entity suggestions.

    The chapter is read scoped to the job's owner — a job row is user-owned
    and the work must stay inside that owner's rows. The provider call happens
    here, in the worker, never in a request (D14); everything this handler
    writes commits once at the end, so a raise leaves no half-written queue.

    Contract 2.1 (uniform run): like the consistency check, the extraction
    records one run — the chapter's scenes as input versions, the prompt
    identity snapshot, and the outcome — in that same terminal commit. No
    evidence span is created for a suggestion; `materialise_scenes` still
    re-resolves existing spans for the scenes it reads, as every source read
    does.

    ``job.payload['chapter_id']`` identifies the chapter as a UUID. Missing or invalid IDs,
    or a chapter missing from the owner's rows, raise ValueError. Invalid
    answers raise MalformedAnswerError; a prompt render the chain refuses
    raises PromptRenderError the same way — a failed, named row; provider and
    database errors propagate.
    Success commits the run and suggestions together, reports progress=100
    through the lane's callback, and returns ``suggestions`` as the parsed
    entity count, including duplicates skipped during filing, plus
    ``truncated`` and the ``run_id``. Provider or answer-validation failures
    create no run or suggestion, but each real provider attempt is already
    booked durably in its own short transaction.
    """
    # The idempotency look: the run's committed outcome is the answer
    # (evidence design section 9.1) — a retry after a dead outcome write
    # must not re-ask the provider or re-file suggestions.
    existing = await run_for_job(session, owner(job), job.id)
    if existing is not None:
        stored = existing.outcome
        if stored is None:
            raise ValueError(f"the run of job {job.id} committed without an outcome")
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
    # concurrent save). `run_sources` means: the scenes this join was built
    # from, as read — including any beyond the prompt-side cut below.
    scenes = await scenes_for_chapter(session, owner(job), chapter_id)
    body = projected_prose(scenes).get(chapter.id, "")
    novel = await EffectiveCanonRepository(session, owner(job)).owned_novel(chapter.novel_id)
    series_id = novel.series_id if novel is not None else None
    truncated = len(body) > BODY_LIMIT
    versions = await materialise_scenes(
        session,
        owner(job),
        [
            SceneSource(novel_id=chapter.novel_id, scene_id=scene.id, body=scene.body)
            for scene in scenes
        ],
    )
    # One prompt snapshot for the fingerprint and the render (the check's
    # discipline): an override saved between the two cannot move the prompt
    # away from the recorded `prompt_version`. The cut stays here: the body
    # behind the marker is never over the bound. A render the chain refuses
    # raises PromptRenderError, which fails this row the way a
    # MalformedAnswerError does — a failed, named job, nothing written. The
    # chain the snapshot walks is the effective one with its series tier:
    # the novel's override, else its series row (the novel's series,
    # unconditionally, as the consistency job rides it), else the global
    # one, else the bundled template (Contract 2.6 prompt scope, Rule 7).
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
    prompt = await render(
        session,
        owner(job),
        EXTRACTION_KEY,
        extraction_variables(chapter_title=chapter.title, body=body[:BODY_LIMIT]),
        novel_id=chapter.novel_id,
        series_id=series_id,
        source=prompt_map[EXTRACTION_KEY],
        sources=prompt_map,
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

    run = await start_run(
        session,
        owner(job),
        job=job,
        analysis="knowledge.extract-entities",
        novel_id=chapter.novel_id,
        versions=versions,
        prompt=identity,
        schema=ENTITIES_SCHEMA,
        resolved=resolved,
    )

    async def audit(call: AuditedCall) -> None:
        # Each real attempt — malformed, raising, retried or the final failed
        # job attempt — is booked at once in its own short transaction, so a
        # later rollback of the job handler cannot erase it. The row names the
        # job, the run and the prompt key so the audit joins the run record in
        # one hop; a failed parse or raise carries its own outcome and code.
        failure = call.failure_text
        await book_call(
            attempt_id=call.attempt_id,
            user_id=owner(job),
            task_key="knowledge.extract-entities",
            provider_kind=resolved.kind,
            model=resolved.model,
            latency_ms=call.latency_ms,
            status="error" if failure is not None or call.parse_error is not None else "ok",
            prompt_text=call.prompt,
            response_text=call.answer,
            error=failure or call.parse_error,
            error_code=(
                str(error_code(call.failure))
                if call.failure is not None
                else ErrorCode.EXTRACTION_FAILED
                if call.parse_error is not None
                else None
            ),
            input_tokens=call.usage.input_tokens if call.usage else None,
            output_tokens=call.usage.output_tokens if call.usage else None,
            novel_id=chapter.novel_id,
            prompt_key=EXTRACTION_KEY,
            job_id=job.id,
            run_id=run.id,
            profile_id=resolved.profile_id,
            base_url=resolved.base_url,
            kind=resolved.kind,
            info=resolved.info,
        )

    entities = await ask_structured(
        resolved.provider,
        prompt,
        schema=ENTITIES_SCHEMA,
        parse=parse_entities,
        audit=audit,
        max_tokens=resolved.resolved_output_tokens,
    )

    suggestions = EntitySuggestionRepository(session, owner(job))
    await suggestions.create_many(chapter.novel_id, chapter_id, entities)
    outcome: dict[str, object] = {
        "suggestions": len(entities),
        "truncated": truncated,
        "run_id": str(run.id),
    }
    await finish_run(session, run, outcome)
    # Progress is the lane's to persist through the report callback — never
    # this session — so the handler's terminal commit stays the only commit
    # the work rides. 100 is the whole job, reported right before returning:
    # the row's status flips only after the handler returns, so 100 never
    # precedes a done row the database lacks.
    await report(100)
    await session.commit()
    return outcome
