"""The PlanningService base: session-bound state and the shared guards
every mixin reads through.
"""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.planning.errors import NotFoundError, TimelineRefusedError
from app.capabilities.planning.models import TimelineEvent  # noqa: TC001
from app.capabilities.planning.repository import (
    ScenePlanRepository,
    StoryboardRepository,
    TimelineEventRepository,
)
from app.kernel.auth import SetupRequiredError
from app.kernel.contracts.models import Chapter, Novel, User


class PlanningServiceBase:
    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        self.session = session
        self.user_id = user_id
        self.scenes = ScenePlanRepository(session, user_id)
        self.events = TimelineEventRepository(session, user_id)
        self.storyboard = StoryboardRepository(session, user_id)

    async def _require_user(self) -> None:
        """Writes belong to a user that setup created; without one there is
        nothing to own the row, and the foreign key would say so at the worst
        possible time. The guard says it in the response instead."""
        if await self.session.get(User, self.user_id) is None:
            raise SetupRequiredError

    async def _require_chapter(
        self, novel_id: UUID, chapter_id: UUID, *, for_update: bool = False
    ) -> Chapter:
        """The chapter when it is ours and the novel's; NotFoundError for an
        absent or unowned chapter, a foreign novel, or a chapter filed under
        another novel — all three read as missing, never as an oracle.
        ``for_update`` holds the chapter's row lock; every aggregate save
        takes it, so guarded and overwrite writers share one lock order."""
        chapter = await self.scenes.require_chapter(novel_id, chapter_id, for_update=for_update)
        if chapter is None:
            raise NotFoundError("chapter not found")
        return chapter

    async def _require_novel(self, novel_id: UUID, message: str = "novel not found") -> Novel:
        """The novel when it is ours; NotFoundError for an absent or unowned
        novel — a foreign novel reads as missing, never as an oracle."""
        novel = await self.events.require_novel(novel_id)
        if novel is None:
            raise NotFoundError(message)
        return novel

    async def _require_event(self, novel_id: UUID, event_id: UUID) -> TimelineEvent:
        """The event when it is ours and the novel's; NotFoundError for an
        absent id, a foreign novel, or an event filed under another novel."""
        await self._require_novel(novel_id, message="timeline event not found")
        event = await self.events.get_for_novel(novel_id, event_id)
        if event is None:
            raise NotFoundError("timeline event not found")
        return event

    async def _chapter_or_refuse(self, novel_id: UUID, chapter_id: UUID | None) -> None:
        """Rule out a chapter link the novel does not hold before any write."""
        if chapter_id is None:
            return
        if await self.events.require_chapter(novel_id, chapter_id) is None:
            raise TimelineRefusedError(f"unknown chapter id: {chapter_id}")

    @staticmethod
    def _titled_or_refuse(title: str | None) -> str:
        """The stored title: trimmed, and never blank — spaces are not a name,
        the chapters' rule. The schema's min_length refuses the empty string;
        this refuses the whitespace-only one."""
        if title is None:
            raise TimelineRefusedError("title must not be blank")
        trimmed = title.strip()
        if not trimmed:
            raise TimelineRefusedError("title must not be blank")
        return trimmed
