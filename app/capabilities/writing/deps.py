"""Writing dependency factories, split out of router.py: the session-
and user-bound service provider the route modules' `Depends` aliases read.
"""

from __future__ import annotations

from logging import getLogger
from typing import Annotated
from uuid import UUID

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.capabilities.writing.service import WritingService
from app.kernel.auth import current_user_id
from app.kernel.db.session import get_session

logger = getLogger("narrare")


SSE_HEADERS = {"Cache-Control": "no-cache"}


SessionDep = Annotated[AsyncSession, Depends(get_session)]


UserDep = Annotated[UUID, Depends(current_user_id)]


def _service(session: SessionDep, user_id: UserDep) -> WritingService:
    """Build the writing service with the request session and current owner."""
    return WritingService(session, user_id)


ServiceDep = Annotated[WritingService, Depends(_service)]
