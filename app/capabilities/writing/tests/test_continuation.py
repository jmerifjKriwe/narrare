"""Scene continuation: the stream is SSE, the chunks add up, and the door stays shut.

The unit is the scene (W4 §5): ``POST /api/writing/scenes/{id}/continue`` streams
the continuation, and the context is assembled nearest-first from the prose on
scenes — the active scene's tail, the chapter's earlier scenes, then earlier
chapters' scenes, chapter titles as separators. The SSE contract is the chapter
endpoint's own, unchanged: the same data/done/error frames, the same headers, the
same coded refusals (key-unavailable, budget-refused, prompt-refused), the same
FinalizingStreamingResponse audit. These tests mirror the chapter oracle on scenes.
"""

import json
from collections.abc import AsyncIterator  # noqa: TC003
from logging import Formatter
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from anyio import Event
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.api.main import app
from app.capabilities.writing import continuation_routes
from app.capabilities.writing import service as writing_service
from app.capabilities.writing.passages import PASSAGES_HEADING, PASSAGES_INTRO
from app.capabilities.writing.prompts import (
    PredecessorScene,
    continuation_prompt,
    scaffold_length,
)
from app.capabilities.writing.router import (
    _continuation_events,  # pyright: ignore[reportPrivateUsage]  test the stream's finalizer
    continue_scene,
)
from app.capabilities.writing.schemas import SceneCreate
from app.capabilities.writing.service import WritingService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.content import project_text
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.context import BudgetImpossibleError, ContextBudgets, allocate
from app.kernel.contracts.models import Entity, Novel, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.llm.contract import (
    DONE,
    CompletionEvent,
    CompletionRequest,
    Delta,
    ModelNotFoundError,
    ProviderAuthError,
    TextProvider,
)
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.llm.streaming import DONE_FRAME, FinalizingStreamingResponse
from app.kernel.prompts.registry import PromptRenderError
from app.kernel.testing.streams import StreamProbeProvider, event_names, interrupt_response

if TYPE_CHECKING:
    from app.kernel.llm.execution.policy import AttemptObserver

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


def _resolved(provider: TextProvider) -> ResolvedProvider:
    """A fake-tier resolved carrier for a stand-in provider the tests inject."""
    return ResolvedProvider(
        provider=provider,
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )


