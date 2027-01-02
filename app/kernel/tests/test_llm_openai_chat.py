"""The openai-chat adapter over the official SDK: a real socket, real SSE, no vendor.

The vendor's side is the local stand-in from :mod:`app.kernel.testing.vendor`;
everything else is real — the SDK client, the HTTP request, the SSE framing,
the JSON deltas, the refusal path. The same shape serves OpenAI, OpenRouter,
DeepSeek, Groq and local servers (Ollama, llama.cpp, vLLM).
"""

import gc
from collections.abc import Generator  # noqa: TC003
from contextlib import contextmanager
from uuid import uuid4

import httpx2
import openai
import pytest

from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.errors import ErrorCode
from app.kernel.llm import openai_chat, streaming
from app.kernel.llm.contract import (
    DONE,
    CompletionReason,
    CompletionRequest,
    Delta,
    IncompleteStreamError,
    Message,
    ModelNotFoundError,
    ProviderAuthError,
    ProviderTimeoutError,
    StreamTimeBudgetError,
    Usage,
    error_code,
)
from app.kernel.llm.openai_chat import DEFAULT_BASE_URL, OpenAIChatProvider
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.llm.resolution import AiDisabled, resolve_provider
from app.kernel.testing.vendor import CHAT_DELTAS, CHAT_USAGE, chat_vendor

EXPECTED_EVENTS = [
    Delta(text=CHAT_DELTAS[0]),
    Delta(text=CHAT_DELTAS[1]),
    Usage(input_tokens=CHAT_USAGE[0], output_tokens=CHAT_USAGE[1]),
    DONE,
]


@contextmanager
def _instant_fail_after(seconds: float) -> Generator[None]:
    """Controlled timing seam for the budget guard's fail_after."""
    assert seconds > 0
    yield


class _RisingClock:
    """Returns 0 for the first guard, then the deadline onwards."""

    def __init__(self, deadline: float) -> None:
        self.deadline = deadline
        self.calls = 0

    def __call__(self) -> float:
        self.calls += 1
        return 0.0 if self.calls == 1 else self.deadline


class _TickingClock:
    """Advances a fixed virtual step on every budget guard."""

    def __init__(self, step: float) -> None:
        self.step = step
        self.calls = 0

    def __call__(self) -> float:
        self.calls += 1
        return self.calls * self.step


def _provider(
    base_url: str,
    model: str = "vendor-mini",
    api_key: str = "test-key",
    temperature_default: float | None = None,
    request_timeout: float | None = None,
) -> OpenAIChatProvider:
    """Build a provider for the test endpoint with optional overrides."""
    return OpenAIChatProvider(
        base_url=base_url,
        model=model,
        api_key=api_key,
        temperature_default=temperature_default,
        request_timeout=request_timeout,
    )


async def test_the_adapter_streams_the_events_in_order() -> None:
    """Verify socket SSE frames become ordered text, usage, and terminal events."""
    with chat_vendor() as vendor:
        events = [
            event async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
        ]
    assert events == EXPECTED_EVENTS


