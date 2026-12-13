"""Writing chapters seam, split out of the service module: one mixin of
WritingService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and setup guard stay in
base.py.
"""

from collections.abc import Sequence  # noqa: TC003
from datetime import UTC, datetime
from uuid import UUID  # noqa: TC003

from sqlalchemy import delete

from app.capabilities.writing.base import WritingServiceBase
from app.capabilities.writing.errors import (
    NotFoundError,
    OrderMismatchError,
)
from app.capabilities.writing.metadata import InvalidNovelUpdateError
from app.capabilities.writing.schemas import ChapterRead, ChapterUpdate
from app.kernel.contracts.models import WORD_GOAL_MAX, WORD_GOAL_MIN, Chapter
from app.kernel.contracts.positions import lock_novel


class ChapterMixin(WritingServiceBase):
    async def create_chapter(self, novel_id: UUID, title: str) -> Chapter:
        await self._require_user()
        if await self.novels.get(novel_id) is None:
            raise NotFoundError("novel not found")
        # The same rule as the update: spaces are not a name, and "" after
        # the trim is the honest unnamed.
        chapter = await self.chapters.create(novel_id, title.strip())
        # A chapter is born an empty shell: no scenes yet, zero words — the
        # activity has nothing to record until the first scene lands. The
        # router reads it as ChapterRead, whose derived defaults (0, 0) are
        # the fresh chapter's honest figures.
        await self.session.commit()
        return chapter

    async def list_chapters(self, novel_id: UUID) -> Sequence[ChapterRead]:
        if await self.novels.get(novel_id) is None:
            raise NotFoundError("novel not found")
        chapters = await self.chapters.list_for_novel(novel_id)
        counts = await self.scenes.counts([chapter.id for chapter in chapters])
        return [
            self._chapter_with_counts(chapter, counts.get(chapter.id, (0, 0)))
            for chapter in chapters
        ]

    async def get_chapter(self, chapter_id: UUID, message: str = "chapter not found") -> Chapter:
        """The chapter row, scoped — the internal getter the write paths and
        the continuation build on. The router's read door is ``read_chapter``,
        which carries the scene-derived figures the raw row has no column for."""
        chapter = await self.chapters.get(chapter_id)
        if chapter is None:
            raise NotFoundError(message)
        return chapter

    async def read_chapter(self, chapter_id: UUID) -> ChapterRead:
        chapter = await self.get_chapter(chapter_id)
        counts = await self.scenes.counts([chapter.id])
        return self._chapter_with_counts(chapter, counts.get(chapter.id, (0, 0)))

    def _chapter_with_counts(self, chapter: Chapter, counts: tuple[int, int]) -> ChapterRead:
        """One chapter row as the response shape, its scene-derived facts filled."""
        scene_count, word_count = counts
        return ChapterRead.model_validate(chapter).model_copy(
            update={"scene_count": scene_count, "word_count": word_count}
        )

    async def update_chapter(self, chapter_id: UUID, changes: ChapterUpdate) -> ChapterRead:
        """Commit a chapter's title and word-goal edits, and update the parent
        novel's timestamp.

        A chapter is a grouping shell now (W4 D1/D2): its prose lives on its
        scenes, so this door carries the title and the chapter's own word
        goal (W4 Task 19, D8/D20) — the body write moved to the scene. A
        carried title is trimmed here, in the service, so a hand-written call
        cannot skip it: spaces are not a name, and ``""`` after the trim is
        the chapter returned to unnamed — stored as it is, with the list's
        placeholder a rendering of it. Over-long stays the schema's 422.
        The goal is present-and-nullable through ``model_fields_set`` (the
        novel update's rule): an absent field keeps the stored goal, a
        carried ``null`` clears it, and a value outside the kernel
        contract's shared word-goal bounds is refused by name. A title or
        goal edit writes no activity — the atelier's ledger follows the
        prose, which the scene writes feed.

        The book's row is locked before the chapter's: the save's flush
        takes the chapter row, and a delete or reorder holding the book's
        row rewrites chapter rows under it — the same two rows, so the one
        order (book first, the delete's and the reorder's) is what keeps
        the pair from waiting on each other's row (Postgres 40P01).

        Return the chapter with its scene-derived figures; raise
        NotFoundError if it is absent or another user's, or
        InvalidNovelUpdateError for a goal outside the bounds, named.
        """
        chapter = await self.get_chapter(chapter_id)
        await lock_novel(self.session, user_id=self.user_id, novel_id=chapter.novel_id)
        updates: dict[str, object] = {}
        if changes.title is not None:
            updates["title"] = changes.title.strip()
        if "target_words" in changes.model_fields_set:
            goal = changes.target_words
            if goal is not None and not WORD_GOAL_MIN <= goal <= WORD_GOAL_MAX:
                raise InvalidNovelUpdateError("target_words")
            updates["target_words"] = goal
        chapter = await self.chapters.save(chapter, updates)
        await self.session.commit()
        counts = await self.scenes.counts([chapter.id])
        return self._chapter_with_counts(chapter, counts.get(chapter.id, (0, 0)))

    async def delete_chapter(self, chapter_id: UUID) -> None:
        """Delete one chapter and close the gap it leaves in the numbering.

        The delete, the survivors' renumber and the novel's timestamp bump
        are one transaction, so the rail never shows a missing number —
        held under the book's row lock, the one every append takes: a
        chapter created beside the delete either commits before the
        survivors are read (and is renumbered with them) or waits and
        allocates the number after the gap closed. The renumber moves a
        position, never a "last written" — ``renumber`` pins each
        survivor's ``updated_at`` to itself, and the novel's row is the
        one that advances: the archive lost a chapter (D8). The chapter's
        scenes and pending suggestions ride the foreign key's cascade;
        findings are the novel's and stay. The removed scenes' words count
        negative on today's activity row, in the same transaction. Raise
        NotFoundError for an absent or unowned chapter.
        """
        chapter = await self.get_chapter(chapter_id)
        novel_id = chapter.novel_id
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        # The chapter's prose lives on its scenes now, and the cascade takes
        # them with the row — so the day loses the words the scenes hold,
        # re-read fresh under the lock: the get above may predate a
        # concurrent scene save, and the day must lose the words the book
        # holds, not the ones this session remembers.
        removed_words = await self.scenes.committed_chapter_words(chapter_id)
        result = await self.session.execute(
            delete(Chapter).where(Chapter.id == chapter_id, Chapter.user_id == self.user_id)
        )
        if getattr(result, "rowcount", 0) == 0:
            raise NotFoundError("chapter not found")
        survivors = await self.chapters.list_for_novel(novel_id)
        await self.chapters.renumber(novel_id, [survivor.id for survivor in survivors])
        await self.chapters.touch_novel(novel_id)
        if removed_words:
            await self.daily_words.add_words(novel_id, datetime.now(UTC).date(), -removed_words)
        await self.session.commit()

    async def reorder_chapters(self, novel_id: UUID, chapter_ids: Sequence[UUID]) -> None:
        """Rewrite the novel's chapter order as the one whole the body carries.

        The body must be exactly the book's current ids — the same set, the
        same length. Both the comparison and the rewrite sit under the
        novel-row lock, the one every append takes: a chapter added or
        deleted beside the reorder either commits before the read (and the
        body, now short or long, is refused) or waits and takes its number
        after the rewrite. A body that repeats an id is refused the same
        way — its set or its length is wrong; the comparison is exact, no
        intersection. On a mismatch nothing is written and
        ``OrderMismatchError`` carries the stored ids in their position
        order, what the client reverts to. The rewrite is ``renumber``
        (each row's ``updated_at`` pinned to itself: an arrangement is not
        a write, D8); the novel's row is the one that advances. Commit
        once. Raise NotFoundError for an absent or unowned novel.
        """
        if await self.novels.get(novel_id) is None:
            raise NotFoundError("novel not found")
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        if await self.novels.get(novel_id) is None:
            raise NotFoundError("novel not found")
        current = [chapter.id for chapter in await self.chapters.list_for_novel(novel_id)]
        # Set and length, one comparison each: the set catches an id the
        # book does not hold (a deleted chapter, a foreign one), the length
        # a body that repeats an id. Nothing is written before both agree.
        if set(chapter_ids) != set(current) or len(chapter_ids) != len(current):
            raise OrderMismatchError(current, key="chapter_ids")
        await self.chapters.renumber(novel_id, chapter_ids)
        await self.chapters.touch_novel(novel_id)
        await self.session.commit()
