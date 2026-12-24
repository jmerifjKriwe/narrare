"""The writers of llm_calls (plan §3.4).

``record_call`` adds to the caller's session and never commits; ``book_call``
books one attempt durably in its own short session under the caller's stable
attempt UUID. The two text columns are capped at 64 KB with a truncated flag,
so a runaway prompt cannot bloat the audit while the row still proves the call.
"""

from collections.abc import AsyncGenerator  # noqa: TC003
from datetime import UTC, datetime
from logging import getLogger
from time import monotonic
from typing import TYPE_CHECKING
from uuid import uuid4

from anyio import CancelScope
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.kernel.db.session import Session
from app.kernel.llm.catalog import ModelInfo, compute_cost
from app.kernel.llm.contract import (
    CompletionEvent,
    CompletionRequest,
    Delta,
    Usage,
    error_code,
)
from app.kernel.llm.models import ERROR, OK, LlmCall
from app.kernel.llm.resolution import ResolvedProvider  # noqa: TC001  audited_stream's parameter

if TYPE_CHECKING:
    from uuid import UUID

logger = getLogger("narrare")

CAP = 65_536
"""The width of each text column: 64 KB of characters bounds the audit without
losing an ordinary prompt or answer."""


def _capped(text: str) -> tuple[str, bool]:
    """The text clipped to CAP, and whether it was clipped at all."""
    if len(text) <= CAP:
        return text, False
    return text[:CAP], True


async def record_call(
    session: AsyncSession,
    *,
    user_id: UUID,
    task_key: str,
    provider_kind: str,
    model: str,
    latency_ms: int,
    status: str,
    prompt_text: str,
    response_text: str,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    novel_id: UUID | None = None,
    prompt_key: str | None = None,
    job_id: UUID | None = None,
    run_id: UUID | None = None,
    error: str | None = None,
    error_code: str | None = None,
    profile_id: UUID | None = None,
    base_url: str | None = None,
    kind: str | None = None,
    info: ModelInfo | None = None,
    attempt_id: UUID | None = None,
) -> None:
    """Add one audit row on the caller's session; the caller's commit lands it.

    Prompt and response are each limited to 65,536 characters; ``truncated``
    is true if either was shortened. Text exactly at the limit is preserved.
    ``latency_ms`` is the caller's elapsed time in milliseconds; absent token
    counts remain NULL; ``attempt_id`` when given is the row's primary key.
    ``error_code`` is the closed wire code a failed call's contract failure
    maps to (:func:`app.kernel.llm.contract.error_code`), absent for a clean
    call. ``job_id`` and ``run_id`` name the lane's job and the run row the
    call rode when it rode one — values, no FK, like ``novel_id``; NULL for a
    call outside a job-driven run. This function neither flushes nor commits
    the session.

    The cost comes from the caller's facts: ``kind`` is the resolved kind (the
    fake tier is free whatever else is known), ``info`` is the catalog entry
    for the model (None when no tier reaches it) and ``base_url`` decides
    locality — a local endpoint is free, an unknown price stays NULL, never 0
    (the truth table, design D4).
    """
    prompt_text, prompt_clipped = _capped(prompt_text)
    response_text, response_clipped = _capped(response_text)
    session.add(
        LlmCall(
            id=attempt_id if attempt_id is not None else uuid4(),
            user_id=user_id,
            task_key=task_key,
            provider_kind=provider_kind,
            model=model,
            latency_ms=latency_ms,
            status=status,
            prompt_text=prompt_text,
            response_text=response_text,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            novel_id=novel_id,
            prompt_key=prompt_key,
            job_id=job_id,
            run_id=run_id,
            error=error,
            error_code=error_code,
            truncated=prompt_clipped or response_clipped,
            profile_id=profile_id,
            cost_usd=compute_cost(
                info,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                base_url=base_url,
                kind=kind,
            ),
        )
    )


