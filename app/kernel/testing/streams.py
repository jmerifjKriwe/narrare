"""ASGI disconnect probes for the real streaming response and database
audits, plus the embedding recorder (``RecordingEmbeddings``) that the
role-aware retrieval tests assert on; ``event_names`` parses an SSE body into
its frames' names, so a test counts frames, not substrings."""

from collections.abc import AsyncIterator, Sequence  # noqa: TC003
from typing import TYPE_CHECKING, Literal, cast

import pytest
from anyio import Event, sleep_forever
from starlette.requests import ClientDisconnect

from app.kernel.embeddings.fake import FakeEmbeddingProvider
from app.kernel.llm.contract import DONE, CompletionEvent, CompletionRequest, Delta, Usage
from app.kernel.llm.fake import FakeProvider

if TYPE_CHECKING:
    from starlette.responses import StreamingResponse
    from starlette.types import Message

    from app.kernel.llm.execution.policy import AttemptObserver


class StreamProbeProvider(FakeProvider):
    """Report known text and usage, then complete, fail, or wait for cancellation."""

    def __init__(self, *, fail: bool = False, waiting: Event | None = None) -> None:
        """Choose how the provider ends after reporting its partial answer."""
        self.fail = fail
        self.waiting = waiting

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Expose cancellation while awaiting the provider as well as at a yield."""
        yield Delta("partial")
        yield Usage(3, 2)
        if self.fail:
            raise RuntimeError("provider failed")
        if self.waiting is not None:
            self.waiting.set()
            await sleep_forever()
        yield DONE


class RecordingEmbeddings(FakeEmbeddingProvider):
    """The embedding fake with the role of every call recorded, for assertions.

    The vectors are the fake's own, so retrieval behaves as it does against
    the catalog fake; ``roles`` is what the contract now carries and the
    tests assert on. The list is pinned to the contract's two role literals
    even though the fake's ``embed`` widens the parameter to ``str``.
    """

    def __init__(self) -> None:
        self.roles: list[Literal["passage", "query"]] = []

    async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
        self.roles.append(cast('Literal["passage", "query"]', role))
        return await super().embed(texts)


async def interrupt_response(
    response: StreamingResponse,
    *,
    spec_version: str,
    frame: str,
    disconnected: Event | None = None,
) -> None:
    """Disconnect through ASGI receive or send; return only after cleanup finishes."""
    disconnected = disconnected if disconnected is not None else Event()

    async def receive() -> Message:
        """Wait until the send or provider probe reaches the interruption point."""
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        """Stop on the chosen SSE frame without resuming the suspended iterator."""
        if frame and frame.encode() in message.get("body", b""):
            if spec_version == "2.4":
                raise OSError("client disconnected")
            disconnected.set()
            await sleep_forever()

    scope = {"type": "http", "asgi": {"spec_version": spec_version}}
    if spec_version == "2.4":
        with pytest.raises(ClientDisconnect):
            await response(scope, receive, send)
    else:
        await response(scope, receive, send)


def event_names(body: str) -> list[str]:
    """The event name of every frame in an SSE body, in order — ``message``
    for a frame that carries none (the SSE default). A count over this list
    is a count of frames; a substring count over the body is not."""
    names: list[str] = []
    for frame in body.split("\n\n"):
        if not frame:
            continue
        name = "message"
        for line in frame.splitlines():
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
                break
        names.append(name)
    return names
