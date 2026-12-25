"""Scene persistence, split out of repository.py.

The facade in repository.py re-exports it, so existing import
paths stand.
"""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003
from datetime import UTC, datetime
from typing import Any
from uuid import UUID  # noqa: TC003

from sqlalchemy import and_, func, literal, select, update
from sqlalchemy.orm import defer

from app.capabilities.writing.models import SceneComment, SceneVersion
from app.capabilities.writing.repository_helpers import apply_changes, word_count_expression
from app.kernel.contracts.models import Chapter, Novel, Scene
from app.kernel.contracts.positions import next_scene_position
from app.kernel.db.base import ScopedRepository


class SceneRepository(ScopedRepository[Scene]):
    model = Scene

    async def list_for_chapter(self, chapter_id: UUID) -> Sequence[Scene]:
        result = await self.session.scalars(
            self.query().where(Scene.chapter_id == chapter_id).order_by(Scene.position)
        )
        return result.all()

    async def list_for_chapter_fresh(self, chapter_id: UUID) -> Sequence[Scene]:
        """The chapter's scenes in position order, re-read past the identity map.

        The replacing import's rescue hook uses this under the book lock: a
        committed concurrent autosave must be the body saved, never a
        pre-lock identity-map copy.
        """
        result = await self.session.scalars(
            self.query()
            .where(Scene.chapter_id == chapter_id)
            .order_by(Scene.position)
            .execution_options(populate_existing=True)
        )
        return result.all()

    async def list_for_novel(self, novel_id: UUID) -> Sequence[Scene]:
        """Every scene of a novel's chapters, scoped, in book reading order —
        chapter position, then scene position. One query: the join orders by
        the chapter's position, so the continuation groups the scenes by
        chapter without a read per chapter. The user predicate rides both the
        scene (the scoped query) and the chapter it hangs off, so a foreign
        chapter's scenes never enter the book's context."""
        result = await self.session.scalars(
            self.query()
            .join(Chapter, and_(Scene.chapter_id == Chapter.id, Chapter.user_id == self.user_id))
            .where(Chapter.novel_id == novel_id)
            .order_by(Chapter.position, Scene.position)
        )
        return result.all()

    async def get(self, scene_id: UUID) -> Scene | None:
        return await self.session.scalar(self.query().where(Scene.id == scene_id))

    async def get_fresh(self, scene_id: UUID) -> Scene | None:
        """One scene, scoped, re-read past the identity map.

        The scoped reload the proposal refusals build their SceneRead from:
        the instance the session loaded earlier may predate the committed
        body (or the row's deletion), and ``populate_existing`` re-reads
        the row instead of trusting it — through :meth:`query`, so the
        user scope rides along. ``None`` when the row is gone or foreign;
        the caller answers ``scene not found``.
        """
        return await self.session.scalar(
            self.query().where(Scene.id == scene_id).execution_options(populate_existing=True)
        )

    async def counts(self, chapter_ids: Sequence[UUID]) -> dict[UUID, tuple[int, int]]:
        """Scene and word counts per chapter, one grouped query — the
        chapter read's derived figures. The words are tokens separated by
        the one whitespace class, counted by the one expression the
        activity's diff uses too. Chapters with no scenes have no row
        here; the caller reports the zeros (D16 — an empty chapter is real).
        """
        if not chapter_ids:
            return {}
        words = func.coalesce(func.sum(word_count_expression(Scene.body)), 0)
        rows = await self.session.execute(
            select(Scene.chapter_id, func.count(Scene.id), words)
            .where(self.owned(), Scene.chapter_id.in_(chapter_ids))
            .group_by(Scene.chapter_id)
        )
        return {chapter: (scenes, word_count) for chapter, scenes, word_count in rows}

    async def count_words(self, *bodies: str) -> list[int]:
        """Word counts of the given bodies in one SELECT — the shelf's own
        rule, so the activity's diff and the shelf's totals agree. The
        bodies ride as bind parameters and the database does the counting;
        the order of the answers is the order of the bodies."""
        if not bodies:
            return []
        row = (
            await self.session.execute(
                select(*(word_count_expression(literal(body)) for body in bodies))
            )
        ).one()
        return [int(words) for words in row]

    async def committed_body(self, scene_id: UUID) -> str | None:
        """The scene's body as committed, read fresh — the caller holds
        the novel lock, so this is the body the activity's diff counts
        from. A column SELECT bypasses the identity map by construction:
        the row the session loaded before the lock may predate a
        concurrent save (a double-fired autosave), and a diff counted
        from that stale snapshot would land on the day's row twice. The
        lock is the allocator's own — the second writer waits, then reads
        the first writer's committed scene (positions.py). None when
        the row is gone; the caller's own write path answers for that."""
        return await self.session.scalar(
            select(Scene.body).where(Scene.id == scene_id, Scene.user_id == self.user_id)
        )

    async def committed_chapter_words(self, chapter_id: UUID) -> int:
        """The words the chapter's scenes hold as committed, read fresh —
        the sum a chapter delete counts negative on today's activity row.
        The aggregate SELECT bypasses the identity map by construction: a
        concurrent scene save that grew the chapter after this session's
        pre-lock read must not stale the subtraction. The caller holds the
        novel lock, so this is the prose the book holds at the delete."""
        words = await self.session.scalar(
            select(func.coalesce(func.sum(word_count_expression(Scene.body)), 0)).where(
                Scene.chapter_id == chapter_id, Scene.user_id == self.user_id
            )
        )
        return int(words or 0)

    async def create(
        self,
        chapter_id: UUID,
        novel_id: UUID,
        title: str,
        body: str,
        setting: str | None,
        story_time: str | None,
        *,
        position: int | None = None,
    ) -> Scene:
        """Append a scene at the next position and update its novel's timestamp.

        Flush both changes without committing; an empty chapter starts at
        position 1 (the migration's wrap, the written-out ordinal). The
        number comes from the one allocator every scene append uses, which
        also takes the book's row lock that keeps two writers off one
        number (#521, one level down).

        A caller that already holds the book's lock and knows the row's seat
        — the split, which inserts directly after its source — passes
        ``position`` instead: no allocator runs, because its ``max`` read
        would answer the number the renumber is about to rewrite. The
        deferrable unique constraint judges the finished set at commit
        (#521), so the colliding intermediate value is harmless.
        """
        scene = Scene(
            user_id=self.user_id,
            chapter_id=chapter_id,
            title=title,
            body=body,
            setting=setting,
            story_time=story_time,
            position=position
            if position is not None
            else await next_scene_position(
                self.session, user_id=self.user_id, novel_id=novel_id, chapter_id=chapter_id
            ),
        )
        self.session.add(scene)
        await self.touch_novel(novel_id)
        await self.session.flush()
        return scene

    async def copy_into(self, chapter_id: UUID, scenes: Sequence[Scene]) -> None:
        """Flush copies of the scenes into a new chapter, positions preserved.

        The copies are new rows — titles, bodies, the overline and in-story
        label and positions as read, timestamps their own. No allocator and
        no lock: the target chapter belongs to a brand-new novel, so no
        other writer can append to it before this transaction commits. The
        caller commits the copies together with the novel row.
        """
        self.session.add_all(
            [
                Scene(
                    user_id=self.user_id,
                    chapter_id=chapter_id,
                    title=scene.title,
                    body=scene.body,
                    setting=scene.setting,
                    story_time=scene.story_time,
                    position=scene.position,
                )
                for scene in scenes
            ]
        )
        await self.session.flush()

    async def save(self, scene: Scene, changes: dict[str, Any], novel_id: UUID) -> Scene:
        """Apply an edit and mark the novel written-in; one write, one bump."""
        apply_changes(scene, changes)
        await self.touch_novel(novel_id)
        await self.session.flush()
        return scene

    async def renumber(self, chapter_id: UUID, ordered_ids: Sequence[UUID]) -> None:
        """Write each listed scene's ordinal as its position, 1 to n.

        One Core UPDATE per scene, and the timestamp is assigned its own
        value: the column's ``onupdate`` fires only for a statement that
        leaves ``updated_at`` unset, so the self-assignment is what keeps a
        survivor's "last written" where it was — a delete moved a number,
        not a hand (D8). The writes ride the caller's one transaction, where
        the deferrable constraint checks the finished set instead of each
        intermediate step (#521, the chapters invariant one level down).
        """
        for position, scene_id in enumerate(ordered_ids, start=1):
            await self.session.execute(
                update(Scene)
                .where(Scene.id == scene_id, Scene.chapter_id == chapter_id)
                .where(self.owned())
                .values(position=position, updated_at=Scene.updated_at)
            )

    async def touch_novel(self, novel_id: UUID) -> None:
        """Advance the parent novel's updated_at from a scene write.

        The column's onupdate fires only for the row an UPDATE statement
        touches — the scene — and cannot reach the novel, whose row the
        write would otherwise leave alone. The start page reads the novel's
        timestamp to decide what was last written in, so the bump is here,
        with the write that earns it. The scene's parent is the chapter,
        but the book's row is the one the shelf reads and the lock holds.
        """
        novel = await self.session.scalar(
            select(Novel).where(Novel.id == novel_id, Novel.user_id == self.user_id)
        )
        if novel is not None:
            novel.updated_at = datetime.now(UTC)