@pytest.mark.parametrize("fail", [False, True])
async def test_audit_failure_does_not_truncate_the_response(
    fail: bool, caplog: pytest.LogCaptureFixture
) -> None:
    """A real audit FK rejection preserves response framing and keeps text out of logs."""
    provider = StreamProbeProvider(fail=fail)
    # This user does not exist: the audit's real database commit must fail.
    response = FinalizingStreamingResponse(
        _continuation_events(_resolved(provider), "audit-private-prompt", uuid4()),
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
        record
        for record in caplog.records
        if record.getMessage() == "writing.continuation audit failed"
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
        _continuation_events(_resolved(provider), "question", uuid4()),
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
        record
        for record in caplog.records
        if record.getMessage() == "writing.continuation audit failed"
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
        _continuation_events(_resolved(provider), "question", LOCAL_USER_ID),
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


def _client() -> AsyncClient:
    """Create an HTTP client that drives the real application through ASGI."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


def _deltas(body: str) -> list[str]:
    """Collect text deltas from SSE data lines while ignoring other event payloads."""
    deltas: list[str] = []
    for line in body.splitlines():
        if line.startswith("data: "):
            payload: dict[str, str] = json.loads(line[len("data: ") :])
            if "delta" in payload:
                deltas.append(payload["delta"])
    return deltas


async def _create_scene(client: AsyncClient, body: str = "") -> str:
    """Create a novel, chapter and one scene through the API; return the scene id.

    The prose lives on the scene now (W4 §5): the chapter is the grouping shell,
    so the continuation's unit is the scene this helper lands."""
    novel = await client.post("/api/writing/novels", json={"title": "Der Nebel"})
    chapter = await client.post(
        f"/api/writing/novels/{novel.json()['id']}/chapters", json={"title": "Ankunft"}
    )
    scene = await client.post(
        f"/api/writing/chapters/{chapter.json()['id']}/scenes", json={"body": body}
    )
    return scene.json()["id"]


async def test_the_continuation_streams_the_provider_chunks() -> None:
    """Verify continuation emits multiple SSE deltas and finishes with a done event."""
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(f"/api/writing/scenes/{scene_id}/continue")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    deltas = _deltas(response.text)
    # More than one event: the endpoint streams, it does not buffer one blob.
    assert len(deltas) > 1
    assert "".join(deltas) == "".join(FakeProvider.CHUNKS)
    assert "done" in event_names(response.text)


async def test_the_continuation_booking_commits_before_the_terminal_frame() -> None:
    """The done frame is the response barrier: the usage row is already
    committed when it is framed.

    The next test's guarded reset runs right after the stream answers; booking
    before the terminal frame means no booking transaction can still be open
    when the reset truncates the tables.
    """
    events = _continuation_events(_resolved(FakeProvider()), "Der Nebel.", LOCAL_USER_ID)
    seen_terminal = False
    async for frame in events:
        if frame == DONE_FRAME:
            seen_terminal = True
            async with Session() as session:
                row = (
                    await session.execute(
                        text("SELECT task_key, calls, errors FROM llm_usage_daily")
                    )
                ).one()
            assert (row.task_key, row.calls, row.errors) == ("writing.continuation", 1, 0)
    assert seen_terminal
    await events.aclose()
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 1


async def test_the_continuation_records_its_anonymous_usage_bucket() -> None:
    """Verify a successful continuation books its anonymous bucket with tokens and free fake."""
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(f"/api/writing/scenes/{scene_id}/continue")
        assert response.status_code == 200

    async with Session() as session:
        row = (
            await session.execute(
                text(
                    "SELECT task_key, calls, errors, input_tokens, output_tokens,"
                    " cost_usd, priced_calls FROM llm_usage_daily"
                )
            )
        ).one()
    assert row.task_key == "writing.continuation"
    assert (row.calls, row.errors) == (1, 0)
    assert row.input_tokens > 0
    assert row.output_tokens > 0
    # The fake kind is free by the truth table (design D4): 0.0, not unknown.
    assert row.cost_usd == 0.0
    assert row.priced_calls == 1


class _DyingProvider:
    """Streams half an answer, then dies: the mid-stream failure path.

    It sits exactly where the real one does — behind the provider boundary —
    so everything below the boundary runs the real code."""

    def __init__(self, failure: Exception) -> None:
        """Script the failure the stream dies with."""
        self.failure = failure

    def describe(self) -> str:
        """Identify the provider that fails after emitting partial text."""
        return "dying"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Yield one partial text delta, then raise the scripted failure."""
        yield Delta(text="Halb")
        raise self.failure

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


@pytest.mark.parametrize(
    ("failure", "frame"),
    [
        (
            RuntimeError("the provider died"),
            'event: error\ndata: {"code": "unknown"}\n\n',
        ),
        (
            ModelNotFoundError("acme/turbo-3"),
            "event: error\ndata: "
            '{"code": "model-not-found", "model": "acme/turbo-3",'
            ' "detail": "the endpoint does not serve the model \'acme/turbo-3\'"}\n\n',
        ),
        (
            ProviderAuthError("the endpoint refused the credential (401): bad key"),
            "event: error\ndata: "
            '{"code": "provider-auth",'
            ' "detail": "the endpoint refused the credential (401)"}\n\n',
        ),
    ],
)
async def test_a_provider_that_dies_mid_stream_ends_with_its_coded_frame(
    failure: Exception, frame: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever killed the stream, the frame names it: code, facts, exact bytes.

    The typed failures arrive through the same `except` the unclassified one
    does — the routers never re-derive a message, they frame what the
    contract raised.
    """

    async def _dying(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return _resolved(_DyingProvider(failure))

    monkeypatch.setattr(continuation_routes, "resolve_provider", _dying)
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(f"/api/writing/scenes/{scene_id}/continue")

    assert response.status_code == 200
    assert _deltas(response.text) == ["Halb"]  # what arrived, arrived
    # The coded frame, byte for byte — and exactly once: one dead stream is
    # one ending, and a second frame would mean the reader sees two failures.
    names = event_names(response.text)
    assert names.count("error") == 1
    assert response.text.endswith(frame)
    assert "done" not in names


async def test_a_provider_that_dies_mid_stream_errors_and_audits_the_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify partial provider output is preserved with an error event and a failed audit."""

    async def _dying(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return _resolved(_DyingProvider(RuntimeError("the provider died")))

    monkeypatch.setattr(continuation_routes, "resolve_provider", _dying)
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(f"/api/writing/scenes/{scene_id}/continue")

    assert response.status_code == 200
    assert _deltas(response.text) == ["Halb"]  # what arrived, arrived
    assert "error" in event_names(response.text)
    assert "done" not in event_names(response.text)

    async with Session() as session:
        row = (
            await session.execute(text("SELECT task_key, calls, errors FROM llm_usage_daily"))
        ).one()
    assert row.task_key == "writing.continuation"
    assert (row.calls, row.errors) == (1, 1)


async def test_a_profile_whose_key_is_lost_ends_the_stream_with_the_one_error_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stored key no tier can produce is the error frame, never a 500.

    The profile is the user's only one, so the cascade resolves it and its
    broken key refuses before any provider call: the response is exactly the
    one error frame, and no audit row claims a call that never ran.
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

    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(f"/api/writing/scenes/{scene_id}/continue")

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "key-unavailable"}\n\n'
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0


async def test_an_impossible_budget_pair_ends_the_stream_with_the_one_error_frame(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The allocator refusing an impossible pair is the one error frame, no audit row.

    Resolution has already succeeded — the refusal comes from the builder the
    route calls second — so the stream ends the way a lost key ends it: one
    coded error frame, no provider call, no usage row claiming either.
    """

    def _impossible(**_: object) -> ContextBudgets:
        raise BudgetImpossibleError(
            "no input room: max_output_tokens 5000 fills or exceeds context_window 4096"
        )

    monkeypatch.setattr("app.capabilities.writing.continuation.allocate", _impossible)
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(f"/api/writing/scenes/{scene_id}/continue")

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "budget-refused"}\n\n'
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0
    refusals = [
        record for record in caplog.records if record.getMessage() == "continuation budget refused"
    ]
    assert len(refusals) == 1
    assert refusals[0].exc_info is not None


async def test_a_refused_prompt_ends_the_stream_with_the_one_error_frame(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A builder refusal by name is the one prompt-refused frame, no audit row.

    A template whose frame grows as the tail shrinks refuses with
    ``PromptRenderError`` after resolution has succeeded. The stream ends the
    way the other coded refusals end it: one error frame naming the prompt,
    no provider call, no usage row claiming either.
    """

    async def _refused(*_: object, **__: object) -> str:
        raise PromptRenderError(
            "budget",
            "the template's frame grew to 5000 characters and leaves no room for the tail",
        )

    monkeypatch.setattr(writing_service.WritingService, "continuation_prompt", _refused)
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(f"/api/writing/scenes/{scene_id}/continue")

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "prompt-refused"}\n\n'
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0
    refusals = [
        record for record in caplog.records if record.getMessage() == "continuation prompt refused"
    ]
    assert len(refusals) == 1
    assert refusals[0].exc_info is not None


class _RequestProbe:
    """A provider boundary that keeps the request the route built.

    It sits exactly where the real one does — behind the boundary the route
    resolves — so the assertion is on the CompletionRequest the wire would
    carry, not on a re-derived copy of it.
    """

    def __init__(self) -> None:
        self.request: CompletionRequest | None = None

    def describe(self) -> str:
        """Identify the probe for startup logging symmetry."""
        return "probe"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Keep the request, then answer a fixed prose piece with the done event."""
        self.request = request
        yield Delta(text="Antwort.")
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


@pytest.mark.parametrize(
    ("window", "output", "temperature", "expected_max_tokens"),
    [
        # The fake tier's facts are unset: no ceiling is invented — the
        # default profile's target stands uncapped.
        (None, None, None, 4_096),
        # A stored ceiling caps the profile at the minimum: balanced's 4 096
        # reserves the stored 777.
        (8192, 777, 0.3, 777),
    ],
)
async def test_the_continuation_request_carries_the_reservation_and_set_facts_only(
    monkeypatch: pytest.MonkeyPatch,
    window: int | None,
    output: int | None,
    temperature: float | None,
    expected_max_tokens: int,
) -> None:
    """max_tokens is always on the wire: the task's resolved output — the
    profile's target, capped by the model's stored ceiling; temperature rides
    only when the resolved facts set it."""
    probe = _RequestProbe()
    resolved = ResolvedProvider(
        provider=probe,
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=window,
        max_output_tokens=output,
        temperature=temperature,
        request_timeout=None,
        base_url=None,
        api_key=None,
        output_profile="balanced",
        resolved_output_tokens=expected_max_tokens,
    )

    async def _resolved_probe(
        session: AsyncSession, user_id: UUID, task_key: str
    ) -> ResolvedProvider:
        return resolved

    monkeypatch.setattr(continuation_routes, "resolve_provider", _resolved_probe)
    async with _client() as client:
        scene_id = await _create_scene(client, body="Der Nebel kam von See.")
        response = await client.post(f"/api/writing/scenes/{scene_id}/continue")

    assert response.status_code == 200
    assert "done" in event_names(response.text)
    assert probe.request is not None
    assert probe.request.messages[0].role == "user"
    # The prompt that reaches the provider is the one the builder assembled,
    # not an empty or re-derived placeholder.
    assert "Text so far:" in probe.request.messages[0].content
    assert "Continue the chapter" in probe.request.messages[0].content
    assert probe.request.max_tokens == expected_max_tokens
    assert probe.request.temperature == temperature


async def test_the_route_hands_back_the_finalizing_response() -> None:
    """The endpoint itself — not a hand-built wrapper — is what carries the audit.

    Every disconnect test above builds the response by hand; this one binds the
    route to the subclass, so reverting the endpoint to a plain StreamingResponse
    fails here instead of silently losing the audit guarantee.
    """
    async with _client() as client:
        scene_id = await _create_scene(client)
    async with Session() as session:
        service = WritingService(session, LOCAL_USER_ID)
        response = await continue_scene(UUID(scene_id), service, LOCAL_USER_ID)
    assert isinstance(response, FinalizingStreamingResponse)


async def _seed_foreign_scene() -> UUID:
    """A scene (under its chapter and novel) another user owns."""
    await seed_user(OTHER_USER)
    async with Session() as session:
        novel_id, chapter_id, scene_id = uuid4(), uuid4(), uuid4()
        await session.execute(
            text(
                "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                "VALUES (:id, :user_id, :title, now(), now())"
            ),
            {"id": novel_id, "user_id": OTHER_USER, "title": "Fremd"},
        )
        await session.execute(
            text(
                "INSERT INTO chapters "
                "(id, user_id, novel_id, title, position, created_at, updated_at) "
                "VALUES (:id, :user_id, :novel_id, :title, 0, now(), now())"
            ),
            {"id": chapter_id, "user_id": OTHER_USER, "novel_id": novel_id, "title": "Fremd"},
        )
        await session.execute(
            text(
                "INSERT INTO scenes "
                "(id, user_id, chapter_id, position, title, body, created_at, updated_at) "
                "VALUES (:id, :user_id, :chapter_id, 1, '', '', now(), now())"
            ),
            {"id": scene_id, "user_id": OTHER_USER, "chapter_id": chapter_id},
        )
        await session.commit()
    return scene_id


async def test_another_users_scene_cannot_be_continued() -> None:
    """Verify continuation hides another user's scene with HTTP 404."""
    scene_id = await _seed_foreign_scene()
    async with _client() as client:
        response = await client.post(f"/api/writing/scenes/{scene_id}/continue")
        assert response.status_code == 404


async def test_a_missing_scene_is_still_a_404_on_the_plain_tier() -> None:
    """Resolution first moved the builder behind it; the normal paths keep 404.

    No profile anywhere and the environment tier resolving to the fake: the
    missing scene is refused with HTTP 404 and the door's own detail string,
    exactly as before the reorder, and no audit row claims a call that never
    ran.
    """
    async with _client() as client:
        response = await client.post(f"/api/writing/scenes/{uuid4()}/continue")
    assert response.status_code == 404
    assert response.json()["detail"] == "scene not found"
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0


async def test_a_broken_key_wins_over_a_missing_scene(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A broken key plus a missing scene is the error frame, never a 404.

    Resolution runs before the builder, so the lost key refuses first even
    when the scene does not exist: a future reorder that resolves the
    scene before the provider would surface a 404 instead, and this pins
    the current order.
    """
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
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
        response = await client.post(f"/api/writing/scenes/{uuid4()}/continue")

    assert response.status_code == 200
    assert response.text == 'event: error\ndata: {"code": "key-unavailable"}\n\n'


async def test_the_old_chapter_endpoint_is_gone() -> None:
    """The chapter continue endpoint is removed (W4 §5): no UI consumes it
    post-rebuild, and the scene endpoint is the one door. A chapter id posted
    to the old path is a 404/405, never a stream."""
    async with _client() as client:
        novel = await client.post("/api/writing/novels", json={"title": "Der Nebel"})
        chapter = await client.post(
            f"/api/writing/novels/{novel.json()['id']}/chapters", json={"title": "Ankunft"}
        )
        response = await client.post(f"/api/writing/chapters/{chapter.json()['id']}/continue")
    assert response.status_code in (404, 405)


_INSTRUCTION_END = (
    "Continue the chapter in the same voice. Keep the language of the existing "
    "text. Return only the new text, without a heading or commentary."
)


def _pred(title: str, body: str, chapter_id: UUID | None = None) -> PredecessorScene:
    """One earlier scene in a named chapter — the predecessor unit, nearest first."""
    return PredecessorScene(
        chapter_id=chapter_id if chapter_id is not None else uuid4(),
        chapter_title=title,
        body=body,
    )


def test_each_section_renders_under_its_heading_and_the_instruction_stays_last() -> None:
    """Verify the prompt's four sections, their headings and the verbatim closing."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=500, recent_chapters=400, style_hints=200
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[Entity(name="Mira", type="character", content="Die Wanderin.", aliases=[])],
        predecessors=[_pred("Ursprung", "Mira kam.")],
        genre="Mystery",
        blurb="Ein Nebeljahr.",
    )
    assert prompt.startswith(
        "Novel: Der Nebel\nChapter: Ankunft\n\nText so far:\nDer Nebel kam von See.\n\n"
    )
    assert "Referenced entities:\n### Mira (character)\nDie Wanderin." in prompt
    assert "Previous chapters:\n### Ursprung\nMira kam." in prompt
    assert "Style notes:\nGenre: Mystery\nBlurb: Ein Nebeljahr." in prompt
    assert prompt.endswith(_INSTRUCTION_END)
    assert "PURPOSE:" not in prompt
    assert "SOURCE:" not in prompt


def test_the_prompt_reads_the_plain_text_projection() -> None:
    """Body, entity bodies and predecessor tails reach the model as plain
    text: no emphasis marker, heading marker or thematic break leaks in."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=800, recent_chapters=800, style_hints=0
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="**Fett** und *kursiv*.\n\n---",
        entities=[
            Entity(
                name="Mira",
                type="character",
                content="## Bio\n\nEin **Satz**.",
                aliases=[],
            )
        ],
        predecessors=[_pred("Ursprung", "## Szene\n\nEin *Satz*.")],
    )
    assert "Fett und kursiv." in prompt
    assert "Ein Satz." in prompt
    assert "**" not in prompt
    assert "## Bio" not in prompt
    assert "## Szene" not in prompt
    assert "\n---" not in prompt


def test_the_immediate_section_truncates_hard_at_its_budget_scaffolding_included() -> None:
    """Header, Text-so-far scaffolding and instruction count against the slice:
    the tail shrinks so the whole section is exactly the immediate budget."""
    budgets = ContextBudgets(
        immediate_text=250, referenced_entities=0, recent_chapters=0, style_hints=0
    )
    body = "Nebel uber der Kuste, und der Wind nahm zu, bis die Laternen flackerten. " * 6
    prompt = continuation_prompt(
        budgets=budgets, novel_title="Der Nebel", chapter_title="Ankunft", body=body
    )
    assert len(prompt) == 250
    assert body[:40] not in prompt  # the front fell away, the tail is the body's end
    assert body.rstrip()[-30:] in prompt


def test_a_zero_floor_slice_omits_its_section_entirely() -> None:
    """A zero-budget slice is absent, not an empty heading."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=0, recent_chapters=0, style_hints=0
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[Entity(name="Mira", type="character", content="Die Wanderin.", aliases=[])],
        predecessors=[_pred("Ursprung", "Mira kam.")],
        genre="Mystery",
        blurb="Ein Nebeljahr.",
    )
    assert "Referenced entities:" not in prompt
    assert "Previous chapters:" not in prompt
    assert "Style notes:" not in prompt
    assert "Mira" not in prompt


def test_a_section_without_entries_is_absent_not_a_bare_heading() -> None:
    """The ordinary first-scene case: no entity and no predecessor section."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=500, recent_chapters=400, style_hints=0
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
    )
    assert "Referenced entities:" not in prompt
    assert "Previous chapters:" not in prompt


def test_an_entity_whose_body_exceeds_the_slice_degrades_to_name_and_type() -> None:
    """A body that no longer fits degrades to the name (type) line, never overflow."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=100, recent_chapters=0, style_hints=0
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[Entity(name="Mira Lange", type="character", content="X" * 300, aliases=[])],
    )
    assert "Mira Lange (character)" in prompt
    assert "### Mira Lange" not in prompt
    assert "X" * 20 not in prompt
    section = prompt[prompt.index("Referenced entities:") : prompt.index("Continue the chapter")]
    assert len(section) <= 100


