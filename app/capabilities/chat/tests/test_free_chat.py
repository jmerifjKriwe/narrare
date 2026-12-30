"""The free chat on the session substrate: the mode boundary and the streaming lane.

Step 1 pins `chat.free` beside the entity interview at the open boundary; the
lane tests then drive real sessions through the app client — sources first,
deltas, one done — and prove the two write paths (pair on send, assistant-only
on regenerate) plus the races the plan names: a close landing mid-stream, two
turns racing on one session, a foreign id, an empty corpus.
"""

import asyncio
import json
import math
from collections.abc import AsyncGenerator, AsyncIterator, Sequence  # noqa: TC003
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.api.main import app
from app.capabilities.chat import freechat
from app.capabilities.chat.freechat import FreeChatService
from app.capabilities.chat.prompts import FREE_CHAT_KEY
from app.capabilities.chat.repository import AssistantSessionRepository
from app.capabilities.chat.router import stream_free_turn
from app.capabilities.chat.schemas import FreeTurnCreate
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.context import CHARS_PER_TOKEN, input_char_budget
from app.kernel.contracts.models import Chunk, Document, Novel
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import FakeEmbeddingProvider, get_embedding_provider
from app.kernel.llm.contract import (
    DONE,
    CompletionEvent,
    CompletionRequest,
    Delta,
    IncompleteStreamError,
    Usage,
)
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.llm.resolution import AI_DISABLED, ResolvedProvider
from app.kernel.llm.streaming import DONE_FRAME
from app.kernel.prompts.models import PromptTemplateRepository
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
QUESTION = "Wo war der Leuchtturm?"


def _client() -> AsyncClient:
    """An HTTP client that drives the real application through ASGI."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _seed_novel(
    title: str = "The Fog",
    genre: str | None = "Mystery",
    user_id: UUID = LOCAL_USER_ID,
) -> Novel:
    """A novels row straight through the session — the row's shape, not a flow."""
    async with Session() as session:
        novel = Novel(user_id=user_id, title=title, genre=genre)
        session.add(novel)
        await session.commit()
        return novel


async def _open_free(client: AsyncClient, novel_id: UUID) -> UUID:
    """Open a free-chat session through the API and require the 201."""
    response = await client.post(
        "/api/chat/sessions", json={"mode": "chat.free", "novel_id": str(novel_id)}
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


async def _seed_passage(text: str = PASSAGE, title: str = "Notizen") -> None:
    """One document, one chunk, through the kernel models — retrieval's corpus."""
    [vector] = await FakeEmbeddingProvider().embed([text])
    async with Session() as session:
        document = Document(user_id=LOCAL_USER_ID, title=title, embedding_width=len(vector))
        session.add(document)
        await session.flush()
        session.add(
            Chunk(
                user_id=LOCAL_USER_ID,
                document_id=document.id,
                position=0,
                text=text,
                embedding=vector,
            )
        )
        await session.commit()


def _frames(body: str) -> list[dict[str, Any]]:
    """Decode the JSON payloads of SSE data lines in their original order."""
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def _answer(body: str) -> str:
    """The joined deltas of one streamed body."""
    return "".join(str(frame["delta"]) for frame in _frames(body) if "delta" in frame)


async def _stored_turns(client: AsyncClient, session_id: UUID) -> list[dict[str, Any]]:
    """The transcript as the detail read serves it, oldest first."""
    response = await client.get(f"/api/chat/sessions/{session_id}")
    assert response.status_code == 200, response.text
    return list(response.json()["turns"])


async def _audit_rows() -> list[dict[str, Any]]:
    """Every booked attempt expanded from the anonymous buckets, in table order."""
    async with Session() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT task_key, calls, errors FROM llm_usage_daily"
                    " ORDER BY day, task_key, provider_kind, model"
                )
            )
        ).all()
    expanded: list[dict[str, Any]] = []
    for row in rows:
        for index in range(row.calls):
            expanded.append(
                {
                    "task_key": row.task_key,
                    "prompt_key": None,
                    "novel_id": None,
                    "status": "error" if index < row.errors else "ok",
                    "error": None,
                }
            )
    return expanded


