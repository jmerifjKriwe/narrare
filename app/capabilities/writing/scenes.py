"""Writing scenes seam, split out of the service module: one mixin of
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
    SceneConflictError,
)
from app.capabilities.writing.models import SCENE_VERSION_KINDS, SceneVersion
from app.capabilities.writing.schemas import (
    SceneCreate,
    SceneRead,
    SceneRestore,
    SceneSplitCreate,
    SceneSplitUndo,
    SceneUpdate,
    SceneVersionCreate,
    SceneVersionDetailRead,
    SceneVersionRead,
)
from app.kernel.content import canonicalize
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import Scene
from app.kernel.contracts.positions import lock_novel
from app.kernel.evidence import content_hash


def body_version(body: str) -> str:
    """The prose's stamp: the body's SHA-256, the scene read's
    ``body_version`` and the value a body write carries back as
    ``expected_version``. Content, not a row timestamp — a title or label
    edit leaves it alone, so the conflict is exactly the prose race. The
    kernel's ``content_hash`` is the one hash over stored text; the check's
    materialised versions cite the same stamp this read carries."""
    return content_hash(body)


class SceneMixin(WritingServiceBase):
    async def create_scene(self, chapter_id: UUID, payload: SceneCreate) -> SceneRead:
        """Commit a scene under an owned chapter; return it with its word count.

        The title is trimmed and the labels folded — spaces are not a name,
        and a blank overline or in-story label is the honest unset (None).
        The scene appends at the chapter's next position under the book's
        row lock. A scene born with prose feeds the atelier's activity
        immediately (the chapter, born an empty shell, did not): the words
        it carries are today's diff, counted by the shelf's one rule. Raise
        SetupRequiredError if setup has not created the owning user, or
        NotFoundError for an absent or unowned chapter.
        """
        await self._require_user()
        chapter = await self.get_chapter(chapter_id)
        # One normalization boundary for the stored body: the client's
        # serializer and this write agree on `scene-prose/2`, so a second
        # consumer cannot bypass the profile.
        body = canonicalize(payload.body, SCENE_PROFILE_ID).text
        scene = await self.scenes.create(
            chapter.id,
            chapter.novel_id,
            payload.title.strip(),
            body,
            (payload.setting or "").strip() or None,
            (payload.story_time or "").strip() or None,
        )
        (words,) = await self.scenes.count_words(scene.body)
        if words:
            await self.daily_words.add_words(chapter.novel_id, datetime.now(UTC).date(), words)
        await self.session.commit()
        return self._scene_with_words(scene, words)

    async def list_scenes(self, chapter_id: UUID) -> Sequence[SceneRead]:
        chapter = await self.get_chapter(chapter_id)
        scenes = await self.scenes.list_for_chapter(chapter.id)
        words = await self.scenes.count_words(*(scene.body for scene in scenes))
        return [
            self._scene_with_words(scene, count) for scene, count in zip(scenes, words, strict=True)
        ]

    async def get_scene(self, scene_id: UUID) -> Scene:
        """The scene row, scoped — the internal getter the write paths build
        on. The router's read door is ``read_scene``, which carries the
        derived word count the raw row has no column for."""
        scene = await self.scenes.get(scene_id)
        if scene is None:
            raise NotFoundError("scene not found")
        return scene

    async def read_scene(self, scene_id: UUID) -> SceneRead:
        scene = await self.get_scene(scene_id)
        (words,) = await self.scenes.count_words(scene.body)
        return self._scene_with_words(scene, words)

    def _scene_with_words(self, scene: Scene, word_count: int) -> SceneRead:
        """One scene row as the response shape, its derived word count and
        prose stamp filled. The stamp is the body's hash, not the row's
        ``updated_at``: a title or label edit in another tab must not refuse
        the writer's next prose save, while another tab's prose write must."""
        return SceneRead.model_validate(scene).model_copy(
            update={"word_count": word_count, "body_version": body_version(scene.body)}
        )

    @staticmethod
    def _scene_updates(changes: SceneUpdate) -> dict[str, str | None]:
        """The carried fields as a change set: title and body keep the
        chapter's rule (None unchanged, "" the honest empty after the trim);
        the labels are present-and-nullable (a carried null clears them)."""
        updates: dict[str, str | None] = {}
        carried = changes.model_fields_set
        if "title" in carried and changes.title is not None:
            updates["title"] = changes.title.strip()
        if "body" in carried and changes.body is not None:
            # The scene service re-validates the profile on write: a client
            # that bypasses the editor still stores canonical text.
            updates["body"] = canonicalize(changes.body, SCENE_PROFILE_ID).text
        if "setting" in carried:
            updates["setting"] = (changes.setting or "").strip() or None
        if "story_time" in carried:
            updates["story_time"] = (changes.story_time or "").strip() or None
        return updates

    async def update_scene(self, scene_id: UUID, changes: SceneUpdate) -> SceneRead:
        """Commit the carried scene edits and update the parent novel's timestamp.

        Present-only: title and body keep the chapter's rule (None unchanged,
        ``""`` the honest empty after the trim); the two labels are
        present-and-nullable (a carried null clears them back to unset). The
        book's row is locked before the scene's — the one order that keeps a
        save and a delete from deadlocking over one book (Postgres 40P01).

        A carried body feeds the atelier's activity: the diff of the one
        whitespace rule, the old body re-read under the novel lock,
        accumulates on today's row in the same transaction. A title- or
        label-only edit is a zero diff and writes no activity row.

        A carried ``expected_version`` makes a BODY write a compare-and-swap
        against the body read under that same lock: a stamp that moved — a
        second tab saved the prose first — raises ``SceneConflictError``
        carrying the stored scene, and nothing is written. A metadata write
        ignores the stamp (the stamp is the prose's): it still takes the
        book's lock and may wait behind a prose write, but it is never
        refused with a 409. Absent is the explicit overwrite, the conflict
        face's own door and the metadata PUTs' unchanged contract.

        Return the scene with its word count and prose stamp; raise
        NotFoundError if it is absent or another user's.
        """
        scene = await self.get_scene(scene_id)
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        novel_id = chapter.novel_id
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        # The OLD body is re-read under the lock: the get above may have
        # loaded it before a concurrent save committed (a double-fired
        # autosave), and a diff counted from that stale snapshot would
        # land on the day's row twice. The second writer waits, then reads
        # the first writer's committed scene (positions.py).
        old_body = await self.scenes.committed_body(scene_id)
        if old_body is None:
            # A delete committed while this save waited for the lock: the
            # row is gone, and the answer is the one every absent scene gets.
            raise NotFoundError("scene not found")
        expected = changes.expected_version
        body_written = changes.body is not None and "body" in changes.model_fields_set
        if expected is not None and body_written and expected != body_version(old_body):
            # The stored row is the truth the conflict face shows; refresh
            # the pre-lock instance, which may predate the other writer.
            await self.session.refresh(scene)
            (words,) = await self.scenes.count_words(scene.body)
            raise SceneConflictError(self._scene_with_words(scene, words))
        updates = self._scene_updates(changes)
        # The activity's diff: both sides count through the shelf's one
        # whitespace rule. A title- or label-only edit — or a body that
        # counts the same — is a zero diff and writes no activity row.
        new_body = updates.get("body")
        delta = 0
        if new_body is not None:
            old_words, new_words = await self.scenes.count_words(old_body or "", new_body)
            delta = new_words - old_words
        scene = await self.scenes.save(scene, updates, novel_id)
        if delta:
            await self.daily_words.add_words(novel_id, datetime.now(UTC).date(), delta)
        await self.session.commit()
        (words,) = await self.scenes.count_words(scene.body)
        return self._scene_with_words(scene, words)

    async def _stored_scene_conflict(self, scene: Scene) -> SceneConflictError:
        """The 409's stored scene, re-read under the book's lock.

        The caller's pre-lock instance may predate the other writer, so the
        conflict face refreshes it and counts the committed prose. Only
        reached before the caller writes, so it reads the truth it raced.
        """
        await self.session.refresh(scene)
        (words,) = await self.scenes.count_words(scene.body)
        return SceneConflictError(self._scene_with_words(scene, words))

    async def append_scene_version(
        self,
        scene: Scene,
        *,
        kind: str,
        label: str | None = None,
        restored_from_version_id: UUID | None = None,
    ) -> SceneVersion:
        """Append one version of the scene's stored body; flush, never commit.

        The one writer every snapshot caller shares (manual snapshot,
        restore, comment creation, split, import): it hashes the body the
        caller's transaction already holds with the kernel content hash
        and deduplicates only consecutively, and only for the snapshot
        kinds -- when a manual or comment-anchor snapshot's latest row
        (by created_at DESC, id DESC) already carries this text, that
        row is the answer and nothing is written, so A-B-A stays three
        rows. A restore (like a split or import event row) never
        deduplicates: restoring the newest row's own text is still a
        restore moment, with its own row naming its source.
        The commit is always the caller's, in the caller's transaction:
        a split or a restore that fails after this flush writes no
        orphan history. ``label`` is the author's word on a manual
        snapshot; a blank label is the honest unset.
        """
        if kind not in SCENE_VERSION_KINDS:
            raise ValueError(f"unknown scene version kind: {kind}")
        chapter = await self.chapters.get(scene.chapter_id)
        if chapter is None:
            raise NotFoundError("scene not found")
        text = scene.body
        digest = content_hash(text)
        if kind in ("manual", "comment-anchor"):
            latest = await self.scene_versions.latest_for_scene(scene.id)
            if latest is not None and latest.content_hash == digest:
                return latest
        return await self.scene_versions.create(
            novel_id=chapter.novel_id,
            scene_id=scene.id,
            content_hash=digest,
            text=text,
            char_count=len(text),
            kind=kind,
            label=(label or "").strip() or None,
            restored_from_version_id=restored_from_version_id,
        )

    def _version_read(self, row: SceneVersion, live_hash: str) -> SceneVersionRead:
        """One version row as history metadata, its live flag derived by
        hash equality against the live scene -- never by list position."""
        return SceneVersionRead.model_validate(row).model_copy(
            update={"is_live": row.content_hash == live_hash}
        )

    async def list_scene_versions(self, scene_id: UUID) -> Sequence[SceneVersionRead]:
        """The scene's history, newest first, metadata only. Raise
        NotFoundError for an absent or unowned scene."""
        scene = await self.get_scene(scene_id)
        live_hash = body_version(scene.body)
        rows = await self.scene_versions.list_for_scene(scene.id)
        return [self._version_read(row, live_hash) for row in rows]

    async def get_scene_version(self, scene_id: UUID, version_id: UUID) -> SceneVersionDetailRead:
        """One version whole, under its scene and owner. A version of
        another scene or another user answers as absent, like the
        scene itself."""
        scene = await self.get_scene(scene_id)
        row = await self.scene_versions.get(scene.id, version_id)
        if row is None:
            raise NotFoundError("scene version not found")
        return SceneVersionDetailRead.model_validate(row).model_copy(
            update={"is_live": row.content_hash == body_version(scene.body)}
        )

    async def snapshot_scene(self, scene_id: UUID, payload: SceneVersionCreate) -> SceneVersionRead:
        """Snapshot the live body as a manual version and answer its row.

        Taken under the book lock from the committed body re-read there,
        so a snapshot racing an autosave saves the text that landed, not
        a pre-lock snapshot of it. Unchanged text answers the latest
        row (the writer's consecutive dedup) and writes nothing new.
        Raise NotFoundError for an absent or unowned scene.
        """
        scene = await self.get_scene(scene_id)
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        await lock_novel(self.session, user_id=self.user_id, novel_id=chapter.novel_id)
        committed = await self.scenes.committed_body(scene_id)
        if committed is None:
            raise NotFoundError("scene not found")
        await self.session.refresh(scene)
        row = await self.append_scene_version(scene, kind="manual", label=payload.label)
        await self.session.commit()
        return self._version_read(row, body_version(scene.body))

    async def restore_scene_version(
        self, scene_id: UUID, version_id: UUID, payload: SceneRestore
    ) -> SceneRead:
        """Restore one version whole, as one edit with one commit.

        Non-committing until complete -- never ``update_scene``, which
        commits itself and would strand the appended row: under the
        book lock, the version is proved the scene's own (another
        scene's or user's version is a 404), a carried
        ``expected_version`` is the compare-and-swap stamp against the
        committed body (a moved stamp raises ``SceneConflictError``
        carrying the stored scene and writes nothing), then the body
        write, its word-count delta and the novel touch land through
        the scene repository's save, a ``restore`` row naming its
        source is appended, and the one commit closes the transaction.
        When the live text already equals the target, the live scene
        is answered and nothing is written -- no second restore row
        for a restore that changed nothing.
        """
        scene = await self.get_scene(scene_id)
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        novel_id = chapter.novel_id
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        old_body = await self.scenes.committed_body(scene_id)
        if old_body is None:
            raise NotFoundError("scene not found")
        target = await self.scene_versions.get(scene.id, version_id)
        if target is None:
            raise NotFoundError("scene version not found")
        expected = payload.expected_version
        if expected is not None and expected != body_version(old_body):
            raise await self._stored_scene_conflict(scene)
        if target.content_hash == body_version(old_body):
            await self.session.refresh(scene)
            (words,) = await self.scenes.count_words(scene.body)
            return self._scene_with_words(scene, words)
        old_words, new_words = await self.scenes.count_words(old_body, target.text)
        delta = new_words - old_words
        scene = await self.scenes.save(scene, {"body": target.text}, novel_id)
        if delta:
            await self.daily_words.add_words(novel_id, datetime.now(UTC).date(), delta)
        await self.append_scene_version(scene, kind="restore", restored_from_version_id=target.id)
        await self.session.commit()
        return self._scene_with_words(scene, new_words)

    async def split_scene(
        self, scene_id: UUID, payload: SceneSplitCreate
    ) -> tuple[SceneRead, SceneRead]:
        """Split an owned scene into two, in one transaction under the book lock.

        The old scene keeps its title and labels and takes ``before`` as its
        body; a new scene carrying the requested title and no labels takes
        ``after`` and sits directly after it. The chapter is renumbered in
        the same transaction with the new id after the old, so the written
        order the client shows is the committed one — the following scenes
        moved a number, never a "last written" (``renumber`` pins each
        survivor's ``updated_at``, D8).

        Both slices are canonicalized through the one scene profile. The
        activity's delta is the new total body words (both scenes) minus the
        old committed body's: when the split line becomes the title, words
        leave the bodies and the day records that loss honestly.

        A carried ``expected_version`` is a compare-and-swap against the
        committed body read under the lock; a stamp that moved raises
        ``SceneConflictError`` carrying the stored scene and nothing is
        written. Return the two reads, each with its word count and stamp.
        Raise NotFoundError for an absent or unowned scene.
        """
        scene = await self.get_scene(scene_id)
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        novel_id = chapter.novel_id
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        # The old body is re-read under the lock: the get above may predate a
        # concurrent save, and both the stamp and the diff count from the
        # committed prose (update_scene's own rule).
        old_body = await self.scenes.committed_body(scene_id)
        if old_body is None:
            # A delete committed while this split waited for the lock.
            raise NotFoundError("scene not found")
        expected = payload.expected_version
        if expected is not None and expected != body_version(old_body):
            error = await self._stored_scene_conflict(scene)
            raise error
        before = canonicalize(payload.before, SCENE_PROFILE_ID).text
        after = canonicalize(payload.after, SCENE_PROFILE_ID).text
        # The chapter's current order, read under the lock: the new row's
        # seat and the renumber both come from this read, never from the
        # pre-lock instance's position, which a reorder may have moved.
        current = [row.id for row in await self.scenes.list_for_chapter(chapter.id)]
        if scene_id not in current:
            raise NotFoundError("scene not found")
        index = current.index(scene_id)
        created = await self.scenes.create(
            chapter.id,
            novel_id,
            payload.title.strip(),
            after,
            None,
            None,
            position=index + 2,
        )
        await self.scenes.renumber(
            chapter.id, [*current[: index + 1], created.id, *current[index + 1 :]]
        )
        old_words, before_words, after_words = await self.scenes.count_words(
            old_body, before, after
        )
        # ``create`` above and ``save`` here already advance the novel's
        # timestamp; a second bump would only repeat the same write.
        scene = await self.scenes.save(scene, {"body": before}, novel_id)
        delta = before_words + after_words - old_words
        if delta:
            await self.daily_words.add_words(novel_id, datetime.now(UTC).date(), delta)
        # Read the rows back under the lock: the refreshed positions are the
        # renumber's, and the response is what the client caches.
        await self.session.refresh(scene)
        await self.session.refresh(created)
        await self.session.commit()
        return (
            self._scene_with_words(scene, before_words),
            self._scene_with_words(created, after_words),
        )

    async def undo_scene_split(self, scene_id: UUID, payload: SceneSplitUndo) -> SceneRead:
        """Undo one split, in one transaction under the book lock, then the
        chapter's.

        The chapter row is taken before any scene row — planning's own order,
        its save locking the chapter first and the written scene's link next —
        so a save and an undo queue instead of deadlocking. ``body`` is the
        original prose restored to the old scene;
        ``next_scene_id`` must be that scene's immediate successor in the
        chapter — the split's own new row — because the undo deletes it and
        closes the gap by renumbering the survivors in the same transaction.

        Both committed bodies are read under the lock, so a concurrent save
        cannot stale the stamps or the activity diff. Carried stamps are
        compare-and-swaps, checked in a fixed order: the old scene's
        ``expected_version`` first — the URL's subject, so a stale one names
        the old scene — then the successor's adjacency, then its
        ``next_expected_version``. A moved or non-adjacent row raises
        ``SceneConflictError`` carrying the stored scene, and nothing is
        written. A non-adjacent successor is a deleted, moved or replaced
        row, never a row this undo removes. A successor carrying attached
        passages refuses the same way, naming the successor: the undo
        deletes that scene and would cascade its passage links, so the
        writer detaches them first and undoes after.

        The activity's delta is the restored body's words minus what the two
        halves held together. Return the restored scene with its word count
        and stamp; raise NotFoundError for an absent or unowned scene.
        """
        scene = await self.get_scene(scene_id)
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        novel_id = chapter.novel_id
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        # Planning's aggregate save locks this chapter row before it touches a
        # written scene: its compare-and-swap reads the stamp under the lock,
        # then its link's INSERT takes the scene's FK KEY SHARE. Take the same
        # chapter row here, after the book lock and before the successor's
        # delete, so the two writers queue on the chapter instead of each
        # holding a row the other needs — a delete's row lock against
        # planning's KEY SHARE is PostgreSQL's 40P01.
        await self.chapters.lock(chapter.id)
        old_body = await self.scenes.committed_body(scene_id)
        if old_body is None:
            raise NotFoundError("scene not found")
        # The URL's subject answers first: a stale old stamp reports the old
        # scene, so the writer sees the prose they actually raced. Only then
        # does the successor check and its stamp matter.
        expected = payload.expected_version
        if expected is not None and expected != body_version(old_body):
            error = await self._stored_scene_conflict(scene)
            raise error
        next_scene = await self.scenes.get(payload.next_scene_id)
        current = [row.id for row in await self.scenes.list_for_chapter(chapter.id)]
        index = current.index(scene_id) if scene_id in current else -1
        if (
            next_scene is None
            or next_scene.chapter_id != chapter.id
            or index < 0
            or index + 1 >= len(current)
            or current[index + 1] != payload.next_scene_id
        ):
            # The split's row is no longer the immediate successor: the undo
            # would delete the wrong words, so it writes nothing.
            error = await self._stored_scene_conflict(next_scene or scene)
            raise error
        next_body = await self.scenes.committed_body(payload.next_scene_id)
        if next_body is None:
            error = await self._stored_scene_conflict(scene)
            raise error
        next_expected = payload.next_expected_version
        if next_expected is not None and next_expected != body_version(next_body):
            error = await self._stored_scene_conflict(next_scene)
            raise error
        # The successor's attached passages refuse the undo: deleting the
        # successor would cascade its links away silently. The attach takes
        # this same book lock before it reads or writes a link, so a
        # concurrent attach is serialized against this check: the undo
        # reads whatever link is committed at the moment it holds the lock.
        # The refusal is the house conflict carrying the successor, and
        # nothing is written — detach first, then undo.
        if await self.passages.list_for_scene(payload.next_scene_id):
            error = await self._stored_scene_conflict(next_scene)
            raise error
        restored = canonicalize(payload.body, SCENE_PROFILE_ID).text
        old_words, next_words, restored_words = await self.scenes.count_words(
            old_body, next_body, restored
        )
        scene = await self.scenes.save(scene, {"body": restored}, novel_id)
        await self.session.delete(next_scene)
        # The flush makes the delete visible to the survivor read below, or
        # the renumber would count the row it just removed (delete_chapter's
        # own note).
        await self.session.flush()
        survivors = await self.scenes.list_for_chapter(chapter.id)
        await self.scenes.renumber(chapter.id, [row.id for row in survivors])
        # The chapter stamp is planning's compare-and-swap: the successor the
        # delete above removed just lost its FK link from any plan, so an open
        # planning draft still carrying that id must meet a moved stamp and
        # reload (409), not the 422 an unchanged stamp would earn for a scene
        # it no longer owns (delete_scene's contract). The restored save
        # above already advanced the novel's row; the chapter is the row
        # planning reads.
        chapter.updated_at = datetime.now(UTC)
        delta = restored_words - old_words - next_words
        if delta:
            await self.daily_words.add_words(novel_id, datetime.now(UTC).date(), delta)
        await self.session.refresh(scene)
        await self.session.commit()
        return self._scene_with_words(scene, restored_words)

    async def delete_scene(self, scene_id: UUID) -> None:
        """Delete one scene and close the gap it leaves in the numbering.

        Always allowed (D16): an empty chapter is a real state, so the last
        scene may go and the chapter reads honestly at zero. The delete, the
        survivors' renumber, the chapter's stamp and the novel's timestamp
        bump are one transaction under the book's row lock, the one every
        append takes, then the chapter's: the chapter row is locked before the
        scene row, planning's own order, so a planning save and this delete
        queue instead of deadlocking (40P01). The renumber moves a position,
        never a "last written" —
        ``renumber`` pins each survivor's ``updated_at`` to itself, while the
        chapter advances: the FK's SET NULL unlinks any plan, so planning's
        compare-and-swap must see the moved stamp and reload. The novel's row
        advances too (D8). The removed words count negative on today's activity
        row, re-read under the lock so a concurrent save cannot stale the
        subtraction. Raise NotFoundError for an absent or unowned scene.
        """
        scene = await self.get_scene(scene_id)
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        chapter_id, novel_id = chapter.id, chapter.novel_id
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        # The chapter row before the scene row, planning's order: its save
        # locks the chapter first and then takes the written scene's FK KEY
        # SHARE, so a delete that locked the scene first and stamped the
        # chapter at commit would deadlock against it (40P01). With this lock
        # the delete waits at the chapter and lands after the save commits.
        await self.chapters.lock(chapter_id)
        removed_body = await self.scenes.committed_body(scene_id)
        (removed_words,) = await self.scenes.count_words(removed_body or "")
        result = await self.session.execute(
            delete(Scene).where(Scene.id == scene_id, Scene.user_id == self.user_id)
        )
        if getattr(result, "rowcount", 0) == 0:
            raise NotFoundError("scene not found")
        survivors = await self.scenes.list_for_chapter(chapter_id)
        await self.scenes.renumber(chapter_id, [survivor.id for survivor in survivors])
        # The chapter stamp is planning's compare-and-swap: the aggregate's
        # `expected_version` and the dock's pre-read both read it. The delete
        # nulls any plan's `scene_id` through the FK, so an open planning
        # draft still carrying the removed scene must meet a moved stamp and
        # reload (409), not the 422 an unchanged stamp would earn for the id
        # it no longer owns. Assigning the loaded row flushes with this one
        # commit; the survivors keep their own stamps above.
        chapter.updated_at = datetime.now(UTC)
        await self.scenes.touch_novel(novel_id)
        if removed_words:
            await self.daily_words.add_words(novel_id, datetime.now(UTC).date(), -removed_words)
        await self.session.commit()

    async def reorder_scenes(self, chapter_id: UUID, ids: Sequence[UUID]) -> None:
        """Rewrite the chapter's scene order as the one whole the body carries.

        The chapter-order contract one level down: the body must be exactly
        the chapter's current ids — the same set, the same length. Both the
        comparison and the rewrite sit under the book's row lock, the one
        every append takes: a scene added or deleted beside the reorder
        either commits before the read (and the body, now short or long, is
        refused) or waits and takes its number after the rewrite. A body
        that repeats an id is refused the same way. On a mismatch nothing is
        written and ``OrderMismatchError`` carries the stored ids in their
        position order, what the client reverts to. The rewrite is
        ``renumber`` (each row's ``updated_at`` pinned to itself: an
        arrangement is not a write, D8); the novel's row advances. Commit
        once. Raise NotFoundError for an absent or unowned chapter.
        """
        chapter = await self.get_chapter(chapter_id)
        novel_id = chapter.novel_id
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        current = [scene.id for scene in await self.scenes.list_for_chapter(chapter_id)]
        # Set and length, one comparison each: the set catches an id the
        # chapter does not hold (a deleted scene, a foreign one), the length
        # a body that repeats an id. Nothing is written before both agree.
        if set(ids) != set(current) or len(ids) != len(current):
            raise OrderMismatchError(current, key="scene_ids")
        await self.scenes.renumber(chapter_id, ids)
        await self.scenes.touch_novel(novel_id)
        await self.session.commit()