def test_an_entity_whose_line_does_not_fit_is_skipped_silently() -> None:
    """Below the line floor the entity is skipped; a smaller later one still fits."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=40, recent_chapters=0, style_hints=0
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[
            Entity(name="Mira Lange", type="character", content="Kurz.", aliases=[]),
            Entity(name="Fuchs", type="object", content="Rot.", aliases=[]),
        ],
    )
    # 40 minus heading and separator leaves 17: the first line (22) does not fit
    # and the skip is silent; the next entity's line (14) degrades in.
    assert "Mira" not in prompt
    assert "Fuchs (object)" in prompt
    assert "### Fuchs" not in prompt


def test_a_slice_that_cannot_hold_its_heading_is_omitted_whole() -> None:
    """Below heading + newline + separator the section is absent; at the threshold
    the heading renders whole and the slice never overflows."""
    prompt = continuation_prompt(
        budgets=ContextBudgets(
            immediate_text=2000, referenced_entities=22, recent_chapters=20, style_hints=0
        ),
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[Entity(name="Mira", type="character", content="Die Wanderin.", aliases=[])],
        predecessors=[_pred("Ursprung", "Mira kam.")],
    )
    assert "Referenced entities:" not in prompt  # 22 < 20 + 3
    assert "Previous chapters:" not in prompt  # 20 < 18 + 3

    whole = continuation_prompt(
        budgets=ContextBudgets(
            immediate_text=2000, referenced_entities=23, recent_chapters=21, style_hints=0
        ),
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[Entity(name="Mira", type="character", content="Die Wanderin.", aliases=[])],
        predecessors=[_pred("Ursprung", "Mira kam.")],
    )
    # With the bare-heading fix, a section whose entries all skip is omitted
    # whole instead of rendering a heading alone.
    assert "Referenced entities:" not in whole
    assert "Previous chapters:" not in whole
    assert "Mira" not in whole  # no entry fits beside the heading: skipped silently
    assert "Ursprung" not in whole  # the tail does not fit beside the heading: dropped


def test_predecessors_render_nearest_first_with_hard_cut_tails() -> None:
    """Nearest predecessor first; the slice is filled greedily and never overflows."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=0, recent_chapters=200, style_hints=0
    )
    near_body = "Nahe beim Ufer. " * 4
    old_body = "Der Ursprung lag weiter draussen. " * 8
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        predecessors=[
            _pred("Naehe", near_body),
            _pred("Ursprung", old_body),
        ],
    )
    assert prompt.index("### Naehe") < prompt.index("### Ursprung")
    section = prompt[prompt.index("Previous chapters:") : prompt.index("Continue the chapter")]
    assert len(section) <= 200
    assert near_body.rstrip() in prompt  # first claim: the whole short body fits
    assert old_body.rstrip() not in prompt  # the remainder was hard-cut
    assert old_body.rstrip()[-60:] in prompt


