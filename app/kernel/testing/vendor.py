"""Stand-in vendors for the tests and E2E stacks: real HTTP, no key, no cost.

The embeddings vendor speaks the OpenAI ``/embeddings`` shape and answers with
signed feature hashing over the lowercased words — the same idea as the kernel
fake, so a query sharing words with a passage ranks it first through the real
pgvector cosine ordering. The width is mutable: a test flipping it is a user
switching models, and everything downstream (the corpus guard, re-embedding)
runs for real.

The chat vendor speaks the OpenAI ``/chat/completions`` SSE shape (deltas in
order, one usage frame, the ``[DONE]`` line) plus ``GET /models`` for
discovery — served at the conventional path and, on demand, at a second path
of the caller's choosing, so a provider whose list lives on its own URL can
be pinned against a real socket. It records every request it receives and can
refuse them: the adapter's raise-once semantics need a vendor that says no.

The messages vendor speaks the Anthropic ``/messages`` SSE shape (a start
frame carrying the input tokens, ``text_delta`` pieces, one delta frame with
the output tokens, one stop) under the same contract: it records, and it can
refuse — the anthropic adapter is pinned against the same kind of socket. Its
``GET /v1/models`` answers discovery the way the real wire does: it demands
``x-api-key`` and the version header before it names any model.

The list vendor is the second host: a tiny OpenAI-shaped list endpoint under
``localhost`` — the chat vendor answers under ``127.0.0.1``, so the two are
different hosts on the same machine. Discovery that must keep its credential
off a list served elsewhere points its ``models_url`` here and asserts on
what arrived (nothing), while the catalog it answers with arrives unsorted
and with one duplicate, pinning the parse's sort and dedupe against what
actually went out.

The files vendor is the Hub's file shape, served from a mirror directory:
``GET /<repo>/resolve/main/<file>`` reads ``<repo>/<file>`` off disk, with
``Content-Length``, ``Range`` answers and every request recorded. Its
``truncate`` switch closes a matching response after so many bytes while
``Content-Length`` still names the whole file — the wire shape of a
connection dying mid-stream, and the only way the download tests can
interrupt a resumable download deterministically.
"""

import hashlib
import json
import math
import re
import threading
import time
from collections.abc import Generator, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from app.kernel.llm.anthropic_messages import ANTHROPIC_VERSION


class _VendorServer(ThreadingHTTPServer):
    """A vendor server whose handler threads are joined on close.

    ``ThreadingHTTPServer`` runs its request handlers as daemon threads, and a
    daemon still writing when the interpreter finalizes dies in
    ``_enter_buffered_busy`` — a suite that passed every test then exits 134
    (#619, #649). With ``daemon_threads`` off and ``block_on_close`` at its
    default, the fixture's ``server_close`` waits for the request it started.
    """

    daemon_threads = False


class EmbeddingsVendor:
    """The stand-in's address, its width, and every request it received."""

    def __init__(self, base_url: str, server: Any, thread: threading.Thread) -> None:
        self.base_url = base_url
        self._server = server
        self._thread = thread

    def set_width(self, width: int) -> None:
        """Answer at another width from now on: the model changed."""
        self._server.width = width

    def received_texts(self) -> list[str]:
        """Every input text the stand-in received, in arrival order.

        The cross-check's contract lives on these texts: the reference embeds
        the same texts the primary path embeds, prefixes and all.
        """
        return list(self._server.inputs)

    def received_headers(self) -> list[dict[str, str]]:
        return list(self._server.headers)

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def _embed(text: str, width: int) -> list[float]:
    vector = [0.0] * width
    for token in re.findall(r"\w+", text.lower()):
        digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "big") % width
        vector[index] += 1.0 if digest[4] % 2 == 0 else -1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


