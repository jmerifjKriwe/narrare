"""Knowledge's background jobs: handlers the api app discovers by convention.

One job kind, one function (spec §9 D10). A handler receives its own session
and owns its transaction: the provider call, the filed rows and the audit row
all ride one commit at the end — a malformed answer raises before any row
exists, and the lane records the failure with nothing written.
"""

from json import JSONDecodeError, loads
from typing import TYPE_CHECKING, NamedTuple, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.knowledge.evidence import (
    PromptIdentity,
    SceneSource,
    attach_evidence,
    finish_run,
    materialise_scenes,
    run_for_job,
    start_run,
)
from app.capabilities.knowledge.models import (  # noqa: TC001  the NamedTuples' field types evaluate
    SourceVersion,
)
from app.capabilities.knowledge.prompts import (
    BODY_LIMIT,
    CONSISTENCY_KEY,
    EXTRACTION_KEY,
    ParsedEntity,
    ParsedFinding,
    ParsedRelation,
    consistency_variables,
    extraction_variables,
)
from app.capabilities.knowledge.repository import (
    ChunkRepository,
    ConsistencyFindingRepository,
    DocumentRepository,
    EntityRepository,
    EntitySuggestionRepository,
)
from app.kernel.content import project_text
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import ENTITY_TYPES, Chapter, Novel, Scene
from app.kernel.embeddings import resolve_embedding_provider
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.state import REEMBED_JOB_KIND
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.evidence import MAX_QUOTE_LENGTH, Resolved, resolve_quote
from app.kernel.jobs import JobFailed
from app.kernel.llm.audit import record_call
from app.kernel.llm.resolution import AiDisabled, require_provider
from app.kernel.llm.structured import AuditedCall, MalformedAnswerError, ask_structured
from app.kernel.prompts import prompt_fingerprint, prompt_sources, render
from app.kernel.secrets import KeyUnavailableError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from app.kernel.jobs.models import Job
    from app.kernel.jobs.worker import JobHandler, ProgressReport

KIND = "extract-entities"
KIND_CHECK = "check-consistency"


# The width of EntitySuggestion.name (and Entity.name): String(200). A longer
# name is the provider breaking the contract, and parse_entities is where it
# is refused — the database's own verdict would arrive as a DataError after
# the fact, which is not this contract's error and says nothing about the answer.
MAX_NAME_LENGTH = 200

# The width of ConsistencyFinding.summary: String(200), refused at parse for
# the same reason the name is.
MAX_SUMMARY_LENGTH = 200

# A relation's target names an entity, so it answers to the name column's
# width; its type answers to EntityRelation.relation_type's. Both are refused
# at parse — the database's own verdict would arrive after the fact, as a
# DataError that says nothing about the answer.
MAX_TARGET_LENGTH = 200
MAX_RELATION_TYPE_LENGTH = 80


def _refuse(shape: str, reason: str, shown: object) -> MalformedAnswerError:
    """Build a parse error with at most 200 characters of the rejected value's repr."""
    return MalformedAnswerError(f"not a JSON array of {shape}: {reason} ({repr(shown)[:200]})")


def _items_of(shape: str, document: object) -> list[object]:
    """The answer's items array, refusing every other document shape.

    The root is an object because structured outputs rejects an array root;
    a bare array is therefore a contract violation, not a tolerated variant
    — accepting both would let a prompt regression pass as green.
    """
    if not isinstance(document, dict):
        raise _refuse(shape, "the answer is not an object with an items array", document)
    # JSON object keys are strings by contract (RFC 8259); the cast states
    # that contract on the type level — the value is re-checked right below.
    record = cast("dict[str, object]", document)
    raw_items = record.get("items")
    if not isinstance(raw_items, list):
        raise _refuse(shape, "the answer is not an object with an items array", record)
    # isinstance narrows to list[Unknown]; the cast restates the check above
    # as the type the callers' loops already re-verify per item.
    return cast("list[object]", raw_items)


# The shape parse_entities accepts, sent as the response schema: one place
# holds the ask and the check, so they cannot drift. The root is an object,
# not the array the answers used to be: structured outputs (the OpenAI
# contract the adapter speaks) rejects an array root outright, so the ask
# and the answer share the {"items": [...]} shape. Every item carries its
# relations — required, like the name: an answer that cannot say what it
# proposes is not a valid answer.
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


