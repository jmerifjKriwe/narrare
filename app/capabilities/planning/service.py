"""The storyboard: structure-aware chapter grouping with sync, plus the
scene-plan and timeline-event aggregates behind it.

The service is composed from seam mixins on the shared base in base.py
(aggregate, timeline, storyboard); the error classes live in errors.py.
This facade re-exports them, so existing import paths stand.
"""

from app.capabilities.planning.aggregate import SceneAggregateMixin
from app.capabilities.planning.base import PlanningServiceBase
from app.capabilities.planning.errors import (
    NotFoundError,
    SceneConflictError,
    SceneRefusedError,
    StoryboardRefusedError,
    TimelineRefusedError,
)
from app.capabilities.planning.storyboard import StoryboardMixin
from app.capabilities.planning.timeline import TimelineMixin

__all__ = [
    "NotFoundError",
    "PlanningService",
    "SceneConflictError",
    "SceneRefusedError",
    "StoryboardRefusedError",
    "TimelineRefusedError",
]


class PlanningService(
    SceneAggregateMixin,
    TimelineMixin,
    StoryboardMixin,
    PlanningServiceBase,
):
    """Every planning read and write, composed from the seam mixins on the shared base."""