def _resolved(
    provider: Any,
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


def _resolving(
    provider: Any,
    *,
    context_window: int | None = None,
    resolved_output_tokens: int = 4_096,
) -> Any:
    """A resolve_provider stand-in that always serves the scripted provider."""

    async def resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return _resolved(
            provider,
            context_window=context_window,
            resolved_output_tokens=resolved_output_tokens,
        )

    return resolve


async def _free_question_at_budget(novel: Novel) -> tuple[str, int, int]:
    """A question whose free-chat prompt lands exactly on an attainable budget.

    The empty corpus keeps the render a pure function of the question, so
    padding the question pads the prompt by the same characters.
    """
    from app.capabilities.chat.service import ChatService

    base_question = "x"
    async with Session() as session:
        prompt, _passages = await ChatService(
            session, LOCAL_USER_ID, FakeEmbeddingProvider()
        ).prepare_free(
            question=base_question,
            transcript="",
            novel_id=novel.id,
            novel_title=novel.title,
            novel_genre=novel.genre or "",
        )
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


class _DyingProvider:
    """Answers nothing and dies: the dead-provider mid-stream path."""

    def __init__(self) -> None:
        self.request: CompletionRequest | None = None

    def describe(self) -> str:
        """Identify the dying provider."""
        return "dying"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Record the request and raise before a single event."""
        self.request = request
        raise RuntimeError("the provider died")
        yield Delta("")  # pragma: no cover — the raise above makes this unreachable

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _BarrierProvider:
    """Two calls, held until both have arrived, then each answers the passage."""

    def __init__(self) -> None:
        self.calls = 0
        self.first_arrived = asyncio.Event()
        self.second_arrived = asyncio.Event()

    def describe(self) -> str:
        """Identify the barrier provider."""
        return "barrier"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Hold until both calls arrived, then answer."""
        self.calls += 1
        if self.calls == 1:
            self.first_arrived.set()
            await self.second_arrived.wait()
        else:
            await self.first_arrived.wait()
            self.second_arrived.set()
        yield Delta(PASSAGE)
        yield Usage(input_tokens=1, output_tokens=1)
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _BlockingProvider:
    """One partial delta, then held until the test releases it."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    def describe(self) -> str:
        """Identify the blocking provider."""
        return "blocking"

    def configuration_problems(self) -> list[str]:
        """Ready by construction."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Yield a partial answer, park, then finish when released."""
        yield Delta("partial")
        self.started.set()
        await self.release.wait()
        yield Delta(" answer")
        yield Usage(input_tokens=1, output_tokens=1)
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _OtherModel:
    """A second embedding model at another width: the mismatch path."""

    async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
        """Return vectors at a different width than the stored corpus."""
        return [[0.25] * 768 for _ in texts]

    def describe(self) -> str:
        """Identify the alternate embedding model used by this test."""
        return "test-other-width"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic embedding provider needs no configuration."""
        return []


# --- Step 1: the mode boundary ------------------------------------------------


async def test_free_mode_opens_bare_and_with_nulls() -> None:
    """`chat.free` with no entity or target — absent or null — opens bare."""
    novel = await _seed_novel()
    async with _client() as client:
        for body in (
            {"mode": "chat.free", "novel_id": str(novel.id)},
            {
                "mode": "chat.free",
                "novel_id": str(novel.id),
                "entity_type": None,
                "target_id": None,
            },
        ):
            response = await client.post("/api/chat/sessions", json=body)
            assert response.status_code == 201, response.text
            opened = response.json()
            assert opened["mode"] == "chat.free"
            assert opened["entity_type"] is None
            assert opened["target_id"] is None
            assert opened["proposal"] is None
            assert opened["closed_at"] is None


@pytest.mark.parametrize(
    "extra",
    [
        {"entity_type": "character"},
        {"target_id": "00000000-0000-0000-0000-000000000099"},
    ],
)
async def test_free_mode_with_entity_or_target_is_refused(extra: dict[str, str]) -> None:
    """The free mode carries neither an entity type nor a target: 422."""
    novel = await _seed_novel()
    async with _client() as client:
        response = await client.post(
            "/api/chat/sessions",
            json={"mode": "chat.free", "novel_id": str(novel.id), **extra},
        )
    assert response.status_code == 422


async def test_unknown_mode_still_answers_mode_unknown() -> None:
    """Any other mode keeps the coded 422 the entity boundary already answers."""
    novel = await _seed_novel()
    async with _client() as client:
        response = await client.post(
            "/api/chat/sessions",
            json={
                "mode": "writing.chat",
                "novel_id": str(novel.id),
                "entity_type": "character",
            },
        )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "mode-unknown"


async def test_the_entity_interview_opens_exactly_as_before() -> None:
    """The entity branch is untouched: type required, valid open lands."""
    novel = await _seed_novel()
    async with _client() as client:
        opened = await client.post(
            "/api/chat/sessions",
            json={
                "mode": "knowledge.entity",
                "novel_id": str(novel.id),
                "entity_type": "character",
            },
        )
    assert opened.status_code == 201
    assert opened.json()["mode"] == "knowledge.entity"
    assert opened.json()["entity_type"] == "character"
    assert opened.json()["proposal"] is None
    assert opened.json()["closed_at"] is None


async def test_free_mode_on_an_absent_or_foreign_novel_is_the_404() -> None:
    """The novel must exist and be the user's — the same absent 404 as today."""
    await seed_user(OTHER_USER)
    foreign = await _seed_novel(user_id=OTHER_USER)
    async with _client() as client:
        for novel_id in (foreign.id, uuid4()):
            response = await client.post(
                "/api/chat/sessions",
                json={"mode": "chat.free", "novel_id": str(novel_id)},
            )
            assert response.status_code == 404
            assert response.json()["detail"]["code"] == "not-found"


# --- Step 3: the lane's frames and write paths --------------------------------


async def test_prepare_free_embeds_the_question_and_renders_at_novel_scope() -> None:
    """prepare_free: query-role embedding, real passages, the sixth key's frame."""
    from app.capabilities.chat.service import ChatService

    await _seed_passage()
    novel = await _seed_novel()
    recording = RecordingEmbeddings()
    async with Session() as session:
        prompt, passages = await ChatService(session, LOCAL_USER_ID, recording).prepare_free(
            question=QUESTION,
            transcript="USER: Earlier question",
            novel_id=novel.id,
            novel_title="The Fog",
            novel_genre="Mystery",
        )
    assert recording.roles == ["query"]
    assert [passage.text for passage in passages] == [PASSAGE]
    assert prompt.startswith("PURPOSE: free-chat")
    assert QUESTION in prompt
    assert "USER: Earlier question" in prompt
    assert PASSAGE in prompt


async def test_prepare_free_uses_the_series_override_only_while_the_volume_inherits() -> None:
    """Contract 2.6 fix round: chat.free-chat threads the series tier.

    A series-level override reaches prepare_free for a volume that

    inherits the series voice, behind any novel override; once the

    volume opts out the series tier is skipped and the bundled frame

    stands again - the chat keys honour inherit_series_voice.

    """
    from app.capabilities.chat.prompts import FREE_CHAT_KEY as KEY
    from app.capabilities.chat.service import ChatService
    from app.kernel.contracts.models import Series

    await _seed_passage()
    novel = await _seed_novel()
    async with Session() as session:
        series = Series(user_id=LOCAL_USER_ID, title="Echo")
        session.add(series)
        await session.flush()
        await session.execute(
            text(
                "UPDATE novels SET series_id = :series_id, inherit_series_voice = true "
                "WHERE id = :novel_id"
            ),
            {"series_id": series.id, "novel_id": novel.id},
        )
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            KEY, "SERIENCHAT {{ question }} {{ transcript }}", None, series_id=series.id
        )
        await session.commit()

    async def prepare() -> str:
        async with Session() as session:
            prompt, _passages = await ChatService(
                session, LOCAL_USER_ID, RecordingEmbeddings()
            ).prepare_free(
                question=QUESTION,
                transcript="USER: Earlier question",
                novel_id=novel.id,
                novel_title="The Fog",
                novel_genre="Mystery",
            )
        return prompt

    first = await prepare()
    assert "SERIENCHAT" in first
    assert QUESTION in first

    async with Session() as session:
        await session.execute(
            text("UPDATE novels SET inherit_series_voice = false WHERE id = :novel_id"),
            {"novel_id": novel.id},
        )
        await session.commit()
    second = await prepare()
    assert "SERIENCHAT" not in second
    assert second.startswith("PURPOSE: free-chat")


