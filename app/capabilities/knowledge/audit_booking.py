"""Shared booking and run-usage accumulation for one structured knowledge attempt.

Extraction and consistency both ask through :func:`ask_structured` and map
each :class:`AuditedCall` to one anonymous bucket booking and one
``AttemptUsage`` in the handler's run accumulator. The outcome, closed error
code and token mapping is written once here; no prompt, answer, book, job or
run identifier is passed to the accounting.
"""

from typing import TYPE_CHECKING

from app.capabilities.knowledge.usage_snapshot import AttemptUsage
from app.kernel.errors import ErrorCode
from app.kernel.llm.audit import book_attempt
from app.kernel.llm.contract import error_code, sane_token_count
from app.kernel.llm.usage import attempt_cost

if TYPE_CHECKING:
    from uuid import UUID

    from app.capabilities.knowledge.usage_snapshot import RunUsageAccumulator
    from app.kernel.llm.resolution import ResolvedProvider
    from app.kernel.llm.structured import AuditedCall


async def book_audited_call(
    call: AuditedCall,
    resolved: ResolvedProvider,
    *,
    user_id: UUID,
    task_key: str,
    accumulator: RunUsageAccumulator,
) -> None:
    """Book one structured attempt and add its usage to the run accumulator.

    A raise carries the contract's closed error code; a malformed answer
    carries ``extraction-failed``; a clean attempt is ``ok``. Absent token
    counts stay NULL and unknown cost stays NULL in the snapshot. A proven
    non-send (``dispatch == "not_dispatched"``) books nothing and adds no usage:
    nothing left, so there is nothing to account.
    """
    if call.dispatch == "not_dispatched":
        return
    failed = call.failure is not None or call.parse_error is not None
    if call.failure is not None:
        code: str | None = str(error_code(call.failure))
    elif call.parse_error is not None:
        code = str(ErrorCode.EXTRACTION_FAILED)
    else:
        code = None
    input_tokens = sane_token_count(call.usage.input_tokens if call.usage else None)
    output_tokens = sane_token_count(call.usage.output_tokens if call.usage else None)
    cost = attempt_cost(resolved, input_tokens, output_tokens)
    accumulator.add(
        AttemptUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost,
            latency_ms=call.latency_ms,
            failed=failed,
        )
    )
    await book_attempt(
        attempt_id=call.attempt_id,
        user_id=user_id,
        task_key=task_key,
        provider_kind=resolved.kind,
        model=resolved.model,
        latency_ms=call.latency_ms,
        status="error" if failed else "ok",
        error_code=code,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        profile_id=resolved.profile_id,
        base_url=resolved.base_url,
        kind=resolved.kind,
        info=resolved.info,
    )
