"""Novel and chapter persistence. Each repository is scoped to one user.

The repositories live in per-aggregate modules (series, novel, chapter,
scene, daily words, scene passages) over shared helpers in
repository_helpers.py; this facade re-exports them, so existing import
paths stand. (Entity reads ride the kernel's EffectiveCanonRepository
since Contract 2.6 Task 4; the novel-only reader retired in fix round 1.)
"""

from app.capabilities.writing.chapter_repository import ChapterRepository
from app.capabilities.writing.daily_words_repository import DailyWordsRepository
from app.capabilities.writing.novel_repository import NovelRepository
from app.capabilities.writing.proposal_repository import ProposalHunkRepository, ProposalRepository
from app.capabilities.writing.repository_helpers import apply_changes
from app.capabilities.writing.scene_passage_repository import ScenePassageRepository
from app.capabilities.writing.scene_repository import (
    SceneCommentRepository,
    SceneRepository,
    SceneVersionRepository,
)
from app.capabilities.writing.series_repository import SeriesRepository

__all__ = [
    "ChapterRepository",
    "DailyWordsRepository",
    "NovelRepository",
    "ProposalHunkRepository",
    "ProposalRepository",
    "SceneCommentRepository",
    "ScenePassageRepository",
    "SceneRepository",
    "SceneVersionRepository",
    "SeriesRepository",
    "apply_changes",
]