class _Handler(BaseHTTPRequestHandler):
    """Answers the vendor's shape from the server object's mutable width.

    http.server's types are invisible repository-wide (``useLibraryCodeForTypes``),
    hence ``Any`` on the members.
    """

    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        server: Any = self.server
        length = int(self.headers.get("content-length", 0))
        body = json.loads(self.rfile.read(length))
        server.inputs.extend(body.get("input", []))
        server.headers.append({name.lower(): value for name, value in self.headers.items()})
        vectors = [_embed(text, server.width) for text in body["input"]]
        payload = json.dumps(
            {
                "data": [
                    {"object": "embedding", "index": index, "embedding": vector}
                    for index, vector in enumerate(vectors)
                ],
                "model": body.get("model"),
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except BrokenPipeError, ConnectionResetError:
            # The same client-hung-up rule as ``_JsonHandler._reply`` (#649).
            return

    def log_message(self, format: str, *args: Any) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]
        """Silence the request log; nothing asserts on it here."""


@contextmanager
def embeddings_vendor(width: int = 384) -> Generator[EmbeddingsVendor]:
    """A real HTTP server on a free port, answering token-hash vectors."""
    server: Any = _VendorServer(("127.0.0.1", 0), _Handler)
    server.width = width
    server.inputs = []
    server.headers = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield EmbeddingsVendor(
            base_url=f"http://127.0.0.1:{server.server_port}", server=server, thread=thread
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


CHAT_DELTAS = ("Der Nebel", " hob sich")
"""The streamed answer, in order: the adapter's tests assert these verbatim."""

CHAT_USAGE = (12, 7)
"""The one usage frame's counts: (prompt_tokens, completion_tokens)."""

CHAT_MODELS = ("vendor-max", "vendor-mini")
"""The discovery endpoint's catalog, in the sorted order the API returns."""


def _models_body() -> bytes:
    """The OpenAI list payload the chat vendor's served paths answer with."""
    return json.dumps(
        {
            "object": "list",
            "data": [
                {"id": model, "object": "model", "created": 0, "owned_by": "vendor"}
                for model in CHAT_MODELS
            ],
        }
    ).encode()


DONE_LINE = "data: [DONE]\n\n"
"""The wire's own terminal line; local servers omit it, so tests can too."""


def _split_answer(text: str) -> tuple[str, ...]:
    """Cut prose into stream-sized pieces without changing one character.

    Four words per piece, and each piece carries the whitespace that preceded its
    first word: an answer that begins with a space keeps it, because what the
    adapter and the editor see is the stream's exact bytes.
    """
    tokens = re.findall(r"\s*\S+|\s+$", text)
    return tuple("".join(tokens[index : index + 4]) for index in range(0, len(tokens), 4))


def _chat_frames(*, done_line: bool, answer: tuple[str, ...]) -> str:
    """The SSE answer: a delta per piece, a finish frame, the usage, maybe [DONE].

    The first delta carries the role as a real server's does; every delta carries
    its own piece, so a caller can watch the answer assemble in order.
    """
    input_tokens, output_tokens = CHAT_USAGE
    deltas = "".join(
        'data: {"choices":[{"index":0,"delta":{'
        + ('"role":"assistant",' if index == 0 else "")
        + '"content":'
        + json.dumps(piece)
        + "}}]}\n\n"
        for index, piece in enumerate(answer)
    )
    frames = (
        deltas + 'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n'
        'data: {"choices":[],"usage":{"prompt_tokens":'
        + str(input_tokens)
        + ',"completion_tokens":'
        + str(output_tokens)
        + "}}\n\n"
    )
    return frames + (DONE_LINE if done_line else "")


class ChatVendor:
    """The chat stand-in's address, its switches, and every request it received."""

    def __init__(self, base_url: str, server: Any, thread: threading.Thread) -> None:
        self.base_url = base_url
        self._server = server
        self._thread = thread

    @property
    def received(self) -> list[dict[str, Any]]:
        """Every request the vendor saw, in arrival order."""
        return self._server.received

    @property
    def completions(self) -> int:
        """How many chat completions the vendor finished serving.

        A timed-out read never gets here: the answer is counted only once the
        delayed reply was written, so a timeout test can prove deterministically
        that the answer never arrived.
        """
        return self._server.completions

    @property
    def last(self) -> dict[str, Any]:
        """The most recent request the vendor saw."""
        return self._server.received[-1]

    def refuse_requests(self, status: int = 401, payload: dict[str, Any] | None = None) -> None:
        """Answer every chat completion with ``status`` from now on.

        The body is the vendor-shaped error the client maps: the default is
        the 401 message a wrong key produces; a 404 test passes the shape the
        wire's own ``not_found_error`` carries, so the adapter's mapping is
        pinned against the body a real server sends.
        """
        self._server.refuse = True
        self._server.refuse_status = status
        self._server.refuse_payload = payload

    def omit_done_marker(self) -> None:
        """End the SSE answer without the wire's ``[DONE]`` line, like a local server."""
        self._server.done_line = False

    @property
    def client_closed(self) -> threading.Event:
        """Set when a write fails because the client closed the connection."""
        return self._server.client_closed

    def pace_chunks(self, seconds: float) -> None:
        """Write the answer's SSE frames one by one with ``seconds`` between them."""
        self._server.pace = seconds

    def stream_endlessly(self, interval: float = 0.05) -> None:
        """Send a data delta every ``interval`` forever, never sending [DONE]."""
        self._server.endless = True
        self._server.endless_interval = interval

    def set_answer(self, text: str) -> None:
        """Answer every chat completion with ``text`` from now on, in pieces.

        The default is :data:`CHAT_DELTAS`; a caller with its own prose — the
        screenshot capture, for one — says it here instead of renaming a constant
        every test asserts verbatim.
        """
        self._server.answer = _split_answer(text)

    def delay_completions(self, seconds: float) -> None:
        """Sleep ``seconds`` before every completions answer from now on.

        The slow endpoint a stored ``request_timeout`` exists for: the read
        timeout tests need a vendor that takes longer to answer than the
        profile allows, or a timeout that never reached the socket would
        pass unnoticed.
        """
        self._server.delay = seconds

    @property
    def origin(self) -> str:
        """The scheme and host:port, for pointing a second path or host here."""
        return f"http://127.0.0.1:{self._server.server_port}"

    def serve_models_at(self, path: str) -> None:
        """Answer ``GET path`` with the model list too, beside ``/v1/models``.

        A provider whose list lives on a URL of its own — the OpenCode
        presets' ``models_url`` — is discovered by asking that URL; the
        second served path is how the tests prove the conventional
        ``{base_url}/models`` stayed untouched.
        """
        self._server.model_paths.add(path)

    def redirect_models(self, status: int = 302) -> None:
        """Answer the models paths with ``status`` and a Location, from now on.

        The redirecting list URL: discovery saves one address and the
        endpoint answers "it moved" — what the client does with a hop (and
        what it refuses to carry along) is pinned against a real redirect
        on the wire, not against a client-side mock of one.
        """
        self._server.model_redirect = status
        self._server.model_redirect_to = "https://elsewhere.example/v1/models"

    @property
    def list_requests(self) -> int:
        """How many requests arrived at any served models path."""
        return sum(1 for entry in self.received if entry["path"] in self._server.model_paths)

    def close(self) -> None:
        self._server.stop.set()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


class _JsonHandler(BaseHTTPRequestHandler):
    """The two moves both wire handlers share: a JSON reply, and the record.

    http.server's types are invisible repository-wide (``useLibraryCodeForTypes``),
    hence ``Any`` on the members.
    """

    protocol_version = "HTTP/1.1"

    def _reply(self, status: int, content_type: str, payload: bytes) -> bool:
        # The client may have gone during a delayed answer: guard the whole
        # reply — status line, headers and body — so a write to a closed
        # socket never escapes as an unhandled traceback. Returns whether the
        # reply reached the socket.
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return True
        except BrokenPipeError, ConnectionResetError, OSError:
            # The client hung up mid-answer — a stream it stopped reading is
            # not a test failure, and its traceback must not reach a stderr
            # the interpreter is already finalizing (#649).
            self._mark_client_closed()
            return False

    def _mark_client_closed(self) -> None:
        event = getattr(self.server, "client_closed", None)
        if event is not None:
            event.set()

    def _reply_paced(self, status: int, content_type: str, payload: bytes, pace: float) -> bool:
        """Send a declared body frame by frame, sleeping between SSE frames."""
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            parts = [part + b"\n\n" for part in payload.split(b"\n\n") if part]
            for index, part in enumerate(parts):
                self.wfile.write(part)
                self.wfile.flush()
                if index < len(parts) - 1:
                    time.sleep(pace)
            return True
        except BrokenPipeError, ConnectionResetError, OSError:
            self._mark_client_closed()
            return False

    def _write_chunk(self, payload: bytes) -> None:
        """Write one HTTP chunked-encoding chunk and flush it to the socket."""
        self.wfile.write(f"{len(payload):x}\r\n".encode() + payload + b"\r\n")
        self.wfile.flush()

    def _record(self, body: dict[str, Any] | None) -> None:
        server: Any = self.server
        # Header names fold to lowercase: httpx and httpx2 spell them
        # differently, and the tests assert on the name, not the client's habit.
        folded = {name.lower(): value for name, value in self.headers.items()}
        server.received.append({"path": self.path, "headers": folded, "body": body})

    def log_message(self, format: str, *args: Any) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]
        """Silence the request log; the record is what tests assert on."""


class _ChatHandler(_JsonHandler):
    """Answers the OpenAI chat shape from the server object's mutable switches."""

    def _stream_endlessly(self, server: Any) -> None:
        """Hold a chunked SSE response open, writing deltas until stopped or gone."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        index = 0
        try:
            while not server.stop.is_set():
                payload = json.dumps(
                    {"choices": [{"index": 0, "delta": {"content": f"Teil {index} "}}]}
                ).encode()
                self._write_chunk(b"data: " + payload + b"\n\n")
                server.endless_chunks += 1
                index += 1
                if server.stop.wait(server.endless_interval):
                    break
        except BrokenPipeError, ConnectionResetError, OSError:
            server.client_closed.set()
        finally:
            self.close_connection = True

    def do_POST(self) -> None:
        server: Any = self.server
        length = int(self.headers.get("content-length", 0))
        raw = self.rfile.read(length)
        body: dict[str, Any] | None = json.loads(raw) if raw else None
        if self.path != "/v1/chat/completions":
            self._record(None)
            self._reply(404, "application/json", b"{}")
            return
        self._record(body)
        if server.refuse:
            payload = json.dumps(
                server.refuse_payload or {"error": {"message": "Incorrect API key provided"}}
            ).encode()
            self._reply(server.refuse_status, "application/json", payload)
            return
        if server.delay:
            # The slow answer the read-timeout tests need: this request's own
            # thread sleeps, so other requests are unaffected.
            time.sleep(server.delay)
        if server.endless:
            self._stream_endlessly(server)
            return
        frames = _chat_frames(done_line=server.done_line, answer=server.answer).encode()
        # The client may have gone during the delay: only count a completion
        # that actually reached the socket, so a timed-out read stays at 0.
        delivered = (
            self._reply_paced(200, "text/event-stream", frames, server.pace)
            if server.pace
            else self._reply(200, "text/event-stream", frames)
        )
        if delivered:
            server.completions += 1

    def do_GET(self) -> None:
        server: Any = self.server
        self._record(None)
        if self.path not in server.model_paths:
            self._reply(404, "application/json", b"{}")
            return
        if server.model_redirect is not None:
            # The redirecting list URL: a bare 302, somewhere else to go.
            self.send_response(server.model_redirect)
            self.send_header("Location", server.model_redirect_to)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if server.refuse:
            payload = json.dumps(
                server.refuse_payload or {"error": {"message": "Incorrect API key provided"}}
            ).encode()
            self._reply(server.refuse_status, "application/json", payload)
            return
        self._reply(200, "application/json", _models_body())


@contextmanager
def chat_vendor() -> Generator[ChatVendor]:
    """A real HTTP server on a free port, answering the OpenAI chat shape."""
    server: Any = _VendorServer(("127.0.0.1", 0), _ChatHandler)
    server.refuse = False
    server.refuse_status = 401
    server.refuse_payload = None
    server.done_line = True
    server.answer = CHAT_DELTAS
    server.delay = 0.0
    server.pace = 0.0
    server.endless = False
    server.endless_interval = 0.05
    server.endless_chunks = 0
    server.stop = threading.Event()
    server.client_closed = threading.Event()
    server.received = []
    server.completions = 0
    server.model_paths = {"/v1/models"}
    server.model_redirect = None
    server.model_redirect_to = None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield ChatVendor(
            base_url=f"http://127.0.0.1:{server.server_port}/v1", server=server, thread=thread
        )
    finally:
        server.stop.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


MESSAGES_DELTAS = ("Hel", "lo")
"""The streamed answer, in order: the adapter's tests assert these verbatim."""

MESSAGES_USAGE = (4, 2)
"""The stream's token counts, as the start and delta frames report them:
``(input_tokens, output_tokens)``."""

MESSAGES_MODELS = ("vendor-large", "vendor-small")
"""The messages vendor's discovery catalog, in the sorted order the API returns."""


def _messages_frames(
    *, stop_frame: bool, error_type: str | None, include_input_tokens: bool = True
) -> str:
    """The Messages SSE answer: a start, the deltas, one delta frame, the stop.

    The framing is the real API's — ``event:`` and ``data:`` lines, blank line
    between frames — and the ``type`` in every ``data:`` payload repeats the
    event's name, the way a real stream carries it. ``include_input_tokens=False``
    omits the start frame's input count, the shape a proxy or terse vendor can send.
    """
    input_tokens, output_tokens = MESSAGES_USAGE
    start_usage = {"output_tokens": 0}
    if include_input_tokens:
        start_usage = {"input_tokens": input_tokens, "output_tokens": 0}
    start = (
        "event: message_start\n"
        "data: "
        + json.dumps(
            {
                "type": "message_start",
                "message": {
                    "id": "msg_vendor",
                    "role": "assistant",
                    "usage": start_usage,
                },
            }
        )
        + "\n\n"
    )
    deltas = "".join(
        "event: content_block_delta\n"
        "data: "
        + json.dumps(
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": piece},
            }
        )
        + "\n\n"
        for piece in MESSAGES_DELTAS
    )
    delta_frame = (
        "event: message_delta\n"
        "data: "
        + json.dumps(
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn"},
                "usage": {"output_tokens": output_tokens},
            }
        )
        + "\n\n"
    )
    stop = delta_frame + (
        'event: message_stop\ndata: {"type":"message_stop"}\n\n' if stop_frame else ""
    )
    error = (
        "event: error\n"
        "data: "
        + json.dumps(
            {
                "type": "error",
                "error": {"type": error_type, "message": "the stand-in refused"},
            }
        )
        + "\n\n"
    )
    return start + deltas + (error if error_type else stop)


