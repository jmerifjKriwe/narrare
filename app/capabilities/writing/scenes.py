"""Writing scenes seam, split out of the service module: one mixin of
WritingService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and setup guard stay in
base.py.
"""

import re
from collections.abc import Awaitable, Callable, Sequence  # noqa: TC003
from datetime import UTC, datetime
from difflib import SequenceMatcher
from itertools import zip_longest
from uuid import UUID, uuid4

from sqlalchemy import delete, inspect
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.writing.base import WritingServiceBase
from app.capabilities.writing.errors import (
    CommentAmbiguousError,
    CommentPassageNotFoundError,
    FieldRefusedError,
    NotFoundError,
    OrderMismatchError,
    SceneConflictError,
)
from app.capabilities.writing.models import (
    SCENE_COMMENT_STATES,
    SCENE_VERSION_KINDS,
    SceneComment,
    SceneVersion,
)
from app.capabilities.writing.schemas import (
    DiffHunkRead,
    DiffWordPairRead,
    DisplacedSceneDetailRead,
    DisplacedSceneRead,
    DisplacedSceneRestore,
    SceneCommentCreate,
    SceneCommentRead,
    SceneCommentUpdate,
    SceneCreate,
    SceneDiffRead,
    SceneRead,
    SceneRecoveryApply,
    SceneRestore,
    SceneSplitCreate,
    SceneSplitUndo,
    SceneUpdate,
    SceneVersionCreate,
    SceneVersionDetailRead,
    SceneVersionRead,
)
from app.kernel.content import (
    canonicalize,
    parse_document,
    project_document,
    project_text,
    serialize_document,
)
from app.kernel.content.ast import Document
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import Chapter, Scene
from app.kernel.contracts.positions import lock_novel
from app.kernel.evidence import (
    CONTEXT_CHARACTERS,
    Ambiguous,
    NotFound,
    Resolved,
    content_hash,
    resolve_quote,
)
from app.kernel.interchange.report import ImportReport  # noqa: TC001  the hooks' annotations


def body_version(body: str) -> str:
    """The prose's stamp: the body's SHA-256, the scene read's
    ``body_version`` and the value a body write carries back as
    ``expected_version``. Content, not a row timestamp — a title or label
    edit leaves it alone, so the conflict is exactly the prose race. The
    kernel's ``content_hash`` is the one hash over stored text; the check's
    materialised versions cite the same stamp this read carries."""
    return content_hash(body)


def effective_anchor_state(
    quote: str | None, anchor_state: str | None, *, scene_live: bool
) -> str | None:
    """The anchor verdict a read answers (evidence 6.5's derived stale).

    A passage comment whose scene is gone reads ``stale`` whatever the
    stored column says -- derived, never written, so no delete path can
    forget to mark it. A scene-level comment (no quote) never reads
    stale: its only binding is the cited version.
    """
    if quote is None:
        return None
    if not scene_live:
        return "stale"
    return anchor_state


DIFF_MAX_PARAGRAPHS = 1000
"""Over this many blocks on either side the derived diff refuses
(design 11): the honest too-large shape, never a truncated diff. The
largest scene fixture the tree tests today is 8 paragraphs
(test_scene_passages), so the cap sits two orders above it."""

DIFF_MAX_PARAGRAPH_TOKENS = 1000
"""Over this many normal-form tokens in one changed paragraph the
word highlight refuses (``word_pairs`` null, an honest paragraph-level
replace). The same largest fixture's paragraphs run to ~91 tokens."""

DIFF_HUNK_KINDS = ("equal", "delete", "insert", "replace")
"""The closed hunk vocabulary of the derived diff (design 5.3A)."""


DIFF_MIN_PAIR_SIMILARITY = 0.35
"""A position-paired paragraph pair whose normal-form token ratio
falls below this reads as unrelated paragraphs: word_pairs null for
the hunk instead of an invented word-by-word diff between them."""

