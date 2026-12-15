"""Knowledge relations seam, split out of the service module: one mixin of
KnowledgeService, which the facade in service.py composes. Methods here are
verbatim moves; the shared session, repositories and owned-novel guard stay
in base.py.
"""

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003

from sqlalchemy.exc import IntegrityError

from app.capabilities.knowledge.base import KnowledgeServiceBase
from app.capabilities.knowledge.errors import (
    NotFoundError,
    RelationExistsError,
)
from app.capabilities.knowledge.repository import touch_novel
from app.capabilities.knowledge.schemas import RelationPatch  # noqa: TC001
from app.capabilities.knowledge.validation import (
    validate_relation_type,
)
from app.kernel.contracts.models import Entity, EntityRelation  # noqa: TC001
from app.kernel.db.sqlstate import UNIQUE_VIOLATION


class _EndsMovedError(Exception):
    """Internal: a merge re-pointed the edge between the read and its lock."""


class _RelationFoldedError(Exception):
    """Internal: the edge is gone by the time its row lock is taken."""


class RelationMixin(KnowledgeServiceBase):
    async def _lock_ends(self, entity_ids: Sequence[UUID]) -> dict[UUID, Entity]:
        """Lock the given entity ends FOR KEY SHARE, ascending id order.

        One statement per row, because a sort above a locking clause does
        not decide the order the locks are taken in. The merge walks the
        same ids ascending with ``FOR UPDATE``; every knowledge relation
        write walks them through here first, so the two cannot take
        opposite rows. Absent ends are simply not in the answer.

        Callers that touch more than one edge lock their whole end set in
        one call, not one pair per edge: the ascending rule is global, and
        two pairs walked in payload order can still take opposite rows.
        """
        found: dict[UUID, Entity] = {}
        for entity_id in sorted(set(entity_ids)):
            row = await self.entities.lock_end(entity_id)
            if row is not None:
                found[entity_id] = row
        return found

    async def _relation_under_lock(self, relation_id: UUID) -> EntityRelation | None:
        """The edge, its current ends locked first and its row lock last.

        The ends are read before they can be locked, and a merge can commit
        in between: it re-points the edge, so the pair just locked is stale
        and the new end — which a second merge locks before re-pointing this
        same row — is unprotected. The row lock alone cannot repair that:
        taking it first and locking the ends after it would invert the
        global ends-before-edge order and deadlock with a merge that holds
        the ends and waits for the row.

        A moved pair is therefore discarded through a savepoint, whose
        rollback releases the locks it took, and the walk restarts on the
        ends the row now carries — still ends first, ascending. Each restart
        needs a merge to have committed inside that narrow window, so the
        walk converges as the merges do.

        Return the edge under both locks, or ``None`` when it is absent
        (scoped, or folded away as a duplicate).
        """
        relation = await self.relations.get(relation_id)
        if relation is None:
            return None
        while True:
            ends = sorted({relation.from_entity_id, relation.to_entity_id})
            try:
                async with self.session.begin_nested():
                    await self._lock_ends(ends)
                    locked = await self.relations.locked(relation_id)
                    if locked is None:
                        raise _RelationFoldedError
                    if sorted({locked.from_entity_id, locked.to_entity_id}) != ends:
                        raise _EndsMovedError
                    return locked
            except _RelationFoldedError:
                return None
            except _EndsMovedError:
                relation = await self.relations.get(relation_id)
                if relation is None:
                    return None

    async def _place_relation(
        self,
        entity: Entity,
        to_entity_id: UUID,
        relation_type: str,
        note: str | None,
    ) -> EntityRelation:
        """Validate one edge from this entity and flush it; no commit.

        The target must be an owned entity of the same novel, the type
        nonblank and at most 80 characters, and the exact edge not already
        present — the add_relation contract, shared with the hand-made create
        and accept's proposal placement so the three cannot drift.

        Both ends are locked FOR KEY SHARE, ascending, before the insert.
        The insert's own foreign-key check takes the same locks but in the
        insert's column order, which an edge added against the higher id
        would take opposite the merge's lower-id-first ``FOR UPDATE`` — the
        pair would wait on each other. One order everywhere is the fix. The
        lock is also the existence check the plain read before it cannot be:
        an end folded away between that read and this lock is the scoped
        absence.
        """
        ends = await self._lock_ends([entity.id, to_entity_id])
        source = ends.get(entity.id)
        target = ends.get(to_entity_id)
        if source is None or target is None or target.novel_id != source.novel_id:
            raise NotFoundError("entity not found")
        checked = validate_relation_type(relation_type)
        if await self.relations.edge(source.id, target.id, checked) is not None:
            raise RelationExistsError
        return await self.relations.create(source.id, target.id, checked, note)

    async def novel_relations(self, novel_id: UUID) -> Sequence[EntityRelation]:
        """The novel's whole edge set, oldest first.

        Raise NotFoundError for an absent or unowned novel.
        """
        await self._own_novel(novel_id)
        return await self.relations.list_for_novel(novel_id)

    async def entity_relations(self, entity_id: UUID) -> Sequence[EntityRelation]:
        """The entity's edges, both directions, oldest first.

        Raise NotFoundError for an absent or unowned entity — another
        user's rows are the same absence, including their edges.
        """
        entity = await self.entities.get(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        return await self.relations.list_for_entity(entity_id)

    async def add_relation(
        self, entity_id: UUID, to_entity_id: UUID, relation_type: str, note: str | None
    ) -> EntityRelation:
        """Create a directed edge from this entity to another of the same novel.

        Self-relations are allowed — flagging them is the UI's business.
        The type is free text, checked only for blankness and length (D7);
        the exact duplicate — same owner, same ends, same type — is a
        RelationExistsError, both as the look-before-write and as the
        unique constraint's race backstop. The ends are fixed at birth:
        moving an edge is delete plus create.

        Commit and return the edge. Raise NotFoundError when either end is
        absent or unowned or not of this novel, InvalidRelationError for a
        blank or over-long type, or RelationExistsError for the duplicate.
        """
        entity = await self.entities.get(entity_id)
        if entity is None:
            raise NotFoundError("entity not found")
        try:
            relation = await self._place_relation(entity, to_entity_id, relation_type, note)
        except IntegrityError as error:
            # The constraint caught what the look-before-write missed: a
            # concurrent create of the same edge — both hold the ends
            # key-share, compatible — is the unique violation's duplicate
            # 409. The foreign-key branch is a defensive backstop: with the
            # ends locked, a committed delete cannot reach the insert, and
            # the lock already refused a vanished end as the scoped
            # absence. The rollback gives the session back clean; this
            # request has written nothing else.
            await self.session.rollback()
            if getattr(error.orig, "sqlstate", None) == UNIQUE_VIOLATION:
                raise RelationExistsError from None
            raise NotFoundError("entity not found") from None
        # the canon gained an edge (D8): the book was written in
        # — a series canon row (Contract 2.6) has no novel to touch.
        if entity.novel_id is not None:
            await touch_novel(self.session, self.user_id, entity.novel_id)
        await self.session.commit()
        return relation

    async def update_relation(self, relation_id: UUID, changes: RelationPatch) -> EntityRelation:
        """Retype or re-note an edge; the ends stay as they are.

        ``model_fields_set`` is what makes the patch partial, the way the
        entity update's is: a carried ``null`` note clears it, an absent
        field is not a change. A changed type may not collide with the
        edge's own sibling — the same uniqueness as creation.

        Commit and return the edge. Raise NotFoundError for an absent or
        unowned edge, InvalidRelationError for a blank or over-long type,
        or RelationExistsError when the new type would duplicate a sibling.
        """
        # The ends' locks come before the edge's own, ascending: the merge
        # takes its pair in that order and its duplicate snapshot is read
        # under them, so a retype that arrives in the fold's window waits
        # for the fold instead of committing under a stale snapshot. A pair
        # that moved under the first read is walked again on the ends the
        # row now carries (see _relation_under_lock), so a later merge on
        # the new source cannot flush onto an unguarded row.
        relation = await self._relation_under_lock(relation_id)
        if relation is None:
            raise NotFoundError("relation not found")
        # The edge's novel, from either end: an edge joins one story —
        # add_relation enforces it at birth and a merge cannot cross
        # novels — so the from-end's row answers for the whole edge. Read
        # before the patch: a later read would autoflush the pending
        # retype outside the race backstop the commit below carries.
        end = await self.entities.get(relation.from_entity_id)
        provided = changes.model_fields_set
        if "relation_type" in provided:
            checked = validate_relation_type(changes.relation_type)
            if checked != relation.relation_type:
                sibling = await self.relations.edge(
                    relation.from_entity_id, relation.to_entity_id, checked
                )
                if sibling is not None:
                    raise RelationExistsError
            relation.relation_type = checked
        if "note" in provided:
            relation.note = changes.note
        try:
            # the canon changed (D8): the retype is a write to the book,
            # and a refused one rolls back with the retype it rode
            if end is not None and end.novel_id is not None:
                await touch_novel(self.session, self.user_id, end.novel_id)
            await self.session.commit()
        except IntegrityError:
            # The constraint caught what the look-before-write missed: a
            # concurrent retype that gave the sibling edge this request's new
            # type between its look and its commit. The rollback gives the
            # session back clean; a retype writes nothing else. The ends are
            # immutable, so no foreign key can fire here — the unique
            # violation's duplicate 409 is the whole backstop.
            await self.session.rollback()
            raise RelationExistsError from None
        return relation

    async def delete_relation(self, relation_id: UUID) -> None:
        """Delete one edge: exactly the edge, nothing else.

        Commit the deletion; raise NotFoundError for an absent or unowned edge.
        """
        # The same ends-then-edge order and restart as the retype (see
        # _relation_under_lock): a delete that arrives in a merge's window
        # waits for the fold, then deletes the row under its current ends or
        # answers its absence — never a row a second merge is re-pointing
        # under a stale read.
        relation = await self._relation_under_lock(relation_id)
        if relation is None:
            raise NotFoundError("relation not found")
        # Either end names the edge's novel (see update_relation): the
        # canon is about to lose an edge (D8), and the book was written in.
        end = await self.entities.get(relation.from_entity_id)
        await self.relations.delete(relation)
        if end is not None and end.novel_id is not None:
            await touch_novel(self.session, self.user_id, end.novel_id)
        await self.session.commit()