async def test_a_send_streams_sources_deltas_done_and_stores_the_pair() -> None:
    """(a) Sources prelude, deltas, one done; the pair stored; the audit committed.

    Frames are pulled one by one from the response iterator — the exact
    sequence the response sends — and the pair plus the audit row are
    asserted the moment the done frame arrives, before the iterator is
    pulled again or closed: a store that ran after the done frame was
    yielded would leave both absent at that point. (An httpx client-stream
    read cannot pin this in-process: the ASGI transport's app task runs
    ahead of its reader and buffers the whole body.)
    """
    await _seed_passage()
    novel = await _seed_novel()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
    async with Session() as session:
        service = FreeChatService(session, LOCAL_USER_ID, FakeEmbeddingProvider())
        response = await stream_free_turn(
            session_id, FreeTurnCreate(text=QUESTION), service, LOCAL_USER_ID
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        frames: list[str] = []
        iterator = cast("AsyncGenerator[str]", response.body_iterator)
        while True:
            frame = await iterator.__anext__()
            frames.append(frame)
            if frame == DONE_FRAME:
                break
        # The done frame has arrived and the generator is suspended at its
        # yield: direct reads only — no further pull, not yet closed.
        async with Session() as read_session:
            stored = await AssistantSessionRepository(read_session, LOCAL_USER_ID).last_turns(
                session_id, 100
            )
            at_done_turns = [(turn.seq, turn.role, turn.text) for turn in stored]
        at_done_rows = await _audit_rows()
        assert at_done_turns == [
            (1, "user", QUESTION),
            (2, "assistant", PASSAGE),
        ]
        assert len(at_done_rows) == 1
        assert at_done_rows[0]["task_key"] == "chat.ask"
        assert at_done_rows[0]["status"] == "ok"
        await iterator.aclose()

    body = "".join(frames)
    names = event_names(body)
    assert names[0] == "message"
    assert names.count("done") == 1
    assert names[-1] == "done"
    assert "error" not in names
    frames_read = _frames(body)
    assert set(frames_read[0]) == {"sources"}
    assert len(frames_read[0]["sources"]) == 1
    source = frames_read[0]["sources"][0]
    assert set(source) == {"chunk_id", "document_title", "text"}
    assert source["document_title"] == "Notizen"
    assert PASSAGE in source["text"]
    delta_frames = [frame for frame in frames_read if "delta" in frame]
    assert len(delta_frames) >= 1
    assert _answer(body) == PASSAGE


async def test_regenerate_appends_one_assistant_turn_and_audits_again() -> None:
    """(b) Regenerate: no new user turn — the question stands exactly once."""
    await _seed_passage()
    novel = await _seed_novel()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        first = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        assert first.status_code == 200
        second = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"regenerate": True}
        )
        turns = await _stored_turns(client, session_id)

    assert second.status_code == 200
    assert event_names(second.text)[-1] == "done"
    assert _frames(second.text)[0]["sources"][0]["text"] == PASSAGE
    assert _answer(second.text) == PASSAGE
    assert [turn["seq"] for turn in turns] == [1, 2, 3]
    assert [turn["role"] for turn in turns] == ["user", "assistant", "assistant"]
    assert [turn["text"] for turn in turns].count(QUESTION) == 1
    assert [turn["text"] for turn in turns if turn["role"] == "assistant"] == [PASSAGE, PASSAGE]
    rows = await _audit_rows()
    assert [(row["task_key"], row["status"]) for row in rows] == [
        ("chat.ask", "ok"),
        ("chat.ask", "ok"),
    ]


