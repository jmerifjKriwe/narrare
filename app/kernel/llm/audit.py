"""The writers of the anonymous usage accounting and the attempt ledger.

``book_attempt`` books one provider attempt durably in its own shielded
short session: the opaque attempt UUID is inserted into ``llm_attempt_keys``
under ``ON CONFLICT DO NOTHING`` (a duplicate booking is a no-op), the
anonymous daily bucket is upserted additively, the profile's slim failure mark
is updated under a timestamp guard, and this user's expired ledger rows are
pruned. No
prompt, answer, error sentence, book, run, job or prompt-key fact can enter the
writer: its signature has no text or subject parameters.
"""

from collections.abc import AsyncGenerator, AsyncIterator  # noqa: TC003
from datetime import UTC, datetime, timedelta
from logging import getLogger
from time import monotonic
from typing import TYPE_CHECKING, cast
from uuid import UUID, uuid4

from anyio import CancelScope

from app.kernel.db.session import Session
from app.kernel.errors import ErrorCode
from app.kernel.llm.catalog import ModelInfo, compute_cost
from app.kernel.llm.contract import (
    CompletionEvent,
    CompletionReason,
    CompletionRequest,
    Done,
    IncompleteStreamError,
    ProviderTimeoutError,
    StreamTimeBudgetError,
    Usage,
    error_code,
    sane_token_count,
)
from app.kernel.llm.models import ERROR, OK
from app.kernel.llm.repositories import ProfileRepository, UsageAccountingRepository
from app.kernel.llm.resolution import ResolvedProvider  # noqa: TC001  audited_stream's parameter
from app.kernel.llm.structured import AttemptEvidence

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

logger = getLogger("narrare")

ATTEMPT_KEY_RETENTION_DAYS = 30
"""The opaque attempt-key ledger keeps a duplicate booking idempotent for 30
days; older keys of the booking user are pruned on every successful booking."""


async def book_attempt(
    *,
    attempt_id: UUID,
    user_id: UUID,
    task_key: str,
    provider_kind: str,
    model: str,
    latency_ms: int,
    status: str,
    error_code: str | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    profile_id: UUID | None = None,
    base_url: str | None = None,
    kind: str | None = None,
    info: ModelInfo | None = None,
) -> None:
    """Book one provider attempt durably in its own shielded short transaction.

    The attempt-identifier insert is the idempotency gate: a duplicate is
    committed as a no-op and touches neither bucket nor profile mark. A fresh
    attempt increments the anonymous daily bucket (unknown token/cost figures
    stay explicitly counted) and updates the profile's slim failure mark under
    the booking timestamp guard, then prunes expired ledger rows. Any failure
    is logged under ``task_key`` and swallowed; rollback removes all changes.
    """
    input_tokens = sane_token_count(input_tokens)
    output_tokens = sane_token_count(output_tokens)
    created_at = datetime.now(UTC)
    day = created_at.date()
    cost = compute_cost(
        info,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        base_url=base_url,
        kind=kind,
    )
    with CancelScope(shield=True):
        try:
            async with Session() as session:
                usage = UsageAccountingRepository(session, user_id)
                if not await usage.insert_attempt_key(attempt_id, created_at):
                    await session.rollback()
                    return
                await usage.add_daily_bucket(
                    day=day,
                    task_key=task_key,
                    provider_kind=provider_kind,
                    model=model,
                    errors=1 if status == ERROR else 0,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cost=cost,
                )
                if profile_id is not None:
                    marked_code = error_code if status == ERROR and error_code is not None else None
                    await ProfileRepository(session, user_id).mark_last_error(
                        profile_id, created_at=created_at, error_code=marked_code
                    )
                await usage.prune_expired_keys(
                    created_at - timedelta(days=ATTEMPT_KEY_RETENTION_DAYS)
                )
                await session.commit()
        except Exception:
            logger.exception("%s audit failed", task_key)


async def _close_provider_stream(provider_events: AsyncIterator[CompletionEvent]) -> None:
    """Close the inner provider generator explicitly, never leaving it to GC."""
    close = cast(
        "Callable[[], Awaitable[object]] | None",
        getattr(provider_events, "aclose", None),
    )
    if close is not None:
        await close()


