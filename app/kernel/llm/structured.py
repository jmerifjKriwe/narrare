"""Structured answers: ask schema-bound, repair the reply, retry once, then raise.

The helper is capability-neutral: the caller supplies the schema the provider
must honour and a ``parse`` function that turns the answer into whatever shape
it wants — the module knows nothing about that shape. It tries the answer
through ``parse``, then its repaired form once without another provider call,
and retries the provider with the parse reason — as often as the retry policy
allows (``RETRY_POLICY.output_retries``: one corrective retry). If every answer
is unreadable, it raises ``MalformedAnswerError`` whose message is the reason.

Every call, the retry included, carries its own attempt identifier generated
before the provider call and the resolved output limit (or the safe default
when none is supplied). Every attempt — including one whose provider raised or
whose task was cancelled — goes through the caller's audit callback, which
books it durably; a failed or cancelled job therefore still leaves every
attempt it made in the audit, with any usage reported before the failure.

Each attempt also carries what it proves about its send (DispatchEvidence): one
observer (AttemptEvidence) is bound to the attempt's identity and handed to the
provider, and the audited call reports the closed state it left. Only a proven
non-send (``not_dispatched``) is cost-free; a legacy provider that reports
no wire events is booked exactly as before.
"""

from dataclasses import dataclass
from time import monotonic
from typing import TYPE_CHECKING, Literal, cast
from uuid import UUID, uuid4

from json_repair import repair_json

from app.kernel.errors import SafeError
from app.kernel.llm.contract import CompletionRequest, Delta, Message, TextProvider, Usage
from app.kernel.llm.execution.policy import RETRY_POLICY, AbortReason
from app.kernel.llm.models import DEFAULT_MAX_TOKENS

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


_UNREAD = object()
"""Marks a failed read. ``None`` is a legitimate ``T`` (``parse=loads`` on ``"null"``)."""

CORRECTION_REASON_LIMIT = 200
"""The most of a parse reason the retry correction echoes.

The plan builders reserve `CORRECTION_MESSAGE_ALLOWANCE` characters in the
input budget for a malformed-answer retry, so the reason must be bounded:
without it a long parse message could push the retry past the profile's
input room even though the retained prompt and source text are unchanged."""

_CORRECTION_PREFIX = "The previous answer was invalid: "
_CORRECTION_SUFFIX = ". Answer again with the JSON only, no prose and no code fences."

CORRECTION_MESSAGE_ALLOWANCE = (
    len(_CORRECTION_PREFIX) + CORRECTION_REASON_LIMIT + len(_CORRECTION_SUFFIX)
)
"""The longest correction message :func:`correction_message` can return."""


def correction_message(reason: str) -> str:
    """The retry's correction message, bounded to the reserved allowance."""
    bounded = (reason or "not the contracted JSON")[:CORRECTION_REASON_LIMIT]
    return f"{_CORRECTION_PREFIX}{bounded}{_CORRECTION_SUFFIX}"


class MalformedAnswerError(SafeError, ValueError):
    """The provider's answer is not the JSON the caller asked for.

    The reason travels as the exception's message; it is our own safe sentence
    naming the contract refusal, never the rejected answer's text. The caller
    decides where it lands — knowledge writes it to ``Job.error``, so the
    user reads why the job refused the answer rather than "the job failed".
    """


DispatchEvidence = Literal["not_dispatched", "dispatched", "unknown"]
"""What one attempt proves about its send. ``not_dispatched``: the attempt ended
before the provider was entered, so nothing left (a vetoed send never gets that
far). ``dispatched``: the observer saw the handoff marker. ``unknown``: everything
else — every legacy provider that reports no wire events included, since a
missing marker, an exception or a cancellation never prove a non-send."""


class AttemptEvidence:
    """One attempt's wire evidence as its observer reports it — in memory only.

    The kernel binds one to the attempt's identity, hands it to the provider as
    the attempt's observer and reads it back when the attempt ends. ``dispatch``
    is ``not_dispatched`` until the provider is entered (enter()), ``unknown`` from
    then on, and ``dispatched`` once the observer's ``dispatched()`` was seen. The
    terminal reports and the HTTP status are kept beside it; nothing here is
    persisted, and the caller observes completion through the stream result,
    never through this object.
    """

    def __init__(self, attempt_id: UUID) -> None:
        self.attempt_id = attempt_id
        self._entered = False
        self._dispatched = False
        self.response_status: int | None = None
        self.end: Literal["marker", "eof"] | None = None
        self.abort_reason: AbortReason | None = None

    def enter(self) -> None:
        """The provider is being entered: its first ``__anext__`` is invoked now."""
        self._entered = True

    @property
    def dispatch(self) -> DispatchEvidence:
        """The closed state the audited call reports."""
        if self._dispatched:
            return "dispatched"
        return "unknown" if self._entered else "not_dispatched"

    def dispatched(self) -> None:
        """The request left for the endpoint."""
        self._entered = True
        self._dispatched = True

    def response_received(self, status_code: int) -> None:
        """The endpoint answered with ``status_code``."""
        self.response_status = status_code

    def completed(self, end: Literal["marker", "eof"]) -> None:
        """The stream ended on the wire's completion marker or at EOF."""
        self.end = end

    def aborted(self, reason: AbortReason) -> None:
        """The attempt ended early, for ``reason``."""
        self.abort_reason = reason


