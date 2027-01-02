"""The anthropic adapter: one streamed completion over the Messages wire.

The protocol is one POST with its own headers (``x-api-key``,
``anthropic-version``), system turns hoisted out of the message list, and a
mandatory ``max_tokens`` — one request, no SDK between it and the socket. The
openai-chat adapter's invariants carry over unchanged: one raise (``httpx``
gets no retry count to spend), delta pieces in arrival order, one Usage from
the frames the server reports, and one terminal DONE only after the stream
sent its own ``message_stop``. EOF without it raises the typed incomplete
failure after the deltas; one wall-clock budget bounds the attempt and closes
the transport on expiry. Errors propagate without DONE.

The refusal path maps the two failures a user can act on into the contract's
typed vocabulary — a 404 (or an in-stream ``not_found_error``) names the
model, a 401 (or ``authentication_error``) names the credential, the same two
:class:`app.kernel.llm.contract.ModelNotFoundError` and
:class:`app.kernel.llm.contract.ProviderAuthError` the openai-chat adapter
raises from the SDK's exceptions. Anything else stays an unclassified
exception; the error frames (plan Task 8) are where codes become messages.
"""

import asyncio
import json
from collections.abc import AsyncIterator  # noqa: TC003
from logging import getLogger
from time import monotonic
from typing import Any, cast

import httpx
from anyio import CancelScope

from app.kernel.errors import SafeRuntimeError
from app.kernel.llm.contract import (
    DEFAULT_REQUEST_TIMEOUT,
    DONE,
    MAX_TOKEN_COUNT,
    CompletionEvent,
    CompletionRequest,
    Delta,
    IncompleteStreamError,
    ModelNotFoundError,
    ProviderAuthError,
    ProviderTimeoutError,
    Usage,
    sane_token_count,
)
from app.kernel.llm.discovery import fetch_model_ids
from app.kernel.llm.execution.policy import AttemptObserver  # noqa: TC001  runtime: inspect.signature(provider.stream) reads the annotation
from app.kernel.llm.models import DEFAULT_MAX_TOKENS
from app.kernel.llm.streaming import attempt_budget

logger = getLogger("narrare")


def _sanitize_reported(value: object, model: str, field: str) -> int | None:
    """A reported count the storage can hold, else unknown — absurd values log once.

    The magnitude rides along as a bit length (or the type name), never the
    raw value, so a hostile frame cannot flood the log with digits.
    """
    clean = sane_token_count(value)
    if clean is None and value is not None:
        magnitude = (
            f"{abs(value).bit_length()} bits"
            if isinstance(value, int) and not isinstance(value, bool)
            else type(value).__name__
        )
        logger.warning("%s: absurd reported %s token count (%s) discarded", model, field, magnitude)
    return clean


ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com/v1"
"""Where the Messages wire lives when a provider row names no endpoint of its own."""

ANTHROPIC_VERSION = "2023-06-01"
"""The ``anthropic-version`` header the Messages wire expects on every request."""

STRUCTURED_OUTPUTS_BETA = "structured-outputs-2025-11-13"
"""The beta feature a ``response_schema`` request needs, sent as
``anthropic-beta`` beside the ``output_format`` body field it unlocks."""

TIMEOUT = httpx.Timeout(connect=10.0, read=DEFAULT_REQUEST_TIMEOUT, write=10.0, pool=10.0)
"""Reading waits: a completion streams for as long as the model takes — the
same split-second connect bound and patient read bound the openai-chat
adapter's client carries."""


def _refusal(model: str, status: int) -> RuntimeError:
    """The typed failure a non-2xx answer maps to, or the fixed one.

    A 404 names the model and a 401 names the credential — the contract's two
    actionable failures, raised the same way the SDK's exceptions are on the
    openai-chat side. Anything else stays unclassified with only the status:
    the response body never enters the exception.
    """
    if status == 404:
        return ModelNotFoundError(model)
    if status == 401:
        return ProviderAuthError("the endpoint refused the credential (401)")
    return SafeRuntimeError(f"the endpoint answered {status}")


def _bounded_int(digits: str) -> int:
    """One JSON integer, capped just past the storable bound when oversized.

    Python refuses int<->str conversions beyond 4300 digits, so a usage
    frame carrying a 4301-digit count would raise before the count could
    degrade to unknown and fail the whole call. Every storable count fits
    in 19 digits and parses exactly; anything longer caps at
    ``MAX_TOKEN_COUNT + 1`` (sign preserved), which the sanitizer still
    discards as absurd.
    """
    significant = digits.lstrip("+-").lstrip("0")
    if len(significant) > 19:
        return -(MAX_TOKEN_COUNT + 1) if digits.startswith("-") else MAX_TOKEN_COUNT + 1
    return int(digits)