def parse_entities(answer: str) -> list[ParsedEntity]:
    """The provider's answer as entities, or a loud refusal.

    Defensive on purpose: a non-JSON answer, a non-array document or an item
    without a name, or with one too long for its column, with an unknown
    type, a non-string description, or a missing or malformed relations
    array raises, so the job fails and nothing is written — the alternative,
    skipping bad items, would silently shrink the review queue and hide a
    prompt regression behind a green job.

    Raise MalformedAnswerError for these refusals. Names must be nonblank and
    at most 200 characters; descriptions may be absent or null; the relations
    are required — every proposal needs a nonblank target of at most 200
    characters and a nonblank type of at most 80. An empty array returns an
    empty list, and valid strings are preserved without trimming.
    """
    try:
        document: object = loads(answer)
    except JSONDecodeError as error:
        raise _refuse("entities", "the answer is not JSON", answer) from error
    items = _items_of("entities", document)
    entities: list[ParsedEntity] = []
    for entry in items:
        if not isinstance(entry, dict):
            raise _refuse("entities", "an item is not an object", entry)
        # JSON object keys are strings by contract (RFC 8259); the cast states
        # that contract on the type level — every value is still checked below.
        item = cast("dict[str, object]", entry)
        name = item.get("name")
        type_ = item.get("type")
        description = item.get("description")
        if not isinstance(name, str) or not name.strip():
            raise _refuse("entities", "an item has no name", item)
        if len(name) > MAX_NAME_LENGTH:
            raise _refuse(
                # The name's true length rides the reason: the repr below
                # clips the shown item, so without the count a 2000-character
                # name would look like a 200-character one.
                "entities",
                f"an item's name is {len(name)} characters, over the {MAX_NAME_LENGTH} limit",
                item,
            )
        if type_ not in ENTITY_TYPES:
            raise _refuse(
                "entities", f"an item's type is not one of {'|'.join(ENTITY_TYPES)}", item
            )
        if description is not None and not isinstance(description, str):
            raise _refuse("entities", "an item's description is not a string", item)
        entities.append(ParsedEntity(name, type_, description, _parse_relations(item)))
    return entities


def _parse_relations(item: dict[str, object]) -> list[ParsedRelation]:
    """The item's proposals, or a loud refusal: required, and every proposal
    must carry a target and a type the columns can hold."""
    relations = item.get("relations")
    if not isinstance(relations, list):
        raise _refuse("entities", "an item has no relations array", item)
    # isinstance narrows to list[Unknown]; the cast restates the check above
    # as the type the loop below re-verifies per proposal.
    proposals = cast("list[object]", relations)
    parsed: list[ParsedRelation] = []
    for proposal in proposals:
        if not isinstance(proposal, dict):
            raise _refuse("entities", "a relation is not an object", proposal)
        proposal_item = cast("dict[str, object]", proposal)
        target = proposal_item.get("target")
        relation_type = proposal_item.get("type")
        if not isinstance(target, str) or not target.strip():
            raise _refuse("entities", "a relation has no target", proposal_item)
        if len(target) > MAX_TARGET_LENGTH:
            raise _refuse(
                "entities",
                f"a relation's target is {len(target)} characters,"
                f" over the {MAX_TARGET_LENGTH} limit",
                proposal_item,
            )
        if not isinstance(relation_type, str) or not relation_type.strip():
            raise _refuse("entities", "a relation has no type", proposal_item)
        if len(relation_type) > MAX_RELATION_TYPE_LENGTH:
            raise _refuse(
                "entities",
                f"a relation's type is {len(relation_type)} characters,"
                f" over the {MAX_RELATION_TYPE_LENGTH} limit",
                proposal_item,
            )
        parsed.append(ParsedRelation(target, relation_type))
    return parsed


# The shape parse_findings accepts, sent as the response schema: one place
# holds the ask and the check, so they cannot drift.
# The object root is the structured-outputs contract (see ENTITIES_SCHEMA).
# Each finding names the readings it rests on, one {"quote": string} per
# reading (PR 2): the parse drops the broken ones and counts them, the job
# resolves the kept ones against the versions the run read.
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