class MessagesVendor:
    """The Messages stand-in's address, its switches, and every request it received."""

    def __init__(self, base_url: str, server: Any, thread: threading.Thread) -> None:
        self.base_url = base_url
        self._server = server
        self._thread = thread

    @property
    def received(self) -> list[dict[str, Any]]:
        """Every request the vendor saw, in arrival order."""
        return self._server.received

    @property
    def last(self) -> dict[str, Any]:
        """The most recent request the vendor saw."""
        return self._server.received[-1]

    def refuse_requests(self, status: int = 401, payload: Any = None) -> None:
        """Answer every message request with ``status`` from now on.

        The payload is whatever JSON the body should carry: normally the
        wire's own error envelope, but a non-object (``[]``) travels
        verbatim — that is how the adapter's body guards are pinned against
        a proxy that answers the wrong shape. ``None`` means the empty
        object: ``{}`` is what goes on the wire.
        """
        self._server.refuse = True
        self._server.refuse_status = status
        self._server.refuse_payload = payload

    def fail_stream(self, error_type: str) -> None:
        """Answer with a 200 stream that ends in an ``error`` event, no stop.

        A refusal can arrive mid-stream on the real wire: the status was 200,
        the headers are sent, and the error travels as an event of its own.
        """
        self._server.fail_stream = error_type

    def omit_stop_frame(self) -> None:
        """End the SSE answer without the wire's ``message_stop``, the proxy's way.

        The usage frame stays; only the stop event is dropped, so the stream
        ends at EOF without its completion marker.
        """
        self._server.stop_frame = False

    def omit_input_tokens(self) -> None:
        """Leave input tokens out of the message_start usage frame."""
        self._server.include_input_tokens = False

    @property
    def client_closed(self) -> threading.Event:
        """Set when a write fails because the client closed the connection."""
        return self._server.client_closed

    def pace_chunks(self, seconds: float) -> None:
        """Write the answer's SSE frames one by one with ``seconds`` between them."""
        self._server.pace = seconds

    def stream_endlessly(self, interval: float = 0.05) -> None:
        """Send Messages delta frames forever, never sending message_stop."""
        self._server.endless = True
        self._server.endless_interval = interval

    def close(self) -> None:
        self._server.stop.set()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


