"""Chat over the knowledge base: real database, catalog's fake provider."""

import json
import math
from collections.abc import AsyncIterator, Sequence  # noqa: TC003
from logging import Formatter
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from anyio import Event
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.api.main import app
from app.capabilities.chat import router as chat_router
from app.capabilities.chat.router import (
    _events,  # pyright: ignore[reportPrivateUsage]  the stream's finalizer is under test
    ask,
)
from app.capabilities.chat.schemas import ChatRequest
from app.capabilities.chat.service import ChatService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.context import CHARS_PER_TOKEN, input_char_budget
from app.kernel.contracts.models import Chunk, Document
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import FakeEmbeddingProvider, get_embedding_provider
from app.kernel.llm.contract import (
    CompletionEvent,
    CompletionRequest,
    ModelNotFoundError,
    ProviderAuthError,
    TextProvider,
)
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.llm.resolution import AI_DISABLED, AiDisabled, ResolvedProvider
from app.kernel.llm.streaming import FinalizingStreamingResponse
from app.kernel.testing.streams import (
    RecordingEmbeddings,
    StreamProbeProvider,
    event_names,
    interrupt_response,
)

if TYPE_CHECKING:
    from app.kernel.llm.execution.policy import AttemptObserver

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")
PASSAGE = "Der Leuchtturm am Horizont war seit Jahren dunkel."


def _resolved(
    provider: TextProvider,
    *,
    context_window: int | None = None,
    resolved_output_tokens: int = 4_096,
) -> ResolvedProvider:
    """A fake-tier resolved carrier for a stand-in provider the tests inject."""
    return ResolvedProvider(
        provider=provider,
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=context_window,
        max_output_tokens=resolved_output_tokens,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
        resolved_output_tokens=resolved_output_tokens,
    )


async def _question_at_budget() -> tuple[str, int, int]:
    """A question whose prompt lands exactly on an attainable profile budget.

    The empty corpus keeps the render a pure function of the question, so
    padding the question pads the prompt by the same characters.
    """
    base_question = "x"
    async with Session() as session:
        prompt, _passages = await ChatService(
            session, LOCAL_USER_ID, FakeEmbeddingProvider()
        ).prepare(base_question, 5)
    tokens = math.ceil((len(prompt) + 10) / CHARS_PER_TOKEN)
    context_window = 1_024 + tokens
    resolved_output_tokens = 1_024
    budget = input_char_budget(
        context_window=context_window,
        max_output_tokens=resolved_output_tokens,
    )
    delta = budget - len(prompt)
    assert delta > 0
    question = base_question + "x" * delta
    assert len(prompt) + delta == budget
    return question, context_window, resolved_output_tokens


@pytest.mark.parametrize("fail", [False, True])
async def test_audit_failure_does_not_truncate_the_response(
    fail: bool, caplog: pytest.LogCaptureFixture
) -> None:
    """A real audit FK rejection preserves response framing and keeps text out of logs."""
    provider = StreamProbeProvider(fail=fail)
    # This user does not exist: the audit's real database commit must fail.
    response = FinalizingStreamingResponse(
        _events(_resolved(provider), "audit-private-prompt", [], uuid4()),
        media_type="text/event-stream",
        headers={},
    )
    async with AsyncClient(
        transport=ASGITransport(app=response), base_url="http://localhost"
    ) as client:
        result = await client.get("/")
    # ASGITransport asserts that more_body=False was received before returning.
    assert result.status_code == 200
    assert '"delta": "partial"' in result.text
    names = event_names(result.text)
    assert (names.count("error") == 1) is fail
    assert ("done" in names) is not fail
    failures = [
        record for record in caplog.records if record.getMessage() == "chat.ask audit failed"
    ]
    assert len(failures) == 1
    assert failures[0].exc_info is not None
    assert isinstance(failures[0].exc_info[1], IntegrityError)
    logged = Formatter().format(failures[0])
    assert "audit-private-prompt" not in logged
    assert "partial" not in logged
    assert "IntegrityError" in logged
    assert "INSERT INTO llm_attempt_keys" in logged


