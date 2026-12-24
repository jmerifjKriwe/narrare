"""The error frame: the one SSE frame a stream that cannot run ends with.

The bytes are the contract — the routers yield this exact shape and the web
reader parses it back into code, model and detail — so every test here pins
the literal frame, never a parsed approximation of it. The frame tail every
stream shares — the deltas, the one terminal frame, the deterministic close
of the audited generator — is pinned the same way.
"""

from collections.abc import AsyncGenerator  # noqa: TC003

import pytest

from app.api.main import _JsonFormatter  # pyright: ignore[reportPrivateUsage]
from app.kernel.errors import ErrorCode
from app.kernel.llm.contract import (
    DONE,
    CompletionEvent,
    Delta,
    ModelNotFoundError,
    ProviderAuthError,
    Usage,
    error_code,
)
from app.kernel.llm.streaming import (
    DONE_FRAME,
    answer_events,
    error_events,
    error_frame,
    failure_frame,
)
from app.kernel.testing.streams import event_names


def test_a_missing_model_gets_its_own_frame() -> None:
    assert error_frame(ErrorCode.MODEL_NOT_FOUND, model="glm-5.3") == (
        'event: error\ndata: {"code": "model-not-found", "model": "glm-5.3"}\n\n'
    )


def test_a_frame_without_parameters_carries_its_code_alone() -> None:
    assert error_frame(ErrorCode.PROMPT_REFUSED) == (
        'event: error\ndata: {"code": "prompt-refused"}\n\n'
    )


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (ErrorCode.KEY_UNAVAILABLE, 'event: error\ndata: {"code": "key-unavailable"}\n\n'),
        (ErrorCode.PROMPT_REFUSED, 'event: error\ndata: {"code": "prompt-refused"}\n\n'),
    ],
)
async def test_the_pre_call_endings_yield_exactly_their_frame(
    code: ErrorCode, expected: str
) -> None:
    """The two refusals a stream can meet before any provider call are coded."""
    assert [frame async for frame in error_events(code)] == [expected]


async def test_the_default_ending_says_unknown_never_prose() -> None:
    """No code given, no facts to name: the frame says so in one code."""
    assert [frame async for frame in error_events()] == [
        'event: error\ndata: {"code": "unknown"}\n\n'
    ]


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (ModelNotFoundError("glm-5.3"), "model-not-found"),
        (
            ProviderAuthError("the endpoint refused the credential (401): no such key"),
            "provider-auth",
        ),
        (RuntimeError("the provider died"), "unknown"),
        (ValueError("a usage frame that breaks its own contract"), "unknown"),
    ],
)
def test_every_failure_maps_to_its_wire_code(failure: Exception, expected: str) -> None:
    """The two typed failures are the whole closed vocabulary; the rest is unknown."""
    assert error_code(failure) == expected


def test_an_unclassified_failure_frame_carries_only_the_code() -> None:
    """A foreign failure's raw message never enters the frame: just the code."""
    assert failure_frame(RuntimeError("the provider died")) == (
        'event: error\ndata: {"code": "unknown"}\n\n'
    )


def test_a_missing_model_frame_names_the_model_and_the_detail() -> None:
    """The typed failure carries what the sentence needs and what it answered from."""
    frame = failure_frame(ModelNotFoundError("glm-5.3"))
    assert frame == (
        'event: error\ndata: {"code": "model-not-found", "model": "glm-5.3",'
        ' "detail": "the endpoint does not serve the model \'glm-5.3\'"}\n\n'
    )


def test_a_refused_credential_frame_carries_the_fixed_refusal_detail() -> None:
    """Even an auth failure constructed with raw text frames the fixed sentence."""
    frame = failure_frame(ProviderAuthError("the endpoint refused the credential (401): bad key"))
    assert frame == (
        'event: error\ndata: {"code": "provider-auth",'
        ' "detail": "the endpoint refused the credential (401)"}\n\n'
    )


def test_a_silent_failure_yields_the_bare_unknown_frame() -> None:
    """An exception with nothing to say sends the code, never an empty detail."""
    assert failure_frame(Exception()) == 'event: error\ndata: {"code": "unknown"}\n\n'