class _MessagesHandler(_JsonHandler):
    """Answers the Anthropic Messages shape from the server object's switches."""

    def _stream_endlessly(self, server: Any) -> None:
        """Hold a chunked Messages SSE response open, writing deltas forever."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            start = (
                "event: message_start\ndata: "
                + json.dumps(
                    {
                        "type": "message_start",
                        "message": {
                            "id": "msg_vendor",
                            "role": "assistant",
                            "usage": {
                                "input_tokens": MESSAGES_USAGE[0],
                                "output_tokens": 0,
                            },
                        },
                    }
                )
                + "\n\n"
            )
            self._write_chunk(start.encode())
            index = 0
            while not server.stop.is_set():
                delta = (
                    "event: content_block_delta\ndata: "
                    + json.dumps(
                        {
                            "type": "content_block_delta",
                            "index": 0,
                            "delta": {"type": "text_delta", "text": f"Teil {index} "},
                        }
                    )
                    + "\n\n"
                )
                self._write_chunk(delta.encode())
                index += 1
                if server.stop.wait(server.endless_interval):
                    break
        except BrokenPipeError, ConnectionResetError, OSError:
            server.client_closed.set()
        finally:
            self.close_connection = True

    def do_POST(self) -> None:
        server: Any = self.server
        length = int(self.headers.get("content-length", 0))
        raw = self.rfile.read(length)
        body: dict[str, Any] | None = json.loads(raw) if raw else None
        if self.path != "/v1/messages":
            self._record(None)
            self._reply(404, "application/json", b"{}")
            return
        self._record(body)
        if server.refuse:
            # `is not None`, not truthiness: the whole point of a `[]` payload
            # is that it travels verbatim, and `[] or {}` would coerce it to
            # `{}` before the socket ever saw it.
            payload = json.dumps(
                server.refuse_payload if server.refuse_payload is not None else {}
            ).encode()
            self._reply(server.refuse_status, "application/json", payload)
            return
        if server.endless:
            self._stream_endlessly(server)
            return
        frames = _messages_frames(
            stop_frame=server.stop_frame,
            error_type=server.fail_stream,
            include_input_tokens=server.include_input_tokens,
        ).encode()
        if server.pace:
            self._reply_paced(200, "text/event-stream", frames, server.pace)
        else:
            self._reply(200, "text/event-stream", frames)

    def do_GET(self) -> None:
        # The discovery route, as the real wire behaves: it names no model to
        # a request that skips the anthropic headers — the version on every
        # request, the key for the credential.
        self._record(None)
        if self.path != "/v1/models":
            self._reply(404, "application/json", b"{}")
            return
        if self.headers.get("anthropic-version") != ANTHROPIC_VERSION or not self.headers.get(
            "x-api-key"
        ):
            payload = json.dumps(
                {
                    "type": "error",
                    "error": {
                        "type": "authentication_error",
                        "message": "the anthropic headers are missing",
                    },
                }
            ).encode()
            self._reply(401, "application/json", payload)
            return
        payload = json.dumps(
            {"data": [{"id": model, "type": "model"} for model in MESSAGES_MODELS]}
        ).encode()
        self._reply(200, "application/json", payload)


@contextmanager
def messages_vendor() -> Generator[MessagesVendor]:
    """A real HTTP server on a free port, answering the Anthropic Messages shape."""
    server: Any = _VendorServer(("127.0.0.1", 0), _MessagesHandler)
    server.refuse = False
    server.refuse_status = 401
    server.refuse_payload = None
    server.fail_stream = None
    server.stop_frame = True
    server.include_input_tokens = True
    server.pace = 0.0
    server.endless = False
    server.endless_interval = 0.05
    server.stop = threading.Event()
    server.client_closed = threading.Event()
    server.received = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield MessagesVendor(
            base_url=f"http://127.0.0.1:{server.server_port}/v1", server=server, thread=thread
        )
    finally:
        server.stop.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


LIST_MODELS = ("vendor-mini", "vendor-max", "vendor-mini")
"""The second host's catalog: unsorted, with one duplicate, so a client's
parse is pinned against what actually went out — its answer is the sorted,
deduplicated ids, or the client never parsed it at all."""


class ListVendor:
    """The second-host stand-in's address, and whether a key arrived there."""

    def __init__(self, base_url: str, server: Any, thread: threading.Thread) -> None:
        self.base_url = base_url
        self._server = server
        self._thread = thread

    @property
    def loopback_url(self) -> str:
        """The same server under ``127.0.0.1`` — the chat vendor's host name.

        The origin pin needs a list that shares the endpoint's host *name*
        but not its port: this is how a test points a ``models_url`` at this
        server while every host-name comparison still reads "the same
        machine". The request arrives here either way; only the rule under
        test decides whether a credential rode along.
        """
        return f"http://127.0.0.1:{self._server.server_port}"

    @property
    def received(self) -> list[dict[str, Any]]:
        """Every request the vendor saw, in arrival order."""
        return self._server.received

    @property
    def last(self) -> dict[str, Any]:
        """The most recent request the vendor saw."""
        return self._server.received[-1]

    @property
    def authorization(self) -> str | None:
        """The Authorization header the last request carried, ``None`` without one."""
        return self.last["headers"].get("authorization")

    def serve_body(self, payload: bytes) -> None:
        """Answer every GET with ``payload`` verbatim, from now on.

        The malformed list: a body that is not the wire's shape is what a
        misconfigured (or lying) endpoint answers, and what the discovery
        parse does with it is pinned against real bytes, not a mocked raise.
        """
        self._server.payload = payload

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