async def test_absurd_reported_counts_stay_unknown_and_are_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Verify an absurd SDK usage count degrades to unknown with a warning."""
    monkeypatch.setattr("app.kernel.testing.vendor.CHAT_USAGE", (10**400, 7))
    with caplog.at_level("WARNING", logger="narrare"), chat_vendor() as vendor:
        events = [
            event async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
        ]
    assert Usage(input_tokens=None, output_tokens=7) in events
    assert "absurd reported input_tokens" in caplog.text


async def test_a_stored_request_timeout_reaches_the_socket() -> None:
    """The profile's ``request_timeout`` bounds the wait: a slow vendor loses.

    The vendor answers a whole second late; a 0.2 s timeout must give up well
    before that. The vendor's completion counter is the deterministic half:
    the answer never reached the client (0 served), so the exception is the
    configured read timeout firing — not a slow runner's wall clock and not
    the delayed answer arriving. Without the wiring the call would succeed a
    second later and the counter would read 1.
    """
    with chat_vendor() as vendor:
        vendor.delay_completions(1.0)
        provider = OpenAIChatProvider(
            base_url=vendor.base_url,
            model="vendor-mini",
            api_key="test-key",
            request_timeout=0.2,
        )
        with pytest.raises(RuntimeError, match="timed out"):
            [event async for event in provider.stream(CompletionRequest.user("Hi"))]
        assert vendor.completions == 0  # the answer never arrived


async def test_the_stored_request_timeout_reaches_the_socket_through_resolution(
    empty_tables: None, schema: None
) -> None:
    """A stored profile's timeout survives ``from_profile`` and bounds the call.

    The row is read back by the resolution cascade — not handed to the adapter
    directly — so dropping ``request_timeout`` from ``from_profile`` lets the
    delayed vendor answer and this test fail. The counter proves the answer
    never arrived; the resolved fact sheet names the configured 0.2 seconds.
    """
    owner = uuid4()
    await seed_user(owner)
    with chat_vendor() as vendor:
        vendor.delay_completions(1.0)
        async with Session() as session:
            providers = ProviderRepository(session, owner)
            provider = await providers.create(
                name="Stored", kind="openai-chat", base_url=vendor.base_url
            )
            await ProfileRepository(session, owner).create(
                name="Stored model",
                provider_id=provider.id,
                model="vendor-mini",
                request_timeout=0.2,
                is_default=True,
            )
            await session.commit()
        async with Session() as session:
            resolved = await resolve_provider(session, owner, "writing.continuation")
            assert resolved is not None
            assert not isinstance(resolved, AiDisabled)
            assert resolved.request_timeout == 0.2
            with pytest.raises(RuntimeError, match="timed out"):
                [event async for event in resolved.provider.stream(CompletionRequest.user("Hi"))]
            assert vendor.completions == 0  # the answer never arrived


async def test_a_stream_closing_without_the_wires_done_line_is_incomplete() -> None:
    """A local server closing without ``[DONE]`` keeps its deltas, but raises.

    The wire marker is the completion proof: EOF alone is not. Deltas and the
    reported usage stay readable; no DONE follows and the typed failure maps
    to the closed provider-error code (the same code the surfaces draw).
    """
    with chat_vendor() as vendor:
        vendor.omit_done_marker()
        events: list[object] = []
        with pytest.raises(IncompleteStreamError) as raised:
            async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi")):
                events.append(event)
        assert len(vendor.received) == 1
    assert events == EXPECTED_EVENTS[:-1]
    assert raised.value.reason is CompletionReason.EOF
    assert error_code(raised.value) is ErrorCode.PROVIDER_ERROR
    assert "the provider stream ended before its completion marker" in str(raised.value)


async def test_a_vendor_answers_with_the_prose_the_caller_chose() -> None:
    """The stand-in says what it was told to say, in pieces, in order.

    The leading space matters: a continuation that follows a full stop arrives
    with one, and the editor shows the stream exactly as it was sent.
    """
    prose = " The fog lifted off the lake and laid itself over the road."
    with chat_vendor() as vendor:
        vendor.set_answer(prose)
        events = [
            event async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
        ]
    deltas = [event.text for event in events if isinstance(event, Delta)]
    assert len(deltas) > 1
    assert "".join(deltas) == prose


async def test_a_vendor_keeps_the_answers_trailing_whitespace() -> None:
    """The stream's last bytes survive: a streamed newline is not trimmed."""
    prose = "The fog lifted off the lake.\n"
    with chat_vendor() as vendor:
        vendor.set_answer(prose)
        events = [
            event async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
        ]
    assert "".join(event.text for event in events if isinstance(event, Delta)) == prose


async def test_a_refusal_raises_exactly_once() -> None:
    """A 401 raises the contract's auth failure, and the vendor saw one request.

    ``max_retries=0`` in force: one refusal, one raise, no second request.
    """
    marker = "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18"
    with chat_vendor() as vendor:
        vendor.refuse_requests(401, {"error": {"message": marker, "type": "authentication_error"}})
        with pytest.raises(ProviderAuthError) as raised:
            [
                event
                async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
            ]
        assert len(vendor.received) == 1
    assert marker not in str(raised.value)
    assert raised.value.__cause__ is None


