"""Document management: the size, the passage count, the delete.

A document knows how large it is (the same UTF-8 byte count the upload
limit already computes), the list states how many passages it carries —
one grouped query, not one per row — and a wrong upload can be removed:
the row goes, the passages cascade, and search no longer finds its text.
"""

from io import BytesIO
from uuid import UUID

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy import text as sql
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.api.main import app
from app.capabilities.knowledge import documents_routes
from app.capabilities.knowledge.errors import DocumentTooLargeError
from app.capabilities.knowledge.service import MAX_UPLOAD_BYTES, KnowledgeService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session, engine
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import FakeEmbeddingProvider, get_embedding_provider
from app.kernel.testing.streams import RecordingEmbeddings

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")

TEXT = "\n\n".join(["Wort " * 100, "Leuchtturm " * 41, "Nebel " * 100])


def _upload(title: str | None) -> dict[str, str] | None:
    return {"title": title} if title else None


async def _post_document(
    client: AsyncClient, text: str, title: str | None = None
) -> tuple[int, dict[str, object]]:
    response = await client.post(
        "/api/knowledge/documents",
        files={"file": ("notizen.txt", text.encode("utf-8"), "text/plain")},
        data=_upload(title),
    )
    return response.status_code, response.json()


async def _ingest(text: str, title: str = "Notizen") -> None:
    async with Session() as session:
        await KnowledgeService(session, LOCAL_USER_ID, FakeEmbeddingProvider()).ingest(title, text)


async def test_ingest_stores_the_utf8_byte_size() -> None:
    # Umlaute and a Gedankenstrich: the byte count must exceed the character
    # count, or the test could not tell an encoding from a len().
    text = "Leuchtturm über dem Nebel — drei Umlaute: äöü."
    await _ingest(text)

    async with Session() as session:
        sizes = await session.scalars(sql("SELECT byte_size FROM documents"))
    assert list(sizes) == [len(text.encode("utf-8"))]


