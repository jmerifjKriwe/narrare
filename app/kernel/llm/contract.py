"""The provider boundary: what an entry offers, real or fake.

One method streams the completion. The other two let the kernel report what a
configured entry is and what it still needs, so a half-configured real provider
fails at startup instead of with the first prompt. The two typed failures — a
missing model, a refused credential — are what a refusal a user can act on
becomes; every other endpoint failure propagates unclassified.
"""

import re
from asyncio import CancelledError
from collections.abc import AsyncIterator  # noqa: TC003
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Protocol

from app.kernel.errors import DomainError, ErrorCode, SafeError, SafeRuntimeError, safe_error_text
from app.kernel.llm.execution.policy import AttemptObserver  # noqa: TC001  runtime: inspect.signature(provider.stream) reads the annotation

SOURCE_PREFIX = "SOURCE: "
"""A prompt that wants its answer to quote a supplied passage marks it with this
prefix, one passage per line. The fake reads it; a real provider reads the
sentence above it. The marker is a kernel constant because the prompt builder
and the providers must agree on it and live in different trees."""

PURPOSE_PREFIX = "PURPOSE: "
"""A prompt that asks for a machine-checked answer shape declares its purpose
with this prefix, one marked line naming it. The fake reads the line and
derives the answer that purpose contracts; a real provider reads it as part
of the instruction. A kernel constant for the same reason the source marker
is: prompt builders and providers must agree on it and live in different
trees."""

PURPOSE_INTERVIEW = "entity-interview"
"""The interview prompt's purpose: a turn-based conversation that proposes an entity.

The template declares it, the interview's contract requires it, and the fake
dispatches on it — the one line that tells an interview from any other prompt.
"""

PURPOSE_FREE_CHAT = "free-chat"
"""The free chat's purpose: a conversational answer from the sources and the transcript.

Like the interview's, the template declares it on its first line, the free
chat's contract requires it, and the fake dispatches on it — onto the prose
path, never a structured shape.
"""

PURPOSE_REWRITE = "rewrite-passage"
"""The rewrite prompt's purpose: return the passage rewritten, nothing else.

Like the free chat's, the prompt declares it on its marked line, the rewrite
contract requires it, and the fake dispatches on it — onto a deterministic
altered passage, never a structured shape. The builder chose the purpose
marker over ``response_schema``: the answer is canonical prose text, and a
JSON envelope would make every provider invent escaping the diff then has
to undo byte-exactly.
"""

TYPE_PREFIX = "TYPE: "
SLOTS_PREFIX = "SLOTS: "
RELATIONS_PREFIX = "RELATIONS: "
TURNS_PREFIX = "TURNS:"
ROSTER_PREFIX = "ROSTER:"
REQUEST_PREFIX = "REQUEST: "
USER_PREFIX = "USER: "
ASSISTANT_PREFIX = "ASSISTANT: "
"""The interview's machine markers: the kernel-fed variables on their own lines.

The template renders each variable behind its marker, the interview's contract
requires every prefix in a saved re-voice, and the fake reads exactly these
lines — ``SLOTS:`` and ``RELATIONS:`` carry JSON, ``TURNS:`` and ``ROSTER:``
head one line per turn or entity, and ``REQUEST:`` names the writer's act. They
live beside ``PURPOSE_PREFIX`` and ``SOURCE_PREFIX`` because the template, the
contract check and the fake all read them.
"""

INTERVIEW_MARKERS: tuple[str, ...] = (
    TYPE_PREFIX,
    SLOTS_PREFIX,
    RELATIONS_PREFIX,
    TURNS_PREFIX,
    ROSTER_PREFIX,
    REQUEST_PREFIX,
)
"""The marker prefixes every interview render must carry, in the template's order."""

_LINE_BREAK_RUN = re.compile(r"[\r\n\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]+")
"""Every run of characters ``str.splitlines()`` treats as a line boundary.

The set is the documented one, not a guess: line feed, carriage return, line
tabulation (``\\v``), form feed (``\\f``), file/group/record separator, next
line, line separator and paragraph separator. Checked against the interpreter
itself — every other code point leaves ``str.splitlines()`` with one line.
"""