def test_the_active_chapters_earlier_scenes_render_without_a_chapter_separator() -> None:
    """The chapter's own earlier scenes share the header's chapter: no ``###``
    separator repeats it, and they arrive nearest first (reverse position)."""
    active = uuid4()
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=0, recent_chapters=400, style_hints=0
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        active_chapter_id=active,
        body="Dritte Szene.",
        predecessors=[
            PredecessorScene(chapter_id=active, chapter_title="Ankunft", body="Zweite Szene."),
            PredecessorScene(chapter_id=active, chapter_title="Ankunft", body="Erste Szene."),
        ],
    )
    section = prompt[prompt.index("Previous chapters:") : prompt.index("Continue the chapter")]
    assert "###" not in section  # the active chapter's title is the header's, not a separator
    assert section.index("Zweite Szene.") < section.index("Erste Szene.")  # nearest first


def test_earlier_chapters_scenes_carry_their_title_as_separator() -> None:
    """Crossing into an earlier chapter renders its title once as a separator;
    the chapter's scenes follow nearest first beneath it."""
    active = uuid4()
    naehe, ankunft = uuid4(), uuid4()
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=0, recent_chapters=400, style_hints=0
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Drittes",
        active_chapter_id=active,
        body="Aktiv.",
        predecessors=[
            PredecessorScene(chapter_id=naehe, chapter_title="Naehe", body="N2."),
            PredecessorScene(chapter_id=naehe, chapter_title="Naehe", body="N1."),
            PredecessorScene(chapter_id=ankunft, chapter_title="Ankunft", body="A2."),
            PredecessorScene(chapter_id=ankunft, chapter_title="Ankunft", body="A1."),
        ],
    )
    section = prompt[prompt.index("Previous chapters:") : prompt.index("Continue the chapter")]
    assert section.count("### Naehe") == 1
    assert section.count("### Ankunft") == 1
    assert section.index("### Naehe") < section.index("N2.") < section.index("N1.")
    assert section.index("N1.") < section.index("### Ankunft") < section.index("A2.")
    assert section.index("A2.") < section.index("A1.")


def test_an_empty_predecessor_scene_is_skipped() -> None:
    """An empty scene carries no prose: it renders neither a separator nor an
    entry, and a section with only empty scenes is absent whole."""
    active = uuid4()
    other = uuid4()
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=0, recent_chapters=400, style_hints=0
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        active_chapter_id=active,
        body="Aktiv.",
        predecessors=[
            PredecessorScene(chapter_id=other, chapter_title="Leer", body=""),
            PredecessorScene(chapter_id=other, chapter_title="Leer", body="   "),
        ],
    )
    assert "Previous chapters:" not in prompt
    assert "Leer" not in prompt


def test_style_notes_truncate_to_the_style_budget() -> None:
    """Genre and blurb render under their heading, hard-cut to the slice — and
    the cut keeps the section separator, so the instruction never glues on."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=0, recent_chapters=0, style_hints=60
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        genre="Mystery",
        blurb="A" * 100,
    )
    section = prompt[prompt.index("Style notes:") : prompt.index("Continue the chapter")]
    assert section == "Style notes:\nGenre: Mystery\nBlurb: " + "A" * 23 + "\n\n"
    assert section.endswith("\n\n")  # the separator survives the truncation
    assert prompt.endswith("\n\n" + _INSTRUCTION_END)  # the instruction keeps its own line


def test_style_notes_are_omitted_when_the_novel_carries_neither_genre_nor_blurb() -> None:
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=500, recent_chapters=0, style_hints=200
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
    )
    assert "Style notes:" not in prompt


def test_a_passage_renders_under_the_research_heading_with_the_other_sections() -> None:
    """One attached passage rides verbatim under its frame, after the
    predecessors and before the style notes, with the blank separator."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=500, recent_chapters=400, style_hints=200
    )
    passage = "The lighthouse keeper logged the fog horns in 1897."
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[Entity(name="Mira", type="character", content="Die Wanderin.", aliases=[])],
        predecessors=[_pred("Ursprung", "Mira kam.")],
        genre="Mystery",
        blurb="Ein Nebeljahr.",
        passages=[passage],
    )
    assert PASSAGES_HEADING + "\n\n" + PASSAGES_INTRO + "\n\n" + passage in prompt
    assert prompt.index("Referenced entities:") < prompt.index(PASSAGES_HEADING)
    assert prompt.index("Previous chapters:") < prompt.index(PASSAGES_HEADING)
    assert prompt.index(PASSAGES_HEADING) < prompt.index("Style notes:")
    assert passage + "\n\nStyle notes:" in prompt


def test_without_passages_the_prompt_is_the_pre_change_arrangement() -> None:
    """No passages: the section is empty and the golden is byte for byte."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=500, recent_chapters=400, style_hints=200
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[Entity(name="Mira", type="character", content="Die Wanderin.", aliases=[])],
        predecessors=[_pred("Ursprung", "Mira kam.")],
        genre="Mystery",
        blurb="Ein Nebeljahr.",
        passages=(),
    )
    assert PASSAGES_HEADING not in prompt
    assert prompt == (
        "Novel: Der Nebel\n"
        "Chapter: Ankunft\n"
        "\n"
        "Text so far:\n"
        "Der Nebel kam von See.\n"
        "\n"
        "Referenced entities:\n"
        "### Mira (character)\n"
        "Die Wanderin.\n"
        "\n"
        "Previous chapters:\n"
        "### Ursprung\n"
        "Mira kam.\n"
        "\n"
        "Style notes:\n"
        "Genre: Mystery\n"
        "Blurb: Ein Nebeljahr.\n"
        "\n"
        "Continue the chapter in the same voice. Keep the language of the existing "
        "text. Return only the new text, without a heading or commentary."
    )


def test_only_the_included_prefix_of_the_passages_renders() -> None:
    """Whole-prefix packing: the second passage stays out whole."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=500, recent_chapters=400, style_hints=0
    )
    first = "a" * 2000
    second = "b" * 1000
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        passages=[first, second],
    )
    assert PASSAGES_HEADING in prompt
    assert first in prompt
    assert second not in prompt