async def audited_stream(
    resolved: ResolvedProvider,
    request: CompletionRequest,
    *,
    user_id: UUID,
    task_key: str,
    begin_attempt: Callable[[], Awaitable[UUID]] | None = None,
) -> AsyncGenerator[CompletionEvent]:
    """Yield the resolved provider's events and book the attempt however it ends.

    One finalizer for every streaming capability. An attempt UUID is generated
    before the provider call — or, when ``begin_attempt`` is given, is the one
    its callback returns right before the provider is entered, which then is
    this attempt's identity at the observer and the booking; a raising callback
    vetoes the send and nothing is booked. The shielded ``finally`` books the
    attempt through :func:`book_attempt` with the resolved facts, status, closed
    failure code and any usage reported before the end, unless the attempt ended
    before the provider was entered — a proven non-send; a provider that was
    entered books exactly as before, whatever its wire shows. ``ok`` names a provider that
    ended cleanly (a ``Done`` event after its completion marker); ``error``
    names a provider that raised, ended without ``Done``, or a consumer that
    walked away before either happened, with the closed wire code for the
    failure (``provider-error`` when a stream ends incomplete or is aborted).
    No prompt or response text is collected for storage; a failed booking is
    logged, never raised into a finished response.
    """
    # The admission seam: nothing awaits between the callback's answer and the
    # provider's first __anext__. A raise here vetoes the send and propagates
    # before anything exists to book.
    evidence = AttemptEvidence(uuid4() if begin_attempt is None else await begin_attempt())
    usage: Usage | None = None
    started = monotonic()
    status = ERROR
    code: str | None = None
    done = False
    reason: CompletionReason | None = None
    provider_events: AsyncIterator[CompletionEvent] | None = None
    try:
        provider_events = resolved.provider.stream(request, observer=evidence)
        evidence.enter()
        async for event in provider_events:
            if isinstance(event, Usage):
                usage = event
            elif isinstance(event, Done):
                # The terminal event by contract — the call ended cleanly even
                # if the consumer stops here instead of draining the generator.
                status = OK
                done = True
                reason = CompletionReason.MARKER
            yield event
        if not done:
            raise IncompleteStreamError
    except IncompleteStreamError as failure:
        status = ERROR
        code = str(error_code(failure))
        reason = failure.reason
        raise
    except StreamTimeBudgetError as failure:
        status = ERROR
        code = str(error_code(failure))
        reason = failure.reason
        raise
    except ProviderTimeoutError as failure:
        status = ERROR
        code = str(error_code(failure))
        reason = CompletionReason.TIME_BUDGET
        raise
    except Exception as failure:
        # A raise after a terminal event is a provider breaking its contract;
        # the row must not claim ok while carrying an error.
        status = ERROR
        code = str(error_code(failure))
        reason = None
        raise
    finally:
        if evidence.dispatch == "not_dispatched":
            # The attempt ended before the provider was entered: nothing was
            # sent, so there is no attempt to book and no stream to close.
            logger.debug("%s: stream attempt ended before the provider was entered", task_key)
        else:
            if provider_events is not None:
                with CancelScope(shield=True):
                    try:
                        await _close_provider_stream(provider_events)
                    except Exception:
                        logger.warning("%s: provider stream close failed", task_key)
            if status == ERROR and code is None:
                # A walk-away or cancellation before completion is still a failed
                # stream attempt: the profile mark names the closed provider code
                # rather than clearing to NULL.
                code = str(ErrorCode.PROVIDER_ERROR)
                reason = CompletionReason.ABORTED
            if reason is not None:
                logger.debug("%s: stream attempt ended (%s)", task_key, reason)
            else:
                logger.debug("%s: stream attempt failed (%s)", task_key, code)
            await book_attempt(
                attempt_id=evidence.attempt_id,
                user_id=user_id,
                task_key=task_key,
                provider_kind=resolved.kind,
                model=resolved.model,
                latency_ms=round((monotonic() - started) * 1000),
                status=status,
                error_code=code,
                input_tokens=usage.input_tokens if usage else None,
                output_tokens=usage.output_tokens if usage else None,
                profile_id=resolved.profile_id,
                base_url=resolved.base_url,
                kind=resolved.kind,
                info=resolved.info,
            )
