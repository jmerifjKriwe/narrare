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
from typing import TYPE_CHECKING, NotRequired, TypedDict, Unpack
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
    safe_failure_detail,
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


class CallFields(TypedDict):
    """The audit row's keyword fields, shared by both writers and their callers.

    ``attempt_id`` is named separately: :func:`book_call` requires it and
    :func:`record_call` generates one when it is absent.
    """

    user_id: UUID
    task_key: str
    provider_kind: str
    model: str
    latency_ms: int
    status: str
    prompt_text: str
    response_text: str
    input_tokens: NotRequired[int | None]
    output_tokens: NotRequired[int | None]
    novel_id: NotRequired[UUID | None]
    prompt_key: NotRequired[str | None]
    job_id: NotRequired[UUID | None]
    run_id: NotRequired[UUID | None]
    error: NotRequired[str | None]
    error_code: NotRequired[str | None]
    profile_id: NotRequired[UUID | None]
    base_url: NotRequired[str | None]
    kind: NotRequired[str | None]
    info: NotRequired[ModelInfo | None]


def _call_values(attempt_id: UUID, fields: CallFields) -> dict[str, object]:
    """The LlmCall column values one attempt's fields spell, cost included."""
    prompt_text, prompt_clipped = _capped(fields["prompt_text"])
    response_text, response_clipped = _capped(fields["response_text"])
    input_tokens = fields.get("input_tokens")
    output_tokens = fields.get("output_tokens")
    return {
        "id": attempt_id,
        "user_id": fields["user_id"],
        "task_key": fields["task_key"],
        "provider_kind": fields["provider_kind"],
        "model": fields["model"],
        "latency_ms": fields["latency_ms"],
        "status": fields["status"],
        "prompt_text": prompt_text,
        "response_text": response_text,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "novel_id": fields.get("novel_id"),
        "prompt_key": fields.get("prompt_key"),
        "job_id": fields.get("job_id"),
        "run_id": fields.get("run_id"),
        "error": fields.get("error"),
        "error_code": fields.get("error_code"),
        "truncated": prompt_clipped or response_clipped,
        "profile_id": fields.get("profile_id"),
        "cost_usd": compute_cost(
            fields.get("info"),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            base_url=fields.get("base_url"),
            kind=fields.get("kind"),
        ),
    }


async def record_call(
    session: AsyncSession,
    *,
    attempt_id: UUID | None = None,
    **fields: Unpack[CallFields],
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
    values = _call_values(attempt_id if attempt_id is not None else uuid4(), fields)
    session.add(LlmCall(**values))


async def book_call(
    *,
    attempt_id: UUID,
    **fields: Unpack[CallFields],
) -> None:
    """Book one provider attempt durably in its own shielded short transaction.

    ``attempt_id`` is the stable identifier generated before the call: the
    primary key under ``ON CONFLICT (id) DO NOTHING``, so booking the same
    attempt twice leaves one row and a new attempt gets a new UUID. A failed
    insert is logged under ``task_key``, never raised; absent tokens stay NULL.
    """
    values = _call_values(attempt_id, fields)
    values["created_at"] = datetime.now(UTC)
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
            logger.exception("%s audit failed", fields["task_key"])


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
        # the row must not claim ok while carrying an error text — safe text only.
        status = ERROR
        error = safe_failure_detail(failure) or type(failure).__name__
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
