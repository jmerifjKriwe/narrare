"""Shared booking of one structured knowledge attempt in the audit.

Extraction and consistency both ask through :func:`ask_structured` and map
each :class:`AuditedCall` to one durable ``llm_calls`` row. The outcome,
error code and token mapping is written once here; each caller names its task,
prompt key, novel, job and run. A failed attempt is booked in its own short
transaction so a later rollback of the job handler cannot erase it.
"""

from typing import TYPE_CHECKING

from app.kernel.errors import ErrorCode
from app.kernel.llm.audit import book_call
from app.kernel.llm.contract import error_code, safe_failure_detail

if TYPE_CHECKING:
    from uuid import UUID

    from app.kernel.llm.resolution import ResolvedProvider
    from app.kernel.llm.structured import AuditedCall


async def book_audited_call(
    call: AuditedCall,
    resolved: ResolvedProvider,
    *,
    user_id: UUID,
    task_key: str,
    prompt_key: str,
    novel_id: UUID,
    job_id: UUID,
    run_id: UUID,
) -> None:
    """Book one structured attempt durably with its outcome and usage.

    A raise carries a safe failure sentence and the contract's closed error
    code; a malformed answer carries the parse reason as ``extraction-failed``;
    a clean attempt is ``ok``. Absent token counts stay NULL.
    """
    failure = None
    if call.failure is not None:
        failure = safe_failure_detail(call.failure) or (
            f"the provider call failed ({type(call.failure).__name__})"
        )
    await book_call(
        attempt_id=call.attempt_id,
        user_id=user_id,
        task_key=task_key,
        provider_kind=resolved.kind,
        model=resolved.model,
        latency_ms=call.latency_ms,
        status="error" if failure is not None or call.parse_error is not None else "ok",
        prompt_text=call.prompt,
        response_text=call.answer,
        error=failure or call.parse_error,
        error_code=(
            str(error_code(call.failure))
            if call.failure is not None
            else ErrorCode.EXTRACTION_FAILED
            if call.parse_error is not None
            else None
        ),
        input_tokens=call.usage.input_tokens if call.usage else None,
        output_tokens=call.usage.output_tokens if call.usage else None,
        novel_id=novel_id,
        prompt_key=prompt_key,
        job_id=job_id,
        run_id=run_id,
        profile_id=resolved.profile_id,
        base_url=resolved.base_url,
        kind=resolved.kind,
        info=resolved.info,
    )
