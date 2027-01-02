"""The anthropic adapter over a real socket: real HTTP, real SSE, no vendor.

The vendor's side is the Messages stand-in from :mod:`app.kernel.testing.vendor`;
everything else is real — the httpx client, the POST, the event framing, the
JSON deltas, the refusal path. The typed failures are the contract's: a 404
names the model and a 401 names the credential, the same two the openai-chat
adapter raises, so the surfaces above can name the mistake without knowing
which vendor refused.
"""

from collections.abc import Generator  # noqa: TC003
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.errors import ErrorCode, SafeRuntimeError
from app.kernel.llm import anthropic_messages, streaming
from app.kernel.llm.anthropic_messages import (
    DEFAULT_MAX_TOKENS,
    AnthropicMessagesProvider,
    _parse_event,  # pyright: ignore[reportPrivateUsage]  the frame parser is the unit under claim
    _stream_error,  # pyright: ignore[reportPrivateUsage]  the body guard is the unit under claim
)
from app.kernel.llm.audit import audited_stream
from app.kernel.llm.contract import (
    DONE,
    MAX_TOKEN_COUNT,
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
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.llm.usage import summarise
from app.kernel.testing.vendor import MESSAGES_DELTAS, MESSAGES_USAGE, messages_vendor

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from uuid import UUID

    from app.kernel.llm.contract import CompletionEvent

EXPECTED_EVENTS = [
    Delta(text=MESSAGES_DELTAS[0]),
    Delta(text=MESSAGES_DELTAS[1]),
    Usage(input_tokens=MESSAGES_USAGE[0], output_tokens=MESSAGES_USAGE[1]),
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
) -> AnthropicMessagesProvider:
    """Build a provider for the test endpoint with optional overrides."""
    return AnthropicMessagesProvider(
        base_url=base_url,
        model=model,
        api_key=api_key,
        temperature_default=temperature_default,
        request_timeout=request_timeout,
    )


def _resolved(base_url: str) -> ResolvedProvider:
    """The vendor model resolved as a saved anthropic profile for audit tests."""
    return ResolvedProvider(
        provider=_provider(base_url),
        profile_id=None,
        kind="anthropic",
        model="vendor-mini",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=base_url,
        api_key="test-key",
    )


def _audit_stream(resolved: ResolvedProvider, owner: UUID) -> AsyncIterator[CompletionEvent]:
    """The audited chat stream for the vendor's single Hi request."""
    return audited_stream(
        resolved,
        CompletionRequest(messages=(Message(role="user", content="Hi"),), max_tokens=512),
        user_id=owner,
        task_key="chat.ask",
    )


async def test_the_adapter_maps_the_messages_stream() -> None:
    """The frames become ordered text, the reported usage, one terminal DONE."""
    with messages_vendor() as vendor:
        events = [
            event async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
        ]
    assert events == EXPECTED_EVENTS


async def test_a_stream_closing_without_the_wires_stop_frame_is_incomplete() -> None:
    """A stream closing without ``message_stop`` keeps its deltas, but raises.

    The mirror of the openai adapter's marker pin: EOF is not completion. The
    deltas and reported usage stay readable, no DONE follows, and the typed
    failure maps to provider-error.
    """
    with messages_vendor() as vendor:
        vendor.omit_stop_frame()
        events: list[object] = []
        with pytest.raises(IncompleteStreamError) as raised:
            async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi")):
                events.append(event)
        assert len(vendor.received) == 1
    assert events == EXPECTED_EVENTS[:-1]
    assert raised.value.reason is CompletionReason.EOF
    assert error_code(raised.value) is ErrorCode.PROVIDER_ERROR
    assert "the provider stream ended before its completion marker" in str(raised.value)


async def test_the_request_carries_the_headers_the_model_and_the_hoisted_system() -> None:
    """The wire's shape: its own auth headers, the messages, system joined."""
    request = CompletionRequest(
        messages=(
            Message(role="system", content="Du bist eine Erzählerin."),
            Message(role="system", content="Antworte auf Deutsch."),
            Message(role="user", content="Erzähl weiter."),
        )
    )
    with messages_vendor() as vendor:
        [_ async for _ in _provider(vendor.base_url, model="vendor-max").stream(request)]
        sent = vendor.last

    assert sent["path"] == "/v1/messages"
    assert sent["body"]["model"] == "vendor-max"
    assert sent["body"]["stream"] is True
    # System turns are hoisted out of the list and joined with one newline.
    assert sent["body"]["system"] == "Du bist eine Erzählerin.\nAntworte auf Deutsch."
    assert sent["body"]["messages"] == [{"role": "user", "content": "Erzähl weiter."}]
    assert sent["headers"]["x-api-key"] == "test-key"
    assert sent["headers"]["anthropic-version"] == "2023-06-01"


async def test_a_missing_model_is_named() -> None:
    """A 404 raises the contract's :class:`ModelNotFoundError`, naming the model."""
    with messages_vendor() as vendor:
        vendor.refuse_requests(404, {"type": "error", "error": {"type": "not_found_error"}})
        with pytest.raises(ModelNotFoundError) as raised:
            [
                event
                async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
            ]
    assert raised.value.model == "vendor-mini"
    assert error_code(raised.value) is ErrorCode.MODEL_NOT_FOUND


async def test_a_refused_key_is_the_typed_auth_failure() -> None:
    """A 401 raises :class:`ProviderAuthError` once: one request, no retry."""
    marker = "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18"
    with messages_vendor() as vendor:
        vendor.refuse_requests(
            401, {"type": "error", "error": {"type": "authentication_error", "message": marker}}
        )
        with pytest.raises(ProviderAuthError) as raised:
            [
                event
                async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
            ]
        assert len(vendor.received) == 1
    assert marker not in str(raised.value)
    assert raised.value.__cause__ is None
    assert error_code(raised.value) is ErrorCode.PROVIDER_AUTH


async def test_a_transport_failure_is_a_safe_sentence_without_the_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A transport failure is our fixed sentence; markers stay out of the whole chain."""
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{marker_key} {marker_prose}"
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(marker, request=request)

    def transport_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return real_client(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(anthropic_messages.httpx, "AsyncClient", transport_client)
    with pytest.raises(SafeRuntimeError) as raised:
        [
            event
            async for event in _provider("http://vendor.example/v1").stream(
                CompletionRequest.user("Hi")
            )
        ]
    failure = raised.value
    assert str(failure) == "the provider could not be reached"
    assert marker_key not in str(failure) and marker_prose not in str(failure)
    assert failure.__cause__ is None
    assert failure.__context__ is None
    assert error_code(failure) is ErrorCode.UNKNOWN


async def test_a_transport_timeout_uses_the_general_timeout_sentence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A read/connect timeout before the total budget is ProviderTimeoutError."""
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    def transport_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return real_client(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(anthropic_messages.httpx, "AsyncClient", transport_client)
    with pytest.raises(ProviderTimeoutError) as raised:
        [
            event
            async for event in _provider("http://vendor.example/v1").stream(
                CompletionRequest.user("Hi")
            )
        ]
    assert str(raised.value) == "the provider call timed out"
    assert error_code(raised.value) is ErrorCode.PROVIDER_ERROR


async def test_a_malformed_stream_frame_is_a_safe_sentence_without_the_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A malformed event payload is our fixed sentence, never a raw parse crash."""
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{marker_key} {marker_prose}"
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=f"data: {marker}\n\n")

    def transport_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        return real_client(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(anthropic_messages.httpx, "AsyncClient", transport_client)
    with pytest.raises(SafeRuntimeError) as raised:
        [
            event
            async for event in _provider("http://vendor.example/v1").stream(
                CompletionRequest.user("Hi")
            )
        ]
    failure = raised.value
    assert str(failure) == "the provider answered malformed stream data"
    assert marker_key not in str(failure) and marker_prose not in str(failure)
    assert failure.__cause__ is None
    assert failure.__context__ is None
    assert error_code(failure) is ErrorCode.UNKNOWN


async def test_an_error_event_raises_without_done() -> None:
    """A 200 stream that ends in an ``error`` event raises; no DONE is yielded.

    The events are collected inside the ``raises`` block: the raise abandons
    the comprehension, so collecting outside it would leave the name holding
    whatever it held before — empty, and the no-DONE claim vacuously true.
    """
    with messages_vendor() as vendor:
        vendor.fail_stream("overloaded_error")
        events: list[object] = []
        with pytest.raises(RuntimeError, match="error event"):
            async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi")):
                events.append(event)
    # Nothing reached DONE; the deltas and the reported input count streamed first.
    assert events == [
        *[Delta(text=delta) for delta in MESSAGES_DELTAS],
        Usage(input_tokens=MESSAGES_USAGE[0], output_tokens=None),
    ]


async def test_an_error_event_names_a_missing_model() -> None:
    """The wire's in-stream ``not_found_error`` raises the contract's failure."""
    with messages_vendor() as vendor:
        vendor.fail_stream("not_found_error")
        with pytest.raises(ModelNotFoundError) as raised:
            [
                event
                async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
            ]
    assert raised.value.model == "vendor-mini"


async def test_an_error_event_names_a_refused_key() -> None:
    """The wire's in-stream ``authentication_error`` raises the auth failure."""
    with messages_vendor() as vendor:
        vendor.fail_stream("authentication_error")
        with pytest.raises(ProviderAuthError):
            [
                event
                async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
            ]


async def test_a_non_object_refusal_body_still_names_the_status() -> None:
    """A proxy answering a non-object error body is not a parser crash.

    The status decides the failure and the body only decorates it: ``[]`` on
    a 5xx stays the unclassified raise naming the status, and the same body
    under a 404 still raises the typed failure naming the model — never an
    ``AttributeError`` from the parser that read it.
    """
    marker = "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18"
    with messages_vendor() as vendor:
        vendor.refuse_requests(503, [])
        with pytest.raises(RuntimeError, match="503") as raised:
            [
                event
                async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
            ]
        assert raised.value.__cause__ is None
        vendor.refuse_requests(503, {"error": {"message": marker}})
        with pytest.raises(RuntimeError) as marked:
            [_ async for _ in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))]
        assert marker not in str(marked.value)
        vendor.refuse_requests(404, [])
        with pytest.raises(ModelNotFoundError) as raised:
            [
                event
                async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
            ]
    assert raised.value.model == "vendor-mini"


