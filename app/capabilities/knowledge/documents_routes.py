"""Document, split out of router.py.
The facade in router.py mounts them in the original order.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID  # noqa: TC003

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.capabilities.knowledge.deps import EmbeddingServiceDep, ServiceDep  # noqa: TC001
from app.capabilities.knowledge.schemas import (
    ChunkRead,
    DocumentEmptyBody,
    DocumentRead,
    DocumentRefusalBody,
    EmbeddingNotConfiguredBody,
    EmbeddingStateRead,
    JobLaneBusyBody,
    KeyUnavailableBody,
    KnowledgeErrorRead,
    KnowledgeValidationBody,
    ReembedAccepted,
    SearchHit,
    SearchRefusalBody,
    SearchRequest,
)
from app.capabilities.knowledge.service import MAX_UPLOAD_BYTES, DocumentTooLargeError

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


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


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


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
    """Ingest a text file. Plain text only; the body is decoded as UTF-8.

    Read at most MAX_UPLOAD_BYTES + 1 bytes: enough to know the body is too
    large without holding or decoding the rest. An oversized upload raises
    DocumentTooLargeError (HTTP 413) before any decoding or ingestion.
    """
    raw = bytearray()
    while len(raw) <= MAX_UPLOAD_BYTES:
        chunk = await file.read(MAX_UPLOAD_BYTES + 1 - len(raw))
        if not chunk:
            break
        raw.extend(chunk)
    resolved = (title or "").strip() or file.filename
    if not resolved:
        raise HTTPException(status_code=422, detail="document needs a title or a filename")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise DocumentTooLargeError
    text = _decode(bytes(raw))
    document = await service.ingest(resolved, text)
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
    await service.delete_document(document_id)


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
    chunks = await service.list_document_chunks(document_id)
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
    job = await service.enqueue_reembed()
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
    hits = await service.search(payload.query, payload.limit)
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