class SceneVersionRepository(ScopedRepository[SceneVersion]):
    """One scene's append-only versions, scoped to one user.

    History order is the model's composite index order -- created_at
    descending, id descending as the tiebreak -- so the list read and
    the writer's latest-row dedup read the same newest row. ``scene_id``
    is a value on the row: the scope predicate is the repository's
    ``user_id`` plus the caller's scene id, which is also how a version
    addressed under the wrong scene answers as absent.
    """

    model = SceneVersion

    async def latest_for_scene(self, scene_id: UUID) -> SceneVersion | None:
        """The newest version row of a scene, or None when none stands."""
        return await self.session.scalar(
            self.query()
            .where(SceneVersion.scene_id == scene_id)
            .order_by(SceneVersion.created_at.desc(), SceneVersion.id.desc())
            .limit(1)
        )

    async def list_for_scene(self, scene_id: UUID) -> Sequence[SceneVersion]:
        """Every version of a scene, newest first (the history order).

        History metadata only: the snapshot text stays deferred, so this
        list read never loads or transfers prose the list face does not
        show; get()/get_by_id() and every writer still load it whole.
        """
        result = await self.session.scalars(
            self.query()
            .options(defer(SceneVersion.text))
            .where(SceneVersion.scene_id == scene_id)
            .order_by(SceneVersion.created_at.desc(), SceneVersion.id.desc())
        )
        return result.all()

    async def get(self, scene_id: UUID, version_id: UUID) -> SceneVersion | None:
        """One version under its scene, scoped: another user's row, or a
        row of another scene, answers as absent."""
        return await self.session.scalar(
            self.query().where(SceneVersion.id == version_id, SceneVersion.scene_id == scene_id)
        )

    async def get_by_id(self, version_id: UUID) -> SceneVersion | None:
        """One version by id alone, scoped to the user.

        The comment read model looks its cited version up this way: a
        comment parked on a surviving scene (undo-split, design 6.6)
        keeps citing a version of the scene it stranded on, and the
        derived facts (scene_moved) still need that row's hash.
        """
        return await self.session.scalar(self.query().where(SceneVersion.id == version_id))

    async def create(
        self,
        novel_id: UUID,
        scene_id: UUID,
        content_hash: str,
        text: str,
        char_count: int,
        kind: str,
        label: str | None,
        restored_from_version_id: UUID | None,
    ) -> SceneVersion:
        """Flush a new version row without committing; the caller commits."""
        version = SceneVersion(
            user_id=self.user_id,
            novel_id=novel_id,
            scene_id=scene_id,
            content_hash=content_hash,
            text=text,
            char_count=char_count,
            kind=kind,
            label=label,
            restored_from_version_id=restored_from_version_id,
        )
        self.session.add(version)
        await self.session.flush()
        return version

    async def list_unassigned_import_replacements(
        self, novel_id: UUID, scene_id: UUID, content_hash: str
    ) -> Sequence[SceneVersion]:
        """Unimported import-replace snapshots of one scene with this body."""
        result = await self.session.scalars(
            self.query()
            .where(
                SceneVersion.novel_id == novel_id,
                SceneVersion.scene_id == scene_id,
                SceneVersion.content_hash == content_hash,
                SceneVersion.kind == "import-replace",
                SceneVersion.import_id.is_(None),
            )
            .order_by(SceneVersion.created_at, SceneVersion.id)
        )
        return result.all()

    async def create_import_rescue(
        self,
        novel_id: UUID,
        scene_id: UUID,
        content_hash: str,
        text: str,
        char_count: int,
        *,
        import_id: UUID,
        source_title: str | None,
        source_chapter_id: UUID | None,
        source_chapter_title: str | None,
        source_position: int | None,
        created_at: datetime,
    ) -> SceneVersion:
        """Flush one assigned rescue row for a replacing import."""
        version = SceneVersion(
            user_id=self.user_id,
            novel_id=novel_id,
            scene_id=scene_id,
            content_hash=content_hash,
            text=text,
            char_count=char_count,
            kind="import-replace",
            label=None,
            restored_from_version_id=None,
            import_id=import_id,
            source_title=source_title,
            source_chapter_id=source_chapter_id,
            source_chapter_title=source_chapter_title,
            source_position=source_position,
            created_at=created_at,
        )
        self.session.add(version)
        await self.session.flush()
        return version

    async def assign_import_rescue(
        self,
        version: SceneVersion,
        *,
        import_id: UUID,
        source_title: str | None,
        source_chapter_id: UUID | None,
        source_chapter_title: str | None,
        source_position: int | None,
        created_at: datetime,
    ) -> SceneVersion:
        """Assign an existing unimported snapshot to this import."""
        version.import_id = import_id
        version.source_title = source_title
        version.source_chapter_id = source_chapter_id
        version.source_chapter_title = source_chapter_title
        version.source_position = source_position
        version.created_at = created_at
        await self.session.flush()
        return version

    async def list_displaced_for_novel(self, novel_id: UUID) -> Sequence[SceneVersion]:
        """Assigned rescue rows of one novel, newest import first, source order."""
        result = await self.session.scalars(
            self.query()
            .options(defer(SceneVersion.text))
            .where(
                SceneVersion.novel_id == novel_id,
                SceneVersion.kind == "import-replace",
                SceneVersion.import_id.is_not(None),
            )
            .order_by(
                SceneVersion.created_at.desc(),
                SceneVersion.source_position.asc(),
                SceneVersion.id.asc(),
            )
        )
        return result.all()

    async def get_displaced(self, novel_id: UUID, version_id: UUID) -> SceneVersion | None:
        """One assigned rescue row under its novel and owner."""
        return await self.session.scalar(
            self.query().where(
                SceneVersion.id == version_id,
                SceneVersion.novel_id == novel_id,
                SceneVersion.kind == "import-replace",
                SceneVersion.import_id.is_not(None),
            )
        )


