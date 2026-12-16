"""The extract-entities job handler, split out of jobs.py: one function,
one transaction (spec section 9 D10).
"""

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.parsing import parse_entities
from app.capabilities.knowledge.prompts import BODY_LIMIT, EXTRACTION_KEY, extraction_variables
from app.capabilities.knowledge.prose import owner, prose_by_chapter
from app.capabilities.knowledge.repository import EntitySuggestionRepository
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.contracts.models import ENTITY_TYPES, Chapter
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.jobs import JobFailed
from app.kernel.llm.audit import record_call
from app.kernel.llm.resolution import require_provider
from app.kernel.llm.structured import AuditedCall, ask_structured
from app.kernel.prompts import render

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

    ``job.payload['chapter_id']`` identifies the chapter as a UUID. Missing or invalid IDs,
    or a chapter missing from the owner's rows, raise ValueError. Invalid
    answers raise MalformedAnswerError; a prompt render the chain refuses
    raises PromptRenderError the same way — a failed, named row; provider and
    database errors propagate.
    Success commits suggestions and the call audit, reports progress=100
    through the lane's callback, and returns ``suggestions`` as the parsed
    entity count, including duplicates skipped during filing. Provider or
    answer-validation failures create no audit row.
    """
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

    body = (await prose_by_chapter(session, owner(job), [chapter.id])).get(chapter.id, "")
    novel = await EffectiveCanonRepository(session, owner(job)).owned_novel(chapter.novel_id)
    truncated = len(body) > BODY_LIMIT
    # The prompt renders through the registry's effective chain — the novel's
    # override, else its series tier (the novel's series, unconditionally,
    # as the consistency job rides it), else the global one, else bundled. The cut
    # stays here: the body behind the marker is never over the bound. A render
    # the chain refuses raises PromptRenderError, which fails this row the way
    # a MalformedAnswerError does — a failed, named job, nothing written.
    prompt = await render(
        session,
        owner(job),
        EXTRACTION_KEY,
        extraction_variables(chapter_title=chapter.title, body=body[:BODY_LIMIT]),
        novel_id=chapter.novel_id,
        series_id=novel.series_id if novel is not None else None,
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

    async def audit(call: AuditedCall) -> None:
        # The audit row rides the handler's terminal commit with the rows it
        # files: the call is part of the work. A raise before the commit — a
        # malformed answer twice over, a dead provider — writes no row; the
        # rollback would take it anyway (D3, D14). The retry audits as its
        # own call because it is one. The row names the job that drove it —
        # the run's link, so the audit joins the run record later.
        await record_call(
            session,
            user_id=owner(job),
            task_key="knowledge.extract-entities",
            provider_kind=resolved.kind,
            model=resolved.model,
            latency_ms=call.latency_ms,
            status="ok",
            prompt_text=call.prompt,
            response_text=call.answer,
            input_tokens=call.usage.input_tokens if call.usage else None,
            output_tokens=call.usage.output_tokens if call.usage else None,
            novel_id=chapter.novel_id,
            job_id=job.id,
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
    )

    suggestions = EntitySuggestionRepository(session, owner(job))
    await suggestions.create_many(chapter.novel_id, chapter_id, entities)
    # Progress is the lane's to persist through the report callback — never
    # this session — so the handler's terminal commit stays the only commit
    # the work rides. 100 is the whole job, reported right before returning:
    # the row's status flips only after the handler returns, so 100 never
    # precedes a done row the database lacks.
    await report(100)
    await session.commit()
    return {"suggestions": len(entities), "truncated": truncated}
