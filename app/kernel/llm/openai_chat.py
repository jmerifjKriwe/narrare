"""The openai-chat adapter: one streamed completion over the official SDK.

One shape covers OpenAI, OpenRouter, DeepSeek, Groq and local servers (Ollama,
llama.cpp, vLLM): they differ in base URL, model and key, not in protocol. A
vendor with a different protocol gets its own module next to this one.

The refusal path names the two mistakes a user can act on: a 401 becomes
:class:`~app.kernel.llm.contract.ProviderAuthError` and a 404 the
:class:`~app.kernel.llm.contract.ModelNotFoundError` carrying this provider's
model — the same two the anthropic adapter raises from the wire's own codes.
Anything else raises unclassified, exactly once — the client is built with
``max_retries=0``, as the hand-rolled client before it — the router turns the
raise into the stream's error frame, and the UI shows a message instead of an
answer that quietly stopped.

Wire semantics are the ones the deleted hand-rolled parser had: delta frames
in arrival order, one Usage when the server reports it (requested always —
without ``stream_options.include_usage`` the stream carries no token counts,
and the audit would have nothing to record), and one terminal DONE only after
the wire's own ``[DONE]`` line arrived. A stream ending at EOF without it
raises the typed incomplete failure after its deltas; the whole attempt is
bounded by one wall-clock budget that closes the transport and raises the
typed budget failure. Errors propagate without DONE.
"""

from collections.abc import AsyncIterator, Mapping  # noqa: TC003
from logging import getLogger
from os import environ
from time import monotonic
from typing import TYPE_CHECKING, Any, cast

import openai
from anyio import CancelScope
from openai import (  # nosemgrep
    AsyncOpenAI,
    AsyncStream,
    AuthenticationError,
    NotFoundError,
    Omit,
    Timeout,
    omit,
)
from openai.types.chat import ChatCompletionChunk

from app.kernel.errors import SafeRuntimeError
from app.kernel.llm.contract import (
    DEFAULT_REQUEST_TIMEOUT,
    DONE,
    CompletionEvent,
    CompletionRequest,
    Delta,
    IncompleteStreamError,
    ModelNotFoundError,
    ProviderAuthError,
    ProviderTimeoutError,
    StreamTimeBudgetError,
    Usage,
    sane_token_count,
)
from app.kernel.llm.discovery import fetch_model_ids
from app.kernel.llm.execution.policy import AttemptObserver  # noqa: TC001  runtime: inspect.signature(provider.stream) reads the annotation
from app.kernel.llm.streaming import attempt_budget
from app.kernel.vendor import needs_api_key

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


if TYPE_CHECKING:
    from openai.types.chat import ChatCompletionMessageParam  # nosemgrep
    from openai.types.chat.completion_create_params import ResponseFormat  # nosemgrep

DEFAULT_BASE_URL = "https://api.openai.com/v1"

TIMEOUT = Timeout(connect=10.0, read=DEFAULT_REQUEST_TIMEOUT, write=10.0, pool=10.0)
"""Reading waits: a completion streams for as long as the model takes.

``Timeout`` is the SDK's own re-export of its HTTP layer's type — the same
object it hands its client — so the split-second connect bound and the patient
read bound of the hand-rolled era both survive the swap, and the module stays
inside the SDK's public surface.
"""

_NO_KEY = "narrare-no-key-configured"
"""The placeholder a keyless endpoint needs: the SDK refuses an empty api_key
at construction because it cannot know this endpoint does not want one."""

_KEYLESS_HEADERS: Mapping[str, Omit] = {"Authorization": Omit()}
"""Per-request headers that drop the placeholder's Authorization header."""


class _ObservedStream(AsyncStream[ChatCompletionChunk]):
    """The SDK's decoded stream, noting whether the wire sent ``[DONE]``.

    The SDK's own ``AsyncStream`` consumes the marker and breaks silently;
    watching the decoded SSE events before that break is what tells a complete
    answer from a server or proxy that simply closed at EOF.
    """

    saw_done: bool = False

    async def _iter_events(self) -> AsyncIterator[Any]:  # pyright: ignore[reportPrivateUsage]
        async for sse in super()._iter_events():
            if sse.data.startswith("[DONE]"):
                self.saw_done = True
            yield sse