def _parse_event(line: str) -> dict[str, Any]:
    """One ``data:`` line as the wire's event object.

    Invalid JSON or a payload that is not the wire's object is a fixed safe
    refusal with no chained cause: raw stream bytes never ride along.
    """
    parsed: Any = None
    failure: Exception | None = None
    try:
        parsed = json.loads(line.removeprefix("data:").strip(), parse_int=_bounded_int)
    except ValueError as caught:
        failure = caught
    if failure is not None or not isinstance(parsed, dict):
        raise SafeRuntimeError("the provider answered malformed stream data") from None
    return cast("dict[str, Any]", parsed)


def _stream_error(model: str, payload: dict[str, Any]) -> RuntimeError:
    """The typed failure an in-stream ``error`` event maps to, or the plain one.

    A refusal can arrive after the headers: the status was 200 and the error
    travels as the stream's own event. The same two types map as above, and
    a body that is not the wire's object stays unclassified the same way.
    The vendor's message and type never ride the exception's sentence.
    """
    error = payload.get("error")
    kind = cast("dict[str, Any]", error).get("type") if isinstance(error, dict) else None
    if kind == "not_found_error":
        return ModelNotFoundError(model)
    if kind == "authentication_error":
        return ProviderAuthError("the endpoint refused the credential (401)")
    return SafeRuntimeError("the stream carried an error event")


