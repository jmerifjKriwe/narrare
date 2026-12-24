"""Structured answers: ask schema-bound, repair the reply, retry once, then raise.

The helper is capability-neutral: the caller supplies the schema the provider
must honour and a ``parse`` function that turns the answer into whatever shape
it wants — the module knows nothing about that shape. It tries the answer
through ``parse``, then its repaired form once without another provider call,
and retries the provider exactly once with the parse reason. If that second
answer is unreadable too, it raises ``MalformedAnswerError`` whose message is
the reason.

Every call, the retry included, carries its own attempt identifier generated
before the provider call and the resolved output limit (or the safe default
when none is supplied). Every attempt — including one whose provider raised —
goes through the caller's audit callback, which books it durably; a failed
job therefore still leaves every attempt it made in the audit.
"""

from dataclasses import dataclass
from time import monotonic
from typing import TYPE_CHECKING, cast
from uuid import UUID, uuid4

from json_repair import repair_json

from app.kernel.llm.contract import CompletionRequest, Delta, Message, TextProvider, Usage
from app.kernel.llm.models import DEFAULT_MAX_TOKENS

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


_UNREAD = object()
"""Marks a failed read. ``None`` is a legitimate ``T`` (``parse=loads`` on ``"null"``)."""


class MalformedAnswerError(ValueError):
    """The provider's answer is not the JSON the caller asked for.

    The reason travels as the exception's message; the caller decides where it
    lands — knowledge writes it to ``Job.error``, so the user reads what the
    model sent rather than "the job failed".
    """


@dataclass(frozen=True)
class AuditedCall:
    """One provider attempt as the handler audits it: what was asked, what came back.

    ``attempt_id`` is the stable identifier generated before this attempt's
    provider call, so a durable booking is idempotent under it. ``parse_error``
    is the reason this attempt's answer could not be read (``None`` when it
    parsed): the caller's audit row tells each attempt's own outcome instead of
    borrowing the turn's final one. ``failure`` is the exception the provider
    raised during this attempt, if any, and ``failure_text`` its class-and-message
    spelling; an attempt the provider raised on carries an empty answer.
    """

    prompt: str
    answer: str
    latency_ms: int
    usage: Usage | None
    attempt_id: UUID
    parse_error: str | None = None
    failure: BaseException | None = None

    @property
    def failure_text(self) -> str | None:
        """The failure's class and message, matching the API's failure spelling."""
        if self.failure is None:
            return None
        message = str(self.failure)
        if not message:
            return type(self.failure).__name__
        return f"{type(self.failure).__name__}: {message}"


async def _ask(provider: TextProvider, request: CompletionRequest) -> tuple[str, Usage | None]:
    """Run one streaming call to its end and report its answer and usage."""
    pieces: list[str] = []
    usage: Usage | None = None
    async for event in provider.stream(request):
        if isinstance(event, Delta):
            pieces.append(event.text)
        elif isinstance(event, Usage):
            usage = event
    return "".join(pieces), usage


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


async def ask_structured[T](
    provider: TextProvider,
    prompt: str,
    *,
    schema: dict[str, object],
    parse: Callable[[str], T],
    audit: Callable[[AuditedCall], Awaitable[None]],
    max_tokens: int | None = None,
) -> T:
    """Ask for a schema-bound answer; repair, retry once, then raise the reason.

    ``parse`` raises ``ValueError`` with a message a writer can act on; that
    message is what the retry sends back and what ``MalformedAnswerError``
    carries when even the retry cannot be read. ``max_tokens`` is the task's
    resolved output reservation; when absent the safe default applies so no
    structured call is ever unbounded. Both requests carry that same limit and
    each gets its own attempt UUID before its provider call.
    """
    limit = max_tokens if max_tokens is not None else DEFAULT_MAX_TOKENS
    first_id = uuid4()
    first = CompletionRequest(
        messages=(Message("user", prompt),),
        max_tokens=limit,
        response_schema=schema,
    )
    started = monotonic()
    try:
        answer, usage = await _ask(provider, first)
    except Exception as failure:
        await audit(
            AuditedCall(
                prompt=prompt,
                answer="",
                latency_ms=round((monotonic() - started) * 1000),
                usage=None,
                attempt_id=first_id,
                failure=failure,
            )
        )
        raise
    latency_ms = round((monotonic() - started) * 1000)
    parsed, reason = _read(answer, parse)
    # The row is audited after the attempt's own read, so it carries whether
    # THIS answer parsed — a malformed attempt beside a raising retry keeps
    # its extraction failure instead of the retry's provider error.
    await audit(
        AuditedCall(
            prompt=prompt,
            answer=answer,
            latency_ms=latency_ms,
            usage=usage,
            attempt_id=first_id,
            parse_error=reason or None,
        )
    )
    if parsed is not _UNREAD:
        return cast("T", parsed)

    correction = (
        f"The previous answer was invalid: {reason}. "
        "Answer again with the JSON only, no prose and no code fences."
    )
    retry_prompt = f"{prompt}\n\n{correction}"
    retry_id = uuid4()
    retry = CompletionRequest(
        messages=(Message("user", prompt), Message("user", correction)),
        max_tokens=limit,
        response_schema=schema,
    )
    started = monotonic()
    try:
        answer, usage = await _ask(provider, retry)
    except Exception as failure:
        await audit(
            AuditedCall(
                prompt=retry_prompt,
                answer="",
                latency_ms=round((monotonic() - started) * 1000),
                usage=None,
                attempt_id=retry_id,
                failure=failure,
            )
        )
        raise
    latency_ms = round((monotonic() - started) * 1000)
    parsed, reason = _read(answer, parse)
    await audit(
        AuditedCall(
            prompt=retry_prompt,
            answer=answer,
            latency_ms=latency_ms,
            usage=usage,
            attempt_id=retry_id,
            parse_error=reason or None,
        )
    )
    if parsed is not _UNREAD:
        return cast("T", parsed)
    raise MalformedAnswerError(reason)