def parse_findings(answer: str) -> list[ParsedFinding]:
    """The provider's answer as findings, or a loud refusal.

    Defensive the way parse_entities is: a non-JSON answer, a non-array
    document, an item that is not an object, without a summary, with a blank
    or over-long one, or with a non-string detail raises, so the job fails
    and nothing is written — the alternative, skipping bad items, would
    silently shrink the findings queue and hide a prompt regression behind
    a green job.

    Raise MalformedAnswerError for these refusals. Summaries must be nonblank
    and at most 200 characters; details may be absent or null. An empty array
    returns an empty list, and valid strings are preserved without trimming.

    The quotes never refuse the finding (PR 2): a missing ``quotes`` key or a
    non-list value offers no evidence, and a quote entry that is not an
    object, or whose ``quote`` is not a nonblank string of at most
    ``MAX_QUOTE_LENGTH`` characters, is dropped and counted on
    ``dropped_quotes`` — one broken reading costs itself, never the finding.
    An identical well-formed string on one finding parses once, at its first
    occurrence: the repeat is neither evidence nor a drop.
    """
    try:
        document: object = loads(answer)
    except JSONDecodeError as error:
        raise _refuse("findings", "the answer is not JSON", answer) from error
    items = _items_of("findings", document)
    findings: list[ParsedFinding] = []
    for entry in items:
        if not isinstance(entry, dict):
            raise _refuse("findings", "an item is not an object", entry)
        item = cast("dict[str, object]", entry)
        summary = item.get("summary")
        detail = item.get("detail")
        if not isinstance(summary, str) or not summary.strip():
            raise _refuse("findings", "an item has no summary", item)
        if len(summary) > MAX_SUMMARY_LENGTH:
            raise _refuse(
                # The summary's true length rides the reason, the way the
                # entity parse's does: the repr below clips the shown item.
                "findings",
                f"an item's summary is {len(summary)} characters,"
                f" over the {MAX_SUMMARY_LENGTH} limit",
                item,
            )
        if detail is not None and not isinstance(detail, str):
            raise _refuse("findings", "an item's detail is not a string", item)
        quotes, dropped = _parse_quotes(item)
        findings.append(ParsedFinding(summary, detail, quotes, dropped))
    return findings


def _parse_quotes(item: dict[str, object]) -> tuple[tuple[str, ...], int]:
    """The item's offered readings, and how many of its entries broke the shape.

    A missing or non-list ``quotes`` offers no evidence and counts nothing;
    every list entry must carry a nonblank string ``quote`` of at most
    ``MAX_QUOTE_LENGTH`` characters, or it is the one that drops. An
    identical well-formed string within one finding collapses to its first
    occurrence — compared as-is, no folding — and is neither a drop nor an
    offer: a repeated identical reading adds no information, and the
    counters stay honest because the dedupe removes the offer and its
    would-be span together.
    """
    offered = item.get("quotes")
    if not isinstance(offered, list):
        return (), 0
    quotes: list[str] = []
    seen: set[str] = set()
    dropped = 0
    for entry in cast("list[object]", offered):
        quote = cast("dict[str, object]", entry).get("quote") if isinstance(entry, dict) else None
        if not isinstance(quote, str) or not quote.strip() or len(quote) > MAX_QUOTE_LENGTH:
            dropped += 1
            continue
        if quote in seen:
            continue
        seen.add(quote)
        quotes.append(quote)
    return tuple(quotes), dropped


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


def _resolve_quotes(
    finding: ParsedFinding,
    group: Sequence[Chapter],
    version_by_scene: Mapping[UUID, SourceVersion],
    sources_by_chapter: Mapping[UUID, list[SceneSource]],
) -> tuple[ResolvedQuote, ...]:
    """Each offered reading resolved against the group's scene versions, in
    reading order — the chapters of the group, then their scenes by position.
    The first scene whose normal form answers ``Resolved`` names the version;
    a miss elsewhere does not stop the walk, and a quote that resolves
    nowhere rides the finding unresolved."""
    normal_by_scene: dict[UUID, str] = {}
    resolved: list[ResolvedQuote] = []
    for quote in finding.quotes:
        hit: ResolvedQuote | None = None
        for chapter in group:
            for source in sources_by_chapter.get(chapter.id, []):
                version = version_by_scene.get(source.scene_id)
                if version is None:  # a skipped chapter's scene: never read
                    continue
                normal = normal_by_scene.get(source.scene_id)
                if normal is None:
                    normal = project_text(version.text, SCENE_PROFILE_ID)
                    normal_by_scene[source.scene_id] = normal
                found = resolve_quote(normal, quote)
                if isinstance(found, Resolved):
                    hit = ResolvedQuote(version, found)
                    break
            if hit is not None:
                break
        if hit is not None:
            resolved.append(hit)
    return tuple(resolved)


