"""Knowledge base against the real database: ingest, chunk, embed, search."""

from collections.abc import AsyncIterator, Sequence  # noqa: TC003
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy import text as sql

from app.api.main import app
from app.capabilities.knowledge import jobs as knowledge_jobs
from app.capabilities.knowledge.chunking import chunk_text
from app.capabilities.knowledge.service import KnowledgeService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Chapter, Document, Novel, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import (
    EmbeddingProvider,
    FakeEmbeddingProvider,
    get_embedding_provider,
)
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.provision import activate as activate_generation
from app.kernel.embeddings.provision import create_profile
from app.kernel.jobs.models import Job
from app.kernel.jobs.worker import Worker
from app.kernel.llm.resolution import AiDisabled
from app.kernel.retrieval import EmbeddingMismatchError
from app.kernel.testing.streams import RecordingEmbeddings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")

TEXT = "\n\n".join(["Wort " * 100, "Leuchtturm " * 41, "Nebel " * 100])


def _upload(title: str | None, text: str) -> dict[str, str] | None:
    return {"title": title} if title else None


async def _post_document(
    client: AsyncClient, text: str, title: str | None = None
) -> tuple[int, dict[str, object]]:
    response = await client.post(
        "/api/knowledge/documents",
        files={"file": ("notizen.txt", text.encode("utf-8"), "text/plain")},
        data=_upload(title, text),
    )
    return response.status_code, response.json()


async def test_upload_chunks_a_document() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        status, body = await _post_document(client, TEXT, "Notizen")
        assert status == 201
        assert body["title"] == "Notizen"

        listed = await client.get("/api/knowledge/documents")
        assert [document["title"] for document in listed.json()] == ["Notizen"]

    async with Session() as session:
        count = await session.scalar(sql("SELECT count(*) FROM chunks"))
    assert count == 3


async def test_search_returns_the_passage_with_the_term() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        await _post_document(client, TEXT, "Notizen")

        response = await client.post("/api/knowledge/search", json={"query": "Leuchtturm"})
        assert response.status_code == 200
        hits = response.json()
        assert hits, "search returned nothing"
        assert "Leuchtturm" in hits[0]["text"]
        assert hits[0]["document_title"] == "Notizen"


@pytest.fixture
def recording_embeddings() -> RecordingEmbeddings:
    return RecordingEmbeddings()


@pytest.fixture
async def service(
    recording_embeddings: RecordingEmbeddings,
) -> AsyncIterator[KnowledgeService]:
    async with Session() as session:
        yield KnowledgeService(session, LOCAL_USER_ID, recording_embeddings)


async def test_search_embeds_the_question_as_a_query(
    service: KnowledgeService, recording_embeddings: RecordingEmbeddings
) -> None:
    await service.search("wer erwarb das Haus", limit=5)
    assert recording_embeddings.roles == ["query"]


async def test_ingest_embeds_the_chunks_as_passages(
    service: KnowledgeService, recording_embeddings: RecordingEmbeddings
) -> None:
    await service.ingest("Notizen", "Ein einzelner Absatz.")
    assert recording_embeddings.roles == ["passage"]