class _ListHandler(_JsonHandler):
    """Answers any GET with the OpenAI list shape, on whatever path it is asked."""

    def do_GET(self) -> None:
        self._record(None)
        payload = getattr(self.server, "payload", None)
        if payload is None:
            payload = json.dumps(
                {
                    "object": "list",
                    "data": [{"id": model, "object": "model"} for model in LIST_MODELS],
                }
            ).encode()
        self._reply(200, "application/json", payload)


@contextmanager
def list_vendor() -> Generator[ListVendor]:
    """A real HTTP server under ``localhost`` — a host of its own, on this machine.

    The discovery rule holds the credential to the endpoint's own host; the
    chat vendor answers under ``127.0.0.1``, this one under ``localhost``,
    so a provider whose ``models_url`` points here can prove an anonymous
    request: the port routes it to this server, the host name keeps the key
    away. Every path answers the list, so the test needs no URL arithmetic.
    """
    server: Any = _VendorServer(("127.0.0.1", 0), _ListHandler)
    server.received = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield ListVendor(
            base_url=f"http://localhost:{server.server_port}", server=server, thread=thread
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@dataclass(frozen=True)
class FileRequest:
    """One request the files vendor received: its path and its headers.

    ``headers`` reads by any spelling of a header's name — the tests spell
    ``Range``, httpx sends ``range`` on the wire — so the record carries the
    request, not the client's habit. The older vendors keep plain dicts with
    folded lowercase names; this one is new, so its reads are typed.
    """

    path: str
    headers: Mapping[str, str]


class _FoldedHeaders(Mapping[str, str]):
    """A request's headers behind a case-insensitive read, ``FileRequest.headers``."""

    def __init__(self, headers: Mapping[str, str]) -> None:
        self._by_name = {name.lower(): value for name, value in headers.items()}

    def __getitem__(self, name: str) -> str:
        return self._by_name[name.lower()]

    def __iter__(self) -> Iterator[str]:
        return iter(self._by_name)

    def __len__(self) -> int:
        return len(self._by_name)

    def __repr__(self) -> str:
        return repr(self._by_name)


class FilesVendor:
    """The Hub-shaped stand-in: its origin, its switches, every file request.

    ``base_url`` is the bare origin, no ``/v1`` — the Hub's file URLs hang
    off the host root, ``{source}/{repo}/resolve/main/{file}``, and the
    downloader builds its URLs from exactly that shape.
    """

    def __init__(self, base_url: str, server: Any, thread: threading.Thread) -> None:
        self.base_url = base_url
        self._server = server
        self._thread = thread

    @property
    def requests(self) -> list[FileRequest]:
        """Every request the vendor saw, in arrival order, misses included."""
        return self._server.requests

    @property
    def truncate(self) -> int | None:
        """Close every matching response after this many body bytes."""
        return self._server.truncate

    @truncate.setter
    def truncate(self, value: int | None) -> None:
        self._server.truncate = value

    @property
    def truncate_path(self) -> str | None:
        """Which request paths truncate matches: every path when ``None``."""
        return self._server.truncate_path

    @truncate_path.setter
    def truncate_path(self, value: str | None) -> None:
        self._server.truncate_path = value

    @property
    def ignore_ranges(self) -> bool:
        """Whether ``Range`` headers are ignored, like a plain static mirror."""
        return self._server.ignore_ranges

    @ignore_ranges.setter
    def ignore_ranges(self, value: bool) -> None:
        self._server.ignore_ranges = value

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def _served_files(server: Any) -> dict[str, Path]:
    """Every file the mirror serves, keyed by its URL-relative path.

    The keys come from the request, the values only from the tree: the
    sink never sees request-derived data, and nothing outside the mirror
    exists to serve.
    """
    root = Path(server.repo_root)
    return {
        path.relative_to(root).as_posix(): path
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


class _FilesHandler(BaseHTTPRequestHandler):
    """Answers the Hub file shape ``/<repo>/resolve/main/<file>`` from a mirror.

    The mirror directory carries ``<repo>/<file>``; the ``/resolve/main/``
    segment the Hub puts between them is stripped to find the file. What may
    be served is the mirror tree itself, listed from disk: the request path
    only ever acts as a lookup key into that listing, so a traversal hopping
    out of the root answers the missing file's 404.
    ``Range: bytes=N-`` answers 206 with ``Content-Range`` and the requested
    slice — the whole resume protocol the downloader needs, no more. When
    ``truncate`` is set, a response whose path matches ``truncate_path``
    (every path when it is ``None``) declares the full ``Content-Length``
    but closes the connection after so many body bytes: the client's read
    fails mid-stream, which is the point.
    """

    protocol_version = "HTTP/1.1"

    # A keep-alive connection whose client went away without closing it must
    # not park its handler thread forever: the socket timeout ends the idle
    # wait, so teardown never depends on the client's manners.
    timeout = 10

    def do_GET(self) -> None:
        server: Any = self.server
        folded = {name.lower(): value for name, value in self.headers.items()}
        server.requests.append(FileRequest(path=self.path, headers=_FoldedHeaders(folded)))
        relative = self.path.lstrip("/").replace("/resolve/main/", "/", 1)
        file_path = _served_files(server).get(relative)
        if file_path is None:
            # A traversal, a directory and a name the tree never had all get
            # the same answer: the escape is indistinguishable on the wire.
            self._reply(404, "application/json", b'{"error": "not found"}')
            return
        data = file_path.read_bytes()
        start = self._range_start(server)
        if start >= len(data):
            # A range past the end: the wire's own refusal, size as ``*/``.
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(data)}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = data[start:]
        self.send_response(206 if start else 200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        cut = server.truncate
        if cut is not None and (server.truncate_path is None or server.truncate_path in self.path):
            body = body[:cut]
            # The declared Content-Length still names the whole file: the client
            # must see the connection die mid-body, that is the point.
            self.close_connection = True
        try:
            self.wfile.write(body)
        except BrokenPipeError, ConnectionResetError:
            # The client hung up mid-answer — a truncation test's own raise is
            # not a traceback for the handler thread's stderr (#649's rule).
            return

    def _range_start(self, server: Any) -> int:
        """The ``bytes=N-`` start the request asked for, 0 without a usable one."""
        if server.ignore_ranges:
            return 0
        header = self.headers.get("Range") or ""
        spec = header.removeprefix("bytes=")
        if not header.startswith("bytes=") or not spec.endswith("-"):
            return 0
        try:
            return int(spec[:-1])
        except ValueError:
            return 0

    def _reply(self, status: int, content_type: str, payload: bytes) -> None:
        """Headers and body on the socket; a client gone mid-answer is not one."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except BrokenPipeError, ConnectionResetError:
            return

    def log_message(self, format: str, *args: Any) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]
        """Silence the request log; the record is what tests assert on."""


class _FilesServer(_VendorServer):
    """The files vendor's server: teardown never waits on a leaked client.

    ``_VendorServer`` joins its handler threads on close (#619) — right for a
    request mid-write, wrong here, where a keep-alive socket held by a client
    that never closed parked the whole suite in ``server_close``. Daemon
    threads are skipped by that join (socketserver's ``_Threads`` tracks
    non-daemon threads only), and the handler's socket ``timeout`` retires an
    idle thread on its own; close is bounded again.
    """

    daemon_threads = True


@contextmanager
def files_vendor(directory: Path) -> Generator[FilesVendor]:
    """A real HTTP server on a free port, serving ``directory`` in the Hub shape.

    ``directory`` mirrors ``<repo>/<file>``: the download tests and the E2E
    copy the assets they want served under their repository path and point
    ``NARRE_EMBEDDING_MODEL_SOURCE`` at the vendor's ``base_url`` — the bare
    origin, exactly the shape the downloader builds its URLs from.
    """
    server: Any = _FilesServer(("127.0.0.1", 0), _FilesHandler)
    server.repo_root = directory
    server.truncate = None
    server.truncate_path = None
    server.ignore_ranges = False
    server.requests = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield FilesVendor(
            base_url=f"http://127.0.0.1:{server.server_port}", server=server, thread=thread
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