async def test_regenerate_answers_the_stored_question_past_the_prompt_window() -> None:
    """19 answers under one question: the lookup outlives the prompt window.

    The stored pair (seq 1-2) plus 19 assistant appends (seq 3-21) leaves the
    last-20 window holding no user turn, yet the completed pair is stored —
    regenerate must answer the seq-1 question again, landing at seq 22.
    """
    await _seed_passage()
    novel = await _seed_novel()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
    async with Session() as session:
        repo = AssistantSessionRepository(session, LOCAL_USER_ID)
        await repo.append_turn(session_id, 1, "user", QUESTION)
        await repo.append_turn(session_id, 2, "assistant", PASSAGE)
        for seq in range(3, 22):
            await repo.append_turn(session_id, seq, "assistant", PASSAGE)
        await session.commit()
    async with _client() as client:
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"regenerate": True}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200, response.text
    assert event_names(response.text)[-1] == "done"
    assert _answer(response.text) == PASSAGE
    assert [turn["seq"] for turn in turns] == list(range(1, 23))
    assert [turn["text"] for turn in turns].count(QUESTION) == 1
    assert turns[-1]["role"] == "assistant"
    assert turns[-1]["text"] == PASSAGE
    rows = await _audit_rows()
    assert [(row["task_key"], row["status"]) for row in rows] == [("chat.ask", "ok")]


async def test_a_disconnect_mid_stream_writes_no_turns() -> None:
    """(c) Stop: consumed partway, the stream closes — no turns, interrupted audit."""
    await _seed_passage()
    novel = await _seed_novel()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
    async with Session() as session:
        service = FreeChatService(session, LOCAL_USER_ID, FakeEmbeddingProvider())
        response = await stream_free_turn(
            session_id, FreeTurnCreate(text=QUESTION), service, LOCAL_USER_ID
        )
    await interrupt_response(response, spec_version="2.0", frame="delta")

    async with _client() as client:
        turns = await _stored_turns(client, session_id)
    assert turns == []
    rows = await _audit_rows()
    assert len(rows) == 1
    assert rows[0]["task_key"] == "chat.ask"
    assert rows[0]["status"] == "error"


async def test_a_dead_provider_ends_provider_error_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(d) A provider that dies mid-stream: one provider-error frame, no turns."""
    await _seed_passage()
    novel = await _seed_novel()
    provider = _DyingProvider()
    monkeypatch.setattr(freechat, "resolve_provider", _resolving(provider))
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    assert event_names(response.text) == ["message", "error"]
    assert response.text.endswith('event: error\ndata: {"code": "provider-error"}\n\n')
    assert turns == []
    rows = await _audit_rows()
    assert len(rows) == 1
    assert rows[0]["status"] == "error"
    assert provider.request is not None
    assert provider.request.max_tokens == 4_096


async def test_an_incomplete_stream_keeps_its_partial_text_but_stores_no_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A markerless EOF streams its partial delta then provider-error; no turn is stored."""
    await _seed_passage()
    novel = await _seed_novel()

    class _IncompleteProvider:
        def describe(self) -> str:
            return "incomplete"

        def configuration_problems(self) -> list[str]:
            return []

        async def stream(
            self, request: CompletionRequest, *, observer: AttemptObserver | None = None
        ) -> AsyncIterator[CompletionEvent]:
            yield Delta("Teilantwort")
            raise IncompleteStreamError

        async def list_models(self) -> list[str]:
            return []

    monkeypatch.setattr(freechat, "resolve_provider", _resolving(_IncompleteProvider()))
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    assert _answer(response.text) == "Teilantwort"
    assert event_names(response.text) == ["message", "message", "error"]
    assert response.text.endswith(
        'event: error\ndata: {"code": "provider-error",'
        ' "detail": "the provider stream ended before its completion marker"}\n\n'
    )
    assert turns == []
    rows = await _audit_rows()
    assert len(rows) == 1
    assert rows[0]["status"] == "error"


async def test_a_closed_session_answers_409_json_before_any_stream() -> None:
    """(e) Closed: the JSON refusal, not a stream — and nothing written."""
    novel = await _seed_novel()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        closed = await client.post(f"/api/chat/sessions/{session_id}/close")
        assert closed.status_code == 200
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "session-closed"
    assert turns == []
    assert await _audit_rows() == []


async def test_a_foreign_session_answers_the_absent_404() -> None:
    """(e) Another user's conversation id is indistinguishable from a missing one."""
    await seed_user(OTHER_USER)
    novel = await _seed_novel()
    async with Session() as session:
        foreign_session = await AssistantSessionRepository(session, OTHER_USER).create(
            novel.id, "chat.free", None, None
        )
        await session.commit()
        foreign_id = foreign_session.id
    async with _client() as client:
        foreign = await client.post(
            f"/api/chat/sessions/{foreign_id}/turns/stream", json={"text": QUESTION}
        )
        absent = await client.post(
            f"/api/chat/sessions/{uuid4()}/turns/stream", json={"text": QUESTION}
        )

    assert foreign.status_code == 404
    assert absent.status_code == 404
    assert foreign.json() == absent.json()
    assert foreign.json()["detail"]["code"] == "not-found"
    assert await _audit_rows() == []