def _multibyte_at_size(size: int) -> bytes:
    """Valid UTF-8 of exactly ``size`` bytes, with umlauts and a dash."""
    lead = "Leuchtturm über dem Nebel — äöü.".encode()
    remaining = size - len(lead)
    assert remaining >= 0
    # "ä" is two bytes: the filler keeps every byte inside a real character.
    body = lead + ("ä".encode() * (remaining // 2)) + b"x" * (remaining % 2)
    assert len(body) == size
    body.decode("utf-8")
    return body


def _oversize_at_limit(encoding: str) -> bytes:
    """Exactly MAX_UPLOAD_BYTES + 1 bytes, single-byte or ending mid-character."""
    if encoding == "single":
        return b"x" * (MAX_UPLOAD_BYTES + 1)
    lead = "Leuchtturm über dem Nebel — äöü.".encode()
    # The last byte 0xC3 starts a two-byte sequence and is cut off: strict
    # decoding fails, so a route that decoded before checking would notice.
    raw = lead + b" " * (MAX_UPLOAD_BYTES - len(lead)) + b"\xc3"
    assert len(raw) == MAX_UPLOAD_BYTES + 1
    with pytest.raises(UnicodeDecodeError):
        raw.decode("utf-8")
    return raw


@pytest.mark.parametrize(
    ("size", "encoding"),
    [
        (MAX_UPLOAD_BYTES - 1, "single"),
        (MAX_UPLOAD_BYTES, "single"),
        (MAX_UPLOAD_BYTES - 1, "multibyte"),
        (MAX_UPLOAD_BYTES, "multibyte"),
    ],
)
async def test_upload_limit_accepts_n_minus_one_and_n(size: int, encoding: str) -> None:
    raw = b"x" * size if encoding == "single" else _multibyte_at_size(size)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post(
            "/api/knowledge/documents",
            files={"file": ("grenze.txt", raw, "text/plain")},
        )
    assert response.status_code == 201
    assert response.json()["byte_size"] == size
    async with Session() as session:
        stored = await session.scalar(sql("SELECT byte_size FROM documents"))
    assert stored == size


@pytest.mark.parametrize("encoding", ["single", "truncated_multibyte"])
async def test_upload_rejects_n_plus_one_before_decoding_ingesting_or_embedding(
    monkeypatch: pytest.MonkeyPatch, encoding: str
) -> None:
    raw = _oversize_at_limit(encoding)
    decoded: list[bytes] = []

    def refuse_decode(data: bytes) -> str:
        decoded.append(data)
        raise AssertionError("an oversized upload must not be decoded")

    ingested: list[str] = []

    async def refuse_ingest(self: object, title: str, text: str) -> object:
        ingested.append(title)
        raise AssertionError("an oversized upload must not reach ingest")

    monkeypatch.setattr(documents_routes, "_decode", refuse_decode)
    monkeypatch.setattr(KnowledgeService, "ingest", refuse_ingest)
    recordings = RecordingEmbeddings()
    app.dependency_overrides[get_embedding_provider] = lambda: recordings
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post(
                "/api/knowledge/documents",
                files={"file": ("riesig.txt", raw, "text/plain")},
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 413
    assert response.json() == {"detail": "document too large"}
    assert decoded == []
    assert ingested == []
    assert recordings.roles == []


async def test_upload_route_reads_at_most_limit_plus_one_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_read = StarletteUploadFile.read
    requests: list[int | None] = []
    returned = 0

    async def spy_read(self: object, size: int = -1) -> bytes:
        nonlocal returned
        requests.append(None if size == -1 else size)
        chunk = await original_read(self, size)  # type: ignore[arg-type]
        returned += len(chunk)
        return chunk

    monkeypatch.setattr(StarletteUploadFile, "read", spy_read)
    raw = b"x" * (MAX_UPLOAD_BYTES + 1000)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post(
            "/api/knowledge/documents",
            files={"file": ("riesig.txt", raw, "text/plain")},
        )
    assert response.status_code == 413
    assert requests, "the route must read the upload through UploadFile.read"
    assert all(size is not None and size <= MAX_UPLOAD_BYTES + 1 for size in requests)
    assert returned == MAX_UPLOAD_BYTES + 1


async def test_upload_route_keeps_the_title_refusal() -> None:
    """A blank title with no filename still answers 422, even when the body
    is oversized: the title check keeps its place before the size refusal."""
    upload = StarletteUploadFile(BytesIO(b"x" * (MAX_UPLOAD_BYTES + 1)), filename="")
    with pytest.raises(HTTPException) as refused:
        await documents_routes.upload_document(object(), upload, None)  # type: ignore[arg-type]
    assert refused.value.status_code == 422
    assert refused.value.detail == "document needs a title or a filename"


async def test_direct_ingest_refuses_n_plus_one_before_embedding() -> None:
    recordings = RecordingEmbeddings()
    text = "ä" + " " * (MAX_UPLOAD_BYTES - 1)
    assert len(text.encode("utf-8")) == MAX_UPLOAD_BYTES + 1
    async with Session() as session:
        service = KnowledgeService(session, LOCAL_USER_ID, recordings)
        with pytest.raises(DocumentTooLargeError):
            await service.ingest("Zu gross", text)
    assert recordings.roles == []
    async with Session() as session:
        stored = await session.scalar(sql("SELECT count(*) FROM documents"))
    assert stored == 0


async def test_document_list_counts_chunks_in_one_query() -> None:
    await _ingest(TEXT)  # three passages
    await _ingest("Ein einzelner Absatz.", "Kurz")  # one

    chunk_count_queries: list[str] = []

    def _record(
        conn: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        lowered = statement.lower()
        if "count" in lowered and "chunks" in lowered:
            chunk_count_queries.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _record)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            listed = await client.get("/api/knowledge/documents")
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _record)

    assert listed.status_code == 200
    by_title = {document["title"]: document for document in listed.json()}
    assert by_title["Notizen"]["chunk_count"] == 3
    assert by_title["Kurz"]["chunk_count"] == 1
    assert by_title["Notizen"]["byte_size"] == len(TEXT.encode("utf-8"))
    # two documents, one grouped count query — not one query per row
    assert len(chunk_count_queries) == 1
    statement = chunk_count_queries[0].lower()
    assert "count" in statement
    assert "chunks" in statement
    assert "group by" in statement


async def test_delete_document_cascades_chunks() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        status, body = await _post_document(client, TEXT, "Notizen")
        assert status == 201
        document_id = body["id"]

        deleted = await client.delete(f"/api/knowledge/documents/{document_id}")
        assert deleted.status_code == 204

        # the row is gone gone: a second delete meets the same absence
        again = await client.delete(f"/api/knowledge/documents/{document_id}")
        assert again.status_code == 404

    async with Session() as session:
        documents = await session.scalar(sql("SELECT count(*) FROM documents"))
        chunks = await session.scalar(sql("SELECT count(*) FROM chunks"))
    assert documents == 0
    assert chunks == 0


async def test_delete_document_removes_its_passages_from_search() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        status, body = await _post_document(client, TEXT, "Notizen")
        assert status == 201
        document_id = body["id"]

        # the passages answer search before the delete, or the test proves
        # nothing about the delete
        before = await client.post("/api/knowledge/search", json={"query": "Leuchtturm"})
        assert before.status_code == 200
        hits = before.json()
        assert hits, "the passages must answer search before the delete"
        assert {hit["document_id"] for hit in hits} == {document_id}

        deleted = await client.delete(f"/api/knowledge/documents/{document_id}")
        assert deleted.status_code == 204

        after = await client.post("/api/knowledge/search", json={"query": "Leuchtturm"})
        assert after.status_code == 200
        assert after.json() == []


async def test_delete_document_answers_404_for_a_foreign_document() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        theirs = await KnowledgeService(session, OTHER_USER, FakeEmbeddingProvider()).ingest(
            "Fremd", "Leuchtturm am Horizont, ganz allein."
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        deleted = await client.delete(f"/api/knowledge/documents/{theirs.id}")
        assert deleted.status_code == 404
        assert deleted.json()["detail"] == "document not found"

        # an unknown id is the same refusal — the scoped absence is one answer
        unknown = "00000000-0000-0000-0000-0000000000ff"
        assert (await client.delete(f"/api/knowledge/documents/{unknown}")).status_code == 404

    # the refusal deleted nothing: the foreign row and its passage survive
    async with Session() as session:
        documents = await session.scalar(sql("SELECT count(*) FROM documents"))
        chunks = await session.scalar(sql("SELECT count(*) FROM chunks"))
    assert documents == 1
    assert chunks == 1


async def test_document_list_and_embedding_state_hide_a_foreign_document() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        await KnowledgeService(session, OTHER_USER, FakeEmbeddingProvider()).ingest(
            "Fremd", "Leuchtturm am Horizont, ganz allein."
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        listed = await client.get("/api/knowledge/documents")
        state = await client.get("/api/knowledge/embedding")

    assert listed.status_code == 200
    assert listed.json() == []
    assert state.status_code == 200
    assert state.json()["total_documents"] == 0
    assert state.json()["stale_documents"] == 0


async def test_upload_answer_carries_the_real_chunk_count() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        status, body = await _post_document(client, TEXT, "Notizen")
        assert status == 201
        assert body["chunk_count"] == 3


async def test_chunk_list_returns_the_ingested_chunks_in_position_order() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        status, body = await _post_document(client, TEXT, "Notizen")
        assert status == 201
        document_id = body["id"]

        listed = await client.get(f"/api/knowledge/documents/{document_id}/chunks")

    assert listed.status_code == 200
    chunks = listed.json()
    assert [chunk["position"] for chunk in chunks] == [0, 1, 2]
    assert [chunk["document_id"] for chunk in chunks] == [document_id] * 3
    assert [chunk["text"] for chunk in chunks] == [
        paragraph.strip() for paragraph in TEXT.split("\n\n")
    ]
    assert all(chunk["id"] and chunk["created_at"] for chunk in chunks)
    # The read carries no embedding: the vector stays in the store.
    assert all("embedding" not in chunk for chunk in chunks)


async def test_chunk_list_answers_404_for_a_foreign_document() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        theirs = await KnowledgeService(session, OTHER_USER, FakeEmbeddingProvider()).ingest(
            "Fremd", "Leuchtturm am Horizont, ganz allein."
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        refused = await client.get(f"/api/knowledge/documents/{theirs.id}/chunks")
        unknown = await client.get(
            "/api/knowledge/documents/00000000-0000-0000-0000-0000000000ff/chunks"
        )

    assert refused.status_code == 404
    assert refused.json() == {"detail": "document not found"}
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "document not found"}
