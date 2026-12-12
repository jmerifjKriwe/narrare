"""HTTP surface. Parses, delegates to the service, returns; no logic here."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.knowledge.schemas import (
    AcceptRead,
    ChunkRead,
    ConsistencyAccepted,
    DocumentEmptyBody,
    DocumentRead,
    DocumentRefusalBody,
    EmbeddingNotConfiguredBody,
    EmbeddingStateRead,
    EntityCreate,
    EntityInvalidRefusalBody,
    EntityMerge,
    EntityRead,
    EntityUpdate,
    ExtractionAccepted,
    ExtractionRequest,
    FindingRead,
    JobLaneBusyBody,
    KeyUnavailableBody,
    KnowledgeErrorRead,
    KnowledgeValidationBody,
    LlmNotConfiguredBody,
    NovelNotFoundBody,
    ReembedAccepted,
    RelationCreate,
    RelationPatch,
    RelationRead,
    RelationRowRefusalBody,
    SearchHit,
    SearchRefusalBody,
    SearchRequest,
    SkippedRelationRead,
    SuggestionRead,
)
from app.capabilities.knowledge.service import (
    AlreadyReviewedError,
    CrossNovelMergeError,
    DocumentTooLargeError,
    EmptyDocumentError,
    FindingAlreadyReviewedError,
    InvalidEntityUpdateError,
    InvalidRelationError,
    KnowledgeService,
    NotFoundError,
    NothingStaleError,
    RelationExistsError,
    RelationLimitError,
    RelationTargetInvalidError,
    SelfMergeError,
)
from app.kernel.auth import SetupRequiredError, current_user_id
from app.kernel.db.session import get_session
from app.kernel.embeddings import AiDisabled, EmbeddingProvider, get_embedding_provider
from app.kernel.errors import ErrorCode, NotConfiguredError, coded, coded_detail
from app.kernel.jobs import JobLaneBusyError
from app.kernel.retrieval import EmbeddingMismatchError
from app.kernel.secrets import KeyUnavailableError

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[UUID, Depends(current_user_id)]
EmbeddingsDep = Annotated[EmbeddingProvider | AiDisabled | None, Depends(get_embedding_provider)]


def _service(session: SessionDep, user_id: UserDep) -> KnowledgeService:
    """The service for the routes that never embed: no provider is resolved,
    so a broken active profile (a moved pin, a lost key) cannot block the
    reads, the deletion, the entity CRUD — or the embedding state read, the
    one read the settings screen shows the problem through. An embedding
    operation on such a service refuses through
    ``require_embedding_provider``'s coded problem, should one ever run."""
    return KnowledgeService(session, user_id, None)


ServiceDep = Annotated[KnowledgeService, Depends(_service)]


def _embedding_service(
    session: SessionDep, user_id: UserDep, embeddings: EmbeddingsDep
) -> KnowledgeService:
    """The service for the two routes that embed — upload and search. The
    provider resolution rides the dependency door, whose coded 409/503 is
    the answer when the active profile cannot serve."""
    return KnowledgeService(session, user_id, embeddings)


EmbeddingServiceDep = Annotated[KnowledgeService, Depends(_embedding_service)]


@router.get(
    "/embedding",
    response_model=EmbeddingStateRead,
    responses={500: {"description": "A server fault answers 500, with no body the client reads"}},
)
async def embedding_state(service: ServiceDep) -> EmbeddingStateRead:
    """The corpus's position: which generation serves, how many documents
    sit outside it, and where the last re-embed job stands. The settings
    section reads this one endpoint; the sources page's stale flags read
    the same generation."""
    return EmbeddingStateRead.model_validate(await service.embedding_state())


@router.get(
    "/documents",
    response_model=list[DocumentRead],
    responses={500: {"description": "A server fault answers 500, with no body the client reads"}},
)
async def list_documents(service: ServiceDep) -> list[DocumentRead]:
    state = await service.embedding_state()
    return [
        DocumentRead.of(
            document,
            count,
            stale=document.embedding_profile_id != state.generation,
        )
        for document, count in await service.list_documents()
    ]


