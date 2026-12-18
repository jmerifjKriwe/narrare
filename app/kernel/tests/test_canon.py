"""The kernel's two-tier canon resolver (Contract 2.6 Task 2).

``EffectiveCanonRepository`` reads a novel's effective canon — its own
volume entities plus the series canon of its series, minus the canon a
volume overlay shadows — and carries the bulk-move guards series deletion
and novel unlinking refuse on: a demote never silently clears another
volume's overlay or edges, and an unlink never silently orphans them.
Every read and move is user-scoped (Rule 4): another user sees no canon,
moves no canon, and cannot tell an owned-but-empty series from one they
do not own beyond the empty answer itself.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select

from app.kernel.canon import CanonBlockedError, EffectiveCanonRepository
from app.kernel.contracts.models import Entity, EntityRelation, Novel, Series
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

if TYPE_CHECKING:
    from collections.abc import Sequence

pytestmark = pytest.mark.usefixtures("schema", "empty_tables")

OWNER = uuid4()
OTHER = uuid4()


@dataclass(frozen=True)
class Seed:
    series_id: UUID
    empty_series_id: UUID
    vol1_id: UUID
    vol2_id: UUID
    standalone_id: UUID
    canon_id: UUID
    second_canon_id: UUID
    vol1_entity_id: UUID
    vol2_plain_id: UUID
    overlay_id: UUID
    vol2_relation_id: UUID


async def _seed() -> Seed:
    """One series, two volumes and a standalone book, with shared canon.

    Vol 2 overlays the first canon row and relates its own entity to it;
    Vol 1 relates its entity to the same canon; the two canon rows relate
    to each other. Those three edges are the blocker arithmetic's cases.
    """
    await seed_user(OWNER)
    async with Session() as session:
        series = Series(user_id=OWNER, title="Echo")
        empty = Series(user_id=OWNER, title="Leere Reihe")
        vol1 = Novel(user_id=OWNER, title="Band Eins")
        vol2 = Novel(user_id=OWNER, title="Band Zwei")
        standalone = Novel(user_id=OWNER, title="Solo")
        session.add_all([series, empty, vol1, vol2, standalone])
        await session.flush()
        vol1.series_id = series.id
        vol1.series_volume = 1
        vol2.series_id = series.id
        vol2.series_volume = 2
        canon = Entity(
            user_id=OWNER,
            series_id=series.id,
            name="Alpha Canon",
            type="character",
            content="Kanone.\n",
        )
        second = Entity(
            user_id=OWNER,
            series_id=series.id,
            name="Beta Canon",
            type="location",
            content="Ort.\n",
        )
        vol1_entity = Entity(
            user_id=OWNER,
            novel_id=vol1.id,
            name="Delta Volume",
            type="character",
            content="Vol 1.\n",
        )
        vol2_plain = Entity(
            user_id=OWNER,
            novel_id=vol2.id,
            name="Gamma Volume",
            type="character",
            content="Vol 2.\n",
        )
        overlay = Entity(
            user_id=OWNER,
            novel_id=vol2.id,
            name="Alpha Canon (Band 2)",
            type="character",
            content="Verletzt.\n",
        )
        session.add_all([canon, second, vol1_entity, vol2_plain])
        await session.flush()
        overlay.overrides_entity_id = canon.id
        session.add(overlay)
        await session.flush()
        vol2_relation = EntityRelation(
            user_id=OWNER,
            from_entity_id=vol2_plain.id,
            to_entity_id=canon.id,
            relation_type="kennt",
            note=None,
        )
        session.add_all(
            [
                vol2_relation,
                EntityRelation(
                    user_id=OWNER,
                    from_entity_id=vol1_entity.id,
                    to_entity_id=canon.id,
                    relation_type="kennt",
                    note=None,
                ),
                EntityRelation(
                    user_id=OWNER,
                    from_entity_id=canon.id,
                    to_entity_id=second.id,
                    relation_type="bewohnt",
                    note=None,
                ),
            ]
        )
        solo_entity = Entity(
            user_id=OWNER,
            novel_id=standalone.id,
            name="Solo Entity",
            type="generic",
            content="Allein.\n",
        )
        session.add(solo_entity)
        await session.flush()
        ids = Seed(
            series_id=series.id,
            empty_series_id=empty.id,
            vol1_id=vol1.id,
            vol2_id=vol2.id,
            standalone_id=standalone.id,
            canon_id=canon.id,
            second_canon_id=second.id,
            vol1_entity_id=vol1_entity.id,
            vol2_plain_id=vol2_plain.id,
            overlay_id=overlay.id,
            vol2_relation_id=vol2_relation.id,
        )
        await session.commit()
        return ids


async def _entity(entity_id: UUID) -> Entity | None:
    async with Session() as session:
        return await session.get(Entity, entity_id)


async def test_effective_canon_merges_series_and_volume_with_overlay_shadowing() -> None:
    seed = await _seed()
    async with Session() as session:
        repo = EffectiveCanonRepository(session, OWNER)
        vol2 = await repo.list_for_novel(seed.vol2_id)
        assert [(e.entity.name, e.scope) for e in vol2] == [
            ("Alpha Canon (Band 2)", "volume"),
            ("Beta Canon", "series"),
            ("Gamma Volume", "volume"),
        ]
        overlay = next(e for e in vol2 if e.entity.id == seed.overlay_id)
        assert overlay.overridden_canon_id == seed.canon_id
        second = next(e for e in vol2 if e.entity.id == seed.second_canon_id)
        assert second.overridden_canon_id is None

        with_overridden = await repo.list_for_novel(seed.vol2_id, include_overridden=True)
        assert [(e.entity.name, e.scope) for e in with_overridden] == [
            ("Alpha Canon", "series"),
            ("Alpha Canon (Band 2)", "volume"),
            ("Beta Canon", "series"),
            ("Gamma Volume", "volume"),
        ]

        vol1 = await repo.list_for_novel(seed.vol1_id)
        assert [(e.entity.name, e.scope) for e in vol1] == [
            ("Alpha Canon", "series"),
            ("Beta Canon", "series"),
            ("Delta Volume", "volume"),
        ]
        assert await repo.count_for_series(seed.series_id) == 2
        assert {e.id for e in await repo.list_for_series(seed.series_id)} == {
            seed.canon_id,
            seed.second_canon_id,
        }


async def test_standalone_novel_sees_only_its_own_entities() -> None:
    seed = await _seed()
    async with Session() as session:
        repo = EffectiveCanonRepository(session, OWNER)
        effective = await repo.list_for_novel(seed.standalone_id)
        assert [(e.entity.name, e.scope) for e in effective] == [("Solo Entity", "volume")]
        assert effective[0].overridden_canon_id is None
        assert await repo.list_for_novel(uuid4()) == []


async def test_canon_reference_counts_expose_shared_blockers_and_metadata() -> None:
    seed = await _seed()
    async with Session() as session:
        repo = EffectiveCanonRepository(session, OWNER)
        counts = await repo.canon_reference_counts({seed.canon_id})
        assert counts.referenced is True
        assert counts.has_overlay is True
        assert counts.canon_relations == 1
        assert set(counts.blockers.pairs) == {
            (seed.vol1_id, 1),
            (seed.vol2_id, 2),
        }
        split = {str(row["novel_id"]): row for row in counts.blockers.to_dicts()}
        assert split[str(seed.vol2_id)] == {
            "novel_id": str(seed.vol2_id),
            "count": 2,
            "overlay_count": 1,
            "relation_count": 1,
        }

        # F2: the target volume's own overlay still blocks; only its
        # relations are excluded where the canon row lands.
        target = await repo.canon_reference_counts(
            {seed.canon_id}, exclude_relation_novel_id=seed.vol2_id
        )
        assert set(target.blockers.pairs) == {
            (seed.vol1_id, 1),
            (seed.vol2_id, 1),
        }
        assert {str(row["novel_id"]): row for row in target.blockers.to_dicts()}[str(seed.vol2_id)][
            "relation_count"
        ] == 0

        # Unlink narrows both overlays and relations to one volume.
        unlink = await repo.canon_reference_counts({seed.canon_id}, only_novel_id=seed.vol2_id)
        assert unlink.blockers.pairs == ((seed.vol2_id, 2),)

        empty = await repo.canon_reference_counts(set())
        assert not empty.blockers
        assert empty.referenced is False and empty.has_overlay is False
        assert empty.canon_relations == 0


async def test_series_canon_blockers_ignore_target_and_series_internal_edges() -> None:
    seed = await _seed()
    async with Session() as session:
        repo = EffectiveCanonRepository(session, OWNER)
        # Demoting into Vol 1: Vol 2's overlay and Vol 2's edge into the
        # canon block; Vol 1's own edge and the canon-to-canon edge do not.
        blockers = await repo.series_canon_blockers(seed.series_id, seed.vol1_id)
        assert blockers.pairs == ((seed.vol2_id, 2),)
        assert blockers.to_dicts() == [
            {
                "novel_id": str(seed.vol2_id),
                "count": 2,
                "overlay_count": 1,
                "relation_count": 1,
            }
        ]
        # Demoting into Vol 2 instead (Greptile F2): Vol 2's overlay now
        # blocks too — landing the canon under its own shadow would
        # leave both versions effective — while Vol 2's edge stays
        # valid where the row lands; Vol 1's edge blocks as before.
        own = await repo.series_canon_blockers(seed.series_id, seed.vol2_id)
        assert set(own.pairs) == {(seed.vol1_id, 1), (seed.vol2_id, 1)}
        own_dicts = {str(row["novel_id"]): row for row in own.to_dicts()}
        assert own_dicts[str(seed.vol2_id)] == {
            "novel_id": str(seed.vol2_id),
            "count": 1,
            "overlay_count": 1,
            "relation_count": 0,
        }


async def test_demote_all_series_canon_refuses_while_blockers_and_moves_when_clear() -> None:
    seed = await _seed()
    async with Session() as session:
        repo = EffectiveCanonRepository(session, OWNER)
        with pytest.raises(CanonBlockedError) as refused:
            await repo.demote_all_series_canon(seed.series_id, seed.vol1_id)
        assert refused.value.blockers.pairs == ((seed.vol2_id, 2),)
        # Into Vol 2 the target's own overlay blocks as well (Greptile
        # F2): the refusal names the target volume beside Vol 1's edge.
        with pytest.raises(CanonBlockedError) as refused_own:
            await repo.demote_all_series_canon(seed.series_id, seed.vol2_id)
        assert set(refused_own.value.blockers.pairs) == {
            (seed.vol1_id, 1),
            (seed.vol2_id, 1),
        }
        # Nothing moved: the canon still stands in the series.
        assert await repo.count_for_series(seed.series_id) == 2
        await session.rollback()

    # Clear the blockers: the overlay and Vol 2's edge into the canon go.
    async with Session() as session:
        overlay = await session.get(Entity, seed.overlay_id)
        relation = await session.get(EntityRelation, seed.vol2_relation_id)
        assert overlay is not None and relation is not None
        await session.delete(overlay)
        await session.delete(relation)
        await session.commit()

    async with Session() as session:
        repo = EffectiveCanonRepository(session, OWNER)
        assert await repo.demote_all_series_canon(seed.series_id, seed.vol1_id) == 2
        await session.commit()
        assert await repo.count_for_series(seed.series_id) == 0
        moved = await repo.list_for_novel(seed.vol1_id)
        by_id = {e.entity.id: e for e in moved}
        assert by_id[seed.canon_id].scope == "volume"
        assert by_id[seed.canon_id].entity.novel_id == seed.vol1_id
        assert by_id[seed.canon_id].entity.series_id is None


async def test_a_row_demoted_concurrently_is_not_reowned_by_the_bulk_move(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Greptile round 2 NEW-1: the bulk move reads its candidates
    unlocked, so a single demote committing before a row's lock lands
    must win for that row — the locked re-read no longer stands in the
    series, the row keeps its new owner (never the bulk target), and
    the returned count is what actually moved. The interleave rides
    the batched-lock seam like the knowledge F1 races (test_relations.py):
    the competing demote commits inside the first ``locked_candidates``
    call, after the candidate read and before the original one-statement
    lock runs (HeyDeer N2 — the per-row lock calls the pin first rode
    are gone; the statements are counted below)."""
    seed = await _seed()
    async with Session() as session:
        overlay = await session.get(Entity, seed.overlay_id)
        relation = await session.get(EntityRelation, seed.vol2_relation_id)
        assert overlay is not None and relation is not None
        await session.delete(overlay)
        await session.delete(relation)
        # The canon-canon edge goes too: once the raced row lands in Vol 2
        # its edge into the remaining canon would block the recount on
        # its own — the pin here is the re-ownership, not that blocker.
        canon_edges = (
            await session.scalars(
                select(EntityRelation).where(EntityRelation.from_entity_id == seed.canon_id)
            )
        ).all()
        for edge in canon_edges:
            await session.delete(edge)
        await session.commit()

    async with Session() as session_a:
        repo_a = EffectiveCanonRepository(session_a, OWNER)
        original_lock = EffectiveCanonRepository.locked_candidates
        raced = False

        async def racing_lock(
            self: EffectiveCanonRepository, candidate_ids: Sequence[UUID]
        ) -> list[Entity]:
            nonlocal raced
            if self.session is session_a and not raced:
                raced = True
                async with Session() as session_b:
                    row = await session_b.get(Entity, seed.canon_id)
                    assert row is not None and row.series_id == seed.series_id
                    row.novel_id = seed.vol2_id
                    row.series_id = None
                    await session_b.commit()
            return await original_lock(self, candidate_ids)

        monkeypatch.setattr(EffectiveCanonRepository, "locked_candidates", racing_lock)
        statements: list[str] = []
        engine = session_a.get_bind()

        def record(
            conn: object,
            cursor: object,
            statement: str,
            parameters: object,
            context: object,
            executemany: bool,
        ) -> None:
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            moved = await repo_a.demote_all_series_canon(seed.series_id, seed.vol1_id)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        await session_a.commit()

    assert raced
    first_id = seed.canon_id
    # HeyDeer N2's shape: the whole bulk lock is one canon-row statement.
    canon_locks = [s for s in statements if "FROM entities" in s and "FOR UPDATE" in s]
    assert len(canon_locks) == 1
    assert moved == 1
    raced_row = await _entity(first_id)
    assert raced_row is not None
    assert raced_row.novel_id == seed.vol2_id and raced_row.series_id is None
    other_id = seed.second_canon_id if first_id == seed.canon_id else seed.canon_id
    other = await _entity(other_id)
    assert other is not None
    assert other.novel_id == seed.vol1_id and other.series_id is None


