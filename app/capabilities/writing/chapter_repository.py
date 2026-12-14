"""Chapter persistence, split out of repository.py.

The facade in repository.py re-exports it, so existing import
paths stand.
"""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003
from datetime import UTC, datetime
from typing import Any
from uuid import UUID  # noqa: TC003

from sqlalchemy import select, update

from app.capabilities.writing.repository_helpers import apply_changes
from app.kernel.contracts.models import Chapter, Novel
from app.kernel.contracts.positions import next_chapter_position
from app.kernel.db.base import ScopedRepository


class ChapterRepository(ScopedRepository[Chapter]):
    model = Chapter

    async def list_for_novel(self, novel_id: UUID) -> Sequence[Chapter]:
        result = await self.session.scalars(
            self.query().where(Chapter.novel_id == novel_id).order_by(Chapter.position)
        )
        return result.all()

    async def get(self, chapter_id: UUID) -> Chapter | None:
        return await self.session.scalar(self.query().where(Chapter.id == chapter_id))

    async def lock(self, chapter_id: UUID) -> None:
        """Take one chapter row's ``FOR UPDATE`` lock for the transaction.

        The scoped query keeps the owner predicate here rather than in the
        service (rule 4). Callers take it after the book's lock and before any
        scene row, the order planning's aggregate save holds — chapter first,
        then the written scene's FK check — so the two writers queue instead
        of deadlocking (40P01).
        """
        await self.session.scalar(self.query().where(Chapter.id == chapter_id).with_for_update())

    async def create(self, novel_id: UUID, title: str) -> Chapter:
        """Append a chapter at the next position and update its novel's timestamp.

        Flush both changes without committing; an empty novel starts at position 0.
        The number comes from the one allocator every append path uses, which
        also takes the lock that keeps two writers off one number (#521).
        """
        chapter = Chapter(
            user_id=self.user_id,
            novel_id=novel_id,
            title=title,
            position=await next_chapter_position(
                self.session, user_id=self.user_id, novel_id=novel_id
            ),
        )
        self.session.add(chapter)
        await self.touch_novel(novel_id)
        await self.session.flush()
        return chapter

    async def copy_into(self, novel_id: UUID, chapters: Sequence[Chapter]) -> Sequence[Chapter]:
        """Flush copies of the chapters into a new novel, positions preserved.

        The copies are new rows — titles and positions as read, timestamps
        their own. The prose is not copied here: it lives on the scenes now
        (W4 §5), and the caller hangs each original's scenes off its own copy
        (``SceneRepository.copy_into``). No allocator and no lock: the target
        novel is brand new, so no other writer can append to it before this
        transaction commits, and the position invariant holds without
        the lock every append to a live book takes. The caller commits
        the copies together with the novel row. The copies come back in
        the order they were given, so the caller can hang each original's
        scenes off its own copy (W4 — the prose rides the scenes now).
        """
        copies = [
            Chapter(
                user_id=self.user_id,
                novel_id=novel_id,
                title=chapter.title,
                position=chapter.position,
            )
            for chapter in chapters
        ]
        self.session.add_all(copies)
        await self.session.flush()
        return copies

    async def save(self, chapter: Chapter, changes: dict[str, Any]) -> Chapter:
        """Apply an edit and mark the novel written-in; one write, one bump."""
        apply_changes(chapter, changes)
        await self.touch_novel(chapter.novel_id)
        await self.session.flush()
        return chapter

    async def delete(self, chapter: Chapter) -> None:
        """Drop the chapter and flush; the commit is the caller's.

        The flush is load-bearing: the delete must be visible to the
        survivor read that follows it, or the renumber would count the row
        it just removed. The chapter-scoped foreign key cascades in the
        database — its pending suggestions ride the delete — while the
        novel's findings, which belong to the book and not to a chapter,
        stay.
        """
        await self.session.delete(chapter)
        await self.session.flush()

    async def renumber(self, novel_id: UUID, ordered_ids: Sequence[UUID]) -> None:
        """Write each listed chapter's ordinal as its position, 0 to n-1.

        One Core UPDATE per chapter, and the timestamp is assigned its own
        value: the column's ``onupdate`` fires only for a statement that
        leaves ``updated_at`` unset, so the self-assignment is what keeps a
        survivor's "last written" where it was — a delete moved a number,
        not a hand (D8). The writes ride the caller's one transaction, where
        the deferrable constraint checks the finished set instead of each
        intermediate step (WP6 §1).
        """
        for position, chapter_id in enumerate(ordered_ids):
            await self.session.execute(
                update(Chapter)
                .where(Chapter.id == chapter_id, Chapter.novel_id == novel_id)
                .where(self.owned())
                .values(position=position, updated_at=Chapter.updated_at)
            )

    async def touch_novel(self, novel_id: UUID) -> None:
        """Advance the parent novel's updated_at from a chapter write.

        The column's onupdate fires only for the row an UPDATE statement
        touches — the chapter — and cannot reach the novel, whose row the
        write would otherwise leave alone. The start page reads the novel's
        timestamp to decide what was last written in, so the bump is here,
        with the write that earns it.
        """
        novel = await self.session.scalar(
            select(Novel).where(Novel.id == novel_id, Novel.user_id == self.user_id)
        )
        if novel is not None:
            novel.updated_at = datetime.now(UTC)