@pytest.mark.parametrize("interruption", ["waiting", "send"])
async def test_audit_failure_does_not_replace_a_disconnect(
    interruption: str, caplog: pytest.LogCaptureFixture
) -> None:
    """A rejected audit breaks neither disconnect path: send raises ClientDisconnect,
    receive returns normally once Starlette's task group closes."""
    waiting = Event() if interruption == "waiting" else None
    provider = StreamProbeProvider(waiting=waiting)
    response = FinalizingStreamingResponse(
        _events(_resolved(provider), "question", [], uuid4()),
        media_type="text/event-stream",
        headers={},
    )
    # The probe asserts ClientDisconnect on send failure; receive cancellation
    # must return normally after Starlette's task group closes.
    await interrupt_response(
        response,
        spec_version="2.0" if waiting else "2.4",
        frame="" if waiting else "event: done",
        disconnected=waiting,
    )
    failures = [
        record for record in caplog.records if record.getMessage() == "chat.ask audit failed"
    ]
    assert len(failures) == 1
    assert failures[0].exc_info is not None
    assert isinstance(failures[0].exc_info[1], IntegrityError)


@pytest.mark.parametrize(
    ("spec_version", "frame"),
    [
        (spec, frame)
        for spec in ("2.0", "2.4")
        for frame in ("delta", "event: done", "event: error", "waiting")
        if (spec, frame) != ("2.4", "waiting")
    ],
)
async def test_disconnected_stream_is_audited_once(spec_version: str, frame: str) -> None:
    """Disconnects preserve partial text, usage, and the provider's outcome."""
    waiting = Event() if frame == "waiting" else None
    provider = StreamProbeProvider(fail=frame == "event: error", waiting=waiting)
    response = FinalizingStreamingResponse(
        _events(_resolved(provider), "question", [], LOCAL_USER_ID),
        media_type="text/event-stream",
        headers={},
    )
    await interrupt_response(
        response, spec_version=spec_version, frame="" if waiting else frame, disconnected=waiting
    )
    async with Session() as session:
        row = (
            await session.execute(
                text(
                    "SELECT calls, errors, input_tokens, input_tokens_unknown,"
                    " output_tokens, output_tokens_unknown FROM llm_usage_daily"
                )
            )
        ).one()
    assert row.calls == 1
    assert row.errors == (0 if frame == "event: done" else 1)
    expected_usage = (0, 1, 0, 1) if frame == "delta" else (3, 0, 2, 0)
    assert (
        row.input_tokens,
        row.input_tokens_unknown,
        row.output_tokens,
        row.output_tokens_unknown,
    ) == expected_usage


async def test_a_disconnect_after_the_sources_frame_leaves_no_audit_row() -> None:
    """The sources go out before the provider call: a reader who walks away
    there ended a stream in which no call ran, so no row claims one."""
    response = FinalizingStreamingResponse(
        _events(_resolved(StreamProbeProvider()), "question", [], LOCAL_USER_ID),
        media_type="text/event-stream",
        headers={},
    )
    await interrupt_response(response, spec_version="2.0", frame="sources", disconnected=Event())
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0


async def test_the_route_hands_back_the_finalizing_response() -> None:
    """The endpoint itself — not a hand-built wrapper — is what carries the audit.

    Every disconnect test above builds the response by hand; this one binds the
    route to the subclass, so reverting the endpoint to a plain StreamingResponse
    fails here instead of silently losing the audit guarantee.
    """
    await _seed(LOCAL_USER_ID, "Notizen", PASSAGE)
    async with Session() as session:
        service = ChatService(session, LOCAL_USER_ID, FakeEmbeddingProvider())
        response = await ask(ChatRequest(question="Wo war der Leuchtturm?"), service, LOCAL_USER_ID)
    assert isinstance(response, FinalizingStreamingResponse)


def _frames(body: str) -> list[dict[str, Any]]:
    """Decode the JSON payloads of SSE data lines in their original order."""
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


