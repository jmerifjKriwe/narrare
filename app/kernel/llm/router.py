"""The one usage-summary endpoint: any surface reads model spend here.

Kernel machinery, not a capability's surface — the audit table is kernel
machinery and the read sits beside it, mounted beside the jobs router
(spec §9 D10 shape). The route answers the caller's own rows only: the
repository scope is structural, so another user's calls never appear.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BeforeValidator
from sqlalchemy.ext.asyncio import AsyncSession

from app.kernel.auth import current_user_id
from app.kernel.db.session import get_session
from app.kernel.llm.usage import UsageDays, UsageSummary, summarise

router = APIRouter(prefix="/api/llm-calls", tags=["llm-calls"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[UUID, Depends(current_user_id)]


_PERIODS = {"0": 0, "7": 7, "30": 30, "90": 90}


def _coerce_days(value: object) -> object:
    """Query values arrive as strings; the period vocabulary is integers.

    A literal-int query parameter refuses the raw string before any
    coercion, so the exact spellings of the vocabulary become the ints
    the literal then checks — anything else passes through to refuse.
    """
    if isinstance(value, str):
        return _PERIODS.get(value, value)
    return value


@router.get("/summary", response_model=UsageSummary)
async def get_usage_summary(
    session: SessionDep,
    user_id: UserDep,
    days: Annotated[UsageDays, BeforeValidator(_coerce_days), Query()] = 30,
) -> UsageSummary:
    """Return the caller's model-call totals and per-task spend for the period."""
    return await summarise(session, user_id, days=days)