def test_a_passage_is_financed_from_recent_chapters_before_entities() -> None:
    """The donor: a passage fitting the recent-chapters slice shrinks the
    predecessors and leaves the entities byte-identical."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=500, recent_chapters=400, style_hints=0
    )
    entity = Entity(name="Mira", type="character", content="Die Wanderin.", aliases=[])
    predecessors = [_pred("Ursprung", "P" * 1000)]
    without = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[entity],
        predecessors=predecessors,
    )
    with_passage = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[entity],
        predecessors=predecessors,
        passages=["Research note."],
    )

    def _section(text: str, start: str, end: str) -> str:
        return text[text.index(start) : text.index(end)]

    entities_without = _section(without, "Referenced entities:", "Previous chapters:")
    entities_with = _section(with_passage, "Referenced entities:", "Previous chapters:")
    assert entities_with == entities_without
    predecessors_without = _section(without, "Previous chapters:", "Continue the chapter")
    predecessors_with = _section(with_passage, "Previous chapters:", PASSAGES_HEADING)
    assert len(predecessors_with) < len(predecessors_without)
    assert "P" * 100 in predecessors_with


def test_a_passage_larger_than_recent_chapters_is_financed_from_entities_next() -> None:
    """The excess donor: past the recent-chapters slice, the entities slice
    pays — the long entity body degrades to its name line."""
    budgets = ContextBudgets(
        immediate_text=2000, referenced_entities=600, recent_chapters=200, style_hints=0
    )
    entity = Entity(name="Mira", type="character", content="E" * 400, aliases=[])
    without = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[entity],
    )
    with_passage = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body="Der Nebel kam von See.",
        entities=[entity],
        passages=["R" * 300],
    )
    assert "E" * 400 in without
    assert "R" * 300 in with_passage
    assert "E" * 400 not in with_passage
    assert "Mira (character)" in with_passage


def test_a_passage_past_both_donor_slices_is_financed_from_the_tail() -> None:
    """Donor exhaustion, numerically: allocate(2048, 1024) allows 3584 chars
    in all, recent+entities hold 1254 of them, and a 2000-char passage fits
    the fixed 2400 ceiling while exceeding both donors. The excess over the
    two donor slices is charged to immediate text, so the tail shrinks by
    exactly that excess and the rendered prompt stays within the allowance
    the profile allocated — the passage still rides whole (prefix intact)."""
    budgets = allocate(context_window=2048, max_output_tokens=1024)
    total = (
        budgets.immediate_text
        + budgets.referenced_entities
        + budgets.recent_chapters
        + budgets.style_hints
    )
    assert total == 3584
    passage = "R" * 2000
    section_len = len(PASSAGES_HEADING) + 2 + len(PASSAGES_INTRO) + 2 + len(passage) + 2
    excess = section_len - budgets.recent_chapters - budgets.referenced_entities
    assert excess > 0
    body = "T" * 5000
    without = continuation_prompt(
        budgets=budgets, novel_title="Der Nebel", chapter_title="Ankunft", body=body
    )
    with_passage = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body=body,
        passages=[passage],
    )
    assert passage in with_passage
    assert len(with_passage) <= total

    # The tail pays the excess, character for character: the tail segment
    # (between "Text so far:" and the blank line after it) is all T's.
    def _tail(text: str) -> str:
        return text.split("Text so far:\n", 1)[1].split("\n\n", 1)[0]

    assert set(_tail(without)) == {"T"} == set(_tail(with_passage))
    assert len(_tail(without)) - len(_tail(with_passage)) == excess


def test_a_passage_past_both_nonempty_donors_displaces_them_and_rides_whole() -> None:
    """#1325: donor exhaustion with both donors actually carrying content.

    The charge exceeds the recent-chapters and referenced-entities slices
    together, so neither donor gate can seat its section: the entity body,
    its name line, the predecessor title separator and its body marker are
    all absent, while the passage itself rides whole and the rendered prompt
    stays within the whole allowance the profile allocated.
    """
    budgets = allocate(context_window=2048, max_output_tokens=1024)
    total = (
        budgets.immediate_text
        + budgets.referenced_entities
        + budgets.recent_chapters
        + budgets.style_hints
    )
    entity = Entity(
        name="Mira",
        type="character",
        content="ENTITY-CONTENT-MARKER " + "E" * 400,
        aliases=[],
    )
    predecessor = _pred(
        "PREDECESSOR-TITLE-MARKER",
        "P" * 800 + " PREDECESSOR-BODY-MARKER",
    )
    passage = "R" * 2000
    section_len = len(PASSAGES_HEADING) + 2 + len(PASSAGES_INTRO) + 2 + len(passage) + 2
    assert section_len > budgets.recent_chapters + budgets.referenced_entities

    body = "T" * 5000
    without = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body=body,
        entities=[entity],
        predecessors=[predecessor],
    )
    with_passage = continuation_prompt(
        budgets=budgets,
        novel_title="Der Nebel",
        chapter_title="Ankunft",
        body=body,
        entities=[entity],
        predecessors=[predecessor],
        passages=[passage],
    )

    # The control proves the donors were carrying the markers before the
    # passage pushed them wholly out.
    assert "ENTITY-CONTENT-MARKER" in without
    assert "PREDECESSOR-TITLE-MARKER" in without
    assert "PREDECESSOR-BODY-MARKER" in without
    assert passage in with_passage
    assert "ENTITY-CONTENT-MARKER" not in with_passage
    assert "Mira (character)" not in with_passage
    assert "PREDECESSOR-TITLE-MARKER" not in with_passage
    assert "PREDECESSOR-BODY-MARKER" not in with_passage
    assert len(with_passage) <= total


def test_a_passage_block_larger_than_the_whole_allowance_is_refused() -> None:
    """The passage section alone exceeds every slice together: refuse by
    name (``budget``) before any provider call instead of rendering over
    the allocated input allowance."""
    budgets = ContextBudgets(
        immediate_text=300, referenced_entities=100, recent_chapters=50, style_hints=0
    )
    with pytest.raises(PromptRenderError) as raised:
        continuation_prompt(
            budgets=budgets,
            novel_title="Der Nebel",
            chapter_title="Ankunft",
            body="Der Nebel kam von See.",
            passages=["R" * 2000],
        )
    assert raised.value.reason == "budget"


async def _fixture_novel(session: AsyncSession) -> Novel:
    """A novel with style facts, two predecessor chapters (one scene each) and three entities."""
    service = WritingService(session, LOCAL_USER_ID)
    novel = await service.create_novel("Der Nebel", genre="Mystery", blurb="Ein Nebeljahr.")
    first = await service.create_chapter(novel.id, "Ankunft")
    await service.create_scene(first.id, _scene_payload("Der Ursprung: Mira kam von See."))
    second = await service.create_chapter(novel.id, "Naehe")
    await service.create_scene(second.id, _scene_payload("Die Naehe wuchs. Brander schwieg."))
    session.add_all(
        [
            Entity(
                user_id=LOCAL_USER_ID,
                novel_id=novel.id,
                name="Mira",
                type="character",
                content="Die Wanderin von der See.",
                aliases=["die Wanderin"],
            ),
            Entity(
                user_id=LOCAL_USER_ID,
                novel_id=novel.id,
                name="Brander",
                type="character",
                content="Der Schweiger.",
                aliases=[],
            ),
            Entity(
                user_id=LOCAL_USER_ID,
                novel_id=novel.id,
                name="Nebelgeist",
                type="generic",
                content="Wird im Text nie genannt.",
                aliases=[],
            ),
        ]
    )
    await session.commit()
    return novel


def _scene_payload(body: str) -> SceneCreate:
    """A SceneCreate carrying just the prose — the fixture's scene seed."""
    return SceneCreate(body=body)


async def test_an_entity_found_by_alias_in_different_case_is_ordered_by_first_occurrence() -> None:
    """The scan folds both sides: an uppercase alias match orders before a later name."""
    async with Session() as session:
        novel = await _fixture_novel(session)
        service = WritingService(session, LOCAL_USER_ID)
        current = await service.create_chapter(novel.id, "Schweigen")
        scene = await service.create_scene(
            current.id, _scene_payload("DIE WANDERIN ging voran. Spater schwieg Brander.")
        )
        await session.commit()

        prompt = await service.continuation_prompt(
            scene.id, context_window=8192, max_output_tokens=1024, model="fake"
        )
    assert prompt.index("### Mira (character)") < prompt.index("### Brander (character)")
    assert "Die Wanderin von der See." in prompt
    assert "Der Schweiger." in prompt
    assert "Nebelgeist" not in prompt  # never named in the tail: excluded


async def test_a_name_split_by_marks_is_still_scanned() -> None:
    """The scan reads the projected tail: a name the stored text splits with
    emphasis marks (`**Captain** Mira`) still ranks the whole entity."""
    async with Session() as session:
        novel = await _fixture_novel(session)
        service = WritingService(session, LOCAL_USER_ID)
        session.add(
            Entity(
                user_id=LOCAL_USER_ID,
                novel_id=novel.id,
                name="Captain Mira",
                type="character",
                content="Die Kapitaenin.",
                aliases=[],
            )
        )
        current = await service.create_chapter(novel.id, "Befehl")
        scene = await service.create_scene(
            current.id, _scene_payload("Das Schiff lag still. **Captain** Mira spricht.")
        )
        await session.commit()

        prompt = await service.continuation_prompt(
            scene.id, context_window=8192, max_output_tokens=1024, model="fake"
        )
    assert "### Captain Mira (character)" in prompt