def projected_prose(scenes: Sequence[Scene]) -> dict[UUID, str]:
    """The projected join, from scene rows already read: each stored body
    projected to plain text and joined in position order with a blank line,
    the manuscript's paragraph seam. The scenes must arrive in their reading
    order (chapter, then position) — the order the check's and this module's
    own reads use. The projection is spec §8's: the extraction and
    consistency prompts receive words, never the storage's Markdown markers.
    """
    bodies: dict[UUID, list[str]] = {}
    for scene in scenes:
        bodies.setdefault(scene.chapter_id, []).append(project_text(scene.body, SCENE_PROFILE_ID))
    return {chapter_id: "\n\n".join(parts) for chapter_id, parts in bodies.items()}


async def prose_by_chapter(
    session: AsyncSession, user_id: UUID, chapter_ids: Sequence[UUID]
) -> dict[UUID, str]:
    """Each chapter's prose as its scenes carry it (W4 §5): the scene bodies
    projected to plain text and joined in position order with a blank line.
    A chapter is a grouping shell now — its prose lives on its scenes — so
    the jobs read the scenes, never the retired chapter body. Each body is
    projected through the scene profile before the join, so a single-scene
    chapter reads back as that scene's plain projection (the migration's wrap
    included), not its stored Markdown bytes. The join is the one convention
    the interchange export shares: an empty chapter reads "". Scoped to the
    job's owner; chapters without scenes have no entry and the caller's
    ``.get(..., "")`` answers the empty prose.
    """
    if not chapter_ids:
        return {}
    scenes = (
        await session.scalars(
            select(Scene)
            .where(Scene.chapter_id.in_(chapter_ids), Scene.user_id == user_id)
            .order_by(Scene.chapter_id, Scene.position)
        )
    ).all()
    return projected_prose(scenes)