async def test_an_entity_mode_session_on_this_route_is_422() -> None:
    """(e) The lane serves the free mode only; the interview mode is refused."""
    novel = await _seed_novel()
    async with _client() as client:
        opened = await client.post(
            "/api/chat/sessions",
            json={
                "mode": "knowledge.entity",
                "novel_id": str(novel.id),
                "entity_type": "character",
            },
        )
        assert opened.status_code == 201
        session_id = UUID(opened.json()["id"])
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "mode-unknown"
    assert turns == []


async def test_regenerate_without_a_completed_pair_is_422_no_context() -> None:
    """(e) Nothing to answer again: the coded no-context refusal."""
    novel = await _seed_novel()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"regenerate": True}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "no-context"
    assert turns == []


async def test_the_turn_body_validation_is_framework_422() -> None:
    """Text is required unless regenerating; regenerate with text is refused."""
    novel = await _seed_novel()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        for body in ({"text": "again", "regenerate": True}, {"text": ""}, {}):
            response = await client.post(f"/api/chat/sessions/{session_id}/turns/stream", json=body)
            assert response.status_code == 422, body
        turns = await _stored_turns(client, session_id)

    assert turns == []


async def test_no_embedding_provider_ends_with_its_error_frame() -> None:
    """(f) No embedding boundary: the one coded frame, no turns, no audit."""
    novel = await _seed_novel()
    app.dependency_overrides[get_embedding_provider] = lambda: None
    try:
        async with _client() as client:
            session_id = await _open_free(client, novel.id)
            response = await client.post(
                f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
            )
            turns = await _stored_turns(client, session_id)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "embedding-not-configured"}\n\n'
    assert turns == []
    assert await _audit_rows() == []


async def test_embedding_mismatch_is_the_http_409_with_its_facts() -> None:
    """(f) A width switch after ingest: HTTP 409 {stored, found}, never a frame."""
    await _seed_passage()
    novel = await _seed_novel()
    app.dependency_overrides[get_embedding_provider] = lambda: _OtherModel()
    try:
        async with _client() as client:
            session_id = await _open_free(client, novel.id)
            response = await client.post(
                f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
            )
            turns = await _stored_turns(client, session_id)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "embedding-mismatch"
    assert detail["stored"] == 384
    assert detail["found"] == 768
    assert turns == []
    assert await _audit_rows() == []


async def test_a_refused_override_ends_with_the_prompt_refused_frame() -> None:
    """(f) An override the render refuses: prompt-refused, never a bundled swap."""
    novel = await _seed_novel()
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            FREE_CHAT_KEY, "Asked: {{ question }} {{ ghost }}", novel.id
        )
        await session.commit()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "prompt-refused"}\n\n'
    assert turns == []
    assert await _audit_rows() == []


async def test_a_lost_key_ends_with_the_key_unavailable_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(f) A profile whose key no tier can produce: key-unavailable, no call ran."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    novel = await _seed_novel()
    async with Session() as session:
        providers = ProviderRepository(session, LOCAL_USER_ID)
        provider = await providers.create(
            name="Broken",
            kind="openai-chat",
            base_url="https://api.vendor.example/v1",
            api_key="gAAAAABlindtext-not-what-this-key-encrypted",
            api_key_hint="roken",
        )
        await ProfileRepository(session, LOCAL_USER_ID).create(
            name="Broken model",
            provider_id=provider.id,
            model="acme/turbo-3",
        )
        await session.commit()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "key-unavailable"}\n\n'
    assert turns == []
    assert await _audit_rows() == []


async def test_the_ai_switch_off_ends_with_the_ai_disabled_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(f) The user's own switch: ai-disabled, by its own name."""
    novel = await _seed_novel()

    async def _off(session: AsyncSession, user_id: UUID, task_key: str) -> Any:
        return AI_DISABLED

    monkeypatch.setattr(freechat, "resolve_provider", _off)
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "ai-disabled"}\n\n'
    assert turns == []
    assert await _audit_rows() == []


async def test_no_model_ends_with_the_llm_not_configured_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(f) No tier serves: llm-not-configured, byte for byte."""
    novel = await _seed_novel()

    async def _missing(session: AsyncSession, user_id: UUID, task_key: str) -> Any:
        return None

    monkeypatch.setattr(freechat, "resolve_provider", _missing)
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "llm-not-configured"}\n\n'
    assert turns == []
    assert await _audit_rows() == []


async def test_two_racing_streams_land_distinct_seqs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(g) Two turns racing on one session serialize: distinct seq, both kept."""
    await _seed_passage()
    novel = await _seed_novel()
    monkeypatch.setattr(freechat, "resolve_provider", _resolving(_BarrierProvider()))
    other_question = "Und woher kam der Nebel?"
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        first, second = await asyncio.gather(
            client.post(f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}),
            client.post(
                f"/api/chat/sessions/{session_id}/turns/stream",
                json={"text": other_question},
            ),
        )
        turns = await _stored_turns(client, session_id)

    assert first.status_code == 200
    assert second.status_code == 200
    assert event_names(first.text)[-1] == "done"
    assert event_names(second.text)[-1] == "done"
    assert [turn["seq"] for turn in turns] == [1, 2, 3, 4]
    assert [turn["role"] for turn in turns] == ["user", "assistant", "user", "assistant"]
    assert sorted(turn["text"] for turn in turns if turn["role"] == "user") == sorted(
        [QUESTION, other_question]
    )
    assert [turn["text"] for turn in turns if turn["role"] == "assistant"] == [PASSAGE, PASSAGE]
    rows = await _audit_rows()
    assert [(row["task_key"], row["status"]) for row in rows] == [
        ("chat.ask", "ok"),
        ("chat.ask", "ok"),
    ]