async def test_a_tail_cut_inside_a_pair_never_leaks_marks() -> None:
    """A budget cut landing inside a marker pair is tolerant twice over.

    The reader pin: a tail that begins inside a pair has no opener on its own
    stack, so the projection answers the fragment with the literal stars —
    never an emphasis mark. The service-level case cuts a body so the
    `**Captain**` pair straddles `len(body) - scan_window` (the ranking
    fixture's pinned budgets, so the window is deterministic): the scan
    neither raises nor ranks the split name from a tail that no longer
    carries it whole, and the tail's own name still ranks.
    """
    # The reader pin: dangling runs project as characters, byte for byte.
    assert project_text("ptain** Mira spricht.", SCENE_PROFILE_ID) == "ptain** Mira spricht."
    assert project_text("ain** Captain", SCENE_PROFILE_ID) == "ain** Captain"

    budgets = allocate(context_window=8192, max_output_tokens=1024, model="fake")
    scan_window = budgets.immediate_text - scaffold_length("Der Nebel", "Schweigen")
    suffix = "z" * (scan_window - len("ptain** Mira spricht."))
    body = f"Vorher stand Ruhe. **Captain** Mira spricht.{suffix}"
    assert body[-scan_window:].startswith("ptain** Mira spricht.")

    async with Session() as session:
        novel = await _fixture_novel(session)
        service = WritingService(session, LOCAL_USER_ID)
        session.add(
            Entity(
                user_id=LOCAL_USER_ID,
                novel_id=novel.id,
                name="Captain Mira",
                type="character",
                content="Die Kapitaenin.",
                aliases=[],
            )
        )
        current = await service.create_chapter(novel.id, "Schweigen")
        scene = await service.create_scene(current.id, _scene_payload(body))
        await session.commit()

        prompt = await service.continuation_prompt(
            scene.id, context_window=8192, max_output_tokens=1024, model="fake"
        )
    assert "### Captain Mira" not in prompt  # the split name is not whole in the tail: no phantom
    assert "### Mira (character)" in prompt  # the tail's own name still ranks


async def test_predecessors_arrive_nearest_first() -> None:
    """The gathering hands the builder position 1 before position 0."""
    async with Session() as session:
        novel = await _fixture_novel(session)
        service = WritingService(session, LOCAL_USER_ID)
        current = await service.create_chapter(novel.id, "Drittes")
        scene = await service.create_scene(current.id, _scene_payload("Das Kapitel endet hier."))
        await session.commit()

        prompt = await service.continuation_prompt(scene.id)
    assert prompt.index("### Naehe") < prompt.index("### Ankunft")
    assert "Die Naehe wuchs. Brander schwieg." in prompt
    assert "Der Ursprung: Mira kam von See." in prompt
    assert "Das Kapitel endet hier." in prompt  # the active scene is the tail itself
    assert "### Drittes" not in prompt


async def test_the_tail_is_the_active_scene_not_the_whole_chapter() -> None:
    """The immediate slice carries the active scene's prose alone; the chapter's
    earlier scenes ride the predecessor section, nearest first, no separator."""
    async with Session() as session:
        service = WritingService(session, LOCAL_USER_ID)
        novel = await service.create_novel("Der Nebel")
        chapter = await service.create_chapter(novel.id, "Ankunft")
        await service.create_scene(chapter.id, _scene_payload("Erste Szene des Kapitels."))
        await service.create_scene(chapter.id, _scene_payload("Zweite Szene des Kapitels."))
        active = await service.create_scene(chapter.id, _scene_payload("Dritte Szene aktiv."))
        await session.commit()

        prompt = await service.continuation_prompt(active.id)
    # The tail is the active scene's own prose.
    assert "Text so far:\nDritte Szene aktiv." in prompt
    # The earlier scenes are predecessors, nearest first, under no chapter separator.
    section = prompt[prompt.index("Previous chapters:") : prompt.index("Continue the chapter")]
    assert "###" not in section
    assert section.index("Zweite Szene des Kapitels.") < section.index("Erste Szene des Kapitels.")
    # The active scene's prose is not duplicated into the predecessors.
    assert "Dritte Szene aktiv." not in section


