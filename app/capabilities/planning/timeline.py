"""The timeline-event mixin, split out of service.py: event CRUD over
one novel's timeline.
"""

from __future__ import annotations

from uuid import UUID  # noqa: TC003

from app.capabilities.planning.base import PlanningServiceBase
from app.capabilities.planning.schemas import (
    TimelineEventCreate,
    TimelineEventRead,
    TimelineEventUpdate,
)


class TimelineMixin(PlanningServiceBase):
    async def create_timeline_event(
        self, novel_id: UUID, payload: TimelineEventCreate
    ) -> TimelineEventRead:
        """Commit one event on the novel's timeline and return it.

        Raise NotFoundError for an absent or unowned novel,
        SetupRequiredError without the setup-created user, or
        TimelineRefusedError for a blank title or a chapter link the novel
        does not hold.
        """
        await self._require_user()
        await self._require_novel(novel_id)
        await self._chapter_or_refuse(novel_id, payload.chapter_id)
        event = await self.events.create(
            novel_id,
            {
                "title": self._titled_or_refuse(payload.title),
                "description": payload.description,
                "chapter_id": payload.chapter_id,
                "position": payload.position,
                "date_label": payload.date_label.strip(),
                "character_names": list(payload.character_names),
            },
        )
        await self.session.commit()
        return TimelineEventRead.model_validate(event)

    async def list_timeline_events(self, novel_id: UUID) -> list[TimelineEventRead]:
        """The novel's events in manual order, unordered rows last.

        Raise NotFoundError for an absent or unowned novel. Reads need no
        owner: without one the novel is missing, not refused.
        """
        await self._require_novel(novel_id)
        return [
            TimelineEventRead.model_validate(event)
            for event in await self.events.list_for_novel(novel_id)
        ]

    async def get_timeline_event(self, novel_id: UUID, event_id: UUID) -> TimelineEventRead:
        """Return one owned event of the novel; raise NotFoundError when the
        event, the novel, or the ownership is missing."""
        return TimelineEventRead.model_validate(await self._require_event(novel_id, event_id))

    async def update_timeline_event(
        self, novel_id: UUID, event_id: UUID, payload: TimelineEventUpdate
    ) -> TimelineEventRead:
        """Commit the carried fields and return the event.

        Only the fields the body carries change; a carried ``null`` clears
        ``chapter_id`` or ``position`` — every other field is non-nullable,
        so a null there never reaches this method (the schema answers 422).
        Raise NotFoundError for an absent or unowned event or novel, or
        TimelineRefusedError for a blank title or a chapter link the novel
        does not hold.
        """
        await self._require_user()
        event = await self._require_event(novel_id, event_id)
        carried = payload.model_dump(exclude_unset=True)
        if "title" in carried:
            carried["title"] = self._titled_or_refuse(carried["title"])
        if "date_label" in carried:
            carried["date_label"] = carried["date_label"].strip()
        if "character_names" in carried:
            carried["character_names"] = list(carried["character_names"])
        await self._chapter_or_refuse(novel_id, carried.get("chapter_id"))
        event = await self.events.save(event, carried)
        await self.session.commit()
        return TimelineEventRead.model_validate(event)

    async def delete_timeline_event(self, novel_id: UUID, event_id: UUID) -> None:
        """Delete one owned event of the novel; raise NotFoundError for an
        absent or unowned event or novel."""
        await self._require_user()
        await self.events.delete(await self._require_event(novel_id, event_id))
        await self.session.commit()