def single_line(text: str) -> str:
    """One turn as exactly one line: every run of breaks becomes a space, ends stripped.

    The interview's rendering invariant. A turn is rendered as its ``USER:`` or
    ``ASSISTANT:`` prefix plus this function's result, so a writer's text can
    never begin a line — and a line that looks like a machine marker is then
    always the template's own, whatever its order.

    Collapses exactly what ``str.splitlines()`` treats as a line boundary —
    ``\\n``, ``\\r``, ``\\r\\n``, ``\\v`` (``\\x0b``), ``\\f`` (``\\x0c``),
    ``\\x1c``, ``\\x1d``, ``\\x1e``, ``\\x85``, ``\\u2028`` and ``\\u2029`` —
    because the fake reads the prompt with ``splitlines()``. Ordinary spaces and
    tabs stay untouched, and the ends are stripped.
    """
    return _LINE_BREAK_RUN.sub(" ", text).strip()


@dataclass(frozen=True)
class Message:
    """One turn of the conversation. The builders send a single user turn
    today; the shape leaves room for a system turn without another swap."""

    role: str  # "system" | "user"
    content: str


@dataclass(frozen=True)
class CompletionRequest:
    """What a consumer asks of the provider: the conversation and its limits.

    ``temperature``, ``max_tokens`` and ``response_schema`` travel to a real
    endpoint only when set — a local server that rejects an unknown field
    still receives the request a plain prompt always sent.
    """

    messages: tuple[Message, ...]
    temperature: float | None = None
    max_tokens: int | None = None
    response_schema: dict[str, object] | None = None

    @classmethod
    def user(cls, prompt: str, *, max_tokens: int | None = None) -> CompletionRequest:
        """The one-turn request every consumer builds today, with an optional limit."""
        return cls(
            messages=(Message(role="user", content=prompt),),
            max_tokens=max_tokens,
        )


@dataclass(frozen=True)
class Delta:
    """One piece of the answer, in order."""

    text: str


@dataclass(frozen=True)
class Usage:
    """The token counts the provider reports for the call.

    A count the provider did not report stays ``None`` (unknown), never 0.
    """

    # nosemgrep
    input_tokens: int | None
    # nosemgrep
    output_tokens: int | None


MAX_TOKEN_COUNT: Final = 2**63 - 1
"""The largest token count the usage storage can hold.

Every column that stores a reported count is a ``BigInteger``, so a count
above this bound cannot be booked anywhere it lands. The bound sits far
above any real per-call count; a reported value beyond it is provider
garbage, never a measurement to store or price.
"""


def sane_token_count(value: object) -> int | None:
    """The reported count when storage can hold it, else unknown (``None``).

    ``None`` — the provider reported nothing — stays ``None``. A bool is
    not a count, and neither is a negative or out-of-range int: those
    degrade to unknown exactly like an unreported count, so no consumer
    downstream has to re-derive the bound.
    """
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_TOKEN_COUNT:
        return value
    return None


@dataclass(frozen=True)
class Done:
    """The terminal event: nothing follows it, whatever the wire said."""


DONE = Done()
"""The singleton terminal event, so ``is DONE`` identifies it."""

DEFAULT_REQUEST_TIMEOUT: Final = 300.0
"""The shared default total budget for one provider attempt in seconds.

The same 300 s read bound both adapters carried before the attempt-wide budget:
a profile's ``request_timeout`` overrides it, and when unset this bound covers
the whole attempt — connect, response headers and every streamed chunk.
"""


class CompletionReason(StrEnum):
    """Why one provider attempt's stream ended; internal, never persisted.

    ``MARKER`` is the provider's own completion marker arriving (the wire's
    ``[DONE]`` or ``message_stop``); ``EOF`` is input ending without it;
    ``ABORTED`` is a consumer closing or cancelling the stream; ``TIME_BUDGET``
    is the attempt's wall-clock budget expiring.
    """

    MARKER = "marker"
    EOF = "eof"
    ABORTED = "aborted"
    TIME_BUDGET = "time-budget"


class IncompleteStreamError(SafeRuntimeError):
    """The provider stream ended at EOF without its completion marker."""

    reason: Final = CompletionReason.EOF

    def __init__(self) -> None:
        super().__init__("the provider stream ended before its completion marker")


