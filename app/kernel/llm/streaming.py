"""Close audited event generators before the response releases their resources.

The error frame is here too: the one frame a stream ends with when it cannot
deliver an answer, carrying a machine code (and whatever facts name the
cause) instead of the empty payload it used to be. The code is what the web
surfaces translate; the frames' exact bytes are pinned in
``app/kernel/tests/test_llm_streaming.py``.
"""

import json
from collections.abc import AsyncGenerator, Generator, Mapping, Sequence  # noqa: TC003
from contextlib import contextmanager
from logging import getLogger
from time import monotonic
from typing import TYPE_CHECKING, Final

from anyio import CancelScope, fail_after
from starlette.responses import StreamingResponse

from app.kernel.errors import ErrorCode
from app.kernel.llm.contract import (
    CompletionEvent,
    Delta,
    Done,
    IncompleteStreamError,
    StreamTimeBudgetError,
    error_code,
    safe_failure_detail,
)

if TYPE_CHECKING:
    from starlette.types import Receive, Scope, Send

logger = getLogger("narrare")


# The one terminal frame a stream ends with when it delivered its answer:
# one spelling for every router, so a change in one cannot drift from the other.
DONE_FRAME: Final = "event: done\ndata: {}\n\n"

# The event vocabulary a stream's frames speak, named on the response itself:
# one version per frame shape, so a client can tell old and new events apart
# before it reads the first frame.
EVENTS_VERSION: Final = "1"
EVENTS_HEADER: Final = "X-Narrare-Events"


@contextmanager
def attempt_budget(deadline: float) -> Generator[None]:
    """Bound one provider await by the attempt's remaining wall-clock budget.

    ``deadline`` is ``monotonic() + budget`` captured before the provider
    attempt; every network wait (connecting, response headers, each next
    chunk) runs inside this guard with the time left, so chunks that keep
    arriving still end when the total budget expires. Only the guard's own
    timeout becomes :class:`StreamTimeBudgetError`; caller cancellation
    propagates unchanged.
    """
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise StreamTimeBudgetError
    try:
        with fail_after(remaining):
            yield
    except TimeoutError:
        raise StreamTimeBudgetError from None


def error_frame(code: ErrorCode, **params: str) -> str:
    """The one frame a stream ends with when it cannot deliver an answer.

    ``event: error`` with a JSON payload that always names ``code`` — what
    the reader localizes — plus the facts that name the cause (``model`` for
    a missing model, ``detail`` for the provider's own message). The bytes
    are the contract: one line per field, the payload's keys in insertion
    order, exactly what the web reader parses back.
    """
    return f"event: error\ndata: {json.dumps({'code': code, **params})}\n\n"


def failure_frame(failure: BaseException) -> str:
    """The frame for a failure a consumer's ``except`` just caught.

    The code comes from the contract's closed vocabulary; a ``model``
    attribute and only :func:`~app.kernel.llm.contract.safe_failure_detail`
    ride along as facts — raw provider or SDK text never enters the frame.
    """
    params: dict[str, str] = {}
    model = getattr(failure, "model", None)
    if isinstance(model, str):
        params["model"] = model
    detail = safe_failure_detail(failure)
    if detail:
        params["detail"] = detail
    return error_frame(error_code(failure), **params)


async def error_events(code: ErrorCode = ErrorCode.UNKNOWN, **params: str) -> AsyncGenerator[str]:
    """Yield exactly the one error frame: a stream's whole ending, coded."""
    yield error_frame(code, **params)


async def answer_events(
    events: AsyncGenerator[CompletionEvent],
    *,
    prelude: Sequence[str] = (),
    first: CompletionEvent | None = None,
    log: str,
) -> AsyncGenerator[str]:
    """The frame tail every stream shares: prelude, deltas, one terminal frame.

    The prelude goes out first — chat's sources, the live test's context — then
    ``first`` when a route already pulled a delta, then every delta the loop
    reads, in order. ``Usage`` and the provider's own ``Done`` pass silently;
    the one done frame follows only once that ``Done`` was observed. An
    iterator that merely ends without it is an incomplete stream and ends
    with the coded failure frame. A failure mid-stream ends with the coded
    frame — the surfaces translate it: the failure's wire code,
    the model a missing one names, the detail behind the reader's disclosure;
    one spelling for every router — and is logged under ``log``, the route's
    own message.

    The prelude and the primed ``first`` sit inside the ``try``, and the
    audited generator is closed before this generator's close returns:
    relying on the loop's async-generator finalizer would lose the anonymous usage booking
    on a disconnect.
    """
    done = isinstance(first, Done)
    try:
        for frame in prelude:
            yield frame
        if isinstance(first, Delta):
            yield f"data: {json.dumps({'delta': first.text})}\n\n"
        async for event in events:
            if isinstance(event, Delta):
                yield f"data: {json.dumps({'delta': event.text})}\n\n"
            elif isinstance(event, Done):
                done = True
        if not done:
            raise IncompleteStreamError
    except Exception as failure:
        logger.error("%s: %s", log, error_code(failure))
        yield failure_frame(failure)
    else:
        yield DONE_FRAME
    finally:
        await events.aclose()


class FinalizingStreamingResponse(StreamingResponse):
    """Run the event generator's finalizer even when sending a frame fails."""

    def __init__(
        self,
        events: AsyncGenerator[str],
        *,
        media_type: str,
        headers: Mapping[str, str],
    ) -> None:
        """Keep the closable generator alongside Starlette's body iterator.

        The response names the event version its frames speak on every
        stream, whatever headers the route adds.
        """
        super().__init__(
            events, media_type=media_type, headers={**headers, EVENTS_HEADER: EVENTS_VERSION}
        )
        self._events = events

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Finish audit cleanup under both ASGI disconnect mechanisms."""
        try:
            await super().__call__(scope, receive, send)
        finally:
            with CancelScope(shield=True):
                await self._events.aclose()