async def test_closing_mid_stream_then_finishing_writes_no_turns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(g) Review Focus 1: a close landing server-side wins over the done write."""
    await _seed_passage()
    novel = await _seed_novel()
    provider = _BlockingProvider()
    monkeypatch.setattr(freechat, "resolve_provider", _resolving(provider))
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        task = asyncio.create_task(
            client.post(f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION})
        )
        await asyncio.wait_for(provider.started.wait(), timeout=10)
        closed = await client.post(f"/api/chat/sessions/{session_id}/close")
        assert closed.status_code == 200
        assert closed.json()["closed_at"] is not None
        provider.release.set()
        response = await asyncio.wait_for(task, timeout=10)
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    assert event_names(response.text)[-1] == "done"
    assert turns == []


async def test_regenerate_superseded_by_a_newer_question_writes_nothing_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """(g) T0: a newer question pair landing mid-regenerate wins.

    Q1A1 is stored; the regenerate provider blocks; a second lane writes
    Q2A2 under the session lock meanwhile (another tab). On release the
    regenerate must write nothing — appending then would misassociate its
    answer under Q2 — and end with the order_mismatch error frame instead
    of done. The provider call's audit row stands, as in the
    closed-mid-stream case.
    """
    second_question = "Und wo war der Nebel?"
    second_answer = "Der Nebel kam vom Meer."
    await _seed_passage()
    novel = await _seed_novel()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        first = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
    assert first.status_code == 200
    assert event_names(first.text)[-1] == "done"
    provider = _BlockingProvider()
    monkeypatch.setattr(freechat, "resolve_provider", _resolving(provider))
    async with _client() as client:
        task = asyncio.create_task(
            client.post(f"/api/chat/sessions/{session_id}/turns/stream", json={"regenerate": True})
        )
        await asyncio.wait_for(provider.started.wait(), timeout=10)
        async with Session() as session:
            repo = AssistantSessionRepository(session, LOCAL_USER_ID)
            locked = await repo.lock(session_id)
            assert locked is not None
            seq = await repo.next_seq(session_id)
            await repo.append_turn(session_id, seq, "user", second_question)
            await repo.append_turn(session_id, seq + 1, "assistant", second_answer)
            await session.commit()
        provider.release.set()
        response = await asyncio.wait_for(task, timeout=10)
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    names = event_names(response.text)
    assert names[-1] == "error"
    assert "done" not in names
    assert _frames(response.text)[-1] == {"code": "order_mismatch"}
    assert [(turn["seq"], turn["role"], turn["text"]) for turn in turns] == [
        (1, "user", QUESTION),
        (2, "assistant", PASSAGE),
        (3, "user", second_question),
        (4, "assistant", second_answer),
    ]
    rows = await _audit_rows()
    assert [(row["task_key"], row["status"]) for row in rows] == [
        ("chat.ask", "ok"),
        ("chat.ask", "ok"),
    ]


async def test_an_empty_corpus_streams_with_empty_sources_and_stores() -> None:
    """(h) Review Focus 4: no passage — sources [], the answer still lands."""
    novel = await _seed_novel()
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    frames = _frames(response.text)
    assert frames[0] == {"sources": []}
    answer = _answer(response.text)
    assert answer
    assert event_names(response.text)[-1] == "done"
    assert [(turn["seq"], turn["role"], turn["text"]) for turn in turns] == [
        (1, "user", QUESTION),
        (2, "assistant", answer),
    ]


# --- Step 2: the mode filter and the first-question label -------------------

ENTITY_NAME = "Mira Chen"


async def _open_entity(client: AsyncClient, novel_id: UUID) -> UUID:
    """Open one entity interview through the API and require the 201."""
    response = await client.post(
        "/api/chat/sessions",
        json={
            "mode": "knowledge.entity",
            "novel_id": str(novel_id),
            "entity_type": "character",
        },
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


async def _give_proposal_name(session_id: UUID, name: str) -> None:
    """Store a proposal carrying only this name — the list's label source."""
    async with Session() as session:
        repo = AssistantSessionRepository(session, LOCAL_USER_ID)
        row = await repo.get(session_id)
        assert row is not None
        await repo.set_proposal(
            row,
            {
                "name": name,
                "name_suggested": False,
                "aliases": [],
                "tags": [],
                "content": "",
                "suggested": {"aliases": [], "tags": [], "content": False},
                "relations": [],
            },
        )
        await session.commit()


async def _listed(client: AsyncClient, novel_id: UUID, mode: str | None = None) -> Any:
    """The session list for one novel, narrowed by mode when the test names one."""
    params: dict[str, str] = {"novel_id": str(novel_id)}
    if mode is not None:
        params["mode"] = mode
    return await client.get("/api/chat/sessions", params=params)


