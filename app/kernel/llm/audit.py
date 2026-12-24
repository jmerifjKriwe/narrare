"""The writers of the anonymous usage accounting and the attempt ledger.

``book_attempt`` books one provider attempt durably in its own shielded
short session: the opaque attempt UUID is inserted into ``llm_attempt_keys``
under ``ON CONFLICT DO NOTHING`` (a duplicate booking is a no-op), the
anonymous daily bucket is upserted additively, the profile's slim failure mark
is updated under a timestamp guard, and expired ledger rows are pruned. No
prompt, answer, error sentence, book, run, job or prompt-key fact can enter the
writer: its signature has no text or subject parameters.
"""

from collections.abc import AsyncGenerator  # noqa: TC003
from datetime import UTC, datetime, timedelta
from logging import getLogger
from time import monotonic
from uuid import UUID, uuid4

from anyio import CancelScope
from sqlalchemy import delete, or_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.kernel.db.session import Session
from app.kernel.llm.catalog import ModelInfo, compute_cost
from app.kernel.llm.contract import (
    CompletionEvent,
    CompletionRequest,
    Delta,
    Usage,
    error_code,
)
from app.kernel.llm.models import ERROR, OK, LlmAttemptKey, LlmUsageDaily, ProviderProfile
from app.kernel.llm.resolution import ResolvedProvider  # noqa: TC001  audited_stream's parameter

logger = getLogger("narrare")

ATTEMPT_KEY_RETENTION_DAYS = 30
"""The opaque attempt-key ledger keeps a duplicate booking idempotent for 30
days; older keys are pruned on every successful booking."""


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
                inserted = await session.scalar(
                    pg_insert(LlmAttemptKey)
                    .values(attempt_id=attempt_id, user_id=user_id, created_at=created_at)
                    .on_conflict_do_nothing(index_elements=[LlmAttemptKey.attempt_id])
                    .returning(LlmAttemptKey.attempt_id)
                )
                if inserted is None:
                    await session.rollback()
                    return
                insert_bucket = pg_insert(LlmUsageDaily).values(
                    user_id=user_id,
                    day=day,
                    task_key=task_key,
                    provider_kind=provider_kind,
                    model=model,
                    calls=1,
                    errors=1 if status == ERROR else 0,
                    input_tokens=input_tokens if input_tokens is not None else 0,
                    input_tokens_unknown=1 if input_tokens is None else 0,
                    output_tokens=output_tokens if output_tokens is not None else 0,
                    output_tokens_unknown=1 if output_tokens is None else 0,
                    cost_usd=cost if cost is not None else 0.0,
                    priced_calls=1 if cost is not None else 0,
                )
                excluded = insert_bucket.excluded
                await session.execute(
                    insert_bucket.on_conflict_do_update(
                        index_elements=[
                            LlmUsageDaily.user_id,
                            LlmUsageDaily.day,
                            LlmUsageDaily.task_key,
                            LlmUsageDaily.provider_kind,
                            LlmUsageDaily.model,
                        ],
                        set_={
                            "calls": LlmUsageDaily.calls + excluded.calls,
                            "errors": LlmUsageDaily.errors + excluded.errors,
                            "input_tokens": LlmUsageDaily.input_tokens + excluded.input_tokens,
                            "input_tokens_unknown": (
                                LlmUsageDaily.input_tokens_unknown + excluded.input_tokens_unknown
                            ),
                            "output_tokens": LlmUsageDaily.output_tokens + excluded.output_tokens,
                            "output_tokens_unknown": (
                                LlmUsageDaily.output_tokens_unknown + excluded.output_tokens_unknown
                            ),
                            "cost_usd": LlmUsageDaily.cost_usd + excluded.cost_usd,
                            "priced_calls": LlmUsageDaily.priced_calls + excluded.priced_calls,
                        },
                    )
                )
                if profile_id is not None:
                    marked_code = error_code if status == ERROR and error_code is not None else None
                    await session.execute(
                        update(ProviderProfile)
                        .where(
                            ProviderProfile.id == profile_id,
                            ProviderProfile.user_id == user_id,
                            or_(
                                ProviderProfile.last_error_at.is_(None),
                                ProviderProfile.last_error_at <= created_at,
                            ),
                        )
                        .values(last_error_code=marked_code, last_error_at=created_at)
                    )
                await session.execute(
                    delete(LlmAttemptKey).where(
                        LlmAttemptKey.created_at
                        < created_at - timedelta(days=ATTEMPT_KEY_RETENTION_DAYS)
                    )
                )
                await session.commit()
        except Exception:
            logger.exception("%s audit failed", task_key)


async def audited_stream(
    resolved: ResolvedProvider,
    request: CompletionRequest,
    *,
    user_id: UUID,
    task_key: str,
) -> AsyncGenerator[CompletionEvent]:
    """Yield the resolved provider's events and book the attempt however it ends.

    One finalizer for every streaming capability. An attempt UUID is generated
    before the provider call; the shielded ``finally`` books it through
    :func:`book_attempt` with the resolved facts, status, closed failure code
    and any usage reported before the end. ``ok`` names a provider that
    ended cleanly (a ``Done`` event); ``error`` names a provider that
    raised or a consumer that walked away before either happened, with the
    closed wire code for a raise and no code for a walk-away. No prompt or
    response text is collected for storage; a failed booking is logged, never
    raised into a finished response.
    """
    attempt_id = uuid4()
    usage: Usage | None = None
    started = monotonic()
    status = ERROR
    code: str | None = None
    try:
        async for event in resolved.provider.stream(request):
            if isinstance(event, Usage):
                usage = event
            elif not isinstance(event, Delta):
                # The union is closed: the remaining event is Done, the
                # terminal event by contract — the call ended cleanly even if
                # the consumer stops here instead of draining the generator.
                status = OK
            yield event
    except Exception as failure:
        # A raise after a terminal event is a provider breaking its contract;
        # the row must not claim ok while carrying an error.
        status = ERROR
        code = str(error_code(failure))
        raise
    finally:
        await book_attempt(
            attempt_id=attempt_id,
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