async def test_a_missing_model_is_named() -> None:
    """A 404 raises the contract's :class:`ModelNotFoundError`, naming the model.

    The refusal carries the wire's ``not_found_error`` shape; the SDK maps the
    status, and the adapter maps the exception — the same typed failure the
    anthropic adapter raises for its own wire's 404.
    """
    with chat_vendor() as vendor:
        vendor.refuse_requests(
            404,
            {"error": {"message": "No model found: vendor-mini", "type": "not_found_error"}},
        )
        with pytest.raises(ModelNotFoundError) as raised:
            [
                event
                async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
            ]
    assert raised.value.model == "vendor-mini"


async def test_the_request_carries_model_messages_stream_options_and_the_key() -> None:
    """Verify request serialization preserves messages and requests usage with auth."""
    request = CompletionRequest(
        messages=(
            Message(role="system", content="Du bist eine Erzählerin."),
            Message(role="user", content="Erzähl weiter."),
        )
    )
    with chat_vendor() as vendor:
        [_ async for _ in _provider(vendor.base_url, model="vendor-max").stream(request)]
        sent = vendor.last

    assert sent["path"] == "/v1/chat/completions"
    assert sent["body"]["model"] == "vendor-max"
    assert sent["body"]["stream"] is True
    # Messages travel as-is, roles and all.
    assert sent["body"]["messages"] == [
        {"role": "system", "content": "Du bist eine Erzählerin."},
        {"role": "user", "content": "Erzähl weiter."},
    ]
    assert sent["body"]["stream_options"] == {"include_usage": True}
    assert sent["headers"]["authorization"] == "Bearer test-key"


async def test_a_keyless_local_endpoint_sends_no_authorization_header() -> None:
    """A local server configured without a key gets no auth header, as before the SDK."""
    with chat_vendor() as vendor:
        [
            _
            async for _ in _provider(vendor.base_url, api_key="").stream(
                CompletionRequest.user("Hi")
            )
        ]
        sent = vendor.last
    assert "Authorization" not in sent["headers"]


async def test_unset_optionals_are_absent_from_the_body() -> None:
    """Verify unset completion options are omitted for compatibility with local servers."""
    with chat_vendor() as vendor:
        [
            _
            async for _ in _provider(vendor.base_url, temperature_default=None).stream(
                CompletionRequest.user("Erzähl weiter.")
            )
        ]
        body = vendor.last["body"]

    assert "temperature" not in body
    assert "max_tokens" not in body
    assert "response_format" not in body


async def test_a_paced_stream_inside_the_total_budget_completes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stream that keeps sending chunks but finishes before the budget completes.

    The budget covers the whole attempt, not a single gap: the virtual clock
    advances one frame step per guard, stays under the one-second total, and
    the real paced stream ends with its marker and DONE.
    """
    budget = 1.0
    clock = _TickingClock(step=0.01)
    with chat_vendor() as vendor:
        vendor.delay_completions(0.15)
        vendor.pace_chunks(0.05)
        monkeypatch.setattr(openai_chat, "monotonic", lambda: 0.0)
        monkeypatch.setattr(streaming, "monotonic", clock)
        monkeypatch.setattr(streaming, "fail_after", _instant_fail_after)
        events = [
            event
            async for event in _provider(vendor.base_url, request_timeout=budget).stream(
                CompletionRequest.user("Hi")
            )
        ]
    assert clock.calls > 1
    assert events == EXPECTED_EVENTS


def test_an_sdk_timeout_maps_to_the_general_timeout_failure() -> None:
    """An SDK per-operation timeout uses the general sentence before the budget."""
    request = httpx2.Request("POST", "http://vendor.example/v1/chat/completions")
    failure = openai_chat._sdk_failure(  # pyright: ignore[reportPrivateUsage]
        openai.APITimeoutError(request=request)
    )
    assert isinstance(failure, ProviderTimeoutError)
    assert str(failure) == "the provider call timed out"


async def test_a_stream_finishing_just_inside_the_budget_completes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Controlled clock: a positive remaining budget lets the marker stream finish."""
    budget = 10.0
    with chat_vendor() as vendor:
        monkeypatch.setattr(openai_chat, "monotonic", lambda: 0.0)
        monkeypatch.setattr(streaming, "monotonic", lambda: budget - 0.001)
        monkeypatch.setattr(streaming, "fail_after", _instant_fail_after)
        events = [
            event
            async for event in _provider(vendor.base_url, request_timeout=budget).stream(
                CompletionRequest.user("Hi")
            )
        ]
    assert events == EXPECTED_EVENTS