async def test_the_mode_filter_labels_a_free_chat_by_its_first_question() -> None:
    """chat.free lists the answered conversation by its first question — a
    regenerate adds no user turn and never changes the label; the turn-less
    free session (created, first send refused) never lists under the filter.
    knowledge.entity lists the interview by its proposal name, and no mode
    lists all three, the turn-less row nameless."""
    await _seed_passage()
    novel = await _seed_novel()
    async with _client() as client:
        free_id = await _open_free(client, novel.id)
        sent = await client.post(
            f"/api/chat/sessions/{free_id}/turns/stream", json={"text": QUESTION}
        )
        assert sent.status_code == 200, sent.text
        turnless_id = await _open_free(client, novel.id)
        entity_id = await _open_entity(client, novel.id)
    await _give_proposal_name(entity_id, ENTITY_NAME)

    async with _client() as client:
        free_listed = await _listed(client, novel.id, "chat.free")
        regenerated = await client.post(
            f"/api/chat/sessions/{free_id}/turns/stream", json={"regenerate": True}
        )
        assert regenerated.status_code == 200, regenerated.text
        free_after_regenerate = await _listed(client, novel.id, "chat.free")
        entity_listed = await _listed(client, novel.id, "knowledge.entity")
        unfiltered = await _listed(client, novel.id)

    assert free_listed.status_code == 200, free_listed.text
    [free_row] = free_listed.json()["items"]
    assert free_row["id"] == str(free_id)
    assert free_row["mode"] == "chat.free"
    assert free_row["name"] == QUESTION

    [free_row_after] = free_after_regenerate.json()["items"]
    assert free_row_after["id"] == str(free_id)
    assert free_row_after["name"] == QUESTION

    [entity_row] = entity_listed.json()["items"]
    assert entity_row["id"] == str(entity_id)
    assert entity_row["mode"] == "knowledge.entity"
    assert entity_row["name"] == ENTITY_NAME

    by_id = {item["id"]: item for item in unfiltered.json()["items"]}
    assert set(by_id) == {str(free_id), str(turnless_id), str(entity_id)}
    assert by_id[str(free_id)]["name"] == QUESTION
    assert by_id[str(entity_id)]["name"] == ENTITY_NAME
    assert by_id[str(turnless_id)]["name"] is None


async def test_an_unknown_list_mode_is_422_and_a_foreign_novel_stays_404() -> None:
    """A bogus mode answers the coded 422; a foreign or absent novel answers
    the same 404 with and without a mode — the filter never widens ownership."""
    await seed_user(OTHER_USER)
    novel = await _seed_novel()
    foreign = await _seed_novel(user_id=OTHER_USER)
    async with _client() as client:
        bogus = await _listed(client, novel.id, "bogus")
        foreign_free = await _listed(client, foreign.id, "chat.free")
        foreign_plain = await _listed(client, foreign.id)
        absent = await _listed(client, uuid4(), "knowledge.entity")

    assert bogus.status_code == 422, bogus.text
    assert bogus.json()["detail"]["code"] == "mode-unknown"
    for response in (foreign_free, foreign_plain, absent):
        assert response.status_code == 404, response.text
        assert response.json()["detail"]["code"] == "not-found"


async def test_a_nameless_entity_interview_with_a_user_turn_keeps_a_null_name() -> None:
    """The first-question fallback is the free mode's alone: an interview with
    no proposal name but a user turn still lists nameless — under its own mode
    and unfiltered — while the answered free conversation keeps its
    first-question label either way and the turn-less free row stays null
    unfiltered and absent under chat.free."""
    novel = await _seed_novel()
    async with _client() as client:
        entity_id = await _open_entity(client, novel.id)
        free_id = await _open_free(client, novel.id)
        turnless_id = await _open_free(client, novel.id)
    async with Session() as session:
        repo = AssistantSessionRepository(session, LOCAL_USER_ID)
        await repo.append_turn(entity_id, 1, "user", "Wie heisst die Station?")
        await repo.append_turn(free_id, 1, "user", QUESTION)
        await repo.append_turn(free_id, 2, "assistant", PASSAGE)
        await session.commit()
    async with _client() as client:
        entity_listed = await _listed(client, novel.id, "knowledge.entity")
        free_listed = await _listed(client, novel.id, "chat.free")
        unfiltered = await _listed(client, novel.id)

    [entity_row] = entity_listed.json()["items"]
    assert entity_row["id"] == str(entity_id)
    assert entity_row["name"] is None

    [free_row] = free_listed.json()["items"]
    assert free_row["id"] == str(free_id)
    assert free_row["name"] == QUESTION

    by_id = {item["id"]: item for item in unfiltered.json()["items"]}
    assert set(by_id) == {str(entity_id), str(free_id), str(turnless_id)}
    assert by_id[str(entity_id)]["name"] is None
    assert by_id[str(free_id)]["name"] == QUESTION
    assert by_id[str(turnless_id)]["name"] is None


def test_provider_error_rewrites_only_unknown_and_passes_other_frames_through() -> None:
    """The lane own code: unknown becomes provider-error with every carried
    fact intact; a named code, a non-object payload and a frame without a
    data line all pass through byte for byte."""
    unknown = (
        "event: error\ndata: "
        + json.dumps({"code": "unknown", "detail": "the provider died", "model": "m1"})
        + "\n\n"
    )
    rewritten = freechat._provider_error(unknown)  # pyright: ignore[reportPrivateUsage]
    payload = json.loads(rewritten.splitlines()[1][6:])
    assert payload == {"code": "provider-error", "detail": "the provider died", "model": "m1"}
    assert rewritten.startswith("event: error\n")

    known = 'event: error\ndata: {"code": "prompt-refused", "detail": "no"}\n\n'
    assert freechat._provider_error(known) == known  # pyright: ignore[reportPrivateUsage]

    non_dict = 'event: error\ndata: ["nope"]\n\n'
    assert freechat._provider_error(non_dict) == non_dict  # pyright: ignore[reportPrivateUsage]

    no_data = "event: error\n\n"
    assert freechat._provider_error(no_data) == no_data  # pyright: ignore[reportPrivateUsage]