async def test_sentinel_key_and_prose_never_reach_frames_or_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Raw provider/SDK markers leak into no frame, log message or traceback; codes stay."""
    import sys
    from logging import ERROR, LogRecord

    key, prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{key} {prose}"
    frames = [
        frame
        async for frame in answer_events(
            streamed(Delta("Halb"), fail=RuntimeError(marker)), log="probe stream failed"
        )
    ]
    assert "".join(frames) == (
        'data: {"delta": "Halb"}\n\nevent: error\ndata: {"code": "unknown"}\n\n'
    )
    assert key not in "".join(frames) + caplog.text and prose not in "".join(frames) + caplog.text
    assert "probe stream failed: unknown" in caplog.text
    try:
        raise RuntimeError(marker)
    except RuntimeError:
        rendered = _JsonFormatter().format(
            LogRecord("narrare", ERROR, __file__, 1, "failed", (), sys.exc_info())
        )
    assert key not in rendered and prose not in rendered and "RuntimeError" in rendered


async def streamed(
    *events: CompletionEvent, fail: Exception | None = None
) -> AsyncGenerator[CompletionEvent]:
    """An audited stream's stand-in: the events in order, then the failure."""
    for event in events:
        yield event
    if fail is not None:
        raise fail


async def test_the_deltas_are_data_frames_between_the_prelude_and_done() -> None:
    """Deltas are data frames in order, the prelude first; usage and the
    provider's own done pass silently; the stream ends with the one done frame."""
    frames = [
        frame
        async for frame in answer_events(
            streamed(Delta("Der Nebel "), Usage(3, 2), Delta("hob sich."), DONE),
            prelude=['data: {"sources": []}\n\n'],
            log="probe stream failed",
        )
    ]
    assert frames == [
        'data: {"sources": []}\n\n',
        'data: {"delta": "Der Nebel "}\n\n',
        'data: {"delta": "hob sich."}\n\n',
        DONE_FRAME,
    ]


@pytest.mark.parametrize("first", [Delta("Erst"), Usage(1, 1), DONE])
async def test_a_primed_first_event_is_framed_before_the_rest(first: CompletionEvent) -> None:
    """The event a route already pulled is framed before the rest; one that
    is no delta passes silently, as it did before the move."""
    frames = [
        frame
        async for frame in answer_events(streamed(Delta("Rest"), DONE), first=first, log="probe")
    ]
    assert frames[-1] == DONE_FRAME
    expected = [] if not isinstance(first, Delta) else ['data: {"delta": "Erst"}\n\n']
    assert frames[:-1] == [*expected, 'data: {"delta": "Rest"}\n\n']


async def test_a_failure_mid_stream_is_the_one_coded_frame(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Whatever killed the stream: the deltas that arrived, exactly one coded
    frame, no done frame — and the failure logged under the route's message."""
    frames = [
        frame
        async for frame in answer_events(
            streamed(Delta("Halb"), fail=ModelNotFoundError("acme/turbo-3")),
            log="probe stream failed",
        )
    ]
    assert frames == [
        'data: {"delta": "Halb"}\n\n',
        "event: error\ndata: "
        '{"code": "model-not-found", "model": "acme/turbo-3",'
        ' "detail": "the endpoint does not serve the model \'acme/turbo-3\'"}\n\n',
    ]
    assert caplog.messages == ["probe stream failed: model-not-found"]


@pytest.mark.parametrize(
    ("stop_after", "first", "closed_after"),
    [(1, None, False), (1, Delta("Erst"), True), (2, None, True)],
    ids=["after the prelude, no call ran", "after the prelude, a primed call", "after a delta"],
)
async def test_a_walkaway_after_any_frame_closes_the_audited_stream(
    stop_after: int, first: CompletionEvent | None, closed_after: bool
) -> None:
    """Closing the framed stream is what the response does when the reader
    walks away: the audited generator closes with it, before the close
    returns. A call that never started has nothing to close."""
    closed = False

    async def audited() -> AsyncGenerator[CompletionEvent]:
        nonlocal closed
        try:
            yield Delta("one")
            yield DONE
        finally:
            closed = True

    events = audited()
    if first is not None:
        await anext(events)
    frames = answer_events(
        events, prelude=['data: {"sources": []}\n\n'], first=first, log="probe stream failed"
    )
    for _ in range(stop_after):
        await anext(frames)
    await frames.aclose()
    assert closed is closed_after


def test_event_names_counts_frames_not_substrings() -> None:
    """A delta that echoes the marker is still a data frame, not a failure."""
    body = 'data: {"delta": "event: error"}\n\nevent: error\ndata: {"code": "unknown"}\n\n'
    assert event_names(body) == ["message", "error"]
