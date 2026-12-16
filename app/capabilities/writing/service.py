"""Writing logic. Routers delegate here; this module knows the unit of work.

The service is a facade over per-seam mixins (novels, chapters, scenes,
passages, continuation, interchange) composed on the shared base in
base.py. Error classes live in errors.py. This module re-exports the names
routers and tests import from it, so those paths stand unchanged.
"""

from app.capabilities.writing.base import WritingServiceBase
from app.capabilities.writing.chapters import ChapterMixin
from app.capabilities.writing.continuation import ContinuationMixin
from app.capabilities.writing.errors import (
    ArchiveInvalidError,
    ArchiveTooLargeError,
    DuplicateSeriesError,
    DuplicateSeriesVolumeError,
    FieldRefusedError,
    HunkAlreadyDecidedError,
    NotFoundError,
    OrderMismatchError,
    PassageAlreadyAttachedError,
    PassageNotFoundError,
    ProposalProviderError,
    ProposalStaleError,
    SceneConflictError,
    SelectionUnresolvedError,
    SeriesCanonConflictError,
    SeriesNotFoundError,
    TargetNotEmptyError,
)
from app.capabilities.writing.interchange import MAX_ARCHIVE_BYTES, InterchangeMixin
from app.capabilities.writing.novels import MAX_ACTIVITY_DAYS, MIN_ACTIVITY_DAYS, NovelShelfMixin
from app.capabilities.writing.passages import ScenePassageMixin
from app.capabilities.writing.proposals import ProposalMixin
from app.capabilities.writing.scenes import SceneMixin, body_version

__all__ = [
    "MAX_ACTIVITY_DAYS",
    "MAX_ARCHIVE_BYTES",
    "MIN_ACTIVITY_DAYS",
    "ArchiveInvalidError",
    "ArchiveTooLargeError",
    "DuplicateSeriesError",
    "DuplicateSeriesVolumeError",
    "FieldRefusedError",
    "HunkAlreadyDecidedError",
    "NotFoundError",
    "OrderMismatchError",
    "PassageAlreadyAttachedError",
    "PassageNotFoundError",
    "ProposalProviderError",
    "ProposalStaleError",
    "SceneConflictError",
    "SelectionUnresolvedError",
    "SeriesCanonConflictError",
    "SeriesNotFoundError",
    "TargetNotEmptyError",
    "WritingService",
    "body_version",
]


class WritingService(
    NovelShelfMixin,
    ChapterMixin,
    ContinuationMixin,
    SceneMixin,
    ScenePassageMixin,
    ProposalMixin,
    InterchangeMixin,
    WritingServiceBase,
):
    """Every writing write, composed from the seam mixins on the shared base."""