async def test_the_reembed_handler_embeds_the_chunks_as_passages(
    service: KnowledgeService,
    recording_embeddings: RecordingEmbeddings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _ingest("Leuchtturm am Horizont.")
    # The corpus is stale once another generation is active: the job is what
    # moves it, and its embeds are passages.
    await activate(await _new_profile("Erstes Modell"))
    _serve_handler_embeddings(monkeypatch, recording_embeddings)
    job = await service.enqueue_reembed()
    job = await run_job(job.id)
    assert job.status == "done"
    assert recording_embeddings.roles == ["passage"]


async def test_another_users_document_is_not_searchable() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        await KnowledgeService(session, OTHER_USER, FakeEmbeddingProvider()).ingest(
            "Fremd", "Leuchtturm am Horizont, ganz allein."
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/knowledge/search", json={"query": "Leuchtturm"})
        assert response.status_code == 200
        assert response.json() == []


async def test_empty_document_is_rejected() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        status, body = await _post_document(client, "   \n\n  ")
        assert status == 422
        assert body["detail"] == {"code": "document-empty", "detail": "document is empty"}


async def test_title_falls_back_to_the_filename() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        status, body = await _post_document(client, "Ein einzelner Absatz.")
        assert status == 201
        assert body["title"] == "notizen.txt"


def test_chunking_keeps_paragraphs_whole() -> None:
    assert chunk_text("eins\n\nzwei", size=8) == ["eins", "zwei"]
    assert chunk_text("eins zwei drei", size=800) == ["eins zwei drei"]
    assert chunk_text("   \n\n ") == []


class _OtherModel:
    """A second model at another width: same contract, other answer."""

    async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
        return [[0.25] * 768 for _ in texts]

    def describe(self) -> str:
        return "test-other-width"

    def configuration_problems(self) -> list[str]:
        return []


async def _ingest(text: str, title: str = "Notizen") -> None:
    async with Session() as session:
        await KnowledgeService(session, LOCAL_USER_ID, FakeEmbeddingProvider()).ingest(title, text)


async def test_a_document_records_its_embedding_width() -> None:
    await _ingest("Ein einzelner Absatz.")
    async with Session() as session:
        widths = await session.scalars(sql("SELECT DISTINCT embedding_width FROM documents"))
    assert list(widths) == [384]


async def test_ingest_refuses_when_the_corpus_was_embedded_at_another_width() -> None:
    # One knowledge base, one model: vectors from two models are not comparable,
    # and a silent mix would corrupt every search result from then on.
    await _ingest("Leuchtturm am Horizont.")

    async with Session() as session:
        service = KnowledgeService(session, LOCAL_USER_ID, _OtherModel())
        with pytest.raises(EmbeddingMismatchError):
            await service.ingest("Neu", "Nebel über dem See.")


async def test_search_refuses_when_the_corpus_was_embedded_at_another_width() -> None:
    await _ingest("Leuchtturm am Horizont.")

    async with Session() as session:
        service = KnowledgeService(session, LOCAL_USER_ID, _OtherModel())
        with pytest.raises(EmbeddingMismatchError):
            await service.search("Leuchtturm", 5)


async def test_the_refusal_is_machine_readable_through_the_api() -> None:
    await _ingest("Leuchtturm am Horizont.")
    app.dependency_overrides[get_embedding_provider] = lambda: _OtherModel()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post("/api/knowledge/search", json={"query": "Leuchtturm"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 409
    # The UI localizes this error, so it needs a code, not the English sentence.
    assert response.json()["detail"] == {
        "code": "embedding-mismatch",
        "stored": 384,
        "found": 768,
    }


async def test_upload_without_an_embedding_provider_is_a_named_409() -> None:
    """The boundary serves nothing: the upload names the missing model and
    writes no row."""
    app.dependency_overrides[get_embedding_provider] = lambda: None
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            status, body = await _post_document(client, TEXT, "Notizen")
    finally:
        app.dependency_overrides.clear()

    assert status == 409
    assert body["detail"] == {"code": "embedding-not-configured"}
    async with Session() as session:
        assert await session.scalar(sql("SELECT count(*) FROM documents")) == 0


async def test_search_without_an_embedding_provider_is_a_named_409() -> None:
    """Search cannot embed its query: the 409 names the embedding, not the LLM."""
    app.dependency_overrides[get_embedding_provider] = lambda: None
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post("/api/knowledge/search", json={"query": "Leuchtturm"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "embedding-not-configured"


async def test_reembed_without_an_embedding_provider_is_a_named_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No embedding boundary serves the move: the same named 409, no job."""
    monkeypatch.delenv("NARRE_EMBEDDING_PROVIDER", raising=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/knowledge/reembed")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "embedding-not-configured"


async def test_an_upload_with_a_missing_model_file_answers_409_with_the_file_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The upload rides the production ``onnx`` map entry: the missing download
    is the named refusal, the file's own name, and no row is written."""
    catalog = Path(__file__).resolve().parents[3] / "kernel/testing/assets/test-catalog.json"
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(catalog))
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "tiny-embedder-test")
    monkeypatch.setenv("NARRE_MODEL_DIR", str(tmp_path))  # no file, no manifest
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post(
            "/api/knowledge/documents", files={"file": ("Notiz.md", b"Text", "text/plain")}
        )
    assert response.status_code == 409
    assert "model.onnx" in response.json()["detail"]["detail"]


async def test_a_generation_switch_rebuilds_the_corpus_as_a_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The switch's fix is a job: enqueue 202, the lane moves every document
    of the old generation into the active one. The new generation answers []
    before the move (its corpus is empty — no refusal, nothing to compare);
    after it, the corpus is the active generation's at its width."""
    await _ingest("Leuchtturm am Horizont.", "Erstes")
    await _ingest("Nebel über dem See.", "Zweites")
    profile = await _new_profile("Anderes Modell")
    await activate(profile)

    app.dependency_overrides[get_embedding_provider] = lambda: _OtherModel()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            # The active generation is empty: the search answers [], and the
            # width guard has nothing of this generation to compare against.
            empty = await client.post("/api/knowledge/search", json={"query": "Leuchtturm"})
            assert empty.status_code == 200
            assert empty.json() == []

            accepted = await client.post("/api/knowledge/reembed")
            assert accepted.status_code == 202
            job_id = accepted.json()["job_id"]
    finally:
        app.dependency_overrides.clear()

    _serve_handler_embeddings(monkeypatch, _OtherModel())
    job = await run_job(UUID(job_id))
    assert job.status == "done"

    app.dependency_overrides[get_embedding_provider] = lambda: _OtherModel()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            searched = await client.post("/api/knowledge/search", json={"query": "Leuchtturm"})
    finally:
        app.dependency_overrides.clear()
    assert searched.status_code == 200
    assert searched.json() != []
    async with Session() as session:
        widths = await session.scalars(sql("SELECT DISTINCT embedding_width FROM documents"))
        stamps = await session.scalars(sql("SELECT DISTINCT embedding_profile_id FROM documents"))
    assert list(widths) == [768]
    assert list(stamps) == [profile.id]


async def test_reembed_with_nothing_stale_refuses_with_409() -> None:
    """Nothing outside the active generation: the refusal, not a job."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/knowledge/reembed")
    assert response.status_code == 409
    assert response.json()["detail"] == "nothing to re-embed"


# --- The generation guard (PR 2b Task 5) --------------------------------------
#
# One knowledge base per generation: the active profile's id is the generation,
# NULL is the environment's. The repository filters by it before any width
# comparison, ingest stamps it, and the re-embed is the job that moves a
# corpus from one generation to the other.


async def _new_profile(name: str) -> EmbeddingProfile:
    """One stored profile row through the kernel's own create door."""
    async with Session() as session:
        profile = await create_profile(
            session, LOCAL_USER_ID, {"name": name, "kind": "fake", "model": "test-model"}
        )
        await session.commit()
        return profile


async def activate(profile: EmbeddingProfile) -> None:
    """The kernel activation door, committed — the flip the settings API runs."""
    async with Session() as session:
        row = await session.get(EmbeddingProfile, profile.id)
        assert row is not None
        await activate_generation(session, LOCAL_USER_ID, row)
        await session.commit()


async def run_job(job_id: UUID) -> Job:
    """Run the lane until this job settles: the real worker, the real handlers.

    A failed-but-requeued run claims again, so the loop only ends on a settled
    row (done or failed) or an empty queue — the way the api app's task runs.
    """
    while await Worker(Session, knowledge_jobs.handlers).run_once():
        pass
    async with Session() as session:
        job = await session.get(Job, job_id)
    assert job is not None
    return job


def _serve_handler_embeddings(monkeypatch: pytest.MonkeyPatch, provider: EmbeddingProvider) -> None:
    """The handler's provider boundary: resolution answers ``provider``.

    The real resolver reads stored rows and the environment; the scripted one
    sits exactly where it does — the handler receives what resolution serves —
    so everything below the boundary runs the real code.
    """

    async def resolving(session: AsyncSession, user_id: UUID) -> EmbeddingProvider | None:
        return provider

    monkeypatch.setattr("app.capabilities.knowledge.reembed.resolve_embedding_provider", resolving)


@pytest.fixture
async def env_docs() -> list[Document]:
    """Two documents under the environment generation: no profile is active."""
    await _ingest("Leuchtturm am Horizont.", "Erstes")
    await _ingest("Nebel über dem See.", "Zweites")
    async with Session() as session:
        rows = (
            await session.scalars(
                select(Document)
                .where(Document.user_id == LOCAL_USER_ID)
                .order_by(Document.created_at)
            )
        ).all()
    return list(rows)


@pytest.fixture
async def profile() -> EmbeddingProfile:
    """One stored profile of the fake's width, not active."""
    return await _new_profile("Erstes Modell")


class _FlipsGeneration:
    """A provider whose second embed call activates another profile mid-job.

    The flip runs through its own session while the handler sits between two
    documents' per-document commits — the second-session hook the guard's
    re-read must catch.
    """

    def __init__(self, inner: EmbeddingProvider, profile_id: UUID) -> None:
        self.inner = inner
        self.profile_id = profile_id
        self.calls = 0

    def describe(self) -> str:
        return self.inner.describe()

    def configuration_problems(self) -> list[str]:
        return self.inner.configuration_problems()

    async def embed(
        self, texts: Sequence[str], role: Literal["passage", "query"] = "passage"
    ) -> list[list[float]]:
        self.calls += 1
        if self.calls == 2:
            async with Session() as session:
                row = await session.get(EmbeddingProfile, self.profile_id)
                assert row is not None
                await activate_generation(session, LOCAL_USER_ID, row)
                await session.commit()
        return await self.inner.embed(texts, role)


class _FailsOneDocument:
    """A provider that refuses the ``Brücke`` document's embed while armed."""

    def __init__(self, inner: EmbeddingProvider, armed: dict[str, bool]) -> None:
        self.inner = inner
        self.armed = armed

    def describe(self) -> str:
        return self.inner.describe()

    def configuration_problems(self) -> list[str]:
        return self.inner.configuration_problems()

    async def embed(
        self, texts: Sequence[str], role: Literal["passage", "query"] = "passage"
    ) -> list[list[float]]:
        if self.armed["armed"] and any("Brücke" in text for text in texts):
            raise RuntimeError("the Brücke document's embed refused")
        return await self.inner.embed(texts, role)


async def test_activation_excludes_and_counts_the_environment_corpus(
    service: KnowledgeService,
    env_docs: list[Document],
    profile: EmbeddingProfile,
) -> None:
    before = await service.embedding_state()
    assert before.source == "environment"
    assert before.generation is None
    assert before.stale_documents == 0
    assert before.total_documents == len(env_docs)
    await activate(profile)
    after = await service.embedding_state()
    assert after.source == "profile"
    assert after.profile_id == profile.id
    assert after.profile_name == "Erstes Modell"
    assert after.generation == profile.id
    assert after.stale_documents == len(env_docs)
    # The guard excludes the other generation before any width comparison:
    # both sides answer at the fake's one width, so only the ids can decide.
    assert await service.search("eins zwei drei", limit=5) == []


async def test_ingest_stamps_the_active_generation(
    service: KnowledgeService, profile: EmbeddingProfile
) -> None:
    await activate(profile)
    document = await service.ingest("Neu", "eins zwei drei")
    assert document.embedding_profile_id == profile.id


class _FlipsActiveOnEmbed:
    """A provider whose embed activates another profile once the vectors
    are made — the concurrent-activation hook the pairing rule must
    survive: the stamp pairs with the vectors' maker."""

    def __init__(self, inner: EmbeddingProvider, profile_id: UUID) -> None:
        self.inner = inner
        self.profile_id = profile_id

    def describe(self) -> str:
        return self.inner.describe()

    def configuration_problems(self) -> list[str]:
        return self.inner.configuration_problems()

    async def embed(
        self, texts: Sequence[str], role: Literal["passage", "query"] = "passage"
    ) -> list[list[float]]:
        vectors = await self.inner.embed(texts, role)
        async with Session() as session:
            row = await session.get(EmbeddingProfile, self.profile_id)
            assert row is not None
            await activate_generation(session, LOCAL_USER_ID, row)
            await session.commit()
        return vectors


async def test_the_stamp_pairs_with_the_generation_that_made_the_vectors(
    service: KnowledgeService,
    profile: EmbeddingProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A profile activated while embed() runs cannot stamp the document
    with the generation that became active mid-flight: the generation is
    read once before embed, and that id is guarded against and stamped."""
    second = await _new_profile("Zweites")
    await activate(profile)
    embeddings = service.embeddings
    assert embeddings is not None and not isinstance(embeddings, AiDisabled)
    monkeypatch.setattr(service, "embeddings", _FlipsActiveOnEmbed(embeddings, second.id))
    document = await service.ingest("Neu", "eins zwei drei")
    assert document.embedding_profile_id == profile.id


async def test_the_job_moves_only_the_other_generation(
    service: KnowledgeService,
    env_docs: list[Document],
    profile: EmbeddingProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await activate(profile)
    _serve_handler_embeddings(monkeypatch, FakeEmbeddingProvider())
    job = await service.enqueue_reembed()
    job = await run_job(job.id)
    assert job.status == "done"
    state = await service.embedding_state()
    assert state.stale_documents == 0
    assert state.total_documents == len(env_docs)
    async with Session() as session:
        stamps = (
            await session.scalars(
                select(Document.embedding_profile_id).where(Document.user_id == LOCAL_USER_ID)
            )
        ).all()
    assert set(stamps) == {profile.id}


async def test_two_profiles_of_one_width_do_not_mix(
    service: KnowledgeService, env_docs: list[Document]
) -> None:
    first = await _new_profile("Erstes")
    await activate(first)
    document = await service.ingest("Eigen", "eins zwei drei")
    assert document.embedding_profile_id == first.id
    second = await _new_profile("Zweites")
    await activate(second)
    state = await service.embedding_state()
    assert state.source == "profile" and state.generation == second.id
    # Activating the second makes the first's documents stale: the guard
    # compares ids before widths, and both profiles answer at one width.
    assert state.stale_documents == len(env_docs) + 1
    moved = await service.ingest("Neu", "vier fünf sechs")
    assert moved.embedding_profile_id == second.id
    # The search answers only the active generation's own rows — the stale
    # documents of the first generation are invisible, whatever their width.
    hits = await service.search("eins zwei drei", limit=5)
    assert [hit.document_title for hit in hits] == ["Neu"]


async def test_a_generation_switch_mid_job_fails_naming_both(
    service: KnowledgeService,
    env_docs: list[Document],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    second = await _new_profile("Zweites")
    third = await _new_profile("Drittes")
    await activate(second)
    _serve_handler_embeddings(monkeypatch, _FlipsGeneration(FakeEmbeddingProvider(), third.id))
    job = await service.enqueue_reembed()
    job = await run_job(job.id)
    assert job.status == "failed"
    assert "Zweites" in str(job.error)
    assert "Drittes" in str(job.error)


async def test_a_failed_job_leaves_moved_documents_moved_and_resumes(
    service: KnowledgeService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = await _new_profile("Erstes")
    second = await _new_profile("Zweites")
    await activate(first)
    await service.ingest("Erstes Dokument", "Wort eins zwei.")
    await service.ingest("Die Brücke", "Die Brücke über den Fluss.")
    await service.ingest("Drittes Dokument", "Der Nebel senkt sich.")
    await activate(second)
    armed = {"armed": True}
    _serve_handler_embeddings(monkeypatch, _FailsOneDocument(FakeEmbeddingProvider(), armed))
    failed = await run_job((await service.enqueue_reembed()).id)
    assert failed.status == "failed"
    async with Session() as session:
        stamps = dict(
            (
                await session.execute(
                    select(Document.title, Document.embedding_profile_id).where(
                        Document.user_id == LOCAL_USER_ID
                    )
                )
            ).all()
        )
    # The commit-per-document walk keeps what it finished: the first document
    # is already at the new generation, the refusal left the other two alone.
    assert stamps["Erstes Dokument"] == second.id
    assert stamps["Die Brücke"] == first.id
    assert stamps["Drittes Dokument"] == first.id
    # „Erneut starten“ is the user's fresh enqueue — the failed lane is free —
    # and the run finishes exactly what is left.
    armed["armed"] = False
    resumed = await run_job((await service.enqueue_reembed()).id)
    assert resumed.status == "done"
    state = await service.embedding_state()
    assert state.stale_documents == 0


async def test_search_sees_one_generation_only(
    service: KnowledgeService,
) -> None:
    first = await _new_profile("Erstes")
    second = await _new_profile("Zweites")
    await activate(first)
    await service.ingest("Eigen", "Leuchtturm im ersten Tal")
    await activate(second)
    await service.ingest("Fremd", "Leuchtturm im zweiten Tal")
    hits = await service.search("Leuchtturm", limit=5)
    assert [hit.document_title for hit in hits] == ["Fremd"]
    await activate(first)
    hits = await service.search("Leuchtturm", limit=5)
    assert [hit.document_title for hit in hits] == ["Eigen"]


# --- The dependency door's coded refusals -------------------------------------
#
# Resolution itself can refuse by name: a snapshot whose pin no longer
# matches the catalog (build fact 3), an entry that left it, a key tier that
# cannot produce a key. The door translates those into the coded answers the
# routers already speak — never a 500 on a route that only wanted its
# provider.


async def _activate_onnx_profile(model_revision: str) -> None:
    """An active onnx profile for the pinned test entry, at the given pin."""
    async with Session() as session:
        profile = await create_profile(
            session,
            LOCAL_USER_ID,
            {
                "name": "Verschoben",
                "kind": "onnx",
                "model": "tiny-embedder-test",
                "model_revision": model_revision,
            },
        )
        await session.commit()
    await activate(profile)


async def test_a_moved_pin_answers_the_coded_not_configured_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An active profile whose pin no longer matches the catalog: the
    upload — a route that resolves the provider — answers the coded
    not-configured 409 — not a 500."""
    catalog = Path(__file__).resolve().parents[3] / "kernel/testing/assets/test-catalog.json"
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(catalog))
    await _activate_onnx_profile("0" * 64)  # not the catalog's pinned sha256
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post(
            "/api/knowledge/documents",
            files={"file": ("Notiz.md", b"Text", "text/plain")},
        )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "embedding-not-configured"
    assert "sha256" in detail["detail"]


async def test_a_broken_profile_does_not_block_the_reads_and_the_state_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A moved pin cannot serve, but it cannot block either: the embedding
    state read answers 200 naming the broken profile — the one read the
    settings screen shows the problem through — the document list answers
    200, and only the upload answers its coded 409."""
    catalog = Path(__file__).resolve().parents[3] / "kernel/testing/assets/test-catalog.json"
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(catalog))
    await _activate_onnx_profile("0" * 64)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        state = await client.get("/api/knowledge/embedding")
        assert state.status_code == 200
        body = state.json()
        assert body["source"] == "profile"
        assert body["profile_name"] == "Verschoben"
        assert body["stale_documents"] == 0

        listed = await client.get("/api/knowledge/documents")
        assert listed.status_code == 200
        assert listed.json() == []

        refused = await client.post(
            "/api/knowledge/documents",
            files={"file": ("Notiz.md", b"Text", "text/plain")},
        )
    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["code"] == "embedding-not-configured"
    assert "sha256" in detail["detail"]


async def test_a_lost_key_answers_the_coded_key_unavailable_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An active endpoint profile whose key tier cannot produce the key:
    the search — a route that resolves the provider — answers the coded
    503 naming the problem — not a 500."""
    async with Session() as session:
        profile = await create_profile(
            session,
            LOCAL_USER_ID,
            {
                "name": "Wolke",
                "kind": "openai-compatible",
                "model": "test-model",
                "base_url": "https://remote.example/v1",
                "api_key": "not-a-fernet-token",
            },
        )
        await session.commit()
    await activate(profile)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/knowledge/search", json={"query": "Leuchtturm"})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "key-unavailable"


async def test_a_deterministic_refusal_ends_the_reembed_as_failed(
    service: KnowledgeService,
    env_docs: list[Document],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The resolver's deterministic refusal is the terminal JobFailed, not
    a lane re-run on the same refusal: the error names the problem and the
    row's retry count shows the re-run was not spent."""
    catalog = Path(__file__).resolve().parents[3] / "kernel/testing/assets/test-catalog.json"
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(catalog))
    await _activate_onnx_profile("0" * 64)
    job = await service.enqueue_reembed()
    job = await run_job(job.id)
    assert job.status == "failed"
    assert "sha256" in str(job.error)
    assert job.retry_count == 1  # the lane's one re-run stayed unspent


async def test_a_disabled_user_ends_the_reembed_as_failed_naming_the_switch(
    service: KnowledgeService,
    env_docs: list[Document],
    profile: EmbeddingProfile,
) -> None:
    """AI switched off is a choice, not an outage: no retry can fix it, the
    job ends failed naming the switch, and the lane's re-run stays unspent.

    The corpus is built first (the ingest door refuses a disabled user), the
    profile's activation makes it stale, and only then does the switch
    stand — so the handler, not the enqueue, is what meets the sentinel."""
    await activate(profile)
    await _switch_ai_off()

    job = await service.enqueue_reembed()
    job = await run_job(job.id)

    assert job.status == "failed"
    assert "switched off" in str(job.error)
    assert job.retry_count == 1  # the lane's one re-run stayed unspent


async def _seed_novel() -> Novel:
    """A novel row, straight through the session — the consistency job's subject."""
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Der Nebel")
        session.add(novel)
        await session.commit()
        return novel


async def _seed_chapter(novel: Novel) -> Chapter:
    """One chapter of the novel — the extraction job's subject."""
    async with Session() as session:
        chapter = Chapter(novel_id=novel.id, title="Ankunft", position=1, user_id=LOCAL_USER_ID)
        session.add(chapter)
        await session.commit()
        return chapter


async def _switch_ai_off() -> None:
    """The user's own switch, on: the suite's seeded local user is the row."""
    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        user.ai_disabled = True
        await session.commit()


async def test_a_disabled_user_ends_the_extraction_as_failed_naming_the_switch(
    service: KnowledgeService,
) -> None:
    """A job enqueued before the switch stands meets the sentinel at run
    time — the race the enqueue pre-check cannot cover. The refusal is a
    choice no retry can fix: the job ends failed naming the switch, and the
    lane's re-run stays unspent (spec §5.2's named race guard, for the new
    code)."""
    novel = await _seed_novel()
    chapter = await _seed_chapter(novel)
    job = await service.enqueue_extraction(novel.id, chapter.id)
    await _switch_ai_off()

    job = await run_job(job.id)

    assert job.status == "failed"
    assert "switched off" in str(job.error)
    assert job.retry_count == 1  # the lane's one re-run stayed unspent


async def test_a_disabled_user_ends_the_consistency_check_as_failed_naming_the_switch(
    service: KnowledgeService,
) -> None:
    """The consistency runner's twin: enqueued with AI on, run with it off —
    the job ends failed naming the switch, the re-run unspent."""
    novel = await _seed_novel()
    job = await service.enqueue_consistency(novel.id)
    await _switch_ai_off()

    job = await run_job(job.id)

    assert job.status == "failed"
    assert "switched off" in str(job.error)
    assert job.retry_count == 1  # the lane's one re-run stayed unspent


async def test_a_disabled_user_cannot_enqueue_the_reembed(
    service: KnowledgeService,
    env_docs: list[Document],
    profile: EmbeddingProfile,
) -> None:
    """The switch stands at the door: the reembed answers the coded 409 and
    no job row lands — stale documents and an active profile change nothing,
    because the boundary read comes first (spec §5.2: ingest stops with the
    flag; the reembed door is one of the 409 doors)."""
    await activate(profile)  # the env corpus becomes stale
    await _switch_ai_off()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/knowledge/reembed")

    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "ai-disabled"}
    async with Session() as session:
        assert await session.scalar(sql("SELECT count(*) FROM jobs")) == 0