class AnthropicMessagesProvider:
    """Streams a chat completion from the Messages wire, hand-rolled over httpx."""

    reports_wire_events: bool = False
    """Whether ``stream`` reports observer events. The legacy adapter does not
    (the replacement wave's does), so the audit keeps Gesamtbericht 07's
    accounting for it."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str,
        request_timeout: float | None = None,
        temperature_default: float | None = None,
        models_url: str | None = None,
    ) -> None:
        """Use the supplied endpoint, model, and API key for subsequent completions.

        ``request_timeout`` is the HTTP timeout for every call;
        ``temperature_default`` applies only to requests that set no
        temperature of their own; ``models_url`` names the discovery list
        URL, the conventional ``{base_url}/models`` when unset.
        """
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.request_timeout = request_timeout
        self.temperature_default = temperature_default
        self.models_url = models_url

    def describe(self) -> str:
        """Describe the configured model and endpoint without exposing the API key."""
        return f"anthropic model={self.model or '(unset)'} base_url={self.base_url}"

    def configuration_problems(self) -> list[str]:
        """What this entry needs but does not have; empty when it is ready.

        The adapter itself knows only the model string — the endpoint and key
        facts are the provider row's, and the settings gate refuses them at
        write time under the same rules openai-chat is gated by.
        """
        problems: list[str] = []
        if not self.model:
            problems.append("model is not set")
        return problems

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Stream text and reported usage, then DONE when the wire says message_stop.

        ``observer`` is accepted and ignored: this adapter reports no wire
        events. System turns are hoisted out of the message list and joined with one
        newline — the wire wants them in a ``system`` field, and a prompt
        builder stacking instructions expects its paragraphs to survive.
        ``max_tokens`` always travels (the wire refuses the request without
        it), the temperature only when set, and a ``response_schema`` adds
        the structured-outputs beta header beside its ``output_format``.
        Usage is yielded once from the counts the start and delta frames
        report; a missing count stays ``None`` (unknown), never 0. When the
        stream ends or fails before an output count arrives, the reported input
        count is still yielded with ``output_tokens=None`` before DONE or the
        raise. The whole attempt — headers and every chunk — is bounded by one
        wall-clock budget (the profile's ``request_timeout`` or the shared
        default); expiry closes the transport and raises the typed budget
        error. ``message_stop`` is the completion marker: EOF without it
        keeps the received deltas and usage, then raises
        :class:`IncompleteStreamError` without DONE. A refusal or an error
        event raises without one.
        """
        system = "\n".join(
            message.content for message in request.messages if message.role == "system"
        )
        body: dict[str, Any] = {
            "model": self.model,
            # The wire carries the non-system roles verbatim (contract:
            # "system" | "user").
            "messages": [
                {"role": message.role, "content": message.content}
                for message in request.messages
                if message.role != "system"
            ],
            "max_tokens": request.max_tokens or DEFAULT_MAX_TOKENS,
            "stream": True,
        }
        if system:
            body["system"] = system
        temperature = (
            request.temperature if request.temperature is not None else self.temperature_default
        )
        if temperature is not None:
            body["temperature"] = temperature
        if request.response_schema is not None:
            body["output_format"] = {
                "type": "json_schema",
                "schema": request.response_schema,
            }
        headers = {"anthropic-version": ANTHROPIC_VERSION}
        if self.api_key:
            # The wire authenticates with its own header, not a bearer scheme;
            # a keyless local endpoint sends none, as on the openai-chat side.
            headers["x-api-key"] = self.api_key
        if request.response_schema is not None:
            headers["anthropic-beta"] = STRUCTURED_OUTPUTS_BETA

        input_tokens: int | None = None
        input_reported = False
        usage_yielded = False
        marker_seen = False

        def pending_usage() -> Usage | None:
            """The reported input count still owed before DONE or the raise."""
            nonlocal usage_yielded
            if usage_yielded or not input_reported:
                return None
            usage_yielded = True
            return Usage(input_tokens=input_tokens, output_tokens=None)

        budget = (
            self.request_timeout if self.request_timeout is not None else DEFAULT_REQUEST_TIMEOUT
        )
        deadline = monotonic() + budget
        failure: SafeRuntimeError | None = None
        client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.request_timeout if self.request_timeout is not None else TIMEOUT,
        )
        try:
            response_cm = client.stream("POST", "/messages", headers=headers, json=body)
            entered = False
            try:
                with attempt_budget(deadline):
                    response = await response_cm.__aenter__()
                entered = True
                if response.status_code >= 300:
                    raise _refusal(self.model, response.status_code)
                try:
                    lines = response.aiter_lines()
                    while True:
                        try:
                            with attempt_budget(deadline):
                                line = await anext(lines)
                        except StopAsyncIteration:
                            break
                        if not line.startswith("data:"):
                            # The ``event:`` lines repeat the payload's type;
                            # the payload is the one authority this parser needs.
                            continue
                        event = _parse_event(line)
                        kind = event.get("type")
                        if kind == "message_start":
                            start: dict[str, Any] = event.get("message") or {}
                            reported_start: dict[str, Any] = start.get("usage") or {}
                            reported_input = reported_start.get("input_tokens")
                            input_reported = reported_input is not None
                            input_tokens = _sanitize_reported(
                                reported_input, self.model, "input_tokens"
                            )
                        elif kind == "content_block_delta":
                            delta: dict[str, Any] = event.get("delta") or {}
                            text = delta.get("text")
                            if delta.get("type") == "text_delta" and isinstance(text, str):
                                yield Delta(text=text)
                        elif kind == "message_delta":
                            reported_delta: dict[str, Any] = event.get("usage") or {}
                            reported_output = reported_delta.get("output_tokens")
                            output = _sanitize_reported(
                                reported_output, self.model, "output_tokens"
                            )
                            if reported_output is not None and not usage_yielded:
                                usage_yielded = True
                                yield Usage(
                                    input_tokens=input_tokens,
                                    output_tokens=output,
                                )
                        elif kind == "message_stop":
                            marker_seen = True
                            break
                        elif kind == "error":
                            raise _stream_error(self.model, event)
                except Exception, asyncio.CancelledError:
                    pending = pending_usage()
                    if pending is not None:
                        yield pending
                    raise
            finally:
                with CancelScope(shield=True):
                    if entered:
                        await response_cm.__aexit__(None, None, None)
        except httpx.TimeoutException:
            failure = ProviderTimeoutError()
        except httpx.HTTPError:
            failure = SafeRuntimeError("the provider could not be reached")
        except ValueError, TypeError, KeyError, AttributeError:
            failure = SafeRuntimeError("the provider answered malformed stream data")
        finally:
            with CancelScope(shield=True):
                await client.aclose()
        if failure is not None:
            pending = pending_usage()
            if pending is not None:
                yield pending
            raise failure from None
        pending = pending_usage()
        if pending is not None:
            yield pending
        if not marker_seen:
            raise IncompleteStreamError
        # Exactly one terminal event, only after the wire's own message_stop.
        yield DONE

    async def list_models(self) -> list[str]:
        """List the models the configured endpoint offers.

        The fetch and its credential gate are the shared helper's
        (:func:`app.kernel.llm.discovery.fetch_model_ids`); this adapter
        contributes the credential header its wire authenticates with and
        the version header every request to the Messages wire carries.
        """
        return await fetch_model_ids(
            endpoint=self.base_url,
            models_url=self.models_url,
            api_key=self.api_key,
            credential_headers={"x-api-key": self.api_key} if self.api_key else {},
            protocol_headers={"anthropic-version": ANTHROPIC_VERSION},
        )