async def _ingest_one_chunk(text: str, title: str = "Recherche") -> UUID:
    """One library chunk through the knowledge capability's HTTP door
    (multipart upload plus its public chunk list) — the attach source.
    Writing tests never import knowledge's service; the door is the
    contract."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        uploaded = await client.post(
            "/api/knowledge/documents",
            files={"file": (f"{title}.txt", text.encode("utf-8"), "text/plain")},
            data={"title": title},
        )
        assert uploaded.status_code == 201, uploaded.text
        chunks = await client.get(f"/api/knowledge/documents/{uploaded.json()['id']}/chunks")
        assert chunks.status_code == 200, chunks.text
    assert chunks.json()
    return UUID(chunks.json()[0]["id"])


async def test_the_service_continuation_carries_the_attached_passages() -> None:
    """The service loads the scene's attached texts and the bundled template
    places them under the research frame."""
    passage = "The lighthouse keeper logged the fog horns in 1897."
    chunk_id = await _ingest_one_chunk(passage)
    async with Session() as session:
        service = WritingService(session, LOCAL_USER_ID)
        novel = await service.create_novel("Der Nebel")
        chapter = await service.create_chapter(novel.id, "Ankunft")
        scene = await service.create_scene(chapter.id, _scene_payload("Der Nebel kam von See."))
        await service.attach_scene_passage(scene.id, chunk_id)
        prompt = await service.continuation_prompt(scene.id)
    assert PASSAGES_HEADING + "\n\n" + PASSAGES_INTRO + "\n\n" + passage in prompt
    assert prompt.index("Text so far:") < prompt.index(PASSAGES_HEADING)
    assert prompt.index(PASSAGES_HEADING) < prompt.index("Continue the chapter")


async def test_an_override_omitting_passages_section_is_refused_only_when_passages_exist() -> None:
    """An override that does not place the section must not drop attached
    passages silently: with passages it refuses by name, without it renders."""
    from app.kernel.prompts.models import PromptTemplateRepository

    override = (
        "Novel: {{ novel_title }}\nChapter: {{ chapter_title }}\n\n"
        "Text so far:\n{{ tail }}\n\n"
        "{{ entities_section }}{{ predecessors_section }}{{ style_section }}"
        "Continue the chapter in the same voice."
    )
    chunk_id = await _ingest_one_chunk("The lighthouse keeper logged the fog horns in 1897.")
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            "writing.continuation", override, None
        )
        await session.commit()
        service = WritingService(session, LOCAL_USER_ID)
        novel = await service.create_novel("Der Nebel")
        chapter = await service.create_chapter(novel.id, "Ankunft")
        scene = await service.create_scene(chapter.id, _scene_payload("Der Nebel kam von See."))
        prompt = await service.continuation_prompt(scene.id)
        assert "Der Nebel kam von See." in prompt
        assert PASSAGES_HEADING not in prompt

        await service.attach_scene_passage(scene.id, chunk_id)
        with pytest.raises(PromptRenderError) as raised:
            await service.continuation_prompt(scene.id)
    assert raised.value.detail == "attached passages are not placed by the active prompt template"


async def test_an_override_trimming_the_passages_section_still_places_them() -> None:
    """A whitespace-trimmed placement is a placement: the passages render in
    full and the verbatim refusal does not fire."""
    from app.kernel.prompts.models import PromptTemplateRepository

    passage = "The lighthouse keeper logged the fog horns in 1897."
    override = (
        "Novel: {{ novel_title }}\nChapter: {{ chapter_title }}\n\n"
        "Text so far:\n{{ tail }}\n\n"
        "{{ entities_section }}{{ predecessors_section }}"
        "{{ passages_section|trim }}"
        "{{ style_section }}"
        "Continue the chapter in the same voice."
    )
    chunk_id = await _ingest_one_chunk(passage)
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            "writing.continuation", override, None
        )
        await session.commit()
        service = WritingService(session, LOCAL_USER_ID)
        novel = await service.create_novel("Der Nebel")
        chapter = await service.create_chapter(novel.id, "Ankunft")
        scene = await service.create_scene(chapter.id, _scene_payload("Der Nebel kam von See."))
        await service.attach_scene_passage(scene.id, chunk_id)
        prompt = await service.continuation_prompt(scene.id)
    assert PASSAGES_HEADING in prompt
    assert PASSAGES_INTRO in prompt
    assert passage in prompt


async def test_an_override_uppercasing_the_passages_section_is_still_refused() -> None:
    """A transform that does not preserve the stripped passage text still
    refuses: the approved boundary is whitespace trimming alone."""
    from app.kernel.prompts.models import PromptTemplateRepository

    passage = "The lighthouse keeper logged the fog horns in 1897."
    override = (
        "Novel: {{ novel_title }}\nChapter: {{ chapter_title }}\n\n"
        "Text so far:\n{{ tail }}\n\n"
        "{{ entities_section }}{{ predecessors_section }}"
        "{{ passages_section|upper }}"
        "{{ style_section }}"
        "Continue the chapter in the same voice."
    )
    chunk_id = await _ingest_one_chunk(passage)
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            "writing.continuation", override, None
        )
        await session.commit()
        service = WritingService(session, LOCAL_USER_ID)
        novel = await service.create_novel("Der Nebel")
        chapter = await service.create_chapter(novel.id, "Ankunft")
        scene = await service.create_scene(chapter.id, _scene_payload("Der Nebel kam von See."))
        await service.attach_scene_passage(scene.id, chunk_id)
        with pytest.raises(PromptRenderError) as raised:
            await service.continuation_prompt(scene.id)
    assert raised.value.detail == "attached passages are not placed by the active prompt template"


async def test_earlier_chapters_scenes_arrive_nearest_first_with_separators() -> None:
    """Earlier chapters' scenes ride nearest first — chapter reverse, scenes
    reverse within each — with the chapter title as the boundary separator."""
    async with Session() as session:
        service = WritingService(session, LOCAL_USER_ID)
        novel = await service.create_novel("Der Nebel")
        first = await service.create_chapter(novel.id, "Ankunft")
        await service.create_scene(first.id, _scene_payload("A1 Prosa."))
        await service.create_scene(first.id, _scene_payload("A2 Prosa."))
        second = await service.create_chapter(novel.id, "Naehe")
        await service.create_scene(second.id, _scene_payload("N1 Prosa."))
        await service.create_scene(second.id, _scene_payload("N2 Prosa."))
        current = await service.create_chapter(novel.id, "Drittes")
        active = await service.create_scene(current.id, _scene_payload("Aktive Szene."))
        await session.commit()

        prompt = await service.continuation_prompt(active.id)
    section = prompt[prompt.index("Previous chapters:") : prompt.index("Continue the chapter")]
    assert section.count("### Naehe") == 1
    assert section.count("### Ankunft") == 1
    # Naehe (nearer chapter) before Ankunft; within each, the later scene first.
    assert section.index("### Naehe") < section.index("N2 Prosa.") < section.index("N1 Prosa.")
    assert section.index("N1 Prosa.") < section.index("### Ankunft")
    assert section.index("### Ankunft") < section.index("A2 Prosa.") < section.index("A1 Prosa.")


async def test_a_small_window_omits_sections_whose_heading_does_not_fit() -> None:
    """Rooms of 10-35 put the small slices below their own headings (the real
    allocator's floors): the sections are omitted whole — no truncated heading
    rides into the prompt, and no section exceeds its slice."""
    async with Session() as session:
        novel = await _fixture_novel(session)
        service = WritingService(session, LOCAL_USER_ID)
        current = await service.create_chapter(novel.id, "Klein")
        scene = await service.create_scene(current.id, _scene_payload("Rest."))
        await session.commit()

        # allocate(1000, 997): room 10 — the fixed scaffold alone exceeds the
        # immediate slice, so the builder refuses instead of overflowing.
        with pytest.raises(BudgetImpossibleError):
            await service.continuation_prompt(
                scene.id, context_window=1000, max_output_tokens=997, model="fake"
            )
        # allocate(1000, 990): room 35 — same refusal: the scaffold does not fit.
        with pytest.raises(BudgetImpossibleError):
            await service.continuation_prompt(
                scene.id, context_window=1000, max_output_tokens=990, model="fake"
            )


async def test_an_impossible_pair_is_refused_before_any_gathering() -> None:
    """allocate runs first: the refusal names the pair and beats NotFoundError."""
    async with Session() as session:
        novel = await _fixture_novel(session)
        service = WritingService(session, LOCAL_USER_ID)
        current = await service.create_chapter(novel.id, "Weiter")
        scene = await service.create_scene(current.id, _scene_payload("Weiter geht es."))
        await session.commit()

        with pytest.raises(BudgetImpossibleError) as raised:
            await service.continuation_prompt(
                scene.id, context_window=4096, max_output_tokens=5000, model="vendor/small"
            )
        message = str(raised.value)
        assert "4096" in message
        assert "5000" in message
        assert "vendor/small" in message
        # A missing scene stays inside the refusal: gathering never ran.
        with pytest.raises(BudgetImpossibleError):
            await service.continuation_prompt(
                uuid4(), context_window=4096, max_output_tokens=5000, model="vendor/small"
            )


async def test_a_tiny_window_omits_the_three_small_sections() -> None:
    """room 3 = floor((1000 - 999) * 3.5): the 25/10/5 % floors stay zero, omitted."""
    async with Session() as session:
        novel = await _fixture_novel(session)
        service = WritingService(session, LOCAL_USER_ID)
        current = await service.create_chapter(novel.id, "Ende")
        scene = await service.create_scene(current.id, _scene_payload("Sie schwiegen."))
        await session.commit()

        with pytest.raises(BudgetImpossibleError):
            await service.continuation_prompt(
                scene.id, context_window=1000, max_output_tokens=999, model="fake"
            )


async def test_the_entity_scan_window_shrinks_by_the_instruction() -> None:
    """The scan ranks only characters that survive into the rendered tail: a
    name the instruction's room pushes out of the tail is never scanned, so
    no entity budget is spent on prose the builder never renders. The same
    window without the prompt still names the entity."""
    async with Session() as session:
        service = WritingService(session, LOCAL_USER_ID)
        novel = await service.create_novel("Der Nebel")
        chapter = await service.create_chapter(novel.id, "Ankunft")
        # allocate(1143, 1000): room 500, immediate 300 — the bare tail room
        # is 112, the whole body; the 12-character prompt's block (36) cuts it
        # to 76, and the name at the body's front falls away.
        scene = await service.create_scene(chapter.id, _scene_payload("Mira " + "Z" * 107))
        session.add(
            Entity(
                user_id=LOCAL_USER_ID,
                novel_id=novel.id,
                name="Mira",
                type="character",
                content="Die Wanderin.",
                aliases=[],
            )
        )
        await session.commit()

        bare = await service.continuation_prompt(
            scene.id, context_window=1143, max_output_tokens=1000, model="fake"
        )
        instructed = await service.continuation_prompt(
            scene.id,
            context_window=1143,
            max_output_tokens=1000,
            model="fake",
            prompt="X" * 12,
        )
    assert "### Mira (character)" in bare
    assert "Mira" not in instructed  # pushed out of the tail: never scanned
    assert "Writer's instruction:" in instructed


async def test_the_effective_canon_lists_only_its_novels_entities() -> None:
    """The scan's source is scoped: another novel's entities never enter the list."""
    async with Session() as session:
        service = WritingService(session, LOCAL_USER_ID)
        novel = await service.create_novel("Erster")
        other = await service.create_novel("Zweiter")
        session.add(Entity(user_id=LOCAL_USER_ID, novel_id=novel.id, name="Mira", type="character"))
        session.add(Entity(user_id=LOCAL_USER_ID, novel_id=other.id, name="Fremd", type="generic"))
        await session.commit()

        mine = await EffectiveCanonRepository(session, LOCAL_USER_ID).list_for_novel(novel.id)
        assert [item.entity.name for item in mine] == ["Mira"]


# --- The optional prompt parameter (W4 D5) ---------------------------------
#
# The body is the chat question's precedent: 1-2000 characters, the schema's
# one refusal a 422 before any stream starts. A prompt the window cannot hold
# is the coded budget frame the builder already owns — never a partial answer.

# Today's prompt for the scene _create_scene lands: novel "Der Nebel", chapter
# "Ankunft", no genre/blurb, no entities, no predecessors — the bare scaffold
# around the whole short tail, hand-derived (frame 188 + tail 22).
_TODAYS_PROMPT = (
    "Novel: Der Nebel\n"
    "Chapter: Ankunft\n"
    "\n"
    "Text so far:\n"
    "Der Nebel kam von See.\n"
    "\n"
    "Continue the chapter in the same voice. Keep the language of the existing "
    "text. Return only the new text, without a heading or commentary."
)


async def test_the_prompt_flows_into_the_provider_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """The carried instruction reaches the wire: today's prompt plus the
    instruction block, byte for byte, and the stream closes with done."""
    probe = _RequestProbe()

    async def _probe_resolved(
        session: AsyncSession, user_id: UUID, task_key: str
    ) -> ResolvedProvider:
        return _resolved(probe)

    monkeypatch.setattr(continuation_routes, "resolve_provider", _probe_resolved)
    async with _client() as client:
        scene_id = await _create_scene(client, body="Der Nebel kam von See.")
        response = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": "Lass Mira zögern."}
        )

    assert response.status_code == 200
    assert "done" in event_names(response.text)
    assert probe.request is not None
    assert probe.request.messages[0].content == (
        _TODAYS_PROMPT + "\n\nWriter's instruction:\nLass Mira zögern."
    )


async def test_the_prompt_is_not_trimmed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The chat question's precedent is the raw string: no trim at the schema
    or the render — a padded instruction reaches the wire as written."""
    probe = _RequestProbe()

    async def _probe_resolved(
        session: AsyncSession, user_id: UUID, task_key: str
    ) -> ResolvedProvider:
        return _resolved(probe)

    monkeypatch.setattr(continuation_routes, "resolve_provider", _probe_resolved)
    async with _client() as client:
        scene_id = await _create_scene(client, body="Der Nebel kam von See.")
        response = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": "  Mira zögert.  "}
        )

    assert response.status_code == 200
    assert probe.request is not None
    assert probe.request.messages[0].content.endswith("\n\nWriter's instruction:\n  Mira zögert.  ")