async def test_a_stream_at_the_budget_boundary_stops_with_the_typed_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Controlled clock: remaining zero stops the stream with StreamTimeBudgetError."""
    budget = 10.0
    clock = _RisingClock(budget)
    with chat_vendor() as vendor:
        monkeypatch.setattr(openai_chat, "monotonic", lambda: 0.0)
        monkeypatch.setattr(streaming, "monotonic", clock)
        monkeypatch.setattr(streaming, "fail_after", _instant_fail_after)
        events: list[object] = []
        with pytest.raises(StreamTimeBudgetError) as raised:
            async for event in _provider(vendor.base_url, request_timeout=budget).stream(
                CompletionRequest.user("Hi")
            ):
                events.append(event)
    assert clock.calls > 1
    assert raised.value.reason is CompletionReason.TIME_BUDGET
    assert DONE not in events


async def test_a_budget_exhausted_before_the_request_starts_creates_no_sdk_coroutine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An expired budget refuses before the SDK coroutine exists.

    The SDK wrapper builds its request coroutine eagerly, so a guard that
    raises before ``__aenter__`` leaves a never-awaited ``create``
    coroutine behind: unraisable at GC time, and with ``filterwarnings =
    error`` a red suite under whichever test GC happens to run in (PR
    #1690 failed that way on a loaded runner). No request is made either.
    """
    with chat_vendor() as vendor:
        monkeypatch.setattr(openai_chat, "monotonic", lambda: 0.0)
        monkeypatch.setattr(streaming, "monotonic", lambda: 10.0)
        provider = _provider(vendor.base_url, request_timeout=1.0)
        with pytest.raises(StreamTimeBudgetError):
            [event async for event in provider.stream(CompletionRequest.user("Hi"))]
        gc.collect()
        assert vendor.received == []