@router.post(
    "/documents",
    response_model=DocumentRead,
    status_code=201,
    responses={
        409: {
            "model": KnowledgeErrorRead | DocumentRefusalBody,
            "description": "Setup required, a generation mismatch, or no embedding model serves",
        },
        413: {"model": KnowledgeErrorRead, "description": "Document too large"},
        422: {
            "model": KnowledgeValidationBody | KnowledgeErrorRead | DocumentEmptyBody,
            "description": "A framework field list, a sentence, or the empty-document refusal",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def upload_document(
    service: EmbeddingServiceDep,
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form()] = None,
) -> DocumentRead:
    """Ingest a text file. Plain text only; the body is decoded as UTF-8."""
    text = (await file.read()).decode("utf-8", errors="replace")
    resolved = (title or "").strip() or file.filename
    if not resolved:
        raise HTTPException(status_code=422, detail="document needs a title or a filename")
    try:
        document = await service.ingest(resolved, text)
    except NotConfiguredError as error:
        # No embedding boundary serves ingest: the named 409, and no row.
        raise HTTPException(status_code=409, detail=error.payload()) from None
    except EmptyDocumentError:
        raise HTTPException(
            status_code=422,
            detail=coded_detail(ErrorCode.DOCUMENT_EMPTY, "document is empty"),
        ) from None
    except DocumentTooLargeError:
        raise HTTPException(status_code=413, detail="document too large") from None
    except SetupRequiredError:
        raise HTTPException(status_code=409, detail="setup required") from None
    except EmbeddingMismatchError as error:
        # A dict, not a sentence: the UI localizes this error and needs a code.
        raise HTTPException(
            status_code=409,
            detail=coded(ErrorCode.EMBEDDING_MISMATCH, stored=error.stored, found=error.found),
        ) from None
    # A document is born inside its generation: ingest stamped it with the
    # generation that embedded it, so the fresh row is never stale.
    return DocumentRead.of(document, await service.chunk_count(document.id), stale=False)


@router.delete(
    "/documents/{document_id}",
    status_code=204,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Document not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def delete_document(document_id: UUID, service: ServiceDep) -> None:
    """Delete a document. Its chunks' foreign key cascades: the passages go
    with the row, and search cannot find its text again.

    Raise HTTP 404 for an absent or unowned document.
    """
    try:
        await service.delete_document(document_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="document not found") from None


@router.get(
    "/documents/{document_id}/chunks",
    response_model=list[ChunkRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Document not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_document_chunks(document_id: UUID, service: ServiceDep) -> list[ChunkRead]:
    """List one owned document's passages in position order, for picking
    passages to attach to a scene. The read carries no embedding.

    Raise HTTP 404 for an absent or unowned document.
    """
    try:
        chunks = await service.list_document_chunks(document_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="document not found") from None
    return [
        ChunkRead(
            id=chunk.id,
            document_id=chunk.document_id,
            position=chunk.position,
            text=chunk.text,
            created_at=chunk.created_at,
        )
        for chunk in chunks
    ]


@router.post(
    "/reembed",
    response_model=ReembedAccepted,
    status_code=202,
    responses={
        409: {
            "model": JobLaneBusyBody | EmbeddingNotConfiguredBody | KnowledgeErrorRead,
            "description": (
                "No embedding model serves, setup required, nothing is stale, or the lane is busy"
            ),
        },
        503: {
            "model": KeyUnavailableBody,
            "description": "The active profile's key cannot be produced",
        },
    },
)
async def reembed(service: EmbeddingServiceDep) -> ReembedAccepted:
    """Enqueue the re-embed: the job moves the corpus into the active
    generation; poll ``GET /api/jobs/{job_id}`` — the row's state and the
    embedding state read are the answers.

    One re-embed runs per user: a queued or running job holds the lane, and
    the answer is HTTP 409 with the coded ``job-lane-busy`` detail naming
    it. Nothing stale answers HTTP 409 too — the corpus already sits inside
    the active generation — and without an embedding boundary at all the
    answer is the named ``embedding-not-configured`` 409, no job lands. The
    user's own switch refuses the same way before the lane: the coded
    ``ai-disabled`` 409, no job row.
    """
    try:
        job = await service.enqueue_reembed()
    except NotConfiguredError as error:
        raise HTTPException(status_code=409, detail=error.payload()) from None
    except SetupRequiredError:
        raise HTTPException(status_code=409, detail="setup required") from None
    except NothingStaleError:
        raise HTTPException(status_code=409, detail="nothing to re-embed") from None
    except JobLaneBusyError as busy:
        raise HTTPException(
            status_code=409,
            detail=coded(ErrorCode.JOB_LANE_BUSY, job_id=str(busy.job.id)),
        ) from None
    return ReembedAccepted(job_id=job.id)


@router.post(
    "/search",
    response_model=list[SearchHit],
    responses={
        409: {"model": SearchRefusalBody, "description": "The corpus cannot serve the search"},
        503: {
            "model": SearchRefusalBody,
            "description": "The active profile's key cannot be produced",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def search(payload: SearchRequest, service: EmbeddingServiceDep) -> list[SearchHit]:
    try:
        hits = await service.search(payload.query, payload.limit)
    except NotConfiguredError as error:
        raise HTTPException(status_code=409, detail=error.payload()) from None
    except EmbeddingMismatchError as error:
        raise HTTPException(
            status_code=409,
            detail=coded(ErrorCode.EMBEDDING_MISMATCH, stored=error.stored, found=error.found),
        ) from None
    return [
        SearchHit(
            chunk_id=hit.chunk_id,
            document_id=hit.document_id,
            document_title=hit.document_title,
            text=hit.text,
            score=hit.score,
        )
        for hit in hits
    ]


@router.post(
    "/extraction/{novel_id}",
    response_model=ExtractionAccepted,
    status_code=202,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel or chapter not found"},
        409: {
            "model": KnowledgeErrorRead | LlmNotConfiguredBody | JobLaneBusyBody,
            "description": "Setup required, no model serves, or the lane already holds a job",
        },
        503: {
            "model": KeyUnavailableBody,
            "description": "The serving profile's key cannot be produced",
        },
    },
)
async def start_extraction(
    novel_id: UUID, payload: ExtractionRequest, service: ServiceDep
) -> ExtractionAccepted:
    """Enqueue entity extraction for a chapter. The worker does the rest; poll
    ``GET /api/jobs/{job_id}`` — the row's state is the answer.

    One extraction runs per novel at a time. Asking again while its job is
    queued for the same chapter answers that job's id (202). A queued job for
    another chapter, or any running job, is HTTP 409 with the coded
    ``job-lane-busy`` detail naming that job: a running job already read its
    inputs, so it cannot cover the requested chapter's edits.

    The provider refusal comes first: without a serving model the answer is
    HTTP 409 ``llm-not-configured`` and no job lands. Once a provider serves,
    HTTP 404 names an absent or unowned novel or chapter, including a chapter
    from a different novel. Respond with HTTP 409 when setup is required, or
    when the novel's extraction lane holds work this request cannot reuse.
    """
    try:
        job = await service.enqueue_extraction(novel_id, payload.chapter_id)
    except NotConfiguredError as error:
        # No model serves the run: refuse before the lane, so no job lands.
        raise HTTPException(status_code=409, detail=error.payload()) from None
    except KeyUnavailableError as error:
        # The row resolved but its key tier cannot produce the key; the
        # message names the row, never the key.
        raise HTTPException(
            status_code=503,
            detail=coded_detail(ErrorCode.KEY_UNAVAILABLE, str(error)),
        ) from None
    except NotFoundError:
        raise HTTPException(status_code=404, detail="novel or chapter not found") from None
    except JobLaneBusyError as busy:
        raise HTTPException(
            status_code=409,
            detail=coded(ErrorCode.JOB_LANE_BUSY, job_id=str(busy.job.id)),
        ) from None
    except SetupRequiredError:
        raise HTTPException(status_code=409, detail="setup required") from None
    return ExtractionAccepted(job_id=job.id)


@router.get(
    "/novels/{novel_id}/entities",
    response_model=list[EntityRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_entities(
    novel_id: UUID,
    service: ServiceDep,
    type: str | None = None,  # pylint: disable=redefined-builtin
    tag: str | None = None,
    q: str | None = None,
) -> list[EntityRead]:
    """The novel's entities: filtered by type and tag, or fuzzy-found by q
    (the trigram tier); unfiltered, oldest first.

    Raise HTTP 404 for an absent or unowned novel.
    """
    try:
        entities = await service.list_entities(novel_id, type=type, tag=tag, q=q)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="novel not found") from None
    return [EntityRead.model_validate(entity) for entity in entities]


@router.get(
    "/novels/{novel_id}/suggestions",
    response_model=list[SuggestionRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_suggestions(
    novel_id: UUID,
    service: ServiceDep,
    status: Literal["pending", "accepted", "discarded"] = "pending",
) -> list[SuggestionRead]:
    """The novel's suggestions in one review state; pending is the queue.

    Return them oldest first; raise HTTP 404 for an absent or unowned novel.
    """
    try:
        suggestions = await service.list_suggestions(novel_id, status)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="novel not found") from None
    return [SuggestionRead.model_validate(suggestion) for suggestion in suggestions]


@router.post(
    "/suggestions/{suggestion_id}/accept",
    response_model=AcceptRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Suggestion not found"},
        409: {
            "model": KnowledgeErrorRead,
            "description": "Suggestion already reviewed, or a relation that exists already",
        },
    },
)
async def accept_suggestion(suggestion_id: UUID, service: ServiceDep) -> AcceptRead:
    """Accept: the entity is created, its proposed relations placed, and the
    suggestion consumed, once.

    Return the entity and the proposals that could not be placed — a target
    still pending, absent, or ambiguous (D8); the UI announces them once,
    and no ledger keeps them. Raise HTTP 404 for an absent or unowned
    suggestion, or HTTP 409 for an already reviewed suggestion.
    """
    try:
        entity, skipped = await service.accept_suggestion(suggestion_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="suggestion not found") from None
    except AlreadyReviewedError:
        raise HTTPException(status_code=409, detail="suggestion already reviewed") from None
    except RelationExistsError:
        # The edge insert's race backstop: a duplicate cannot survive the
        # dedupe, but if the unique constraint catches one anyway, the answer
        # is add_relation's — the conflict, not a crash.
        raise HTTPException(status_code=409, detail="this relation exists already") from None
    return AcceptRead(
        entity=EntityRead.model_validate(entity),
        skipped_relations=[
            SkippedRelationRead(target_name=skip.target_name, relation_type=skip.relation_type)
            for skip in skipped
        ],
    )


@router.post(
    "/suggestions/{suggestion_id}/discard",
    response_model=SuggestionRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Suggestion not found"},
        409: {"model": KnowledgeErrorRead, "description": "Suggestion already reviewed"},
    },
)
async def discard_suggestion(suggestion_id: UUID, service: ServiceDep) -> SuggestionRead:
    """Discard: the suggestion is consumed without creating anything.

    Return the suggestion; raise HTTP 404 for an absent or unowned suggestion,
    or HTTP 409 for an already reviewed suggestion.
    """
    try:
        suggestion = await service.discard_suggestion(suggestion_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="suggestion not found") from None
    except AlreadyReviewedError:
        raise HTTPException(status_code=409, detail="suggestion already reviewed") from None
    return SuggestionRead.model_validate(suggestion)


@router.post(
    "/consistency/{novel_id}",
    response_model=ConsistencyAccepted,
    status_code=202,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        409: {
            "model": KnowledgeErrorRead | LlmNotConfiguredBody | JobLaneBusyBody,
            "description": "Setup required, no model serves, or the lane already holds a job",
        },
        503: {
            "model": KeyUnavailableBody,
            "description": "The serving profile's key cannot be produced",
        },
    },
)
async def start_consistency(novel_id: UUID, service: ServiceDep) -> ConsistencyAccepted:
    """Enqueue the whole-novel consistency check. The worker does the rest;
    poll ``GET /api/jobs/{job_id}`` — the row's state is the answer.

    One check runs per novel: a queued check answers that job's id (202). A
    running check is HTTP 409 with the coded ``job-lane-busy`` detail naming
    it — the running check already read the novel, so it could not cover edits
    saved since; retry after it settles.

    The provider refusal comes first: without a serving model the answer is
    HTTP 409 ``llm-not-configured`` and no job lands. Once a provider serves,
    HTTP 404 names an absent or unowned novel. Raise HTTP 409 if setup is
    required, or while the novel's check lane holds a running job.
    """
    try:
        job = await service.enqueue_consistency(novel_id)
    except NotConfiguredError as error:
        # No model serves the run: refuse before the lane, so no job lands.
        raise HTTPException(status_code=409, detail=error.payload()) from None
    except KeyUnavailableError as error:
        # The row resolved but its key tier cannot produce the key; the
        # message names the row, never the key.
        raise HTTPException(
            status_code=503,
            detail=coded_detail(ErrorCode.KEY_UNAVAILABLE, str(error)),
        ) from None
    except NotFoundError:
        raise HTTPException(status_code=404, detail="novel not found") from None
    except JobLaneBusyError as busy:
        raise HTTPException(
            status_code=409,
            detail=coded(ErrorCode.JOB_LANE_BUSY, job_id=str(busy.job.id)),
        ) from None
    except SetupRequiredError:
        raise HTTPException(status_code=409, detail="setup required") from None
    return ConsistencyAccepted(job_id=job.id)


@router.get(
    "/novels/{novel_id}/findings",
    response_model=list[FindingRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_findings(
    novel_id: UUID,
    service: ServiceDep,
    status: Literal["pending", "acknowledged", "dismissed"] = "pending",
) -> list[FindingRead]:
    """The novel's findings in one review state; pending is the queue.

    Return them oldest first, each with its evidence composed; raise HTTP 404
    for an absent or unowned novel.
    """
    try:
        findings = await service.list_findings(novel_id, status)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="novel not found") from None
    return list(findings)


@router.post(
    "/findings/{finding_id}/acknowledge",
    response_model=FindingRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Finding not found"},
        409: {"model": KnowledgeErrorRead, "description": "Finding already reviewed"},
    },
)
async def acknowledge_finding(finding_id: UUID, service: ServiceDep) -> FindingRead:
    """Acknowledge: the finding is consumed — seen, the text stays as it is.

    Return the composed read; raise HTTP 404 for an absent or unowned finding,
    or HTTP 409 for an already reviewed finding.
    """
    try:
        finding = await service.acknowledge_finding(finding_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="finding not found") from None
    except FindingAlreadyReviewedError:
        raise HTTPException(status_code=409, detail="finding already reviewed") from None
    return finding


@router.post(
    "/findings/{finding_id}/dismiss",
    response_model=FindingRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Finding not found"},
        409: {"model": KnowledgeErrorRead, "description": "Finding already reviewed"},
    },
)
async def dismiss_finding(finding_id: UUID, service: ServiceDep) -> FindingRead:
    """Dismiss a finding and return its composed read with status dismissed.

    Raise HTTP 404 for an absent or unowned finding, or HTTP 409 if already reviewed.
    """
    try:
        finding = await service.dismiss_finding(finding_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="finding not found") from None
    except FindingAlreadyReviewedError:
        raise HTTPException(status_code=409, detail="finding already reviewed") from None
    return finding


@router.post(
    "/entities",
    response_model=EntityRead,
    status_code=201,
    responses={
        404: {"model": NovelNotFoundBody, "description": "Novel not found"},
        422: {
            "model": KnowledgeValidationBody | RelationRowRefusalBody | EntityInvalidRefusalBody,
            "description": "A framework field list, or a coded refusal naming its row or field",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def create_entity(payload: EntityCreate, service: ServiceDep) -> EntityRead:
    """Create an entity by hand, with its relation lines, in one transaction.

    Return the entity; raise HTTP 404 for an absent or unowned novel, or
    HTTP 422 for an invalid name, type or label (``entity-invalid``), more
    than twelve relation lines (``relation-limit``), a relation line outside
    the novel (``relation-target-invalid``, naming the row), or a duplicate
    line (``relation-duplicate``).
    """
    try:
        entity = await service.create_entity(payload)
    except NotFoundError:
        raise HTTPException(
            status_code=404, detail=coded_detail(ErrorCode.NOT_FOUND, "novel not found")
        ) from None
    except RelationLimitError as error:
        raise HTTPException(
            status_code=422,
            detail=coded_detail(ErrorCode.RELATION_LIMIT, str(error), row=error.row),
        ) from None
    except InvalidEntityUpdateError as error:
        raise HTTPException(
            status_code=422,
            detail=coded_detail(ErrorCode.ENTITY_INVALID, str(error), field=error.field),
        ) from None
    except InvalidRelationError as error:
        raise HTTPException(
            status_code=422,
            detail=coded_detail(
                ErrorCode.ENTITY_INVALID, f"relation type: {error}", field="relation type"
            ),
        ) from None
    except RelationTargetInvalidError as error:
        raise HTTPException(
            status_code=422,
            detail=coded_detail(ErrorCode.RELATION_TARGET_INVALID, str(error), row=error.index),
        ) from None
    except RelationExistsError as error:
        raise HTTPException(
            status_code=422,
            detail=coded_detail(ErrorCode.RELATION_DUPLICATE, str(error), row=error.row),
        ) from None
    return EntityRead.model_validate(entity)


@router.patch(
    "/entities/{entity_id}",
    response_model=EntityRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        422: {
            "model": KnowledgeValidationBody | KnowledgeErrorRead,
            "description": "A framework field list or a refusal sentence",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def update_entity(entity_id: UUID, payload: EntityUpdate, service: ServiceDep) -> EntityRead:
    """Correct an entity by hand: only the fields the body carries change.

    Return the entity; raise HTTP 404 for an absent or unowned entity, or
    HTTP 422 for an invalid name, type, alias or tag — a null content
    clears the body.
    """
    try:
        entity = await service.update_entity(entity_id, payload)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="entity not found") from None
    except InvalidEntityUpdateError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return EntityRead.model_validate(entity)


@router.delete(
    "/entities/{entity_id}",
    status_code=204,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def delete_entity(entity_id: UUID, service: ServiceDep) -> None:
    """Delete an entity. Its relations' foreign keys cascade: the edges go
    with the row.

    Raise HTTP 404 for an absent or unowned entity.
    """
    try:
        await service.delete_entity(entity_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="entity not found") from None


@router.get(
    "/novels/{novel_id}/relations",
    response_model=list[RelationRead],
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Novel not found"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def list_novel_relations(novel_id: UUID, service: ServiceDep) -> list[RelationRead]:
    """The novel's whole relation set, oldest first — the graph canvas's one
    read call instead of a per-entity fan-out.

    Raise HTTP 404 for an absent or unowned novel.
    """
    try:
        relations = await service.novel_relations(novel_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="novel not found") from None
    return [RelationRead.model_validate(relation) for relation in relations]


@router.get(
    "/entities/{entity_id}/relations",
    response_model=list[RelationRead],
    responses={404: {"model": KnowledgeErrorRead, "description": "Entity not found"}},
)
async def list_relations(entity_id: UUID, service: ServiceDep) -> list[RelationRead]:
    """The entity's relations, both directions, oldest first.

    Raise HTTP 404 for an absent or unowned entity — another user's rows
    are the same absence, including their edges.
    """
    try:
        relations = await service.entity_relations(entity_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="entity not found") from None
    return [RelationRead.model_validate(relation) for relation in relations]


@router.post(
    "/entities/{entity_id}/relations",
    response_model=RelationRead,
    status_code=201,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        409: {"model": KnowledgeErrorRead, "description": "This relation exists already"},
        422: {
            "model": KnowledgeValidationBody | EntityInvalidRefusalBody,
            "description": "A framework field list or a coded relation-type refusal",
        },
    },
)
async def add_relation(
    entity_id: UUID, payload: RelationCreate, service: ServiceDep
) -> RelationRead:
    """Create a directed edge to another entity of the same novel.

    Self-relations are allowed. Raise HTTP 404 when either end is absent
    or unowned or not of this novel, HTTP 422 for a blank or over-long
    type (``entity-invalid``, the create endpoint's own shape), or HTTP 409
    when this exact edge carries the type already.
    """
    try:
        relation = await service.add_relation(
            entity_id, payload.to_entity_id, payload.relation_type, payload.note
        )
    except NotFoundError:
        raise HTTPException(status_code=404, detail="entity not found") from None
    except InvalidRelationError as error:
        raise HTTPException(
            status_code=422,
            detail=coded_detail(
                ErrorCode.ENTITY_INVALID, f"relation type: {error}", field="relation type"
            ),
        ) from None
    except RelationExistsError:
        raise HTTPException(status_code=409, detail="this relation exists already") from None
    return RelationRead.model_validate(relation)


@router.patch(
    "/relations/{relation_id}",
    response_model=RelationRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Relation not found"},
        409: {"model": KnowledgeErrorRead, "description": "This relation exists already"},
        422: {
            "model": KnowledgeValidationBody | EntityInvalidRefusalBody,
            "description": "A framework field list or a coded relation-type refusal",
        },
    },
)
async def update_relation(
    relation_id: UUID, payload: RelationPatch, service: ServiceDep
) -> RelationRead:
    """Retype or re-note an edge; the ends are immutable.

    Return the edge; raise HTTP 404 for an absent or unowned edge,
    HTTP 422 for a blank or over-long type (``entity-invalid``, the create
    endpoint's own shape), or HTTP 409 when the new type would duplicate the
    edge's sibling.
    """
    try:
        relation = await service.update_relation(relation_id, payload)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="relation not found") from None
    except InvalidRelationError as error:
        raise HTTPException(
            status_code=422,
            detail=coded_detail(
                ErrorCode.ENTITY_INVALID, f"relation type: {error}", field="relation type"
            ),
        ) from None
    except RelationExistsError:
        raise HTTPException(status_code=409, detail="this relation exists already") from None
    return RelationRead.model_validate(relation)


@router.delete(
    "/relations/{relation_id}",
    status_code=204,
    responses={404: {"model": KnowledgeErrorRead, "description": "Relation not found"}},
)
async def delete_relation(relation_id: UUID, service: ServiceDep) -> None:
    """Delete one edge: exactly the edge.

    Raise HTTP 404 for an absent or unowned edge.
    """
    try:
        await service.delete_relation(relation_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="relation not found") from None


@router.post(
    "/entities/{entity_id}/merge",
    response_model=EntityRead,
    responses={
        404: {"model": KnowledgeErrorRead, "description": "Entity not found"},
        422: {
            "model": KnowledgeValidationBody | KnowledgeErrorRead,
            "description": "A framework field list or a merge refusal sentence",
        },
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def merge_entity(entity_id: UUID, payload: EntityMerge, service: ServiceDep) -> EntityRead:
    """Fold this entity into another: the target survives, the source is
    deleted, and the source's edges re-point and its fields fold into the
    survivor.

    Return the folded target; raise HTTP 404 if either entity is absent or
    unowned, or HTTP 422 for a self-merge or a target in another novel.
    """
    try:
        target = await service.merge_entities(entity_id, payload.target_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="entity not found") from None
    except SelfMergeError:
        raise HTTPException(status_code=422, detail="an entity cannot merge into itself") from None
    except CrossNovelMergeError:
        raise HTTPException(
            status_code=422, detail="an entity cannot merge into another novel's entity"
        ) from None
    return EntityRead.model_validate(target)