DIFF_MAX_WORD_DIFF_TOKENS = 10000
"""The cumulative budget of normal-form tokens (both sides) the word
highlight may spend across one diff. A pair that would exceed it --
and every later replace hunk -- answers word_pairs null; the budget
bounds total matcher work no matter how many paragraphs changed."""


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
        # Reload the instance under the lock: if another writer committed B
        # after we read A, assigning A to the stale instance emits no UPDATE.
        # The version check, activity diff and write must all start from B.
        fresh = await self.scenes.get_fresh(scene_id)
        if fresh is None:
            raise NotFoundError("scene not found")
        scene = fresh
        old_body = scene.body
        expected = changes.expected_version
        body_written = changes.body is not None and "body" in changes.model_fields_set
        if expected is not None and body_written and expected != body_version(old_body):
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
        if new_body is not None and new_body != old_body:
            # The landed autosave re-resolves passage anchors (design
            # 6.3): existence-guarded, so a comment-free scene pays one
            # check and no resolver scan.
            await self._reresolve_scene(scene)
        await self.session.commit()
        (words,) = await self.scenes.count_words(scene.body)
        return self._scene_with_words(scene, words)

    async def recovery_apply_scene(self, scene_id: UUID, payload: SceneRecoveryApply) -> SceneRead:
        """Apply the recovery reader's draft as the scene's stored prose.

        Its own door, not the ordinary PUT: the replaced prose keeps its
        manual version in the write's own transaction, so a server that
        does not know this route answers 404 before any prose changes.

        Under the book lock: an absent or unowned scene is the 404; a
        carried ``expected_version`` is the compare-and-swap stamp against
        the body read under that lock — a moved stamp raises
        ``SceneConflictError`` carrying the stored scene and writes neither
        text nor version. When the body changes, the replaced text is
        preserved through ``append_scene_version`` (a manual snapshot,
        deduplicated only when already the latest manual row); the body
        write, the daily-words delta and anchor re-resolution land in the
        same transaction, and one commit closes it.
        """
        scene = await self.get_scene(scene_id)
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        novel_id = chapter.novel_id
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        fresh = await self.scenes.get_fresh(scene_id)
        if fresh is None:
            raise NotFoundError("scene not found")
        scene = fresh
        old_body = scene.body
        expected = payload.expected_version
        if expected is not None and expected != body_version(old_body):
            (words,) = await self.scenes.count_words(scene.body)
            raise SceneConflictError(self._scene_with_words(scene, words))
        new_body = canonicalize(payload.body, SCENE_PROFILE_ID).text
        delta = 0
        if new_body != old_body:
            await self.append_scene_version(scene, kind="manual")
            old_words, new_words = await self.scenes.count_words(old_body or "", new_body)
            delta = new_words - old_words
        scene = await self.scenes.save(scene, {"body": new_body}, novel_id)
        if delta:
            await self.daily_words.add_words(novel_id, datetime.now(UTC).date(), delta)
        if new_body != old_body:
            await self._reresolve_scene(scene)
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

    @staticmethod
    def _displaced_read(row: SceneVersion) -> DisplacedSceneRead:
        """One assigned rescue row as metadata; an unassigned row is absent."""
        import_id = row.import_id
        if import_id is None:
            raise NotFoundError("displaced scene not found")
        return DisplacedSceneRead(
            id=row.id,
            import_id=import_id,
            source_scene_id=row.scene_id,
            title=row.source_title,
            chapter_id=row.source_chapter_id,
            chapter_title=row.source_chapter_title,
            position=row.source_position,
            char_count=row.char_count,
            content_hash=row.content_hash,
            created_at=row.created_at,
        )

    async def list_displaced_scenes(self, novel_id: UUID) -> Sequence[DisplacedSceneRead]:
        """The novel's assigned rescue rows, newest import first."""
        novel = await self.novels.get(novel_id)
        if novel is None:
            raise NotFoundError("novel not found")
        rows = await self.scene_versions.list_displaced_for_novel(novel_id)
        return [self._displaced_read(row) for row in rows]

    async def get_displaced_scene(
        self, novel_id: UUID, version_id: UUID
    ) -> DisplacedSceneDetailRead:
        """One assigned rescue row and its stored text under its novel."""
        novel = await self.novels.get(novel_id)
        if novel is None:
            raise NotFoundError("novel not found")
        row = await self.scene_versions.get_displaced(novel_id, version_id)
        if row is None:
            raise NotFoundError("displaced scene not found")
        read = self._displaced_read(row)
        return DisplacedSceneDetailRead(**read.model_dump(), text=row.text)

    async def restore_displaced_scene(
        self, novel_id: UUID, version_id: UUID, payload: DisplacedSceneRestore
    ) -> SceneRead:
        """Restore one rescue row as a new scene in an owned chapter of the novel."""
        novel = await self.novels.get(novel_id)
        if novel is None:
            raise NotFoundError("novel not found")
        await lock_novel(self.session, user_id=self.user_id, novel_id=novel_id)
        row = await self.scene_versions.get_displaced(novel_id, version_id)
        if row is None:
            raise NotFoundError("displaced scene not found")
        chapter = await self.chapters.get(payload.chapter_id)
        if chapter is None or chapter.novel_id != novel_id:
            raise NotFoundError("chapter not found")
        body = canonicalize(row.text, SCENE_PROFILE_ID).text
        scene = await self.scenes.create(
            chapter.id,
            novel_id,
            row.source_title or "",
            body,
            None,
            None,
        )
        (words,) = await self.scenes.count_words(scene.body)
        if words:
            await self.daily_words.add_words(novel_id, datetime.now(UTC).date(), words)
        await self.session.commit()
        return self._scene_with_words(scene, words)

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
        carrying the stored scene and writes nothing). Preserve changed
        outgoing text as a manual snapshot unless already latest.
        The body write, word-count delta and novel touch land through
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
        # The scene loaded before the lock may predate a concurrent
        # commit (identity map): refresh under the lock so the CAS,
        # the live-equal check and the body assignment (an A->A
        # assignment on a stale instance emits no UPDATE and would
        # silently leave the concurrent text in the row) all read
        # the committed body (PR #1435 F3).
        await self.session.refresh(scene)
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
        await self.append_scene_version(scene, kind="manual")
        old_words, new_words = await self.scenes.count_words(old_body, target.text)
        delta = new_words - old_words
        scene = await self.scenes.save(scene, {"body": target.text}, novel_id)
        if delta:
            await self.daily_words.add_words(novel_id, datetime.now(UTC).date(), delta)
        await self.append_scene_version(scene, kind="restore", restored_from_version_id=target.id)
        await self._reresolve_scene(scene)
        await self.session.commit()
        return self._scene_with_words(scene, new_words)

    @staticmethod
    def _diff_paragraphs(text: str) -> list[tuple[str, str]]:
        """Stored text as (stored, normal-form) paragraph pairs, in order.

        Each top-level block is one paragraph unit: the rendered text is
        that block serialized on its own (the 5.3A wrapper -- parse, then
        ``Document(children=[block])`` through the serializer), and the
        comparison text is the same block's plain projection, where
        markers vanish. A block that serializes to nothing (a dropped
        construct) carries no paragraph and is skipped.
        """
        paragraphs: list[tuple[str, str]] = []
        for block in parse_document(text).children:
            stored = serialize_document(Document(children=[block]), SCENE_PROFILE_ID)
            if not stored:
                continue
            paragraphs.append((stored, project_document(Document(children=[block]))))
        return paragraphs

    @staticmethod
    def _stored_tokens(text: str) -> tuple[list[str], list[str]]:
        """Stored tokens with the whitespace before each (separators kept).

        The highlight renders from these spans, so a hard break or any
        other stored whitespace survives into the face instead of being
        rejoined with single spaces. ``seps[i]`` is the whitespace run
        immediately before ``tokens[i]`` (empty for the first token
        unless the text leads with whitespace); a trailing run after
        the last token belongs to no token and is dropped.
        """
        tokens: list[str] = []
        seps: list[str] = []
        pending = ""
        for part in re.split(r"(\s+)", text):
            if not part:
                continue
            if part.isspace():
                pending = part
            else:
                tokens.append(part)
                seps.append(pending)
                pending = ""
        return tokens, seps

    @staticmethod
    def _diff_word_pairs(
        old_paragraph: tuple[str, str], new_paragraph: tuple[str, str]
    ) -> list[DiffWordPairRead] | None:
        """Token pairs for one changed paragraph pair, or None (5.3A).

        The token diff runs over the normal forms; each pair carries
        the opcode ``kind`` that diff decided (equal/replace/insert/
        delete, computed on NORMAL-form tokens -- a marker change on an
        unchanged word is ``equal``, never a highlight) and the stored
        tokens at the same positions, markers and separators included.
        None -- an honest paragraph-level replace -- when either side
        is over the per-paragraph token cap, when the pair's normal
        forms are dissimilar (token ratio under
        ``DIFF_MIN_PAIR_SIMILARITY``: position pairing would invent
        word diffs between unrelated paragraphs), or when stored and
        normal token counts disagree (a list block's markers have no
        normal tokens to map onto), so the highlight never guesses.
        """
        old_stored, old_normal = old_paragraph
        new_stored, new_normal = new_paragraph
        old_tokens = old_normal.split()
        new_tokens = new_normal.split()
        if (
            len(old_tokens) > DIFF_MAX_PARAGRAPH_TOKENS
            or len(new_tokens) > DIFF_MAX_PARAGRAPH_TOKENS
        ):
            return None
        old_stored_tokens, old_seps = SceneMixin._stored_tokens(old_stored)
        new_stored_tokens, new_seps = SceneMixin._stored_tokens(new_stored)
        if len(old_stored_tokens) != len(old_tokens) or len(new_stored_tokens) != len(new_tokens):
            return None
        matcher = SequenceMatcher(None, old_tokens, new_tokens, autojunk=False)
        if matcher.ratio() < DIFF_MIN_PAIR_SIMILARITY:
            return None
        pairs: list[DiffWordPairRead] = []
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                pairs.extend(
                    DiffWordPairRead(
                        old=old_stored_tokens[i],
                        new=new_stored_tokens[j],
                        kind=tag,
                        old_sep_before=old_seps[i],
                        new_sep_before=new_seps[j],
                    )
                    for i, j in zip(range(i1, i2), range(j1, j2), strict=True)
                )
            elif tag == "delete":
                pairs.extend(
                    DiffWordPairRead(
                        old=old_stored_tokens[i],
                        new="",
                        kind=tag,
                        old_sep_before=old_seps[i],
                        new_sep_before="",
                    )
                    for i in range(i1, i2)
                )
            elif tag == "insert":
                pairs.extend(
                    DiffWordPairRead(
                        old="",
                        new=new_stored_tokens[j],
                        kind=tag,
                        old_sep_before="",
                        new_sep_before=new_seps[j],
                    )
                    for j in range(j1, j2)
                )
            else:  # replace: pair by position, the tail against empty
                for i, j in zip_longest(range(i1, i2), range(j1, j2)):
                    pairs.append(
                        DiffWordPairRead(
                            old=old_stored_tokens[i] if i is not None else "",
                            new=new_stored_tokens[j] if j is not None else "",
                            kind=tag,
                            old_sep_before=old_seps[i] if i is not None else "",
                            new_sep_before=new_seps[j] if j is not None else "",
                        )
                    )
        return pairs

    @classmethod
    def _diff_texts(cls, old_text: str, new_text: str) -> SceneDiffRead:
        """The derived diff between two stored texts (design 5.3A).

        Paragraphs compare in the normal form -- a marker-only edit
        answers equal hunks while the rendered stored texts keep their
        markers -- with ``autojunk=False`` at both levels. Over the
        paragraph cap the answer is the too-large shape: no hunks and
        null counts, never a truncated diff.
        """
        old_paragraphs = cls._diff_paragraphs(old_text)
        new_paragraphs = cls._diff_paragraphs(new_text)
        if len(old_paragraphs) > DIFF_MAX_PARAGRAPHS or len(new_paragraphs) > DIFF_MAX_PARAGRAPHS:
            return SceneDiffRead(
                hunks=[], paragraphs_added=None, paragraphs_removed=None, too_large=True
            )
        opcodes = SequenceMatcher(
            None,
            [normal for _stored, normal in old_paragraphs],
            [normal for _stored, normal in new_paragraphs],
            autojunk=False,
        ).get_opcodes()
        if not opcodes:
            # Two empty texts: identical answers one equal hunk, like
            # every other identical pair.
            opcodes = [("equal", 0, 0, 0, 0)]
        added = sum(j2 - j1 for tag, _i1, _i2, j1, j2 in opcodes if tag in {"insert", "replace"})
        removed = sum(i2 - i1 for tag, i1, i2, _j1, _j2 in opcodes if tag in {"delete", "replace"})
        hunks: list[DiffHunkRead] = []
        spent = 0
        budget_done = False
        for tag, i1, i2, j1, j2 in opcodes:
            if tag not in DIFF_HUNK_KINDS:  # SequenceMatcher's closed tag set
                raise ValueError(f"unknown diff hunk kind: {tag}")
            word_pairs: list[list[DiffWordPairRead]] | None = None
            if tag == "replace" and not budget_done and (i2 - i1) == (j2 - j1):
                # Only a cleanly 1:1 run pairs paragraphs by position; an
                # unequal run (an interior insert inside a change) has no
                # honest pairing and reads as a paragraph-level replace.
                collected: list[list[DiffWordPairRead]] | None = []
                for old_paragraph, new_paragraph in zip(
                    old_paragraphs[i1:i2], new_paragraphs[j1:j2], strict=True
                ):
                    cost = len(old_paragraph[1].split()) + len(new_paragraph[1].split())
                    if spent + cost > DIFF_MAX_WORD_DIFF_TOKENS:
                        # The cumulative budget is spent: this hunk and
                        # every later replace read without word pairs.
                        collected = None
                        budget_done = True
                        break
                    spent += cost
                    pair = cls._diff_word_pairs(old_paragraph, new_paragraph)
                    if pair is None:
                        collected = None
                        break
                    collected.append(pair)
                word_pairs = collected
            hunks.append(
                DiffHunkRead(
                    kind=tag,
                    old_start=i1,
                    old_end=i2,
                    new_start=j1,
                    new_end=j2,
                    old_texts=[stored for stored, _normal in old_paragraphs[i1:i2]],
                    new_texts=[stored for stored, _normal in new_paragraphs[j1:j2]],
                    word_pairs=word_pairs,
                )
            )
        return SceneDiffRead(
            hunks=hunks, paragraphs_added=added, paragraphs_removed=removed, too_large=False
        )

    async def diff_scene_versions(
        self, scene_id: UUID, version_id: UUID, against: str
    ) -> SceneDiffRead:
        """The derived diff of one version against another text (6.2).

        ``against`` is a version id of this scene or ``live`` -- the
        saved live body, read as stored; the read never flushes and
        writes nothing. A version of another scene or user, on either
        side, answers as absent like the scene itself. Nothing is
        stored: paragraphs compare in the normal form and render from
        the stored blocks (``_diff_texts``).
        """
        scene = await self.get_scene(scene_id)
        subject = await self.scene_versions.get(scene.id, version_id)
        if subject is None:
            raise NotFoundError("scene version not found")
        if against == "live":
            other_text = scene.body
        else:
            try:
                against_id = UUID(against)
            except ValueError:
                raise NotFoundError("scene version not found") from None
            other = await self.scene_versions.get(scene.id, against_id)
            if other is None:
                raise NotFoundError("scene version not found")
            other_text = other.text
        return self._diff_texts(subject.text, other_text)

    async def _comment_reads(
        self, scene: Scene, rows: Sequence[SceneComment]
    ) -> list[SceneCommentRead]:
        """Comment rows as reads, ``scene_moved`` derived for scene-level.

        The derivation is a hash comparison -- live ``body_version``
        against the cited version's hash -- never a stored verdict: a
        scene-level note is not stale because the scene was edited, it
        merely moved since its note. Passage comments always read
        ``scene_moved`` false here; their anchor verdict is the other
        axis, written by the body-write re-resolution hooks and read
        here through the derived-stale rule (a passage on a dead scene
        reads stale whatever the stored column says). The cited lookup
        is by version id alone: a comment parked on a survivor cites a
        version of the scene it stranded on.
        """
        # Liveness is asked, not assumed (evidence 6.5): the scene row
        # is re-read scoped, so a scene deleted under this read answers
        # derived stale instead of the stored verdict.
        scene_live = await self.scenes.get(scene.id) is not None
        live_hash = body_version(scene.body)
        cited_hashes: dict[UUID, str | None] = {}
        for row in rows:
            if row.scene_version_id not in cited_hashes:
                cited = await self.scene_versions.get_by_id(row.scene_version_id)
                cited_hashes[row.scene_version_id] = cited.content_hash if cited else None
        reads: list[SceneCommentRead] = []
        for row in rows:
            cited_hash = cited_hashes.get(row.scene_version_id)
            moved = row.quote is None and cited_hash is not None and cited_hash != live_hash
            reads.append(
                SceneCommentRead.model_validate(row).model_copy(
                    update={
                        "scene_moved": moved,
                        "anchor_state": effective_anchor_state(
                            row.quote, row.anchor_state, scene_live=scene_live
                        ),
                    }
                )
            )
        return reads

    async def _get_scene_comment(
        self, scene_id: UUID, comment_id: UUID
    ) -> tuple[Scene, SceneComment]:
        """One comment under its scene and owner; anything else is absent."""
        scene = await self.get_scene(scene_id)
        row = await self.scene_comments.get(scene.id, comment_id)
        if row is None:
            raise NotFoundError("scene comment not found")
        return scene, row

    async def list_scene_comments(self, scene_id: UUID) -> Sequence[SceneCommentRead]:
        """The scene's comments in creation order. Raise NotFoundError
        for an absent or unowned scene."""
        scene = await self.get_scene(scene_id)
        rows = await self.scene_comments.list_for_scene(scene.id)
        return await self._comment_reads(scene, rows)

    async def create_scene_comment(
        self, scene_id: UUID, payload: SceneCommentCreate
    ) -> SceneCommentRead:
        """Create a comment against the cited latest snapshot, one commit.

        Under the book lock the committed body is refreshed, the Task 2
        writer answers the cited version (``comment-anchor``, consulting
        only the latest row), and a passage quote resolves in the cited
        normal form with the client's context as disambiguation inputs
        only -- the stored quote/context are the server's own cut. A
        refused resolution (not found, ambiguous after context) raises
        before the commit, so no comment and no snapshot row land.
        Raise NotFoundError for an absent scene, FieldRefusedError for a
        blank body.
        """
        scene = await self.get_scene(scene_id)
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        if not payload.body.strip():
            raise FieldRefusedError(("body",), "comment body must not be empty")
        await lock_novel(self.session, user_id=self.user_id, novel_id=chapter.novel_id)
        committed = await self.scenes.committed_body(scene_id)
        if committed is None:
            raise NotFoundError("scene not found")
        await self.session.refresh(scene)
        cited = await self.append_scene_version(scene, kind="comment-anchor")
        quote_raw = payload.quote
        if quote_raw is None or not quote_raw.strip():
            row = await self.scene_comments.create(
                novel_id=chapter.novel_id,
                scene_id=scene.id,
                scene_version_id=cited.id,
                body=payload.body,
                quote=None,
                prefix=None,
                suffix=None,
                start_n=None,
                end_n=None,
                anchor_state=None,
            )
        else:
            normal = project_text(cited.text, SCENE_PROFILE_ID)
            verdict = resolve_quote(
                normal, quote_raw, payload.context_before, payload.context_after
            )
            if isinstance(verdict, Ambiguous):
                raise CommentAmbiguousError(len(verdict.hits))
            if isinstance(verdict, NotFound):
                raise CommentPassageNotFoundError()
            start, end = verdict.start_n, verdict.end_n
            row = await self.scene_comments.create(
                novel_id=chapter.novel_id,
                scene_id=scene.id,
                scene_version_id=cited.id,
                body=payload.body,
                quote=normal[start:end],
                prefix=normal[max(0, start - CONTEXT_CHARACTERS) : start],
                suffix=normal[end : end + CONTEXT_CHARACTERS],
                start_n=start,
                end_n=end,
                anchor_state="current",
            )
        read = (await self._comment_reads(scene, [row]))[0]
        await self.session.commit()
        return read

    async def update_scene_comment(
        self, scene_id: UUID, comment_id: UUID, payload: SceneCommentUpdate
    ) -> SceneCommentRead:
        """Rewrite a comment's body; the cited half never moves. Raise
        NotFoundError for an absent scene or comment under it."""
        if not payload.body.strip():
            raise FieldRefusedError(("body",), "comment body must not be empty")
        scene, row = await self._get_scene_comment(scene_id, comment_id)
        row = await self.scene_comments.save(row, {"body": payload.body})
        read = (await self._comment_reads(scene, [row]))[0]
        await self.session.commit()
        return read

    async def set_scene_comment_state(
        self, scene_id: UUID, comment_id: UUID, state: str
    ) -> SceneCommentRead:
        """Flip only the editorial state (``open``/``resolved``); the
        anchor verdict and offsets stand. Raise NotFoundError likewise."""
        if state not in SCENE_COMMENT_STATES:
            raise ValueError(f"unknown scene comment state: {state}")
        scene, row = await self._get_scene_comment(scene_id, comment_id)
        row = await self.scene_comments.save(row, {"state": state})
        read = (await self._comment_reads(scene, [row]))[0]
        await self.session.commit()
        return read

    async def delete_scene_comment(self, scene_id: UUID, comment_id: UUID) -> None:
        """Delete one comment; its cited version row stands. Raise
        NotFoundError for an absent scene or comment under it."""
        _scene, row = await self._get_scene_comment(scene_id, comment_id)
        await self.scene_comments.delete(row)
        await self.session.commit()

    async def _apply_anchor_verdict(
        self, row: SceneComment, verdict: Resolved | Ambiguous | NotFound
    ) -> None:
        """Write one stay verdict: the checked half answers for the live
        text, the cited half (version, quote, context, offsets) never
        moves. A hit at the cited offsets is ``current``, a hit elsewhere
        ``shifted``; ambiguous and not-found clear the checked offsets
        (no position exists -- the panel badge is their face)."""
        if isinstance(verdict, Resolved):
            state = (
                "current"
                if (verdict.start_n, verdict.end_n) == (row.start_n, row.end_n)
                else "shifted"
            )
            await self.scene_comments.save(
                row,
                {
                    "anchor_state": state,
                    "checked_start_n": verdict.start_n,
                    "checked_end_n": verdict.end_n,
                },
            )
        elif isinstance(verdict, Ambiguous):
            await self.scene_comments.save(
                row,
                {"anchor_state": "ambiguous", "checked_start_n": None, "checked_end_n": None},
            )
        else:
            await self.scene_comments.save(
                row,
                {"anchor_state": "stale", "checked_start_n": None, "checked_end_n": None},
            )

    async def _reresolve_scene(self, scene: Scene) -> None:
        """Re-resolve the scene's passage anchors against its live body.

        The one hook every landed body write shares (autosave, restore;
        split and undo layer their own order on top): existence-guarded
        -- a scene without passage comments pays one list read and no
        resolver scan (design 6.3's stated cost). Scene-level comments
        carry no anchor to move and are left alone.
        """
        rows = await self.scene_comments.list_for_scene(scene.id)
        passages = [row for row in rows if row.quote is not None]
        if not passages:
            return
        normal = project_text(scene.body, SCENE_PROFILE_ID)
        for row in passages:
            quote = row.quote
            if quote is None:
                continue
            verdict = resolve_quote(normal, quote, row.prefix, row.suffix)
            await self._apply_anchor_verdict(row, verdict)

    async def _rehome_passage_comment(
        self,
        row: SceneComment,
        target: Scene,
        snapshot: SceneVersion,
        normal: str,
        verdict: Resolved,
    ) -> None:
        """Move a passage comment to its new scene, citing its snapshot.

        The one sanctioned move of the cited half (design 6.6): beside
        ``scene_id``/``scene_version_id`` the cited offsets and server
        context rebaseline onto the snapshot the hit resolved in -- the
        words are the same, so checked and cited agree (``current``).
        """
        start, end = verdict.start_n, verdict.end_n
        await self.scene_comments.save(
            row,
            {
                "scene_id": target.id,
                "scene_version_id": snapshot.id,
                "quote": normal[start:end],
                "prefix": normal[max(0, start - CONTEXT_CHARACTERS) : start],
                "suffix": normal[end : end + CONTEXT_CHARACTERS],
                "start_n": start,
                "end_n": end,
                "anchor_state": "current",
                "checked_start_n": start,
                "checked_end_n": end,
            },
        )

    async def _split_reanchor(
        self, old_scene: Scene, new_scene: Scene, before: str, after: str
    ) -> None:
        """Split anchors (design 6.6), after the cut, never before it.

        Per passage comment on the old scene: first half found -- stays
        with the first-half verdict; not found there and unique in the
        second half -- re-homes to the new scene citing its split
        snapshot (appended here, once, in the split transaction);
        found in both or neither -- stays on the old scene with the
        first-half verdict (ambiguous or stale).
        """
        rows = await self.scene_comments.list_for_scene(old_scene.id)
        passages = [row for row in rows if row.quote is not None]
        if not passages:
            return
        first_normal = project_text(before, SCENE_PROFILE_ID)
        second_normal = project_text(after, SCENE_PROFILE_ID)
        second_snapshot: SceneVersion | None = None
        for row in passages:
            quote = row.quote
            if quote is None:
                continue
            verdict = resolve_quote(first_normal, quote, row.prefix, row.suffix)
            if isinstance(verdict, (Resolved, Ambiguous)):
                await self._apply_anchor_verdict(row, verdict)
                continue
            second = resolve_quote(second_normal, quote, row.prefix, row.suffix)
            if isinstance(second, Resolved):
                if second_snapshot is None:
                    second_snapshot = await self.append_scene_version(new_scene, kind="split")
                await self._rehome_passage_comment(
                    row, new_scene, second_snapshot, second_normal, second
                )
            else:
                await self._apply_anchor_verdict(row, verdict)

    async def _undo_reanchor(
        self,
        survivor: Scene,
        stranded: Sequence[SceneComment],
        snapshot: SceneVersion,
        merged_text: str,
    ) -> None:
        """Undo-split anchors (design 6.6), when the undo proceeded.

        The survivor's own passage comments re-resolve against the
        merged text as stays; a comment stranded on the deleted scene
        re-homes to the survivor on a unique hit (citing the merged
        snapshot) or parks stale there -- visible in its panel, never
        cascade-deleted with the scene row. A stranded scene-level
        note moves to the survivor keeping its cited version (its
        anchor axis stays NULL; only its scene binding follows).
        """
        await self._reresolve_scene(survivor)
        merged_normal = project_text(merged_text, SCENE_PROFILE_ID)
        for row in stranded:
            quote = row.quote
            if quote is None:
                await self.scene_comments.save(row, {"scene_id": survivor.id})
                continue
            verdict = resolve_quote(merged_normal, quote, row.prefix, row.suffix)
            if isinstance(verdict, Resolved):
                await self._rehome_passage_comment(row, survivor, snapshot, merged_normal, verdict)
            else:
                await self.scene_comments.save(
                    row,
                    {
                        "scene_id": survivor.id,
                        "anchor_state": "stale",
                        "checked_start_n": None,
                        "checked_end_n": None,
                    },
                )

    @staticmethod
    def _source_chapter_title(chapter: Chapter) -> str:
        """The chapter title before a revising import overwrites row.title.

        The kernel merge applies the file's title before calling the
        before-replace hook; the attribute history still carries the
        committed title the rescue metadata names.
        """
        history = inspect(chapter).attrs.title.history
        if history.deleted:
            return str(history.deleted[0])
        return chapter.title

    async def _rescue_displaced_scene(
        self,
        scene: Scene,
        chapter: Chapter,
        *,
        import_id: UUID,
        imported_at: datetime,
        source_chapter_title: str,
    ) -> SceneVersion:
        """Assign a reusable unimported snapshot, or create one rescue row."""
        digest = content_hash(scene.body)
        matches = await self.scene_versions.list_unassigned_import_replacements(
            chapter.novel_id, scene.id, digest
        )
        if len(matches) == 1:
            return await self.scene_versions.assign_import_rescue(
                matches[0],
                import_id=import_id,
                source_title=scene.title,
                source_chapter_id=chapter.id,
                source_chapter_title=source_chapter_title,
                source_position=scene.position,
                created_at=imported_at,
            )
        return await self.scene_versions.create_import_rescue(
            chapter.novel_id,
            scene.id,
            digest,
            scene.body,
            len(scene.body),
            import_id=import_id,
            source_title=scene.title,
            source_chapter_id=chapter.id,
            source_chapter_title=source_chapter_title,
            source_position=scene.position,
            created_at=imported_at,
        )

    def _import_lifecycle_hooks(
        self,
    ) -> tuple[
        Callable[[AsyncSession, UUID, Chapter], Awaitable[None]],
        Callable[[AsyncSession, UUID, Chapter, ImportReport], Awaitable[None]],
    ]:
        """The import-revision hooks (design 6.6): rescue each replaced scene
        under the import id before its chapter's scenes are deleted, then
        answer for every comment of the replaced scenes against the chapter's
        new scenes in position order. A passage comment with a unique hit
        re-homes citing a new-scene import-replace snapshot; every comment
        that does not re-home -- a passage with zero or several hits, and
        every scene-level note, which has no quote to resolve -- stays on its
        dead scene id -- passage comments reading derived stale, scene-level
        notes reading scene_moved only -- and tallies
        ``unanchored_comments`` on the report: reported, never dropped
        (OD-11 A).
        """
        import_id = uuid4()
        imported_at = datetime.now(UTC)
        replaced: dict[UUID, list[UUID]] = {}
        snapshots: dict[UUID, SceneVersion] = {}

        async def before_replace(_session: AsyncSession, _user_id: UUID, chapter: Chapter) -> None:
            source_chapter_title = self._source_chapter_title(chapter)
            old_scenes = await self.scenes.list_for_chapter_fresh(chapter.id)
            replaced[chapter.id] = [old.id for old in old_scenes]
            for old in old_scenes:
                await self._rescue_displaced_scene(
                    old,
                    chapter,
                    import_id=import_id,
                    imported_at=imported_at,
                    source_chapter_title=source_chapter_title,
                )

        async def after_replace(
            _session: AsyncSession, _user_id: UUID, chapter: Chapter, report: ImportReport
        ) -> None:
            old_ids = replaced.get(chapter.id, [])
            if not old_ids:
                return
            new_scenes = await self.scenes.list_for_chapter(chapter.id)
            normals = {new.id: project_text(new.body, SCENE_PROFILE_ID) for new in new_scenes}
            for old_id in old_ids:
                rows = await self.scene_comments.list_for_scene(old_id)
                for row in rows:
                    quote = row.quote
                    if quote is None:
                        # Scene-level: no quote to resolve, so it cannot
                        # re-home -- dead id, tallied like any unresolved
                        # comment (reported, never dropped silently).
                        report.unanchored_comments += 1
                        continue
                    hits: list[tuple[Scene, Resolved]] = []
                    ambiguous = False
                    for new in new_scenes:
                        verdict = resolve_quote(normals[new.id], quote, row.prefix, row.suffix)
                        if isinstance(verdict, Resolved):
                            hits.append((new, verdict))
                        elif isinstance(verdict, Ambiguous):
                            ambiguous = True
                    if len(hits) == 1 and not ambiguous:
                        target, verdict = hits[0]
                        snapshot = snapshots.get(target.id)
                        if snapshot is None:
                            snapshot = await self.append_scene_version(
                                target, kind="import-replace"
                            )
                            snapshots[target.id] = snapshot
                        await self._rehome_passage_comment(
                            row, target, snapshot, normals[target.id], verdict
                        )
                    else:
                        report.unanchored_comments += 1

        return before_replace, after_replace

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
        # The pre-split snapshot (design 6.6): the whole body as one
        # split row on the old scene, before the cut -- refreshed so
        # the writer hashes the committed text read under the lock.
        await self.session.refresh(scene)
        await self.append_scene_version(scene, kind="split")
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
        await self._split_reanchor(scene, created, before, after)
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
        # Reload the scene under the held locks: the get before the lock may
        # predate a concurrent commit (identity map), and assigning the
        # restored body to that stale instance emits no UPDATE — the row
        # would keep the concurrent prose behind a successful response while
        # the successor is deleted. The stamp check and the save both start
        # from the committed row (update_scene's rule).
        scene = await self.scenes.get_fresh(scene_id)
        if scene is None:
            raise NotFoundError("scene not found")
        old_body = scene.body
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
        # The successor's comments strand on its dead id once the row
        # goes (design 6.6): read them before the delete.
        stranded = await self.scene_comments.list_for_scene(payload.next_scene_id)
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
        merged_snapshot = await self.append_scene_version(scene, kind="split")
        await self._undo_reanchor(scene, stranded, merged_snapshot, restored)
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