class SceneCommentRepository(ScopedRepository[SceneComment]):
    """One scene's comments, scoped to one user.

    ``scene_id`` is a value on the row: the scope predicate is the
    repository's ``user_id`` plus the caller's scene id, which is also
    how a comment addressed under the wrong scene answers as absent.
    """

    model = SceneComment

    async def list_for_scene(self, scene_id: UUID) -> Sequence[SceneComment]:
        """Every comment of a scene, oldest first (creation order)."""
        result = await self.session.scalars(
            self.query()
            .where(SceneComment.scene_id == scene_id)
            .order_by(SceneComment.created_at, SceneComment.id)
        )
        return result.all()

    async def get(self, scene_id: UUID, comment_id: UUID) -> SceneComment | None:
        """One comment under its scene, scoped: another user's row, or a
        row of another scene, answers as absent."""
        return await self.session.scalar(
            self.query().where(SceneComment.id == comment_id, SceneComment.scene_id == scene_id)
        )

    async def create(
        self,
        *,
        novel_id: UUID,
        scene_id: UUID,
        scene_version_id: UUID,
        body: str,
        quote: str | None,
        prefix: str | None,
        suffix: str | None,
        start_n: int | None,
        end_n: int | None,
        anchor_state: str | None,
    ) -> SceneComment:
        """Flush a new comment row without committing; the caller commits.

        A passage comment starts ``current`` with its checked half at the
        cited offsets (the caller passes them through ``start_n``); a
        scene-level comment carries NULL anchor fields throughout.
        """
        comment = SceneComment(
            user_id=self.user_id,
            novel_id=novel_id,
            scene_id=scene_id,
            scene_version_id=scene_version_id,
            body=body,
            state="open",
            quote=quote,
            prefix=prefix,
            suffix=suffix,
            start_n=start_n,
            end_n=end_n,
            anchor_state=anchor_state,
            checked_start_n=start_n,
            checked_end_n=end_n,
        )
        self.session.add(comment)
        await self.session.flush()
        return comment

    async def save(self, comment: SceneComment, changes: dict[str, Any]) -> SceneComment:
        """Apply an edit (body or editorial state) and flush; caller commits."""
        apply_changes(comment, changes)
        await self.session.flush()
        return comment

    async def delete(self, comment: SceneComment) -> None:
        """Delete one comment row and flush; the cited version stands."""
        await self.session.delete(comment)
        await self.session.flush()