async def test_delete_all_series_canon_keeps_overlays_as_standalone_volume_entities() -> None:
    seed = await _seed()
    async with Session() as session:
        repo = EffectiveCanonRepository(session, OWNER)
        assert await repo.delete_all_series_canon(seed.series_id) == 2
        await session.commit()
    overlay = await _entity(seed.overlay_id)
    assert overlay is not None
    assert overlay.novel_id == seed.vol2_id
    assert overlay.overrides_entity_id is None
    assert overlay.content == "Verletzt.\n"
    assert await _entity(seed.canon_id) is None
    async with Session() as session:
        relations = (
            await session.scalars(select(EntityRelation).where(EntityRelation.user_id == OWNER))
        ).all()
        assert relations == []


async def test_novel_unlink_blockers_count_overlay_and_relation() -> None:
    """The kernel calculation alone (HeyDeer H7): Vol 2's overlay on the
    canon plus its edge into it are the unlink blockers, counted and
    split; cleared, the calculation answers empty. The refusal-and-retry
    workflow — 409 with nothing mutated, then the unlink proceeding once
    cleared — is the writing suite's HTTP twin
    (test_unlinking_a_novel_that_references_series_canon_returns_409);
    no kernel test drives another capability's service."""
    seed = await _seed()
    async with Session() as session:
        repo = EffectiveCanonRepository(session, OWNER)
        blockers = await repo.novel_unlink_blockers(seed.vol2_id, seed.series_id)
        assert blockers.pairs == ((seed.vol2_id, 2),)
        assert blockers.to_dicts() == [
            {
                "novel_id": str(seed.vol2_id),
                "count": 2,
                "overlay_count": 1,
                "relation_count": 1,
            }
        ]

    async with Session() as session:
        overlay = await session.get(Entity, seed.overlay_id)
        relation = await session.get(EntityRelation, seed.vol2_relation_id)
        assert overlay is not None and relation is not None
        await session.delete(overlay)
        await session.delete(relation)
        await session.commit()

    async with Session() as session:
        repo = EffectiveCanonRepository(session, OWNER)
        assert not await repo.novel_unlink_blockers(seed.vol2_id, seed.series_id)