def owner(job: Job) -> UUID:
    """The job's owning user — never absent for a knowledge kind.

    The jobs table's CHECK fences ownerless rows to the download kind (the
    wizard's installation work), so a knowledge job always carries the user
    whose request enqueued it; this narrow is the model's ``UUID | None``
    meeting that fact, typed once instead of asserted at every use — an
    explicit named error, not an ``assert`` that ``python -O`` strips into
    an ``AttributeError``.
    """
    user_id = job.user_id
    if user_id is None:
        raise RuntimeError(
            f"job {job.id} of kind {job.kind!r} carries no user:"
            " only the download kind runs ownerless"
        )
    return user_id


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
    truncated = len(body) > BODY_LIMIT
    # The prompt renders through the registry's effective chain — the novel's
    # override, else the user's global one, else the bundled template. The cut
    # stays here: the body behind the marker is never over the bound. A render
    # the chain refuses raises PromptRenderError, which fails this row the way
    # a MalformedAnswerError does — a failed, named job, nothing written.
    prompt = await render(
        session,
        owner(job),
        EXTRACTION_KEY,
        extraction_variables(chapter_title=chapter.title, body=body[:BODY_LIMIT]),
        novel_id=chapter.novel_id,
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


def chapter_groups(
    chapters: Sequence[Chapter],
    prose: dict[UUID, str],
) -> tuple[list[list[Chapter]], list[dict[str, object]]]:
    """Pack chapters into prompt-sized groups in reading order.

    A group carries at most ``BODY_LIMIT`` characters of prose, so a pass cannot
    overflow a real model's window. The prose is the chapter's scenes joined
    (:func:`prose_by_chapter`), not a chapter column. Chapters over the bound on
    their own come back as skipped: a chapter half-read would yield findings
    that claim a completeness the check does not have.
    """
    groups: list[list[Chapter]] = []
    skipped: list[dict[str, object]] = []
    current: list[Chapter] = []
    size = 0
    for chapter in chapters:
        body = prose.get(chapter.id, "")
        if len(body) > BODY_LIMIT:
            # Position and stored title, no invented wording: a chapter usually
            # has no title yet (renaming is WP6), and the dock carries the
            # localized fallback. The backend must not speak one locale.
            skipped.append({"position": chapter.position, "title": chapter.title})
            continue
        if current and size + len(body) > BODY_LIMIT:
            groups.append(current)
            current = []
            size = 0
        current.append(chapter)
        size += len(body)
    if current:
        groups.append(current)
    return groups, skipped


async def check_consistency(
    session: AsyncSession, job: Job, report: ProgressReport
) -> dict[str, object]:
    """Read the novel in prompt-sized chapter groups and file pending findings.

    Map-reduce over chapters: chapters are packed greedily into groups under
    ``BODY_LIMIT`` (a group is one provider pass), findings are merged across
    groups and deduplicated by summary. A chapter over the bound is never sent
    and is returned as skipped by title — a partially checked chapter would be
    a lie a writer acts on. A novel whose chapters all fit makes exactly one
    pass, which is what the check always did.

    The handler's first act is the idempotency look (design §9.1): a committed
    run for this job means the terminal commit landed and only the lane's
    outcome write died — the stored outcome is returned, and no second
    provider pass, run row or finding set is made. A first attempt that fails
    before its commit leaves nothing, so the retry starts clean.

    The check also writes the run record (design §9.2): the stored scene
    bodies it reads are materialised as versions (``source_versions``, deduped
    by content), the run row (``analysis_runs``) names the job, the novel, the
    prompt and schema fingerprints and the resolved model configuration, and
    ``run_sources`` links the run to the exact versions it read. Skipped
    chapters are never referenced — they leave no version. The prompt's
    chapters read the projected prose as always; the versions keep the stored
    text, whose hash is the scene read's own ``body_version``. Each filed
    finding's offered readings are resolved against those versions (PR 2):
    one span per resolved quote, linked to the finding in the same
    transaction, and the two outcome counters — ``unresolved_quotes`` (every
    quote that made no evidence) and ``deduplicated_quotes`` (the subset the
    summary dedup skipped) — name the quotes that never became evidence. The
    outcome is written once onto the run (:func:`finish_run`) and everything
    — versions, run, links, findings, spans, audit rows — rides the handler's
    one terminal commit: a raise leaves no run, as it leaves no findings.

    The novel's chapters and entities are read scoped to the job's owner.
    The provider calls happen here, in the worker, never in a request (D14).
    A novel without chapters, or one whose every chapter is over the bound,
    makes no provider call and files no findings — and still leaves its run
    row, written before the group loop.

    ``job.payload['novel_id']`` identifies the novel as a UUID. Missing or invalid IDs,
    or a novel missing from the owner's rows, raise ValueError. Invalid answers
    raise MalformedAnswerError; a prompt render the chain refuses raises
    PromptRenderError the same way — a failed, named row; provider and
    database errors propagate.
    Progress is reported through the lane's callback after each group; success
    commits findings and every call's audit together, and returns ``findings``
    as the filed count plus ``skipped_chapters``. A failure writes no audit row.
    """
    # The idempotency look: the run's committed outcome is the answer (§9.1).
    # A committed run always carries its outcome — ``finish_run`` wrote it in
    # the same transaction; a run without one is a defect that fails loudly.
    existing = await run_for_job(session, owner(job), job.id)
    if existing is not None:
        stored = existing.outcome
        if stored is None:
            raise ValueError(f"the run of job {job.id} committed without an outcome")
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
    entities = await EntityRepository(session, owner(job)).list_for_novel(novel_id)

    canon = [(entity.name, entity.type) for entity in entities]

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
    groups, skipped = chapter_groups(chapters, prose)
    sources_by_chapter: dict[UUID, list[SceneSource]] = {}
    for scene in scenes:
        sources_by_chapter.setdefault(scene.chapter_id, []).append(
            SceneSource(novel_id=novel.id, scene_id=scene.id, body=scene.body)
        )
    # Only the chapters a pass will carry are referenced: a skipped chapter
    # was never read, so it leaves no version behind.
    sent = [chapter for group in groups for chapter in group]
    scene_sources = [
        source for chapter in sent for source in sources_by_chapter.get(chapter.id, [])
    ]
    versions = await materialise_scenes(session, owner(job), scene_sources)
    # The scene a finding's quote resolved in: versions and sources share the
    # order, so the map answers the walk's lookups once, before the loop.
    version_by_scene = dict(
        zip([source.scene_id for source in scene_sources], versions, strict=True)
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
    # One snapshot for the fingerprint and every group's render: an override
    # saved between groups cannot move the provider prompt away from the
    # recorded ``prompt_version`` (READ COMMITTED — the re-read would land on
    # the newer row). The hash is computed over the same map the renders use.
    sources = await prompt_sources(session, owner(job), CONSISTENCY_KEY, novel_id)
    identity = PromptIdentity(
        CONSISTENCY_KEY,
        await prompt_fingerprint(session, owner(job), CONSISTENCY_KEY, novel_id, sources=sources),
    )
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

    async def audit(call: AuditedCall) -> None:
        # One row per pass, riding the terminal commit with the findings: a
        # raise before the commit writes none (D3), and a retry audits as the
        # separate call it is. The row names the job, the run and the prompt
        # key, so the audit joins the run record in one hop.
        await record_call(
            session,
            user_id=owner(job),
            task_key="knowledge.check-consistency",
            provider_kind=resolved.kind,
            model=resolved.model,
            latency_ms=call.latency_ms,
            status="ok",
            prompt_text=call.prompt,
            response_text=call.answer,
            input_tokens=call.usage.input_tokens if call.usage else None,
            output_tokens=call.usage.output_tokens if call.usage else None,
            novel_id=novel_id,
            prompt_key=CONSISTENCY_KEY,
            job_id=job.id,
            run_id=run.id,
            profile_id=resolved.profile_id,
            base_url=resolved.base_url,
            kind=resolved.kind,
            info=resolved.info,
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
    done = 0
    total = sum(len(group) for group in groups)
    if total:
        # A re-run must not inherit the previous run's percentage.
        await report(0)
    for group in groups:
        # Render through the snapshot: the entry source and every include
        # come from the map the run recorded, so each group renders exactly
        # what the fingerprint hashed. (Without the snapshot the chain would
        # re-read the effective rows and could drift mid-run.)
        rendered = await render(
            session,
            owner(job),
            CONSISTENCY_KEY,
            consistency_variables(
                entities=canon,
                chapters=[(chapter.title, prose.get(chapter.id, "")) for chapter in group],
            ),
            novel_id=novel_id,
            source=sources[CONSISTENCY_KEY],
            sources=sources,
        )
        found = await ask_structured(
            resolved.provider,
            rendered,
            schema=FINDINGS_SCHEMA,
            parse=parse_findings,
            audit=audit,
        )
        offered_quotes += sum(len(finding.quotes) for finding in found)
        dropped_quotes += sum(finding.dropped_quotes for finding in found)
        for finding in found:
            # Resolve against the producing group before dedup (design §9.2).
            # A duplicate's resolutions are discarded; its quotes count
            # toward deduplicated_quotes and write no spans.
            resolved_quotes = _resolve_quotes(finding, group, version_by_scene, sources_by_chapter)
            if finding.summary in seen:
                deduplicated_quotes += len(finding.quotes)
                continue
            seen.add(finding.summary)
            findings.append(EvidenceFinding(finding, resolved_quotes))
        done += len(group)
        await report(round(done / total * 100))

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
        "skipped_chapters": skipped,
        "run_id": str(run.id),
        "unresolved_quotes": unresolved_quotes,
        "deduplicated_quotes": deduplicated_quotes,
    }
    await finish_run(session, run, outcome)
    await report(100)
    await session.commit()
    return outcome


async def _generation_name(session: AsyncSession, user_id: UUID, profile_id: UUID | None) -> str:
    """A generation's name for the failure that names both: the profile's
    own, or the environment's when the generation is the NULL one. A column
    read, so a profile row the session already carries cannot answer from a
    stale snapshot."""
    if profile_id is None:
        return "the environment"
    name = await session.scalar(
        select(EmbeddingProfile.name).where(
            EmbeddingProfile.id == profile_id, EmbeddingProfile.user_id == user_id
        )
    )
    return name or f"profile {profile_id}"


async def reembed_documents(
    session: AsyncSession, job: Job, report: ProgressReport
) -> dict[str, object]:
    """Move the corpus into the job's generation, one document per commit.

    The payload freezes the target — ``profile_id`` (``null`` is the
    environment's generation) and the ``total_documents`` the percentage
    divides by — and the handler resolves the embedding boundary itself,
    the way a request's dependency would: the job runs outside any request.

    Each round re-reads the active generation from the database *before*
    picking the next stale document, so a profile switched under a running
    job ends it terminally, naming the generation the job was moving to and
    the one the user activated — finishing the walk would stamp half the
    corpus with a generation that no longer serves.

    A stale document's stored chunk texts are embedded with role
    ``passage`` and written back with the new vectors, the new width and
    the new stamp, and that document commits alone (the lane's re-run finds
    the moved documents moved and continues with exactly the rest). An
    embed that raises for reasons no retry can fix is the caller's
    :class:`JobFailed` verdict; everything else propagates and earns the
    lane's one re-run. Progress is ``100 * moved / total``, reported
    through the lane's callback — never this session.
    """
    raw_profile = job.payload.get("profile_id")
    generation = UUID(str(raw_profile)) if raw_profile else None
    documents_total = job.payload.get("total_documents")
    total = int(documents_total) if isinstance(documents_total, int) else 0
    try:
        provider = await resolve_embedding_provider(session, owner(job))
    except NotConfiguredError as error:
        # Deterministic: the profile's snapshot no longer serves — a moved
        # catalog pin, an entry that left the catalog. No retry can fix it,
        # so the job ends terminally naming the problem and the lane's
        # re-run stays unspent.
        raise JobFailed(f"the re-embed cannot serve its model: {error}") from None
    except KeyUnavailableError as error:
        # Equally deterministic: the key tier cannot produce the key.
        raise JobFailed(f"the re-embed cannot read its key: {error}") from None
    if isinstance(provider, AiDisabled):
        # Deterministic and chosen: AI is switched off, so no boundary may
        # serve. The job ends terminally naming it, and the lane's re-run
        # stays unspent.
        raise JobFailed("the re-embed cannot serve its model: AI is switched off")
    if provider is None:
        # Deterministic: no retry serves a boundary that is not there.
        raise JobFailed("no embedding model serves the re-embed; configure one and start it again")
    documents = DocumentRepository(session, owner(job))
    chunks_of = ChunkRepository(session, owner(job))
    moved = 0
    while True:
        active = (
            await session.execute(
                select(EmbeddingProfile.id, EmbeddingProfile.name).where(
                    EmbeddingProfile.user_id == owner(job), EmbeddingProfile.is_active
                )
            )
        ).first()
        active_id = active[0] if active else None
        if active_id != generation:
            was = await _generation_name(session, owner(job), generation)
            now = await _generation_name(session, owner(job), active_id)
            raise JobFailed(
                "the active generation changed while the re-embed ran:"
                f" the job was moving the corpus to {was},"
                f" but {now} is active now; start the re-embed again"
            )
        document = await documents.next_stale(generation)
        if document is None:
            break
        chunks = await chunks_of.of_document(document.id)
        if chunks:
            vectors = await provider.embed([chunk.text for chunk in chunks], role="passage")
            for chunk, vector in zip(chunks, vectors, strict=True):
                chunk.embedding = list(vector)
            document.embedding_width = len(vectors[0])
        document.embedding_profile_id = generation
        moved += 1
        # One document, one commit: what is moved stays moved across a
        # failure and a re-run — the corpus moves in named steps, not all
        # at once, so a large corpus can resume instead of restarting.
        await session.commit()
        # The last increment stays unreported: a switch caught on the next
        # round's re-read fails the row, and a failed row must never read
        # progress 100 — the walk's whole number belongs to the done row
        # only, which the report after the loop writes.
        if total and moved < total:
            await report(round(100 * moved / total))
    await report(100)
    return {"moved": moved, "total_documents": total}


# The annotation is the convention the api app reads (``jobs.py`` exporting
# ``handlers``); the explicit type keeps dict invariance honest.
handlers: dict[str, JobHandler] = {
    KIND: extract_entities,
    KIND_CHECK: check_consistency,
    REEMBED_JOB_KIND: reembed_documents,
}