def test_an_in_stream_error_with_a_non_object_field_stays_unclassified() -> None:
    """``_stream_error`` on a non-dict ``error`` field is the plain raise, not a crash.

    The stand-in always emits the wire's envelope, so this branch has no
    socket path to drive; the function is the unit under claim, and the
    claim is that a proxy's malformed event cannot crash the parser — it
    classifies nothing and says so.
    """
    failure = _stream_error("vendor-mini", {"type": "error", "error": ["not", "an", "object"]})
    assert isinstance(failure, RuntimeError)
    assert not isinstance(failure, ModelNotFoundError | ProviderAuthError)
    assert "error event" in str(failure)


async def test_a_paced_stream_inside_the_total_budget_completes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A slow Messages stream that ends before the total budget completes.

    The virtual clock advances a small step per guard: cumulative checks stay
    under the total budget while the real paced stream still ends with DONE.
    """
    budget = 1.0
    clock = _TickingClock(step=0.01)
    with messages_vendor() as vendor:
        vendor.pace_chunks(0.05)
        monkeypatch.setattr(anthropic_messages, "monotonic", lambda: 0.0)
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


async def test_a_stream_finishing_just_inside_the_budget_completes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Controlled clock: a positive remaining budget lets the marker stream finish."""
    budget = 10.0
    with messages_vendor() as vendor:
        monkeypatch.setattr(anthropic_messages, "monotonic", lambda: 0.0)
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
    with messages_vendor() as vendor:
        monkeypatch.setattr(anthropic_messages, "monotonic", lambda: 0.0)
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
    with messages_vendor() as vendor:
        vendor.pace_chunks(0.05)
        monkeypatch.setattr(anthropic_messages, "monotonic", lambda: 0.0)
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
    with messages_vendor() as vendor:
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
    with messages_vendor() as vendor:
        vendor.stream_endlessly(interval=0.02)
        stream = _provider(vendor.base_url, request_timeout=5.0).stream(
            CompletionRequest.user("Hi")
        )
        first = await anext(stream)
        assert isinstance(first, Delta)
        await stream.aclose()  # pyright: ignore[reportUnknownMemberType, reportAttributeAccessIssue]
        assert vendor.client_closed.wait(timeout=3.0)
        assert len(vendor.received) == 1