@dataclass(frozen=True)
class AuditedCall:
    """One provider attempt as the handler audits it: its facts, never its text.

    ``attempt_id`` is the stable identifier generated before this attempt's
    provider call, so a durable booking is idempotent under it. ``latency_ms``
    and ``usage`` are the measured facts (unreported token counts stay
    ``None``). ``parse_error`` is the reason this attempt's answer could not
    be read (``None`` when it parsed); ``failure`` is the exception the provider
    raised (or cancellation) during this attempt, if any. ``dispatch`` is what the
    attempt proved about its send (DispatchEvidence), conservative by default.
    Prompt and answer text stay local to the provider request and parse path.
    """

    attempt_id: UUID
    latency_ms: int
    usage: Usage | None
    parse_error: str | None = None
    failure: BaseException | None = None
    dispatch: DispatchEvidence = "unknown"


async def _ask(
    provider: TextProvider,
    request: CompletionRequest,
    usage: list[Usage | None],
    observer: AttemptEvidence,
) -> str:
    """Run one streaming call to its end; ``usage`` keeps the last Usage reported.

    The box is written as events arrive, so a provider that raises after
    reporting usage still hands that partial usage to the caller's booking.
    ``observer`` is handed to the provider and marked entered right before its
    first ``__anext__``: a provider that raises before returning a stream was
    never entered, and its attempt proves a non-send.
    """
    pieces: list[str] = []
    events = provider.stream(request, observer=observer)
    observer.enter()
    async for event in events:
        if isinstance(event, Delta):
            pieces.append(event.text)
        elif isinstance(event, Usage):
            usage[0] = event
    return "".join(pieces)


def _read[T](answer: str, parse: Callable[[str], T]) -> tuple[T | object, str]:
    """Parse the answer, then its repair; report the reason the last attempt refused."""
    try:
        return parse(answer), ""
    except ValueError as error:
        reason = str(error) or "not the contracted JSON"
    repaired = repair_json(answer, return_objects=False)
    if repaired != answer:
        try:
            return parse(repaired), ""
        except ValueError as error:
            reason = str(error) or reason
    return _UNREAD, reason


async def _run_attempt[T](
    provider: TextProvider,
    request: CompletionRequest,
    *,
    parse: Callable[[str], T],
    audit: Callable[[AuditedCall], Awaitable[None]],
    observer: AttemptEvidence,
) -> tuple[T | object, str]:
    """Run one provider attempt and audit its failure or its answer.

    A raise or cancellation is audited with any usage reported first, then
    propagates unchanged; a returned answer is read and audited under THIS
    attempt's own outcome. Each audited call carries the dispatch evidence the
    observer collected.
    """
    observed: list[Usage | None] = [None]
    started = monotonic()
    try:
        answer = await _ask(provider, request, observed, observer)
    except BaseException as failure:
        await audit(
            AuditedCall(
                attempt_id=observer.attempt_id,
                latency_ms=round((monotonic() - started) * 1000),
                usage=observed[0],
                failure=failure,
                dispatch=observer.dispatch,
            )
        )
        raise
    usage = observed[0]
    latency_ms = round((monotonic() - started) * 1000)
    parsed, reason = _read(answer, parse)
    await audit(
        AuditedCall(
            attempt_id=observer.attempt_id,
            latency_ms=latency_ms,
            usage=usage,
            parse_error=reason or None,
            dispatch=observer.dispatch,
        )
    )
    return parsed, reason


async def ask_structured[T](
    provider: TextProvider,
    prompt: str,
    *,
    schema: dict[str, object],
    parse: Callable[[str], T],
    audit: Callable[[AuditedCall], Awaitable[None]],
    max_tokens: int | None = None,
    begin_attempt: Callable[[], Awaitable[UUID]] | None = None,
) -> T:
    """Ask for a schema-bound answer; repair, retry, then raise the reason.

    ``parse`` raises ``ValueError`` with a message a writer can act on; that
    message is what each retry sends back and what ``MalformedAnswerError``
    carries when the last attempt cannot be read either. The attempts are the
    policy's — the first call and ``RETRY_POLICY.output_retries`` corrective
    retries, one today. ``max_tokens`` is the task's resolved output
    reservation; when absent the safe default applies so no structured call is
    ever unbounded. Every request carries that same limit and gets its own
    attempt UUID before its provider call. An attempt's failure — cancellation
    included — is audited before it propagates unchanged, with any usage the
    provider reported first.

    ``begin_attempt``, when given, is awaited once per attempt right before the
    provider is entered — the first send and each corrective retry alike — and
    the UUID it returns is that attempt's identity everywhere: at the observer,
    in every audited call and at the booking. Without it a UUID is allocated in
    memory. A raise vetoes the send: no provider call, no audited call, and the
    exception propagates unchanged.
    """
    limit = max_tokens if max_tokens is not None else DEFAULT_MAX_TOKENS
    messages: tuple[Message, ...] = (Message("user", prompt),)
    reason = ""
    for attempt in range(1 + RETRY_POLICY.output_retries):
        if attempt > 0:
            messages = (*messages, Message("user", correction_message(reason)))
        request = CompletionRequest(messages=messages, max_tokens=limit, response_schema=schema)
        # The row is audited after the attempt's own read, so it carries whether
        # THIS answer parsed — a malformed attempt beside a raising retry keeps
        # its extraction failure instead of the retry's provider error.
        # The admission seam: nothing awaits between the callback's answer and
        # the provider's first __anext__.
        attempt_id = uuid4() if begin_attempt is None else await begin_attempt()
        parsed, reason = await _run_attempt(
            provider,
            request,
            parse=parse,
            audit=audit,
            observer=AttemptEvidence(attempt_id),
        )
        if parsed is not _UNREAD:
            return cast("T", parsed)
    raise MalformedAnswerError(reason)
