"""The interview session-lifecycle mixin, split out of interviews.py:
open, list, read and close over the shared base.
"""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from app.capabilities.chat.errors import InterviewNotFoundError, InterviewValidationError
from app.capabilities.chat.interview_base import (
    MODE_FREE_CHAT,
    MODE_KNOWLEDGE_ENTITY,
    SESSION_MODES,
    TRANSCRIPT_READ_LIMIT,
    InterviewServiceBase,
)
from app.capabilities.chat.models import AssistantSession  # noqa: TC001
from app.capabilities.chat.repository import SessionListRow  # noqa: TC001
from app.capabilities.chat.schemas import SessionCreate  # noqa: TC001
from app.kernel.contracts.models import ENTITY_TYPES
from app.kernel.errors import ErrorCode


class SessionMixin(InterviewServiceBase):
    async def open_session(self, payload: SessionCreate) -> AssistantSession:
        """Open an interview after checking the mode, its type and the novel."""
        if payload.mode == MODE_FREE_CHAT:
            # The free mode's boundary is the schema's: entity type and target
            # stay null (a set value never validates), so only the novel's
            # ownership is checked here — the same absent 404 as the entity
            # branch, and the proposal stays null.
            if not await self.novels.exists(payload.novel_id):
                raise InterviewNotFoundError(f"novel {payload.novel_id} is absent or not yours")
            session = await self.sessions.create(payload.novel_id, payload.mode, None, None)
            await self.session.commit()
            return session
        if payload.mode != MODE_KNOWLEDGE_ENTITY:
            raise InterviewValidationError(
                ErrorCode.MODE_UNKNOWN,
                f"mode {payload.mode!r} is not {MODE_KNOWLEDGE_ENTITY!r}",
            )
        entity_type = payload.entity_type.strip() if payload.entity_type else None
        if not entity_type:
            raise InterviewValidationError(
                ErrorCode.ENTITY_TYPE_REQUIRED, "the entity interview needs an entity type"
            )
        if entity_type not in ENTITY_TYPES:
            raise InterviewValidationError(
                ErrorCode.ENTITY_TYPE_UNKNOWN,
                f"the entity type {entity_type!r} is not one of {'|'.join(ENTITY_TYPES)}",
            )
        if not await self.novels.exists(payload.novel_id):
            raise InterviewNotFoundError(f"novel {payload.novel_id} is absent or not yours")
        if payload.target_id is not None and not await self.roster.owns_entity(
            payload.novel_id, payload.target_id
        ):
            # The target is a stored reference, so it is checked like the
            # novel: absent, another user's and another novel's answer one 404
            # with one body, the id never quoted back.
            raise InterviewNotFoundError("the target is absent or not yours in this novel")
        session = await self.sessions.create(
            payload.novel_id, payload.mode, entity_type, payload.target_id
        )
        await self.session.commit()
        return session

    async def list_sessions(self, novel_id: UUID, mode: str | None = None) -> list[SessionListRow]:
        """The user's sessions in the novel: open first, then closed, newest first.

        ``mode`` narrows the list to one mode's rows; an unknown mode is the
        coded 422, refused before the novel is looked up — the vocabulary
        check needs no ownership fact. No mode lists every mode's rows, as
        before.
        """
        if mode is not None and mode not in SESSION_MODES:
            raise InterviewValidationError(
                ErrorCode.MODE_UNKNOWN,
                f"mode {mode!r} is not {MODE_KNOWLEDGE_ENTITY!r} or {MODE_FREE_CHAT!r}",
            )
        if not await self.novels.exists(novel_id):
            raise InterviewNotFoundError(f"novel {novel_id} is absent or not yours")
        return await self.sessions.list_for_novel(novel_id, mode)

    async def read_session(self, session_id: UUID) -> AssistantSession:
        """The session with the transcript, up to ``TRANSCRIPT_READ_LIMIT`` turns, as ``turns``."""
        session = await self.sessions.get(session_id)
        if session is None:
            raise InterviewNotFoundError("the session is absent or not yours")
        turns = await self.sessions.last_turns(session_id, TRANSCRIPT_READ_LIMIT)
        # The detail's schema reads the transcript off the row; the model has
        # no relationship, so the read attaches the loaded list.
        session.turns = turns  # pyright: ignore[reportAttributeAccessIssue]
        return session

    async def close_session(self, session_id: UUID) -> AssistantSession:
        """End the interview; closing an already closed one changes nothing."""
        session = await self.sessions.get(session_id)
        if session is None:
            raise InterviewNotFoundError("the session is absent or not yours")
        if session.closed_at is None:
            await self.sessions.close(session)
            await self.session.commit()
        return session
