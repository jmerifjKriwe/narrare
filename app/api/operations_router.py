"""The operations API: one read-only availability route.

The route delegates immediately to :func:`app.api.operations.availability`;
a None answer is the single 404 for an unknown, retired, uncheckable or
unmounted operation. The response carries the operation id, state and reason
only.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.operations import AvailabilityRead, availability
from app.kernel.auth import current_user_id
from app.kernel.db.session import get_session

router = APIRouter(prefix="/api/operations", tags=["operations"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[UUID, Depends(current_user_id)]


@router.get(
    "/{operation_id}/availability",
    response_model=AvailabilityRead,
    responses={
        404: {"description": "Unknown, retired or uncheckable operation"},
        422: {"description": "Missing or malformed novel_id"},
        500: {"description": "A server fault answers 500, with no body the client reads"},
    },
)
async def operation_availability(
    operation_id: str,
    request: Request,
    novel_id: UUID,
    session: SessionDep,
    user_id: UserDep,
) -> AvailabilityRead:
    """Answer whether the operation's check can run for the open novel.

    The operation must be declared with a check target and its bound route
    must be mounted; the target must belong to the requesting user; then one
    call to the existing model resolution answers ready or unavailable with
    an existing setup code. No key, destination, model name or internal
    message leaves the route.
    """
    answer = await availability(
        session,
        request.app,
        user_id=user_id,
        operation_id=operation_id,
        target_id=novel_id,
    )
    if answer is None:
        raise HTTPException(status_code=404, detail="operation not found")
    return AvailabilityRead(operation_id=operation_id, state=answer.state, reason=answer.reason)