async def test_the_write_lane_passes_malformed_frames_through_and_stores_only_deltas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Malformed, non-object and non-data frames ride through untouched and
    contribute nothing; only string deltas accumulate, and the store runs
    before the done frame is yielded. An error frame never writes."""
    stored: list[tuple[freechat._TurnRead, str]] = []  # pyright: ignore[reportPrivateUsage]
    service = FreeChatService.__new__(FreeChatService)

    async def fake_store(state: freechat._TurnRead, answer: str) -> bool:  # pyright: ignore[reportPrivateUsage]
        stored.append((state, answer))
        return True

    monkeypatch.setattr(service, "_store_answer", fake_store)
    state = freechat._TurnRead(  # pyright: ignore[reportPrivateUsage]
        session_id=uuid4(),
        novel_id=uuid4(),
        question=QUESTION,
        question_seq=None,
        regenerate=False,
        transcript="",
        novel_title="The Fog",
        novel_genre="Mystery",
    )
    frames_in = [
        'data: {"sources": []}\n\n',
        "data: not-json\n\n",
        "data: [1, 2]\n\n",
        ": keep-alive\n\n",
        'data: {"delta": "Hallo "}\n\n',
        'data: {"delta": 42}\n\n',
        'data: {"delta": "Welt"}\n\n',
        DONE_FRAME,
    ]

    async def events() -> AsyncGenerator[str]:
        for frame in frames_in:
            yield frame

    out: list[str] = []
    async for frame in service._with_write(events(), state=state):  # pyright: ignore[reportPrivateUsage]
        if frame == DONE_FRAME:
            # A reader holding done holds a stored answer already.
            assert stored == [(state, "Hallo Welt")]
        out.append(frame)
    assert out == frames_in
    assert stored == [(state, "Hallo Welt")]

    error_frames = [
        'data: {"delta": "x"}\n\n',
        'event: error\ndata: {"code": "unknown", "detail": "died"}\n\n',
    ]

    async def error_events() -> AsyncGenerator[str]:
        for frame in error_frames:
            yield frame

    error_out = [frame async for frame in service._with_write(error_events(), state=state)]  # pyright: ignore[reportPrivateUsage]
    assert error_out == [
        error_frames[0],
        'event: error\ndata: {"code": "provider-error", "detail": "died"}\n\n',
    ]
    assert stored == [(state, "Hallo Welt")]


# --- Step 3 of finding 14: chat obeys the profile window --------------------


async def test_a_free_prompt_at_the_profile_budget_boundary_reaches_the_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A prompt exactly on the profile's input room is accepted and stored."""
    novel = await _seed_novel()
    question, context_window, resolved_output_tokens = await _free_question_at_budget(novel)
    provider = StreamProbeProvider()
    monkeypatch.setattr(
        freechat,
        "resolve_provider",
        _resolving(
            provider,
            context_window=context_window,
            resolved_output_tokens=resolved_output_tokens,
        ),
    )
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": question}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    assert event_names(response.text)[-1] == "done"
    assert _answer(response.text) == "partial"
    assert [(turn["seq"], turn["role"], turn["text"]) for turn in turns] == [
        (1, "user", question),
        (2, "assistant", "partial"),
    ]
    assert [(row["task_key"], row["status"]) for row in await _audit_rows()] == [("chat.ask", "ok")]


async def test_a_free_prompt_one_character_over_the_profile_budget_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One character over is budget-refused: no call, no turn, no usage row."""
    novel = await _seed_novel()
    question, context_window, resolved_output_tokens = await _free_question_at_budget(novel)
    provider = _DyingProvider()
    monkeypatch.setattr(
        freechat,
        "resolve_provider",
        _resolving(
            provider,
            context_window=context_window,
            resolved_output_tokens=resolved_output_tokens,
        ),
    )
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream",
            json={"text": question + "x"},
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "budget-refused"}\n\n'
    assert provider.request is None
    assert turns == []
    assert await _audit_rows() == []


@pytest.mark.parametrize(
    ("context_window", "resolved_output_tokens"),
    [(1_000, 1_000), (1_000, 1_500)],
)
async def test_a_free_profile_whose_output_fills_the_window_answers_budget_refused(
    context_window: int,
    resolved_output_tokens: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An output reserve filling or exceeding the window is the same refusal."""
    novel = await _seed_novel()
    provider = _DyingProvider()
    monkeypatch.setattr(
        freechat,
        "resolve_provider",
        _resolving(
            provider,
            context_window=context_window,
            resolved_output_tokens=resolved_output_tokens,
        ),
    )
    async with _client() as client:
        session_id = await _open_free(client, novel.id)
        response = await client.post(
            f"/api/chat/sessions/{session_id}/turns/stream", json={"text": QUESTION}
        )
        turns = await _stored_turns(client, session_id)

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "budget-refused"}\n\n'
    assert provider.request is None
    assert turns == []
    assert await _audit_rows() == []