async def test_paced_frames_crossing_the_total_budget_stop_with_the_typed_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Controlled clock: many small gaps add up past the total budget, not one gap.

    Every virtual step is smaller than the budget, yet the cumulative stream
    crosses the deadline captured before the attempt: the adapter stops with
    the typed provider error and emits no DONE, without waiting on a real clock.
    """
    budget = 0.1
    clock = _TickingClock(step=0.03)
    with chat_vendor() as vendor:
        vendor.pace_chunks(0.05)
        monkeypatch.setattr(openai_chat, "monotonic", lambda: 0.0)
        monkeypatch.setattr(streaming, "monotonic", clock)
        monkeypatch.setattr(streaming, "fail_after", _instant_fail_after)
        events: list[object] = []
        with pytest.raises(StreamTimeBudgetError) as raised:
            async for event in _provider(vendor.base_url, request_timeout=budget).stream(
                CompletionRequest.user("Hi")
            ):
                events.append(event)
    assert clock.calls > 2
    assert raised.value.reason is CompletionReason.TIME_BUDGET
    assert error_code(raised.value) is ErrorCode.PROVIDER_ERROR
    assert DONE not in events


async def test_an_endless_stream_exhausts_the_total_budget_and_closes_the_transport() -> None:
    """Chunks arriving forever hit the total budget: typed failure, transport closed.

    The real endless vendor and the genuinely ticking budget prove the expiry
    reaches the socket: the adapter raises the typed budget error, emits no
    DONE and closes the client so the stand-in observes the disconnect. The
    generous budget leaves no race against a loaded runner, and no assertion
    depends on how many deltas arrived before the deadline.
    """
    budget = 5.0
    with chat_vendor() as vendor:
        vendor.stream_endlessly(interval=0.02)
        provider = _provider(vendor.base_url, request_timeout=budget)
        events: list[object] = []
        with pytest.raises(StreamTimeBudgetError) as raised:
            async for event in provider.stream(CompletionRequest.user("Hi")):
                events.append(event)
        assert vendor.client_closed.wait(timeout=3.0)
        assert len(vendor.received) == 1
    assert raised.value.reason is CompletionReason.TIME_BUDGET
    assert error_code(raised.value) is ErrorCode.PROVIDER_ERROR
    assert DONE not in events


async def test_closing_the_stream_early_closes_the_transport_promptly() -> None:
    """A consumer abort closes the connection without yielding DONE."""
    with chat_vendor() as vendor:
        vendor.stream_endlessly(interval=0.02)
        stream = _provider(vendor.base_url, request_timeout=5.0).stream(
            CompletionRequest.user("Hi")
        )
        first = await anext(stream)
        assert isinstance(first, Delta)
        await stream.aclose()  # pyright: ignore[reportUnknownMemberType, reportAttributeAccessIssue]
        assert vendor.client_closed.wait(timeout=3.0)
        assert len(vendor.received) == 1


async def test_the_temperature_default_applies_only_when_the_request_sets_none() -> None:
    """The request's temperature wins; without one, the profile's default travels."""
    with chat_vendor() as vendor:
        provider = _provider(vendor.base_url, temperature_default=0.5)
        [_ async for _ in provider.stream(CompletionRequest.user("Erstens"))]
        [
            _
            async for _ in provider.stream(
                CompletionRequest(
                    messages=CompletionRequest.user("Zweitens").messages, temperature=0.9
                )
            )
        ]
        unset, set_explicitly = vendor.received[-2], vendor.received[-1]

    assert unset["body"]["temperature"] == 0.5
    assert set_explicitly["body"]["temperature"] == 0.9


async def test_set_optionals_travel_in_the_body() -> None:
    """Verify an explicit token limit reaches the vendor request."""
    request = CompletionRequest(
        messages=CompletionRequest.user("Erzähl weiter.").messages, max_tokens=512
    )
    with chat_vendor() as vendor:
        [_ async for _ in _provider(vendor.base_url).stream(request)]
        assert vendor.last["body"]["max_tokens"] == 512


async def test_a_response_schema_reaches_the_wire_as_the_json_response_format() -> None:
    """Verify a requested response schema uses the vendor JSON schema format."""
    schema: dict[str, object] = {"type": "object", "properties": {"names": {"type": "array"}}}
    request = CompletionRequest(
        messages=CompletionRequest.user("Nenne die Namen.").messages, response_schema=schema
    )
    with chat_vendor() as vendor:
        [_ async for _ in _provider(vendor.base_url).stream(request)]
        assert vendor.last["body"]["response_format"] == {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": schema},
        }


# The environment tier: NARRE_LLM_* semantics unchanged, the alias's own factory.


def test_the_environment_factory_reads_the_narre_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify the factory reads the same variables the hand-rolled adapter did."""
    monkeypatch.setenv("NARRE_LLM_BASE_URL", "https://openrouter.ai/api/v1/")
    monkeypatch.setenv("NARRE_LLM_MODEL", "deepseek/deepseek-chat")
    monkeypatch.setenv("NARRE_LLM_API_KEY", "sk-env")

    provider = OpenAIChatProvider.from_environment()

    assert provider.base_url == "https://openrouter.ai/api/v1"  # trailing slash dropped
    assert provider.model == "deepseek/deepseek-chat"
    assert provider.api_key == "sk-env"


def test_an_empty_base_url_falls_back_to_the_public_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cleared compose or Unraid field arrives empty; it must not reach the SDK.

    An empty string would otherwise become the request's base URL and fail far
    from the configuration, so it reads as unset and keeps the public default.
    """
    monkeypatch.setenv("NARRE_LLM_BASE_URL", "")

    provider = OpenAIChatProvider.from_environment()

    assert provider.base_url == DEFAULT_BASE_URL


def test_a_remote_provider_without_a_key_reports_what_it_needs() -> None:
    """Verify remote settings report both missing model and missing API key."""
    provider = OpenAIChatProvider(base_url="https://api.openai.com/v1", model="", api_key="")
    problems = provider.configuration_problems()
    assert any("NARRE_LLM_MODEL" in problem for problem in problems)
    assert any("NARRE_LLM_API_KEY" in problem for problem in problems)


def test_a_local_provider_needs_no_key() -> None:
    """Verify a configured local endpoint is valid without an API key."""
    provider = OpenAIChatProvider(base_url="http://localhost:11434/v1", model="llama3", api_key="")
    assert provider.configuration_problems() == []


def test_the_description_names_the_model_and_the_endpoint() -> None:
    """Verify the provider description identifies its kind, model, and endpoint."""
    described = _provider("https://openrouter.ai/api/v1", model="deepseek/deepseek-chat").describe()
    assert "openai-chat" in described
    assert "deepseek/deepseek-chat" in described
    assert "openrouter.ai" in described
