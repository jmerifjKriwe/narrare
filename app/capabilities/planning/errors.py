"""Planning domain errors, split out of service.py: the coded refusals
the planning handlers answer through the central error handler.
"""

from __future__ import annotations

from app.capabilities.planning.schemas import (
    SceneAggregateConflictRead,
    SceneAggregateRead,
)
from app.kernel.errors import DomainError


class NotFoundError(DomainError):
    """The chapter, novel or event is absent, foreign, or filed under
    another novel. The message is the resource sentence the surface
    answers — ``chapter not found``, ``novel not found``, ``timeline event
    not found``; the default keeps a bare raise honest."""

    status = 404

    def __init__(self, message: str = "not found") -> None:
        super().__init__(message)


class SceneRefusedError(DomainError, ValueError):
    """A PUT the diff-sync law refuses: a doubled id, an id owned elsewhere,
    or a status outside the lifecycle."""

    status = 422


class SceneConflictError(DomainError):
    """A conditional aggregate PUT whose stamp moved: the stale list is
    refused, and the server's current aggregate travels with the refusal."""

    status = 409

    def __init__(self, aggregate: SceneAggregateRead) -> None:
        super().__init__("the chapter changed since it was read")
        self.aggregate = aggregate

    def response_body(self) -> dict[str, object]:
        return SceneAggregateConflictRead(detail=str(self), aggregate=self.aggregate).model_dump(
            mode="json"
        )


class TimelineRefusedError(DomainError, ValueError):
    """An event write the timeline law refuses: a blank title, or a chapter
    link that is absent, foreign, or filed under another novel."""

    status = 422


class StoryboardRefusedError(DomainError, ValueError):
    """A storyboard write the refetch-compare law refuses: a chapter id the
    novel does not hold, a stage key outside the current structure, or a
    structure id outside the registry — each names its reason, and a refused
    write leaves the aggregate exactly as the refetch found it."""

    status = 422