@pytest.mark.parametrize("body", [None, {}, {"prompt": None}])
async def test_absent_null_and_empty_bodies_are_todays_prompt(
    monkeypatch: pytest.MonkeyPatch, body: dict[str, object] | None
) -> None:
    """No body, an empty object and a carried null are one behavior: the
    prompt that reaches the provider is today's, byte for byte — no heading,
    no separator, nothing of the instruction."""
    probe = _RequestProbe()

    async def _probe_resolved(
        session: AsyncSession, user_id: UUID, task_key: str
    ) -> ResolvedProvider:
        return _resolved(probe)

    monkeypatch.setattr(continuation_routes, "resolve_provider", _probe_resolved)
    async with _client() as client:
        scene_id = await _create_scene(client, body="Der Nebel kam von See.")
        if body is None:
            response = await client.post(f"/api/writing/scenes/{scene_id}/continue")
        else:
            response = await client.post(f"/api/writing/scenes/{scene_id}/continue", json=body)

    assert response.status_code == 200
    assert "done" in event_names(response.text)
    assert probe.request is not None
    assert probe.request.messages[0].content == _TODAYS_PROMPT


@pytest.mark.parametrize("prompt", ["", "X" * 2001])
async def test_an_empty_or_overlong_prompt_is_a_422_before_any_stream(prompt: str) -> None:
    """The chat question's bound, mirrored: the schema refuses the field with
    the 422 field shape — a JSON answer naming the field, never a stream, and
    no audit row claims a call that never ran."""
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": prompt}
        )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/json")
    detail = response.json()["detail"]
    assert detail[0]["loc"] == ["body", "prompt"]
    assert "data:" not in response.text  # no partial answer streamed
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0


@pytest.mark.parametrize("length", [1, 2000])
async def test_prompts_at_the_bounds_stream(length: int) -> None:
    """Exactly at the bound is accepted — the chat precedent's 1 and 2000."""
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": "X" * length}
        )

    assert response.status_code == 200
    assert "".join(_deltas(response.text)) == "".join(FakeProvider.CHUNKS)
    assert "done" in event_names(response.text)


@pytest.mark.parametrize(("count", "status"), [(2000, 200), (2001, 422)])
async def test_the_bound_counts_code_points_not_utf16_units(count: int, status: int) -> None:
    """The schema's len() counts Python code points: an astral character is
    one there, two in JS .length — the client mirror (promptWithinBound)
    counts the same way. 2000 emoji are 4000 UTF-16 units and still within
    the bound; 2001 refuse before any stream."""
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": "🌊" * count}
        )

    assert response.status_code == status
    if status == 200:
        assert "done" in event_names(response.text)


async def test_a_prompt_the_window_cannot_hold_is_the_budget_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The instruction is charged to the immediate slice: a window that holds
    the bare continuation refuses the one carrying a prompt it cannot fit —
    the coded budget frame, no provider call, no audit row. The same window
    without the prompt streams: the refusal is the instruction's charge."""
    resolved = ResolvedProvider(
        provider=FakeProvider(),
        profile_id=None,
        kind="fake",
        model="fake",
        # allocate(1000, 900): room 350, immediate 211 — the scaffold (188)
        # fits with 23 to spare; the 100-character prompt's block (124) does not.
        context_window=1000,
        max_output_tokens=900,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
        resolved_output_tokens=900,
    )

    async def _small_window(
        session: AsyncSession, user_id: UUID, task_key: str
    ) -> ResolvedProvider:
        return resolved

    monkeypatch.setattr(continuation_routes, "resolve_provider", _small_window)
    async with _client() as client:
        scene_id = await _create_scene(client, body="Der Nebel kam von See.")
        bare = await client.post(f"/api/writing/scenes/{scene_id}/continue")
        refused = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": "X" * 100}
        )

    assert bare.status_code == 200
    assert "done" in event_names(bare.text)
    assert refused.status_code == 200
    assert refused.text == 'event: error\ndata: {"code": "budget-refused"}\n\n'
    async with Session() as session:
        # The bare call booked; the refused one never ran.
        rows = (await session.execute(text("SELECT calls, errors FROM llm_usage_daily"))).all()
    assert [(row.calls, row.errors) for row in rows] == [(1, 0)]


async def test_the_stream_and_audit_are_unchanged_with_a_prompt() -> None:
    """A carried prompt changes the prompt alone: the same data frames add up
    to the fake's prose, done closes, and the audit row is the same kind."""
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": "Mehr Nebel."}
        )
        assert response.status_code == 200

    assert "".join(_deltas(response.text)) == "".join(FakeProvider.CHUNKS)
    assert "done" in event_names(response.text)
    assert "error" not in event_names(response.text)
    async with Session() as session:
        row = (
            await session.execute(
                text(
                    "SELECT task_key, calls, errors, input_tokens, output_tokens, cost_usd"
                    " FROM llm_usage_daily"
                )
            )
        ).one()
    assert row.task_key == "writing.continuation"
    assert (row.calls, row.errors) == (1, 0)
    assert row.input_tokens > 0 and row.output_tokens > 0
    assert row.cost_usd == 0.0


async def test_a_dying_provider_with_a_prompt_keeps_the_coded_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The mid-stream failure path is the prompt's downstream: what arrived
    arrived, and the coded error frame closes byte for byte as without one."""

    async def _dying(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return _resolved(_DyingProvider(RuntimeError("the provider died")))

    monkeypatch.setattr(continuation_routes, "resolve_provider", _dying)
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": "Mehr Nebel."}
        )

    assert response.status_code == 200
    assert _deltas(response.text) == ["Halb"]
    names = event_names(response.text)
    assert names.count("error") == 1
    assert response.text.endswith('event: error\ndata: {"code": "unknown"}\n\n')
    assert "done" not in names


async def test_a_continuation_without_a_provider_ends_the_stream_with_the_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No tier serves: the stream ends with the coded frame, before any prompt
    assembly and with no audit row claiming a call that never ran."""

    async def _missing(session: AsyncSession, user_id: UUID, task_key: str) -> None:
        return None

    monkeypatch.setattr(continuation_routes, "resolve_provider", _missing)
    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": "weiter"}
        )

    assert response.status_code == 200
    assert event_names(response.text) == ["error"]
    assert response.text == 'event: error\ndata: {"code": "llm-not-configured"}\n\n'
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0


async def test_a_disabled_user_ends_the_stream_with_the_ai_disabled_code() -> None:
    """AI switched off outranks every tier: the one coded frame names it.

    The user's own choice is not the missing-model state — the frame carries
    ``ai-disabled``, no prompt assembly runs and no audit row claims a call
    that never happened."""
    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        user.ai_disabled = True
        await session.commit()

    async with _client() as client:
        scene_id = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": "weiter"}
        )

    assert response.status_code == 200
    assert event_names(response.text) == ["error"]
    assert response.text == 'event: error\ndata: {"code": "ai-disabled"}\n\n'
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0


async def test_a_foreign_scene_with_a_prompt_is_still_a_404() -> None:
    """The ownership door does not move for the parameter: another user's
    scene is the honest 404, prompt or no prompt, and no call runs."""
    scene_id = await _seed_foreign_scene()
    async with _client() as client:
        response = await client.post(
            f"/api/writing/scenes/{scene_id}/continue", json={"prompt": "Weiter."}
        )
    assert response.status_code == 404
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM llm_usage_daily")) == 0