async def test_get_series_distinguishes_owned_empty_from_unowned() -> None:
    seed = await _seed()
    await seed_user(OTHER)
    async with Session() as session:
        owner_repo = EffectiveCanonRepository(session, OWNER)
        empty = await owner_repo.get_series(seed.empty_series_id)
        assert empty is not None and empty.id == seed.empty_series_id
        assert await owner_repo.list_for_series(seed.empty_series_id) == []
        assert await owner_repo.count_for_series(seed.empty_series_id) == 0
        assert await owner_repo.get_series(uuid4()) is None

        other_repo = EffectiveCanonRepository(session, OTHER)
        assert await other_repo.get_series(seed.series_id) is None
        assert await other_repo.get_series(seed.empty_series_id) is None


async def test_effective_canon_isolates_users() -> None:
    seed = await _seed()
    await seed_user(OTHER)
    async with Session() as session:
        intruder = EffectiveCanonRepository(session, OTHER)
        assert await intruder.list_for_novel(seed.vol1_id) == []
        assert await intruder.list_for_series(seed.series_id) == []
        assert await intruder.count_for_series(seed.series_id) == 0
        assert not await intruder.series_canon_blockers(seed.series_id, seed.vol1_id)
        assert not await intruder.novel_unlink_blockers(seed.vol2_id, seed.series_id)
        assert await intruder.demote_all_series_canon(seed.series_id, seed.vol1_id) == 0
        assert await intruder.delete_all_series_canon(seed.series_id) == 0
        await session.commit()

        owner_repo = EffectiveCanonRepository(session, OWNER)
        assert await owner_repo.count_for_series(seed.series_id) == 2
    overlay = await _entity(seed.overlay_id)
    assert overlay is not None and overlay.overrides_entity_id == seed.canon_id
