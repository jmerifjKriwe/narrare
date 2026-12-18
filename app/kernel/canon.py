"""The kernel's two-tier canon resolver (Contract 2.6, Approach B).

Shared by ``writing`` and ``knowledge`` without either capability
importing the other (Rule 1): a novel's effective canon is its own volume
entities plus, when it belongs to a series, that series' canon minus the
rows one of its overlays shadows. The bulk moves series deletion and
novel unlinking ride on — demote-all and delete-all — refuse on the
blockers their callers surface as 409s: nothing here ever silently clears
another volume's overlay or rewrites its edges (Decision 3 = A,
``docs/superpowers/specs/2026-12-12-phase2-26-series-design.md`` §7.2).

Every query is user-scoped through :class:`ScopedRepository` (Rule 4);
the series and edges of another user read as absent — including
:meth:`EffectiveCanonRepository.get_series`, which distinguishes an
owned-but-empty series from one the caller does not own, the distinction
a bare canon list cannot make. Moves flush inside the caller's
transaction and never commit: the caller decides when the whole seam
lands.
"""

from collections.abc import Iterable, Iterator, Sequence  # noqa: TC003
from dataclasses import dataclass
from typing import Literal
from uuid import UUID  # noqa: TC003

from sqlalchemy import any_, func, or_, select

from app.kernel.contracts.knowledge import Entity, EntityRelation
from app.kernel.contracts.novel import Novel
from app.kernel.contracts.series import Series
from app.kernel.contracts.voice_profile import VoiceProfileRepository
from app.kernel.db.base import ScopedRepository

CanonScope = Literal["series", "volume"]
"""Which tier an effective entity stands in: the series' shared canon, or
one volume's own row (a plain volume entity or its overlay)."""


@dataclass(frozen=True)
class EffectiveEntity:
    """One row of a novel's effective canon.

    ``overridden_canon_id`` is the overlay's link: for a volume overlay
    it names the series canon row it shadows; every other row carries
    ``None``. A shadowed canon row returned with
    ``include_overridden=True`` is itself an ordinary series row — its
    being shadowed is the overlay's fact, not its own.
    """

    entity: Entity
    scope: CanonScope
    overridden_canon_id: UUID | None


@dataclass(frozen=True)
class CanonBlocker:
    """What one volume holds against a bulk canon move, counted.

    ``overlays`` are this volume's overlay rows on the canon in play;
    ``relations`` its edges into that canon. ``count`` is their sum —
    the one figure a refusal names beside the volume.
    """

    novel_id: UUID
    overlays: int = 0
    relations: int = 0

    @property
    def count(self) -> int:
        return self.overlays + self.relations


@dataclass(frozen=True)
class CanonBlockers:
    """The volumes blocking a demote or an unlink, as (volume, count)
    pairs — empty means the move may proceed. ``pairs`` is the brief's
    shorthand; the entries keep the overlay/relation split a surface
    needs to say what to clear."""

    blockers: tuple[CanonBlocker, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.blockers)

    def __len__(self) -> int:
        return len(self.blockers)

    def __iter__(self) -> Iterator[CanonBlocker]:
        return iter(self.blockers)

    @property
    def pairs(self) -> tuple[tuple[UUID, int], ...]:
        return tuple((blocker.novel_id, blocker.count) for blocker in self.blockers)

    @property
    def total(self) -> int:
        return sum(blocker.count for blocker in self.blockers)

    def to_dicts(self) -> list[dict[str, object]]:
        """The 409 body's blocker rows: the volume id as text (JSON),
        the total count, and the overlay/relation split behind it."""
        return [
            {
                "novel_id": str(blocker.novel_id),
                "count": blocker.count,
                "overlay_count": blocker.overlays,
                "relation_count": blocker.relations,
            }
            for blocker in self.blockers
        ]


@dataclass(frozen=True)
class CanonReferenceCounts:
    """What references one canon row or a series' canon, counted.

    ``blockers`` is the volume-attributed refusal arithmetic shared by
    demote and unlink guards. The remaining fields keep the knowledge
    checks that need more than the blocker rows: whether anything at all
    references the canon, whether an overlay stands on it, and how many
    self/canon-to-canon edges exist for the delete refusal's wording.
    """

    blockers: CanonBlockers
    referenced: bool
    has_overlay: bool
    canon_relations: int