async def test_unset_optionals_are_absent_and_max_tokens_gets_the_default() -> None:
    """Temperature travels only when set; the wire's mandatory max_tokens does not.

    The Messages wire has no default for ``max_tokens`` — the request would
    be refused without one — so the module default travels where the request
    set none, and an explicit limit overrides it.
    """
    with messages_vendor() as vendor:
        [_ async for _ in _provider(vendor.base_url).stream(CompletionRequest.user("Erstens"))]
        [
            _
            async for _ in _provider(vendor.base_url).stream(
                CompletionRequest(
                    messages=CompletionRequest.user("Zweitens").messages, max_tokens=512
                )
            )
        ]
        unset, set_explicitly = vendor.received[-2], vendor.received[-1]

    assert unset["body"]["max_tokens"] == DEFAULT_MAX_TOKENS
    assert "temperature" not in unset["body"]
    assert set_explicitly["body"]["max_tokens"] == 512


async def test_the_temperature_default_applies_only_when_the_request_sets_none() -> None:
    """The request's temperature wins; without one, the profile's default travels."""
    with messages_vendor() as vendor:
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


async def test_a_response_schema_reaches_the_wire_as_the_output_format() -> None:
    """A schema travels as ``output_format`` under its own beta header."""
    schema: dict[str, object] = {"type": "object", "properties": {"names": {"type": "array"}}}
    request = CompletionRequest(
        messages=CompletionRequest.user("Nenne die Namen.").messages, response_schema=schema
    )
    with messages_vendor() as vendor:
        [_ async for _ in _provider(vendor.base_url).stream(request)]
        sent = vendor.last

    assert sent["headers"]["anthropic-beta"] == "structured-outputs-2025-11-13"
    assert sent["body"]["output_format"] == {"type": "json_schema", "schema": schema}


