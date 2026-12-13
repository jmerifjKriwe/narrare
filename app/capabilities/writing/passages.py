"""Attached-passage packing: the fixed budget slice and its verdict.

One helper, two readers: the lore dock's ``included`` verdict and the
continuation assembly pack by the same rule, so the card's claim is
exactly the set the prompt would use. Packing is prefix packing in
attach order — passages enter whole until the first that no longer
fits; packing stops there and every later passage is excluded whole,
never cut mid-passage. A single passage larger than the slice therefore
never enters while attached and shows as overflow from the first chip.

The scene-passage attach/detach service mixin also lives here, beside
the packing rule its reads use.
"""

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003

from sqlalchemy.exc import IntegrityError

from app.capabilities.writing.base import WritingServiceBase
from app.capabilities.writing.errors import (
    NotFoundError,
    PassageAlreadyAttachedError,
    PassageNotFoundError,
)
from app.capabilities.writing.schemas import ScenePassageRead
from app.kernel.contracts.positions import lock_novel
from app.kernel.db.sqlstate import FOREIGN_KEY_VIOLATION, UNIQUE_VIOLATION

PASSAGE_CHAR_BUDGET = 2400
"""The passage slice's fixed character ceiling, independent of the
resolved model profile: the joined research block (heading, intro and
the included texts) is at most this long."""

PASSAGES_HEADING = "## Research passages for this scene"
PASSAGES_INTRO = (
    "These passages are research material the author attached to this scene. "
    "Use them as reference; they are not canon and do not override the manuscript."
)


def included_prefix(texts: Sequence[str]) -> int:
    """How many leading texts fit the joined block within the budget.

    The block is the heading, the intro and the texts joined by blank
    lines; the count is the longest prefix whose block length stays at
    or under :data:`PASSAGE_CHAR_BUDGET`. Prefix, not best-fit: the
    first text that does not fit stops the count, and every later text
    is excluded whole beside it.
    """
    total = len(PASSAGES_HEADING) + 2 + len(PASSAGES_INTRO) + 2
    count = 0
    for text in texts:
        addition = len(text) + (2 if count else 0)
        if total + addition > PASSAGE_CHAR_BUDGET:
            break
        total += addition
        count += 1
    return count


def passage_block(texts: Sequence[str]) -> str:
    """The research block for the included prefix, or ``""`` when none fit."""
    count = included_prefix(texts)
    if count == 0:
        return ""
    return PASSAGES_HEADING + "\n\n" + PASSAGES_INTRO + "\n\n" + "\n\n".join(texts[:count])


# The scene-passages table's two foreign keys, named as the migration names
# them: a flush-time 23503 carries one of these in the driver's diagnostics,
# and the name is what tells a vanished chunk from a vanished scene.
_CHUNK_FK = "fk_scene_passages_chunk_id_chunks"
_SCENE_FK = "fk_scene_passages_scene_id_scenes"


def _fk_constraint_name(error: IntegrityError) -> str | None:
    """The violated foreign key's constraint name, when the driver reports one.

    asyncpg exposes the violated constraint on the error itself; SQLAlchemy's
    adapter keeps the asyncpg error as the cause, and the diagnostic
    namespace is the fallback. Anything unrecognized answers None, so the
    caller keeps its existing behavior for it."""
    for candidate in (error.orig, getattr(error.orig, "__cause__", None)):
        if candidate is None:
            continue
        constraint = getattr(candidate, "constraint_name", None)
        if constraint is None:
            diag = getattr(candidate, "diag", None)
            constraint = getattr(diag, "constraint_name", None)
        if constraint is not None:
            return constraint
    return None