async def _seed(user_id: UUID, title: str, passage: str) -> None:
    """One document, one chunk, through the kernel models — chat's own tests do
    not reach into the knowledge capability for their fixtures."""
    await seed_user(user_id)
    [vector] = await FakeEmbeddingProvider().embed([passage])
    async with Session() as session:
        document = Document(user_id=user_id, title=title, embedding_width=len(vector))
        session.add(document)
        await session.flush()
        session.add(
            Chunk(
                user_id=user_id,
                document_id=document.id,
                position=0,
                text=passage,
                embedding=vector,
            )
        )
        await session.commit()


async def _upload(client: AsyncClient, text: str, title: str) -> None:
    """Upload a text document through the API and require a successful creation."""
    response = await client.post(
        "/api/knowledge/documents",
        files={"file": ("notizen.txt", text.encode("utf-8"), "text/plain")},
        data={"title": title},
    )
    assert response.status_code == 201


async def test_answer_comes_back_with_the_passage_as_source() -> None:
    """Verify a retrieved passage grounds the streamed answer and its successful audit row."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        await _upload(client, PASSAGE, "Notizen")

        response = await client.post("/api/chat/ask", json={"question": "Wo war der Leuchtturm?"})
        assert response.status_code == 200

        frames = _frames(response.text)
        assert frames[0]["sources"][0]["document_title"] == "Notizen"
        assert PASSAGE in frames[0]["sources"][0]["text"]

        answer = "".join(str(frame["delta"]) for frame in frames if "delta" in frame)
        assert PASSAGE in answer

    # The call is booked anonymously (plan §3.4): task, counts, tokens and
    # cost; no novel link or prompt/response text exists in the table.
    async with Session() as session:
        row = (
            await session.execute(
                text(
                    "SELECT task_key, calls, errors, input_tokens, output_tokens,"
                    " cost_usd, priced_calls FROM llm_usage_daily"
                )
            )
        ).one()
    assert row.task_key == "chat.ask"
    assert (row.calls, row.errors) == (1, 0)
    assert row.input_tokens > 0
    assert row.output_tokens > 0
    # The fake kind is free by the truth table (design D4): 0.0, not unknown.
    assert row.cost_usd == 0.0
    assert row.priced_calls == 1


async def test_prompt_carries_the_question_and_the_passage() -> None:
    """Verify prompt preparation includes the question and the retrieved passage."""
    await _seed(LOCAL_USER_ID, "Notizen", PASSAGE)

    async with Session() as session:
        prompt, passages = await ChatService(
            session, LOCAL_USER_ID, FakeEmbeddingProvider()
        ).prepare("Wo war der Leuchtturm?", 5)

    assert "Wo war der Leuchtturm?" in prompt
    assert PASSAGE in prompt
    assert [passage.text for passage in passages] == [PASSAGE]


@pytest.fixture
def recording_embeddings() -> RecordingEmbeddings:
    return RecordingEmbeddings()


@pytest.fixture
async def service(
    recording_embeddings: RecordingEmbeddings,
) -> AsyncIterator[ChatService]:
    async with Session() as session:
        yield ChatService(session, LOCAL_USER_ID, recording_embeddings)


async def test_prepare_embeds_the_question_as_a_query(
    service: ChatService, recording_embeddings: RecordingEmbeddings
) -> None:
    await service.prepare("Wo war der Leuchtturm?", 5)
    assert recording_embeddings.roles == ["query"]


async def test_another_users_passage_is_not_a_source() -> None:
    """Verify retrieval excludes passages belonging to another user."""
    await _seed(OTHER_USER, "Fremd", PASSAGE)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/chat/ask", json={"question": "Wo war der Leuchtturm?"})
        assert response.status_code == 200
        assert _frames(response.text)[0]["sources"] == []


async def test_answer_without_sources_does_not_invent_a_citation() -> None:
    """Verify an answer can stream with an explicitly empty source list."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/chat/ask", json={"question": "Wo war der Leuchtturm?"})
        assert response.status_code == 200
        frames = _frames(response.text)
        assert frames[0]["sources"] == []
        assert any("delta" in frame for frame in frames)