def _sdk_failure(failure: Exception) -> SafeRuntimeError:
    if isinstance(failure, openai.APITimeoutError):
        return ProviderTimeoutError()
    if isinstance(failure, openai.APIConnectionError):
        return SafeRuntimeError("the provider could not be reached")
    return SafeRuntimeError("the provider call failed")


def client_for(
    base_url: str, api_key: str, *, timeout: float | Timeout | None = None
) -> AsyncOpenAI:
    """One SDK client aimed at the endpoint, with the adapter's two invariants.

    ``max_retries=0`` preserves the raise-once error semantics, and a missing
    timeout keeps the reading-waits default of the hand-rolled era.
    """
    return AsyncOpenAI(
        base_url=base_url,
        api_key=api_key or _NO_KEY,
        max_retries=0,
        timeout=timeout,
    )


def keyless_headers(api_key: str) -> Mapping[str, Omit] | None:
    """The extra headers one request needs so a keyless endpoint stays keyless.

    ``None`` when a key is configured: the client's own Authorization header
    is correct. Without a key the placeholder would send ``Bearer
    narrare-no-key-configured``; the Omit drops the header instead, the way
    the hand-rolled client simply sent none.
    """
    return None if api_key else _KEYLESS_HEADERS


class OpenAIChatProvider:
    """Streams a chat completion from any OpenAI-shaped endpoint, over the SDK."""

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

        ``request_timeout`` is the SDK timeout for every call; ``temperature_default``
        applies only to requests that set no temperature of their own;
        ``models_url`` names the discovery list URL, the conventional
        ``{base_url}/models`` when unset.
        """
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.request_timeout = request_timeout
        self.temperature_default = temperature_default
        self.models_url = models_url

    @classmethod
    def from_environment(cls) -> OpenAIChatProvider:
        """The environment tier's factory: ``NARRE_LLM_*`` decides, semantics unchanged."""
        return cls(
            base_url=environ.get("NARRE_LLM_BASE_URL") or DEFAULT_BASE_URL,
            model=environ.get("NARRE_LLM_MODEL", ""),
            api_key=environ.get("NARRE_LLM_API_KEY", ""),
        )

    def describe(self) -> str:
        """Describe the configured model and endpoint without exposing the API key."""
        return f"openai-chat model={self.model or '(unset)'} base_url={self.base_url}"

    def configuration_problems(self) -> list[str]:
        """What this entry needs but does not have; empty when it is ready.

        The names are the environment tier's, whose provider this factory
        builds; a half-configured *profile* is the settings gate's to refuse
        with 422s naming its fields, not this method's to log at startup.
        """
        problems: list[str] = []
        if not self.model:
            problems.append("NARRE_LLM_MODEL is not set")
        if not self.api_key and needs_api_key(self.base_url):
            problems.append("NARRE_LLM_API_KEY is not set (a remote endpoint needs one)")
        return problems

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Stream text and reported usage, then DONE when the wire says [DONE].

        ``observer`` is accepted and ignored: this adapter reports no wire
        events. Messages retain their roles; optional completion settings travel only
        when set — the request's temperature over the configured default, and
        neither when both are absent. Usage is yielded only when the server
        reports it. The whole attempt — connect, headers and every chunk — is
        bounded by one wall-clock budget (the profile's ``request_timeout``
        or the shared default); expiry closes the transport and raises the
        typed budget error. The wire's ``[DONE]`` marker is observed: a stream
        that ends without it keeps its deltas and usage, then raises
        :class:`IncompleteStreamError` without DONE. Transport and parsing
        errors propagate without yielding DONE.
        """
        temperature = (
            request.temperature if request.temperature is not None else self.temperature_default
        )
        response_format: ResponseFormat | None = None
        if request.response_schema is not None:
            # The dict is the wire shape the hand-rolled client sent; the
            # SDK's param type is a TypedDict spelling of the same keys.
            response_format = cast(
                "ResponseFormat",
                {
                    "type": "json_schema",
                    "json_schema": {"name": "answer", "schema": request.response_schema},
                },
            )
        budget = (
            self.request_timeout if self.request_timeout is not None else DEFAULT_REQUEST_TIMEOUT
        )
        deadline = monotonic() + budget
        client = client_for(
            self.base_url,
            self.api_key,
            timeout=self.request_timeout if self.request_timeout is not None else TIMEOUT,
        )
        seen_done = False
        stream: _ObservedStream | None = None
        try:
            try:
                # Built inside the guard: the SDK wrapper creates its request
                # coroutine eagerly, and a guard that refuses first (an
                # expired budget) would leave that coroutine never awaited.
                with attempt_budget(deadline):
                    response_cm = client.chat.completions.with_streaming_response.create(
                        model=self.model,
                        # The wire carries the roles verbatim (contract: "system" |
                        # "user"); the cast states that contract over the SDK's literals.
                        messages=cast(
                            "list[ChatCompletionMessageParam]",
                            [
                                {"role": message.role, "content": message.content}
                                for message in request.messages
                            ],
                        ),
                        # Always: without it the stream carries no token counts, and
                        # the audit (plan §3.4) would have nothing to record.
                        stream=True,
                        stream_options={"include_usage": True},
                        temperature=temperature if temperature is not None else omit,
                        max_tokens=(request.max_tokens if request.max_tokens is not None else omit),
                        response_format=(response_format if response_format is not None else omit),
                        extra_headers=keyless_headers(self.api_key),
                    )
                    response = await response_cm.__aenter__()
                try:
                    with attempt_budget(deadline):
                        stream = await response.parse(to=_ObservedStream)
                    iterator = stream.__aiter__()
                    while True:
                        try:
                            with attempt_budget(deadline):
                                chunk = await anext(iterator)
                        except StopAsyncIteration:
                            break
                        if chunk.usage is not None:
                            # A usage frame yields its counts; the same frame's
                            # text deltas still follow below — both events yield,
                            # neither takes precedence. The SDK validates the
                            # types; an absurd magnitude still degrades to
                            # unknown here, with a warning.
                            yield Usage(
                                input_tokens=_sanitize_reported(
                                    chunk.usage.prompt_tokens, self.model, "input_tokens"
                                ),
                                output_tokens=_sanitize_reported(
                                    chunk.usage.completion_tokens, self.model, "output_tokens"
                                ),
                            )
                        for choice in chunk.choices:
                            content = choice.delta.content
                            if isinstance(content, str):
                                yield Delta(text=content)
                    seen_done = stream.saw_done
                finally:
                    with CancelScope(shield=True):
                        if stream is not None:
                            await stream.close()
                        await response_cm.__aexit__(None, None, None)
            except NotFoundError:
                raise ModelNotFoundError(self.model) from None
            except AuthenticationError:
                raise ProviderAuthError("the endpoint refused the credential (401)") from None
            except StreamTimeBudgetError:
                raise
            except openai.OpenAIError as failure:
                raise _sdk_failure(failure) from None
        finally:
            with CancelScope(shield=True):
                await client.close()
        if not seen_done:
            raise IncompleteStreamError
        # Exactly one terminal event, only after the wire's own [DONE] arrived.
        yield DONE

    async def list_models(self) -> list[str]:
        """List the models the configured endpoint offers.

        The fetch and its credential gate are the shared helper's
        (:func:`app.kernel.llm.discovery.fetch_model_ids`); this adapter
        contributes only the bearer credential its wire speaks.
        """
        return await fetch_model_ids(
            endpoint=self.base_url,
            models_url=self.models_url,
            api_key=self.api_key,
            credential_headers=(
                {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            ),
            protocol_headers={},
        )