@pytest.mark.usefixtures("schema", "empty_tables")
async def test_a_response_without_input_tokens_stays_unknown_in_the_audit_and_summary() -> None:
    """Missing input tokens are unknown: counted as unknown in the bucket, NULL in summary."""
    owner = uuid4()
    await seed_user(owner)
    with messages_vendor() as vendor:
        vendor.omit_input_tokens()
        resolved = _resolved(vendor.base_url)
        events = [event async for event in _audit_stream(resolved, owner)]
    assert Usage(input_tokens=None, output_tokens=MESSAGES_USAGE[1]) in events
    async with Session() as session:
        row = (
            await session.execute(
                text(
                    "SELECT input_tokens, input_tokens_unknown, output_tokens,"
                    " output_tokens_unknown FROM llm_usage_daily"
                )
            )
        ).one()
        assert (row.input_tokens, row.input_tokens_unknown) == (0, 1)
        assert (row.output_tokens, row.output_tokens_unknown) == (MESSAGES_USAGE[1], 0)
        summary = await summarise(session, owner, days=30)
    assert summary.totals.calls == 1
    assert summary.totals.input_tokens is None
    assert summary.totals.output_tokens == MESSAGES_USAGE[1]


def test_parse_event_caps_an_oversized_integer_instead_of_raising() -> None:
    """A 4301-digit usage integer survives parsing as a capped absurd int."""
    huge = "9" * 4301
    event = _parse_event('data: {"type":"message_delta","usage":{"output_tokens":' + huge + "}}")
    assert event["usage"]["output_tokens"] == MAX_TOKEN_COUNT + 1
    negative = _parse_event('data: {"usage":{"input_tokens":-' + huge + "}}")
    assert negative["usage"]["input_tokens"] == -(MAX_TOKEN_COUNT + 1)
    ordinary = _parse_event('data: {"usage":{"output_tokens":42}}')
    assert ordinary["usage"]["output_tokens"] == 42


async def test_absurd_reported_counts_stay_unknown_and_are_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Absurd wire counts degrade to unknown at the adapter, each with a warning."""
    monkeypatch.setattr("app.kernel.testing.vendor.MESSAGES_USAGE", (10**400, 2**63))
    with caplog.at_level("WARNING", logger="narrare"), messages_vendor() as vendor:
        events = [
            event async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
        ]
    assert Usage(input_tokens=None, output_tokens=None) in events
    assert "absurd reported input_tokens" in caplog.text
    assert "absurd reported output_tokens" in caplog.text


async def test_a_non_integer_reported_count_stays_unknown_and_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A float count on the wire is not a count: unknown, warned, output untouched."""
    monkeypatch.setattr("app.kernel.testing.vendor.MESSAGES_USAGE", (1.5, 7))
    with caplog.at_level("WARNING", logger="narrare"), messages_vendor() as vendor:
        events = [
            event async for event in _provider(vendor.base_url).stream(CompletionRequest.user("Hi"))
        ]
    assert Usage(input_tokens=None, output_tokens=7) in events
    assert "absurd reported input_tokens" in caplog.text
    assert "absurd reported output_tokens" not in caplog.text


@pytest.mark.usefixtures("schema", "empty_tables")
async def test_a_failed_stream_books_reported_input_tokens_with_output_unknown() -> None:
    """An in-stream failure keeps the message_start input count and leaves output NULL."""
    owner = uuid4()
    await seed_user(owner)
    with messages_vendor() as vendor:
        vendor.fail_stream("overloaded_error")
        resolved = _resolved(vendor.base_url)
        with pytest.raises(RuntimeError, match="error event"):
            [event async for event in _audit_stream(resolved, owner)]
    async with Session() as session:
        row = (
            await session.execute(
                text(
                    "SELECT calls, errors, input_tokens, input_tokens_unknown,"
                    " output_tokens, output_tokens_unknown FROM llm_usage_daily"
                )
            )
        ).one()
    assert (
        row.calls,
        row.errors,
        row.input_tokens,
        row.input_tokens_unknown,
        row.output_tokens,
        row.output_tokens_unknown,
    ) == (1, 1, MESSAGES_USAGE[0], 0, 0, 1)


async def test_a_keyless_local_endpoint_sends_no_api_key_header() -> None:
    """A local server configured without a key gets no ``x-api-key``, not an empty one."""
    with messages_vendor() as vendor:
        [
            _
            async for _ in _provider(vendor.base_url, api_key="").stream(
                CompletionRequest.user("Hi")
            )
        ]
        sent = vendor.last
    assert "x-api-key" not in sent["headers"]