async def test_an_empty_question_is_rejected() -> None:
    """Verify request validation rejects an empty question with HTTP 422."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/chat/ask", json={"question": ""})
        assert response.status_code == 422


async def test_a_profile_whose_key_is_lost_ends_the_stream_with_the_one_error_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stored key no tier can produce is the error frame, never a 500.

    The profile is the user's only one, so the cascade resolves it and its
    broken key refuses before any provider call: the response is exactly the
    one error frame (no sources frame either — nothing was answered), and no
    audit row claims a call that never ran.
    """
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    async with Session() as session:
        providers = ProviderRepository(session, LOCAL_USER_ID)
        provider = await providers.create(
            name="Broken",
            kind="openai-chat",
            base_url="https://api.vendor.example/v1",
            # Ciphertext another NARRE_SECRET_KEY made: undecryptable on purpose.
            api_key="gAAAAABlindtext-not-what-this-key-encrypted",
            api_key_hint="roken",
        )
        await ProfileRepository(session, LOCAL_USER_ID).create(
            name="Broken model",
            provider_id=provider.id,
            model="acme/turbo-3",
        )
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/chat/ask", json={"question": "Wo war der Leuchtturm?"})

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "key-unavailable"}\n\n'
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0


class _DyingProvider:
    """Answers nothing and dies on the scripted failure: the mid-stream path."""

    def __init__(self, failure: Exception) -> None:
        """Script the failure the stream dies with."""
        self.failure = failure
        self.request: CompletionRequest | None = None

    def describe(self) -> str:
        """Identify the provider that refuses to answer at all."""
        return "dying"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Record the request and raise the scripted failure before a single event."""
        self.request = request
        raise self.failure
        yield  # pragma: no cover — the raise above makes this an async generator

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


@pytest.mark.parametrize(
    ("failure", "frame"),
    [
        (
            RuntimeError("sk-SENTINEL-KEY-18 SENTINEL-PROSE-18"),
            'event: error\ndata: {"code": "unknown"}\n\n',
        ),
        (
            ModelNotFoundError("acme/turbo-3"),
            "event: error\ndata: "
            '{"code": "model-not-found", "model": "acme/turbo-3",'
            ' "detail": "the endpoint does not serve the model \'acme/turbo-3\'"}\n\n',
        ),
        (
            ProviderAuthError("the endpoint refused the credential (401): sk-SENTINEL-KEY-18"),
            "event: error\ndata: "
            '{"code": "provider-auth",'
            ' "detail": "the endpoint refused the credential (401)"}\n\n',
        ),
    ],
)
async def test_a_dead_provider_ends_the_answer_with_its_coded_frame(
    failure: Exception,
    frame: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Whatever killed the answer, the frame names it: code, facts, exact bytes.

    The typed failures arrive through the same `except` the unclassified one
    does — the router never re-derives a message, it frames what the
    contract raised. The sources frame went out first; the error frame is
    the terminal one.
    """
    await _seed(LOCAL_USER_ID, "Notizen", PASSAGE)

    provider = _DyingProvider(failure)

    async def _dying(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return _resolved(provider)

    monkeypatch.setattr(chat_router, "resolve_provider", _dying)
    with caplog.at_level("ERROR", logger="narrare"):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post(
                "/api/chat/ask", json={"question": "Wo war der Leuchtturm?"}
            )

    assert response.status_code == 200
    # The sources frame went out first; the error frame is the terminal one.
    assert event_names(response.text) == ["message", "error"]
    assert set(_frames(response.text)[0]) == {"sources"}
    assert response.text.endswith(frame)
    assert "sk-SENTINEL-KEY-18" not in response.text
    assert "SENTINEL-PROSE-18" not in response.text
    assert "sk-SENTINEL-KEY-18" not in caplog.text
    assert provider.request is not None
    assert provider.request.max_tokens == 4_096


class _OtherModel:
    """A second model at another width: same contract, other answer."""

    async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
        """Return vectors at a different width to exercise embedding mismatch detection."""
        return [[0.25] * 768 for _ in texts]

    def describe(self) -> str:
        """Identify the alternate embedding model used by this test."""
        return "test-other-width"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic embedding provider needs no configuration."""
        return []


async def test_a_model_switch_after_ingest_answers_with_the_refusal() -> None:
    """Verify switching embedding widths after ingest returns the HTTP 409 mismatch code."""
    await _seed(LOCAL_USER_ID, "Notizen", PASSAGE)
    app.dependency_overrides[get_embedding_provider] = lambda: _OtherModel()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post("/api/chat/ask", json={"question": "Leuchtturm?"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "embedding-mismatch"


async def test_a_chat_without_a_provider_ends_the_stream_with_the_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No tier serves: the one error frame names the missing model, byte for byte."""

    async def _missing(session: AsyncSession, user_id: UUID, task_key: str) -> None:
        return None

    monkeypatch.setattr(chat_router, "resolve_provider", _missing)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/chat/ask", json={"question": "Wo war er?"})

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "llm-not-configured"}\n\n'