async def book_call(
    *,
    attempt_id: UUID,
    user_id: UUID,
    task_key: str,
    provider_kind: str,
    model: str,
    latency_ms: int,
    status: str,
    prompt_text: str,
    response_text: str,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    novel_id: UUID | None = None,
    prompt_key: str | None = None,
    job_id: UUID | None = None,
    run_id: UUID | None = None,
    error: str | None = None,
    error_code: str | None = None,
    profile_id: UUID | None = None,
    base_url: str | None = None,
    kind: str | None = None,
    info: ModelInfo | None = None,
) -> None:
    """Book one provider attempt durably in its own shielded short transaction.

    ``attempt_id`` is the stable identifier generated before the call: the
    primary key under ``ON CONFLICT (id) DO NOTHING``, so booking the same
    attempt twice leaves one row and a new attempt gets a new UUID. A failed
    insert is logged under ``task_key``, never raised; absent tokens stay NULL.
    """
    prompt_text, prompt_clipped = _capped(prompt_text)
    response_text, response_clipped = _capped(response_text)
    values: dict[str, object] = {
        "id": attempt_id,
        "user_id": user_id,
        "task_key": task_key,
        "provider_kind": provider_kind,
        "model": model,
        "latency_ms": latency_ms,
        "status": status,
        "prompt_text": prompt_text,
        "response_text": response_text,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "novel_id": novel_id,
        "prompt_key": prompt_key,
        "job_id": job_id,
        "run_id": run_id,
        "error": error,
        "error_code": error_code,
        "truncated": prompt_clipped or response_clipped,
        "profile_id": profile_id,
        "cost_usd": compute_cost(
            info,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            base_url=base_url,
            kind=kind,
        ),
        "created_at": datetime.now(UTC),
    }
    with CancelScope(shield=True):
        try:
            async with Session() as session:
                await session.execute(
                    pg_insert(LlmCall)
                    .values(**values)
                    .on_conflict_do_nothing(index_elements=[LlmCall.id])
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
    novel_id: UUID | None = None,
    prompt_key: str | None = None,
) -> AsyncGenerator[CompletionEvent]:
    """Yield the resolved provider's events and audit the call however it ends.

    One finalizer for every streaming capability. The row names the resolved
    configuration — kind, model, profile id — and the prompt key the call
    rode when the caller names one (W8's live test), and prices the call
    from the same facts: the resolved kind (the fake tier is free), the
    catalog entry the resolution carried (``resolved.info``), the resolved
    endpoint deciding locality. It is written in a ``finally`` under a
    shielded cancel scope, so a disconnecting client or a cancelled task
    cannot take it with it; a failed audit is logged, never raised into a
    finished response (§3.4 — a log row, not user data).
    Status names the call, not the delivery: ``ok`` once the provider ended
    cleanly — a ``Done`` event, when the provider sends one, ends it — ``error``
    when the provider raised (the error text rides along, and the row carries
    the code the failure maps to, ``error_code``; NULL for a clean call), and
    ``error`` with "stream interrupted" and no code when the consumer went
    away before either happened — nothing failed that a code could name.
    The row lands before the caller yields its terminal frame — the audit's
    commit happens on the ``__anext__`` that ends or raises.
    """
    attempt_id = uuid4()
    pieces: list[str] = []
    usage: Usage | None = None
    started = monotonic()
    status = ERROR
    error: str | None = "stream interrupted"
    code: str | None = None
    try:
        async for event in resolved.provider.stream(request):
            if isinstance(event, Delta):
                pieces.append(event.text)
            elif isinstance(event, Usage):
                usage = event
            else:
                # The union is closed: the remaining event is Done, the
                # terminal event by contract — the call ended cleanly even if
                # the consumer stops here instead of draining the generator.
                status, error = OK, None
            yield event
    except Exception as failure:
        # A raise after a terminal event is a provider breaking its contract;
        # the row must not claim ok while carrying an error text.
        status = ERROR
        error = str(failure)
        code = error_code(failure)
        raise
    else:
        status, error = OK, None
    finally:
        await book_call(
            attempt_id=attempt_id,
            user_id=user_id,
            task_key=task_key,
            provider_kind=resolved.kind,
            model=resolved.model,
            latency_ms=round((monotonic() - started) * 1000),
            status=status,
            prompt_text="\n".join(message.content for message in request.messages),
            response_text="".join(pieces),
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
            novel_id=novel_id,
            prompt_key=prompt_key,
            error=error,
            error_code=code,
            profile_id=resolved.profile_id,
            base_url=resolved.base_url,
            kind=resolved.kind,
            info=resolved.info,
        )