class ProviderTimeoutError(SafeRuntimeError):
    """A transport wait (connect or read) timed out before the total budget did."""

    def __init__(self) -> None:
        super().__init__("the provider call timed out")


class StreamTimeBudgetError(SafeRuntimeError):
    """The provider attempt exhausted its total wall-clock budget."""

    reason: Final = CompletionReason.TIME_BUDGET

    def __init__(self) -> None:
        super().__init__("the provider call timed out (time budget exceeded)")


type CompletionEvent = Delta | Usage | Done


class ModelNotFoundError(SafeError, RuntimeError):
    """The endpoint answered "no such model": the configured name does not exist there.

    ``model`` carries the asked-for string, so a message can name the row to
    fix. Both adapters raise it — the openai-chat adapter from the SDK's 404,
    the anthropic adapter from the wire's 404/``not_found_error`` — so the
    surfaces above name the mistake without knowing which vendor refused.
    Anything else an endpoint says stays an unclassified exception; the error
    frames (plan Task 8) are where codes become user-facing messages.
    """

    def __init__(self, model: str) -> None:
        super().__init__(f"the endpoint does not serve the model {model!r}")
        self.model = model


class ProviderAuthError(RuntimeError):
    """The endpoint refused the credential: the key is missing, wrong or expired.

    Both adapters raise it — the openai-chat adapter from the SDK's
    ``AuthenticationError``, the anthropic adapter from a 401 or the wire's
    ``authentication_error`` — so a refusal reads the same whichever vendor
    produced it.
    """


class ModelDiscoveryError(DomainError, RuntimeError):
    """The endpoint did not answer with a usable model list."""

    status = 502


class NoEndpointError(DomainError, RuntimeError):
    """This provider has no endpoint to list models from."""

    status = 409


class UnknownProviderKindError(ValueError):
    """A provider row carries a kind no adapter serves.

    Deliberately not a DomainError: request schemas reject unknown kinds at
    the HTTP boundary, so reaching a kernel construction site with one is an
    internal persistence or invariant corruption, not a client refusal.
    Inheriting from ValueError keeps existing callers that wrap ValueError
    working and lets an unhandled instance surface as a server fault.
    """


def error_code(failure: BaseException) -> ErrorCode:
    """The wire code a stream failure becomes: a member of the closed list, never prose.

    The typed failures and task cancellation map to their codes; anything else
    — an endpoint answering the wrong shape, a wire that died mid-frame — is
    unclassified by contract, so it rides as ``unknown`` and the surfaces say
    the one generic sentence.
    """
    if isinstance(failure, ModelNotFoundError):
        return ErrorCode.MODEL_NOT_FOUND
    if isinstance(failure, ProviderAuthError):
        return ErrorCode.PROVIDER_AUTH
    if isinstance(
        failure,
        IncompleteStreamError | ProviderTimeoutError | StreamTimeBudgetError | CancelledError,
    ):
        return ErrorCode.PROVIDER_ERROR
    return ErrorCode.UNKNOWN


def safe_failure_detail(failure: BaseException) -> str:
    """The display-and-log-safe sentence for a provider failure, or "" for a foreign one.

    The auth refusal is always the fixed sentence and every :class:`SafeError`
    keeps our own text; a foreign SDK or transport error yields "".
    """
    if isinstance(failure, ProviderAuthError):
        return "the endpoint refused the credential (401)"
    return safe_error_text(failure)


class TextProvider(Protocol):
    """What every entry offers, real or fake."""

    def describe(self) -> str:
        """One line for the startup log, naming what is configured."""
        ...

    def configuration_problems(self) -> list[str]:
        """What this entry needs but does not have; empty when it is ready."""
        ...

    def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Yield the completion's events: Delta pieces in order, one Usage, then DONE.

        ``observer`` receives the attempt's wire events when the provider
        reports them (its ``reports_wire_events`` says whether it does); a
        provider that does not, takes it and ignores it.
        """
        ...

    async def list_models(self) -> list[str]:
        """List the models the configured endpoint offers."""
        ...