async def test_a_chat_for_a_disabled_user_ends_the_stream_with_the_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The user's own switch: the one error frame names the choice, byte for
    byte — the same door, the new code, never the missing model's."""
    # The ask door resolves the embedding boundary first, so a real disabled
    # user is refused there (the sweep pins that half); this twin pins the
    # language-model half's own branch — the sentinel in, the coded frame out.

    async def _off(session: AsyncSession, user_id: UUID, task_key: str) -> AiDisabled:
        return AI_DISABLED

    monkeypatch.setattr(chat_router, "resolve_provider", _off)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/chat/ask", json={"question": "Wo war er?"})

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "ai-disabled"}\n\n'


async def test_a_chat_without_an_embedding_provider_ends_the_stream_with_the_code() -> None:
    """The retrieval boundary is missing: the stream names the embedding, not the LLM."""
    app.dependency_overrides[get_embedding_provider] = lambda: None
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://localhost"
        ) as client:
            response = await client.post("/api/chat/ask", json={"question": "Wo war er?"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "embedding-not-configured"}\n\n'


async def test_a_prompt_at_the_profile_budget_boundary_reaches_the_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A prompt exactly on the profile's input room is accepted."""
    question, context_window, resolved_output_tokens = await _question_at_budget()
    provider = StreamProbeProvider()

    async def _limited(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return _resolved(
            provider,
            context_window=context_window,
            resolved_output_tokens=resolved_output_tokens,
        )

    monkeypatch.setattr(chat_router, "resolve_provider", _limited)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/chat/ask", json={"question": question})

    assert response.status_code == 200
    assert event_names(response.text)[-1] == "done"
    assert '"delta": "partial"' in response.text
    async with Session() as session:
        row = (
            await session.execute(text("SELECT task_key, calls, errors FROM llm_usage_daily"))
        ).one()
    assert (row.task_key, row.calls, row.errors) == ("chat.ask", 1, 0)


async def test_a_prompt_one_character_over_the_profile_budget_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One character over the room is budget-refused: no call, no usage row."""
    question, context_window, resolved_output_tokens = await _question_at_budget()
    provider = _DyingProvider(RuntimeError("the provider must not be called"))

    async def _limited(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return _resolved(
            provider,
            context_window=context_window,
            resolved_output_tokens=resolved_output_tokens,
        )

    monkeypatch.setattr(chat_router, "resolve_provider", _limited)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/chat/ask", json={"question": question + "x"})

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "budget-refused"}\n\n'
    assert provider.request is None
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0


@pytest.mark.parametrize(
    ("context_window", "resolved_output_tokens"),
    [(1_000, 1_000), (1_000, 1_500)],
)
async def test_a_profile_whose_output_fills_the_window_answers_budget_refused(
    context_window: int,
    resolved_output_tokens: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An output reserve filling or exceeding the window is the same refusal."""
    provider = _DyingProvider(RuntimeError("the provider must not be called"))

    async def _impossible(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return _resolved(
            provider,
            context_window=context_window,
            resolved_output_tokens=resolved_output_tokens,
        )

    monkeypatch.setattr(chat_router, "resolve_provider", _impossible)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post("/api/chat/ask", json={"question": "Wo war er?"})

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "budget-refused"}\n\n'
    assert provider.request is None
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0