class ScenePassageMixin(WritingServiceBase):
    async def attach_scene_passage(self, scene_id: UUID, chunk_id: UUID) -> ScenePassageRead:
        """Link one owned library passage to one owned scene; commit once.

        The scene is proved first (404 ``scene not found``), then the
        chunk (404 ``passage not found``) — a foreign chunk and an unknown
        one are the same scoped absence. The book's row is then locked, the
        one gate every numbering writer passes, and the scene is proved
        again under it: the position allocator below reads ``max + 1``, so
        two attaches must not share that read, and a split undo that
        deleted the scene while this attach waited answers the scoped
        absence, never a foreign-key fault. A chunk already on the scene
        is refused as the named duplicate (409 at the router); the table's
        unique key is the backstop for a race past the check, answered
        with the same refusal. A chunk or scene the other side deletes
        between the checks and the flush trips the insert's foreign key
        instead, and answers as the same scoped absence (404), never a 500.
        The new link takes the next attach position (``max + 1``, 0 on an
        empty scene). Return the attached passage as the list reads it,
        budget verdict included.
        """
        scene = await self.get_scene(scene_id)
        if await self.passages.owned_chunk(chunk_id) is None:
            raise PassageNotFoundError("passage not found")
        chapter = await self.get_chapter(scene.chapter_id, message="scene not found")
        await lock_novel(self.session, user_id=self.user_id, novel_id=chapter.novel_id)
        # The get above may predate a split undo queued on this same lock
        # (undo_scene_split's first lock is the book's too). Re-read the
        # scene under it: the allocator counts from the rows committed
        # here, and a row the undo removed is the scoped absence the
        # router answers, never the FK's fault.
        await self.get_scene(scene_id)
        if await self.passages.find(scene_id, chunk_id) is not None:
            raise PassageAlreadyAttachedError
        try:
            passage = await self.passages.create(
                scene_id, chunk_id, await self.passages.next_position(scene_id)
            )
        except IntegrityError as error:
            # The failed flush aborts the transaction; roll back first and
            # leave the session usable. Only the unique violation is the
            # duplicate verdict. A foreign-key refusal names its constraint:
            # the chunk's means the chunk vanished between the ownership read
            # and the flush (a knowledge-side delete takes no novel lock),
            # the scene's means the scene went the same way — both are the
            # scoped absences the pre-checks would have raised (#1337).
            # Anything else, including a 23503 whose constraint the driver
            # does not name, surfaces as itself.
            await self.session.rollback()
            sqlstate = getattr(error.orig, "sqlstate", None)
            if sqlstate == UNIQUE_VIOLATION:
                raise PassageAlreadyAttachedError from None
            if sqlstate == FOREIGN_KEY_VIOLATION:
                constraint = _fk_constraint_name(error)
                if constraint == _CHUNK_FK:
                    raise PassageNotFoundError("passage not found") from None
                if constraint == _SCENE_FK:
                    raise NotFoundError("scene not found") from None
            raise
        await self.session.commit()
        for row in await self.list_scene_passages(scene_id):
            if row.id == passage.id:
                return row
        raise AssertionError("the attached passage must read back from the list")

    async def list_scene_passages(self, scene_id: UUID) -> list[ScenePassageRead]:
        """One owned scene's attached passages, in attach order, each
        carrying the budget verdict over the scene's ordered texts.
        Raise NotFoundError for an absent or unowned scene."""
        await self.get_scene(scene_id)
        rows = await self.passages.for_scene(scene_id)
        included = included_prefix([chunk.text for _, chunk, _ in rows])
        return [
            ScenePassageRead(
                id=link.id,
                scene_id=link.scene_id,
                chunk_id=chunk.id,
                document_id=document.id,
                document_title=document.title,
                text=chunk.text,
                chunk_position=chunk.position,
                position=link.position,
                included=index < included,
            )
            for index, (link, chunk, document) in enumerate(rows)
        ]

    async def detach_scene_passage(self, scene_id: UUID, passage_id: UUID) -> None:
        """Remove exactly the one link; commit once.

        The scene is proved first (404 ``scene not found``); a link that
        is absent, foreign, or belongs to another scene answers 404
        ``passage not found``. The passage itself stays in the library —
        only the link goes. Raise NotFoundError for an absent or unowned
        scene.
        """
        await self.get_scene(scene_id)
        passage = await self.passages.get(scene_id, passage_id)
        if passage is None:
            raise PassageNotFoundError("passage not found")
        await self.passages.delete(passage)
        await self.session.commit()
