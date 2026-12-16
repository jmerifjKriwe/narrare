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
    RelationScopeError,
)
from app.capabilities.knowledge.repository import novel_series_id
from app.capabilities.knowledge.schemas import RelationPatch  # noqa: TC001
from app.capabilities.knowledge.validation import (
    validate_relation_type,
)
from app.kernel.contracts.models import Entity, EntityRelation, Novel  # noqa: TC001
from app.kernel.db.sqlstate import UNIQUE_VIOLATION


class _EndsMovedError(Exception):
    """Internal: a merge re-pointed the edge between the read and its lock."""


class _RelationFoldedError(Exception):
    """Internal: the edge is gone by the time its row lock is taken."""


class RelationMixin(KnowledgeServiceBase):
    async def _lock_ends(self, entity_ids: Sequence[UUID]) -> dict[UUID, Entity]:
        """Lock the given entity ends FOR KEY SHARE, ascending id order.

        One statement per row, ascending: callers need the per-row
        answer (absent ends included). (Postgres sorts before locking,
        so one ``ORDER BY id ... FOR UPDATE`` statement would also lock
        in sorted order — the kernel bulk lock's shape — but the dict
        of found ends is this seam's contract.) The merge walks the
        same ids ascending with ``FOR UPDATE``; every knowledge
        relation write walks them through here (after its touch-set
        novel locks), so the two cannot take opposite rows. Absent
        ends are simply not in the answer.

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
        """The edge, its touch novels first, its ends next, its row last.

        The ends are read before they can be locked, and a merge can commit
        in between: it re-points the edge, so the pair just locked is stale
        and the new end — which a second merge locks before re-pointing this
        same row — is unprotected. The row lock alone cannot repair that:
        taking it first and locking the ends after it would invert the
        global ends-before-edge order and deadlock with a merge that holds
        the ends and waits for the row.

        A moved pair is therefore discarded through a savepoint, whose
        rollback releases the locks it took, and the walk restarts on the
        ends the row now carries — still novels, then ends, ascending. Each restart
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
                    # Novel row(s) before entity rows (fix round 2): the
                    # retype/delete touch rides these novels, so they are
                    # locked ascending before the ends — a concurrent
                    # overlay create holding a novel lock and waiting on
                    # an end can then never cycle with the touch UPDATE.
                    await self._lock_touch_novels(ends)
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

    async def _scope_compatible(
        self, source: Entity, target: Entity, locked_novels: dict[UUID, Novel | None] | None = None
    ) -> bool:
        """Whether an edge may join these two rows (Contract 2.6, spec
        section 7.3): both ends in the same novel, both series canon of
        the same series, or a volume entity against canon of its own
        novel's series. The two series rows of different series must
        never pass on ``novel_id`` equality - both are ``None`` there,
        which is exactly the gap this check closes. A mixed pair asks
        the volume's novel row for its series, scoped to the caller.
        """
        if source.novel_id is not None and target.novel_id is not None:
            return source.novel_id == target.novel_id
        if source.series_id is not None and target.series_id is not None:
            return source.series_id == target.series_id
        volume, canon = (source, target) if source.novel_id is not None else (target, source)
        if volume.novel_id is None or canon.series_id is None:
            return False
        # Under the caller's novel locks the locked row answers (fix
        # round 2, GAP-1): a membership change that committed before
        # the locks is what this reads, never a stale unlocked peek.
        if locked_novels is not None and volume.novel_id in locked_novels:
            novel = locked_novels[volume.novel_id]
            series_id = novel.series_id if novel is not None else None
        else:
            series_id = await novel_series_id(self.session, self.user_id, volume.novel_id)
        return series_id is not None and series_id == canon.series_id

    async def _place_relation(
        self,
        entity: Entity,
        to_entity_id: UUID,
        relation_type: str,
        note: str | None,
        locked_novels: dict[UUID, Novel | None] | None = None,
    ) -> EntityRelation:
        """Validate one edge from this entity and flush it; no commit.

        The target must be an owned entity in a scope-compatible story
        world (see :meth:`_scope_compatible` - same novel, same-series
        canon, or a volume entity against its series' canon), the type
        nonblank and at most 80 characters, and the exact edge not
        already present — the add_relation contract, shared with the
        hand-made create and accept's proposal placement so the three
        cannot drift.

        The touch-set novel rows are locked FOR UPDATE, ascending,
        before the ends (fix round 2, GAP-1 + NEW-1): an edge into
        canon is a reference the unlink recount counts, so it
        serializes with membership changes exactly like an overlay —
        the scope recheck below reads the locked novels, and the
        caller's touch rides locks already held. Both ends are then
        locked FOR KEY SHARE, ascending, before the insert.
        The insert's own foreign-key check takes the same locks but in the
        insert's column order, which an edge added against the higher id
        would take opposite the merge's lower-id-first ``FOR UPDATE`` — the
        pair would wait on each other. One order everywhere is the fix. The
        lock is also the existence check the plain read before it cannot be:
        an end folded away between that read and this lock is the scoped
        absence.
        """
        # Batch doors pass their pre-locked map (fix round 3, L1): the
        # whole touch set is already held, so this line pays no novel-
        # lock statements beyond acquiring a novel the batch peek
        # missed (ascending, before this line's end locks). Standalone
        # writes acquire the set here, as before.
        if locked_novels is None:
            locked_novels = await self._lock_touch_novels([entity.id, to_entity_id])
        else:
            locked_novels = await self._ensure_touch_locked(
                [entity.id, to_entity_id], locked_novels
            )
        ends = await self._lock_ends([entity.id, to_entity_id])
        source = ends.get(entity.id)
        target = ends.get(to_entity_id)
        if source is None or target is None:
            raise NotFoundError("entity not found")
        # Both ends exist and are owned: an incompatible pair is the
        # scope refusal (422), never the absence's 404 - the row is
        # there, the relationship is what the invariant refuses. The
        # create-by-hand door maps it to its row refusal, accept skips
        # the proposal, the relation door answers it by name.
        if not await self._scope_compatible(source, target, locked_novels):
            raise RelationScopeError
        checked = validate_relation_type(relation_type)
        if await self.relations.edge(source.id, target.id, checked) is not None:
            raise RelationExistsError
        return await self.relations.create(source.id, target.id, checked, note)

    async def novel_relations(self, novel_id: UUID) -> Sequence[EntityRelation]:
        """The novel's graph edge set, oldest first: every edge whose
        both ends stand in the novel's effective canon (Contract 2.6).

        A standalone novel keeps its own edges exactly as before. In a
        series, canon-canon edges show in every member volume, a volume
        entity's edge into canon only in its own volume, and another
        volume's edge into the same canon never leaks across - the
        both-ends rule of ``list_for_both_ends``.

        Raise NotFoundError for an absent or unowned novel.
        """
        novel = await self._own_novel(novel_id)
        if novel.series_id is None:
            return await self.relations.list_for_novel(novel_id)
        effective = await self.canon.list_for_novel(novel_id)
        return await self.relations.list_for_both_ends([item.entity.id for item in effective])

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
        """Create a directed edge from this entity to another in a compatible scope.

        Compatible means the same novel, both series canon of one series,
        or a volume entity against canon of its own novel's series
        (Contract 2.6, see the scope check this write shares).

        Self-relations are allowed — flagging them is the UI's business.
        The type is free text, checked only for blankness and length (D7);
        the exact duplicate — same owner, same ends, same type — is a
        RelationExistsError, both as the look-before-write and as the
        unique constraint's race backstop. The ends are fixed at birth:
        moving an edge is delete plus create.

        Commit and return the edge. Raise NotFoundError when either end is
        absent or unowned, RelationScopeError (422) when the pair shares
        no compatible scope, InvalidRelationError for a blank or
        over-long type, or RelationExistsError for the duplicate.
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
        # the canon gained an edge (D8): every volume whose effective
        # canon the edge moves is touched - the source's novel, or every
        # member volume when an end is series canon (Contract 2.6 policy).
        await self._touch_entity_scope(entity)
        target = await self.entities.get(relation.to_entity_id)
        if target is not None and target.id != entity.id:
            await self._touch_entity_scope(target)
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
        # Both ends, read before the patch: a later read would autoflush
        # the pending retype outside the race backstop the commit below
        # carries. The ends also name the touch scope below - an edge's
        # volumes are its ends' volumes (Contract 2.6 policy).
        from_end = await self.entities.get(relation.from_entity_id)
        to_end = await self.entities.get(relation.to_entity_id)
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
            if from_end is not None:
                await self._touch_entity_scope(from_end)
            if to_end is not None:
                await self._touch_entity_scope(to_end)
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
        # Both ends name the touch scope (see update_relation): the
        # canon is about to lose an edge (D8), and the books were written in.
        from_end = await self.entities.get(relation.from_entity_id)
        to_end = await self.entities.get(relation.to_entity_id)
        await self.relations.delete(relation)
        if from_end is not None:
            await self._touch_entity_scope(from_end)
        if to_end is not None:
            await self._touch_entity_scope(to_end)
        await self.session.commit()