def demote_blocked_detail(
    blocker_novel_ids: Sequence[UUID], target_novel_id: UUID, *, fallback: str
) -> str:
    """The 409 detail sentence for a demote refusal (Greptile round 3).

    One wording for both demote doors — knowledge's single-row demote
    and writing's bulk demote on series delete: when the sole blocking
    volume is the demote target itself, the sentence names the target
    volume (its own overlay is what stands in the way); every other
    shape answers the caller's ``fallback`` sentence unchanged. The
    sentence lives here so the two capabilities cannot drift apart —
    neither may import the other (Rule 1), and the kernel is the seam
    both already ride. API bodies carry it; catalogs localize the UI.
    """
    if len(blocker_novel_ids) == 1 and blocker_novel_ids[0] == target_novel_id:
        return "series canon is still referenced by the demote target volume"
    return fallback


class CanonBlockedError(RuntimeError):
    """A bulk demote found blockers standing: the kernel's refusal, which
    the writing service answers as its named 409. Carries the blockers so
    the caller never recomputes them."""

    def __init__(self, blockers: CanonBlockers) -> None:
        super().__init__("series canon is still referenced by other volumes")
        self.blockers = blockers


def _blockers(overlays: dict[UUID, int], relations: dict[UUID, int]) -> CanonBlockers:
    """The union of both counts, one entry per volume in id order —
    deterministic whatever the rows' insertion order was."""
    novel_ids = sorted({*overlays, *relations}, key=str)
    return CanonBlockers(
        tuple(
            CanonBlocker(
                novel_id,
                overlays=overlays.get(novel_id, 0),
                relations=relations.get(novel_id, 0),
            )
            for novel_id in novel_ids
        )
    )


class EffectiveCanonRepository(ScopedRepository[Entity]):
    """A user's effective canon, through the narrowed base (Rule 4)."""

    model = Entity

    async def _owned_novel(self, novel_id: UUID) -> Novel | None:
        """The novel row scoped to this user; another user's reads absent."""
        return await self.session.scalar(
            select(Novel).where(Novel.id == novel_id, Novel.user_id == self.user_id)
        )

    async def owned_novel(self, novel_id: UUID) -> Novel | None:
        """The novel row scoped to this user (the public ownership read).

        Cross-capability callers that must prove a novel is the caller's
        before reading its series link (the prompts live test's series
        context, fix round 1) ride this instead of hand-writing a
        ``user_id`` comparison outside a repository (Rule 4).
        """
        return await self._owned_novel(novel_id)

    async def locked_novel(self, novel_id: UUID) -> Novel | None:
        """The novel row locked FOR UPDATE (scoped), refreshed under the lock.

        The one novel-lock seam beside :meth:`owned_novel` (fix round 2:
        writing's and knowledge's former per-capability copies route
        here): the first lock of the global order — novel row(s)
        ascending, then entity/canon rows ascending — that serializes
        membership and tier changes against canon-reference creation
        and every canon move. ``populate_existing`` answers the row as
        it stands after the wait, never the instance a peek cached.
        Another user's row reads absent, lock and all.
        """
        return await self.session.scalar(
            select(Novel)
            .where(Novel.id == novel_id, Novel.user_id == self.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def locked_series(self, series_id: UUID) -> Series | None:
        """The series row locked FOR UPDATE (scoped), refreshed under it.

        The series-create door's lock (fix round 3, M1/#1463): taken
        after the member novels and before the canon insert, so a
        concurrent series deletion — which locks members, then touched
        and unlinked novels, and only then deletes this row — serializes
        in the same novels-then-series order instead of meeting the
        insert's foreign-key KEY SHARE halfway. Another user's series
        reads absent, lock and all.
        """
        return await self.session.scalar(
            select(Series)
            .where(Series.id == series_id, Series.user_id == self.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def locked(self, entity_id: UUID) -> Entity | None:
        """The row with its row lock taken (``SELECT ... FOR UPDATE``), scoped.

        The bulk moves' lock seam (Greptile F1, round 2 NEW-1): one
        statement per row, walked ascending by the caller — the house
        order every knowledge write also takes, so the kernel's locks
        and knowledge's ``EntityRepository.locked`` serialize against
        each other instead of deadlocking. ``populate_existing`` is the
        point: the bulk move's unlocked candidate read may already hold
        the instance, and the locked re-read must answer what the row
        says now — including an owner a concurrent single demote
        committed meanwhile.
        """
        return await self.session.scalar(
            self.query()
            .where(Entity.id == entity_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    async def locked_candidates(self, candidate_ids: Sequence[UUID]) -> list[Entity]:
        """Lock every candidate row in ONE statement, ascending by id.

        The bulk moves' batched lock (HeyDeer N2, bounded in round 2):
        one ``SELECT ... FOR UPDATE`` over the candidate ids as a single
        ANY array bind — never one parameter per row — ordered by id,
        ``populate_existing`` so a row a concurrent single demote already
        moved answers with its new owner; the caller rechecks the series
        per locked row and skips rows that left it while the statement
        waited. Postgres sorts before locking (LockRows sits above the
        sort), so the ORDER BY id is the lock acquisition order. An
        empty candidate set locks nothing and asks nothing. Kept as the
        one seam the NEW-1 interleave pin rides (see test_canon.py).
        """
        if not candidate_ids:
            return []
        rows = (
            await self.session.scalars(
                self.query()
                .where(
                    Entity.id == any_(list(candidate_ids))  # pyright: ignore[reportArgumentType]  # sequence binds as one array
                )
                .order_by(Entity.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        return list(rows)

    async def get_series(self, series_id: UUID) -> Series | None:
        """The series row scoped to this user, canon or no canon.

        The read ``knowledge``/``prompts`` 404s ride on: an owned series
        with zero canon returns its row here while :meth:`list_for_series`
        returns ``[]`` for it and for a stranger's series alike — only this
        read tells the two apart.
        """
        return await self.session.scalar(
            select(Series).where(Series.id == series_id, Series.user_id == self.user_id)
        )

    async def list_for_novel(
        self, novel_id: UUID, *, include_overridden: bool = False
    ) -> list[EffectiveEntity]:
        """A novel's effective canon: volume entities plus its series'
        non-shadowed canon, sorted by ``(name.casefold(), id)``.

        A novel the user does not own reads as an empty canon — the
        scoped absence, never another user's rows. A standalone novel
        sees only its own entities. With ``include_overridden`` the
        shadowed canon rows stand beside the overlays that shadow them;
        without it they are the one thing the volume does not see.
        """
        novel = await self._owned_novel(novel_id)
        if novel is None:
            return []
        volume = (await self.session.scalars(self.query().where(Entity.novel_id == novel_id))).all()
        effective = [
            EffectiveEntity(entity, "volume", entity.overrides_entity_id) for entity in volume
        ]
        if novel.series_id is not None:
            shadowed = {
                entity.overrides_entity_id
                for entity in volume
                if entity.overrides_entity_id is not None
            }
            series_rows = (
                await self.session.scalars(self.query().where(Entity.series_id == novel.series_id))
            ).all()
            effective.extend(
                EffectiveEntity(entity, "series", None)
                for entity in series_rows
                if include_overridden or entity.id not in shadowed
            )
        effective.sort(key=lambda item: (item.entity.name.casefold(), item.entity.id))
        return effective

    async def list_for_series(self, series_id: UUID) -> list[Entity]:
        """All series canon rows of one owned series, name order. An
        unowned series reads as an empty list — :meth:`get_series` is the
        ownership read."""
        rows = (await self.session.scalars(self.query().where(Entity.series_id == series_id))).all()
        return sorted(rows, key=lambda entity: (entity.name.casefold(), entity.id))

    async def count_for_series(self, series_id: UUID) -> int:
        """How many canon rows the owned series holds — one count."""
        count = await self.session.scalar(
            select(func.count())
            .select_from(Entity)
            .where(self.owned(), Entity.series_id == series_id)
        )
        return int(count or 0)

    async def counts_for_series(self, series_ids: Sequence[UUID]) -> dict[UUID, int]:
        """Canon counts for many series in one grouped query — the shelf
        list's derived fact, never one count per series row. Series with
        no canon (and strangers' series) have no entry; read them as 0."""
        if not series_ids:
            return {}
        rows = await self.session.execute(
            select(Entity.series_id, func.count())
            .where(self.owned(), Entity.series_id.in_(list(series_ids)))
            .group_by(Entity.series_id)
        )
        return {series_id: int(count) for series_id, count in rows.all() if series_id is not None}

    async def _canon_ids(self, series_id: UUID) -> set[UUID]:
        rows = (await self.session.scalars(self.query().where(Entity.series_id == series_id))).all()
        return {entity.id for entity in rows}

    async def canon_reference_counts(
        self,
        canon_ids: Iterable[UUID],
        *,
        only_novel_id: UUID | None = None,
        exclude_relation_novel_id: UUID | None = None,
    ) -> CanonReferenceCounts:
        """What references these canon rows, counted per volume.

        One primitive for the single-row knowledge guards and the series
        wide move guards (Greptile F2): overlays always count under their
        owning volume — a demote target's own overlay blocks the move —
        while an excluded relation volume's edges stay valid in place and
        never count. ``only_novel_id`` narrows the blocker counts for both
        overlays and relations to one volume — the unlink ask — while
        ``has_overlay`` still reports any overlay standing on the canon.
        Self-edges and canon-to-canon edges move with the canon and name
        no volume, so they never block; they set ``referenced`` and
        increment ``canon_relations`` for the delete refusal's wording.
        Reads stay user-scoped."""
        ids = set(canon_ids)
        if not ids:
            return CanonReferenceCounts(CanonBlockers(), False, False, 0)
        overlay_rows = (
            await self.session.scalars(
                self.query().where(
                    Entity.overrides_entity_id.in_(ids),
                    Entity.novel_id.is_not(None),
                )
            )
        ).all()
        overlays: dict[UUID, int] = {}
        has_overlay = False
        for entity in overlay_rows:
            has_overlay = True
            if entity.novel_id is None:
                continue
            if only_novel_id is not None and entity.novel_id != only_novel_id:
                continue
            overlays[entity.novel_id] = overlays.get(entity.novel_id, 0) + 1

        relations = (
            await self.session.scalars(
                select(EntityRelation).where(
                    EntityRelation.user_id == self.user_id,
                    or_(
                        EntityRelation.from_entity_id.in_(ids),
                        EntityRelation.to_entity_id.in_(ids),
                    ),
                )
            )
        ).all()
        referenced = has_overlay or bool(relations)
        canon_relations = 0
        relation_counts: dict[UUID, int] = {}
        far_ids = {
            relation.to_entity_id if relation.from_entity_id in ids else relation.from_entity_id
            for relation in relations
        }
        far_by_id: dict[UUID, Entity] = {}
        if far_ids:
            far_rows = (
                await self.session.scalars(self.query().where(Entity.id.in_(far_ids)))
            ).all()
            far_by_id = {entity.id: entity for entity in far_rows}
        for relation in relations:
            from_in = relation.from_entity_id in ids
            to_in = relation.to_entity_id in ids
            if from_in == to_in:
                canon_relations += 1
                continue
            far = far_by_id.get(relation.to_entity_id if from_in else relation.from_entity_id)
            if far is None:
                continue
            if far.novel_id is None:
                canon_relations += 1
                continue
            if only_novel_id is not None and far.novel_id != only_novel_id:
                continue
            if far.novel_id == exclude_relation_novel_id:
                continue
            relation_counts[far.novel_id] = relation_counts.get(far.novel_id, 0) + 1
        return CanonReferenceCounts(
            blockers=_blockers(overlays, relation_counts),
            referenced=referenced,
            has_overlay=has_overlay,
            canon_relations=canon_relations,
        )

    async def series_canon_blockers(self, series_id: UUID, target_novel_id: UUID) -> CanonBlockers:
        """What a bulk demote of this series' canon into ``target_novel_id``
        would orphan or duplicate: every volume's overlays on the canon
        — the target's included (Greptile F2: landing a canon row under
        the target's own overlay would leave both versions effective
        there, so the pair names the target volume) — and other
        volumes' edges into it, as (volume id, count) pairs. The
        target's own edges stay valid where the canon lands, and edges
        between two canon rows move together — neither blocks."""
        canon_ids = await self._canon_ids(series_id)
        counts = await self.canon_reference_counts(
            canon_ids, exclude_relation_novel_id=target_novel_id
        )
        return counts.blockers

    async def novel_unlink_blockers(self, novel_id: UUID, old_series_id: UUID) -> CanonBlockers:
        """What this novel holds against ``old_series_id``'s canon: its
        overlays on that canon and its edges into it. Non-empty refuses
        the unlink (the writing service's 409) — leaving a series never
        silently deletes overlays or graph edges."""
        canon_ids = await self._canon_ids(old_series_id)
        counts = await self.canon_reference_counts(canon_ids, only_novel_id=novel_id)
        return counts.blockers

    async def demote_all_series_canon(self, series_id: UUID, target_novel_id: UUID) -> int:
        """Move every canon row of the series into the target novel, in
        the caller's transaction; return how many moved.

        Refuses while :meth:`series_canon_blockers` stands — raises
        :class:`CanonBlockedError` carrying them and moves nothing. The
        caller validated the target belongs to the series; this helper
        owns the blocker arithmetic and the move, nothing else.

        The target novel is locked FOR UPDATE first (HeyDeer H2 global
        order: novel row(s) ascending, then canon rows), then every
        candidate canon row is locked in ONE ``SELECT ... FOR UPDATE``
        over the candidate ids, ordered ascending by id (HeyDeer N2),
        before the blockers are recounted under the locks: a concurrent
        overlay create on a canon row (which takes novel-then-canon locks
        in knowledge) either committed before the locks, and the recount
        refuses the move, or waits for this transaction's commit and
        answers against a volume row. A lock taken after the recount
        would change nothing.

        The candidates are read unlocked, so a concurrent single demote
        can commit before the lock statement lands (Greptile round 2,
        NEW-1): only locked rows whose refreshed read still stands in
        this series move — a row demoted meanwhile keeps its new owner
        and never re-enters the bulk target, and the count returned is
        what actually moved.
        """
        await self.locked_novel(target_novel_id)
        candidates = (
            await self.session.scalars(self.query().where(Entity.series_id == series_id))
        ).all()
        candidate_ids = sorted(candidate.id for candidate in candidates)
        rows = [
            row for row in await self.locked_candidates(candidate_ids) if row.series_id == series_id
        ]
        blockers = await self.series_canon_blockers(series_id, target_novel_id)
        if blockers:
            raise CanonBlockedError(blockers)
        for entity in rows:
            entity.novel_id = target_novel_id
            entity.series_id = None
        await self.session.flush()
        await VoiceProfileRepository(self.session, self.user_id).move_character_profiles(
            [entity.id for entity in rows], target_novel_id
        )
        return len(rows)

    async def delete_all_series_canon(self, series_id: UUID) -> int:
        """Delete every canon row of the series in the caller's
        transaction; return how many went.

        Only after the caller's explicit ``canon_action="delete"``: the
        canon rows go, volume overlays keep their own content and lose
        the link (the FK's SET NULL makes them standalone volume
        entities), and edges into the canon fall with the relations'
        CASCADE. No surviving volume's entity content is mutated.

        Every candidate row is locked in one ascending ``SELECT ...
        FOR UPDATE`` over the candidate ids (HeyDeer N2, the demote-all
        shape) and rechecked against the series under the lock before
        any delete — a row a concurrent single demote already moved out
        of the series is left with its new owner. The caller locks the
        member novels first (HeyDeer H2 global order).
        """
        candidates = (
            await self.session.scalars(self.query().where(Entity.series_id == series_id))
        ).all()
        candidate_ids = sorted(candidate.id for candidate in candidates)
        rows = [
            row for row in await self.locked_candidates(candidate_ids) if row.series_id == series_id
        ]
        for entity in rows:
            await self.session.delete(entity)
        await self.session.flush()
        return len(rows)
