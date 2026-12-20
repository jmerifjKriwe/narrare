"""Series canon through the knowledge API (Contract 2.6 Task 3).

The two-tier canon the kernel resolves (Task 2) becomes user-visible here:
series canon listed and created on the series, a volume entity promoted,
a canon entity demoted with its 409 blocker guard, a volume overlay
shadowing canon for one book only, and the relation scope invariant that
keeps edges inside one story world. Another user's series and canon
answer as absent everywhere (Rule 4), and a series-canon write touches
every member volume whose effective canon it moves (D8).
"""

import asyncio
from datetime import UTC, datetime
from typing import cast
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.api.main import app
from app.capabilities.knowledge.base import TouchScopeMovedError
from app.capabilities.knowledge.errors import (
    CanonConflictError,
    EntityConflictError,
    RelationScopeError,
)
from app.capabilities.knowledge.repository import EntityRepository, touch_novel
from app.capabilities.knowledge.schemas import (
    EntityCreate,
    EntityOverrideCreate,
    RelationLine,
    SeriesEntityCreate,
    VoiceProfileUpdate,
)
from app.capabilities.knowledge.service import KnowledgeService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.contracts.models import (
    Chapter,
    Entity,
    EntityRelation,
    EntitySuggestion,
    Novel,
    Series,
)
from app.kernel.contracts.voice_profile import VoiceProfile
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import FakeEmbeddingProvider

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()
SENTINEL = datetime(2000, 1, 1, tzinfo=UTC)

SPEC = app.openapi()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _series_with_volumes(client: AsyncClient, title: str = "Echo") -> dict[str, str]:
    """One series, two linked volumes and a standalone book, through the APIs."""
    series = await client.post("/api/writing/series", json={"title": title})
    assert series.status_code == 201, series.text
    series_id = series.json()["id"]
    vol1 = await client.post("/api/writing/novels", json={"title": "Band Eins"})
    vol2 = await client.post("/api/writing/novels", json={"title": "Band Zwei"})
    solo = await client.post("/api/writing/novels", json={"title": "Solo"})
    vol1_id, vol2_id, solo_id = vol1.json()["id"], vol2.json()["id"], solo.json()["id"]
    for novel_id, number in ((vol1_id, 1), (vol2_id, 2)):
        linked = await client.patch(
            f"/api/writing/novels/{novel_id}",
            json={"series_id": series_id, "series_volume": number},
        )
        assert linked.status_code == 200, linked.text
    return {
        "series_id": series_id,
        "vol1_id": vol1_id,
        "vol2_id": vol2_id,
        "solo_id": solo_id,
    }


async def _create_entity(
    client: AsyncClient, novel_id: str, name: str, content: str = ""
) -> dict[str, object]:
    created = await client.post(
        "/api/knowledge/entities",
        json={"novel_id": novel_id, "name": name, "type": "character", "content": content},
    )
    assert created.status_code == 201, created.text
    return created.json()  # type: ignore[return-value]


async def _create_canon(
    client: AsyncClient, series_id: str, name: str, content: str = "Kanon."
) -> dict[str, object]:
    created = await client.post(
        f"/api/knowledge/series/{series_id}/entities",
        json={"name": name, "type": "character", "content": content},
    )
    assert created.status_code == 201, created.text
    return created.json()  # type: ignore[return-value]


async def _entities(client: AsyncClient, novel_id: str) -> list[dict[str, object]]:
    listed = await client.get(f"/api/knowledge/novels/{novel_id}/entities")
    assert listed.status_code == 200, listed.text
    return listed.json()  # type: ignore[return-value]


async def _reset_timestamps(*novel_ids: str) -> None:
    async with Session() as session:
        for novel_id in novel_ids:
            novel = await session.get(Novel, UUID(novel_id))
            assert novel is not None
            novel.updated_at = SENTINEL
        await session.commit()


async def _timestamps(*novel_ids: str) -> dict[str, datetime]:
    async with Session() as session:
        stamps: dict[str, datetime] = {}
        for novel_id in novel_ids:
            novel = await session.get(Novel, UUID(novel_id))
            assert novel is not None
            stamps[novel_id] = novel.updated_at
        return stamps


def _by_name(rows: list[dict[str, object]], name: str) -> dict[str, object]:
    matches = [row for row in rows if row["name"] == name]
    assert len(matches) == 1, rows
    return matches[0]


async def test_create_and_list_series_canon_visible_in_all_member_volumes() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client)
        canon = await _create_canon(client, ids["series_id"], "Alpha")
        assert canon["scope"] == "series"
        assert canon["series_id"] == ids["series_id"]
        assert canon["novel_id"] is None
        assert canon["overrides_entity_id"] is None

        for novel_id in (ids["vol1_id"], ids["vol2_id"]):
            rows = await _entities(client, novel_id)
            seen = _by_name(rows, "Alpha")
            assert seen["scope"] == "series"
            assert seen["series_id"] == ids["series_id"]
            relations = await client.get(f"/api/knowledge/novels/{novel_id}/relations")
            assert relations.status_code == 200

        solo_rows = await _entities(client, ids["solo_id"])
        assert all(row["name"] != "Alpha" for row in solo_rows)

        listed = await client.get(f"/api/knowledge/series/{ids['series_id']}/entities")
        assert listed.status_code == 200
        assert [row["name"] for row in listed.json()] == ["Alpha"]


async def test_promote_volume_entity_to_series_canon_and_reject_standalone() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client)
        hero = await _create_entity(client, ids["vol1_id"], "Heldin", "Mutig.")
        hero_id = str(hero["id"])

        promoted = await client.post(f"/api/knowledge/entities/{hero_id}/promote")
        assert promoted.status_code == 200, promoted.text
        body = promoted.json()
        assert body["novel_id"] is None
        assert body["series_id"] == ids["series_id"]
        assert body["scope"] == "series"

        vol2_seen = _by_name(await _entities(client, ids["vol2_id"]), "Heldin")
        assert vol2_seen["scope"] == "series"

        again = await client.post(f"/api/knowledge/entities/{hero_id}/promote")
        assert again.status_code == 409

        solo = await _create_entity(client, ids["solo_id"], "Eigen")
        refused = await client.post(f"/api/knowledge/entities/{solo['id']}/promote")
        assert refused.status_code == 409


async def test_override_canon_for_volume_shadows_only_that_volume() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client)
        canon = await _create_canon(client, ids["series_id"], "Alpha", "Der Kanon.")

        overlay = await client.post(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities/{canon['id']}/override",
            json={"content": "Band zwei Fassung."},
        )
        assert overlay.status_code == 201, overlay.text
        body = overlay.json()
        assert body["scope"] == "volume"
        assert body["novel_id"] == ids["vol2_id"]
        assert body["overrides_entity_id"] == canon["id"]
        assert body["content"] == "Band zwei Fassung."

        vol2_seen = _by_name(await _entities(client, ids["vol2_id"]), "Alpha")
        assert vol2_seen["id"] == body["id"]
        assert vol2_seen["overrides_entity_id"] == canon["id"]
        vol1_seen = _by_name(await _entities(client, ids["vol1_id"]), "Alpha")
        assert vol1_seen["id"] == canon["id"]
        assert vol1_seen["content"] == "Der Kanon."

        duplicate = await client.post(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities/{canon['id']}/override",
            json={},
        )
        assert duplicate.status_code == 409

        outside = await client.post(
            f"/api/knowledge/novels/{ids['solo_id']}/entities/{canon['id']}/override",
            json={},
        )
        assert outside.status_code == 409


async def test_demote_blocked_409_when_other_volume_overrides_or_links_canon() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client)
        canon = await _create_canon(client, ids["series_id"], "Alpha")
        canon_id = str(canon["id"])
        overlay = await client.post(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities/{canon_id}/override",
            json={"content": "Overlay."},
        )
        assert overlay.status_code == 201, overlay.text
        vol2_entity = await _create_entity(client, ids["vol2_id"], "Gamma")
        linked = await client.post(
            f"/api/knowledge/entities/{vol2_entity['id']}/relations",
            json={"to_entity_id": canon_id, "relation_type": "kennt"},
        )
        assert linked.status_code == 201, linked.text

        blocked = await client.post(
            f"/api/knowledge/entities/{canon_id}/demote",
            json={"target_novel_id": ids["vol1_id"]},
        )
        assert blocked.status_code == 409, blocked.text
        body = blocked.json()
        assert body["canon_count"] == 1
        assert body["blockers"] == [
            {
                "novel_id": ids["vol2_id"],
                "count": 2,
                "overlay_count": 1,
                "relation_count": 1,
            }
        ]
        assert _by_name(await _entities(client, ids["vol1_id"]), "Alpha")["scope"] == "series"

        wrong_target = await client.post(
            f"/api/knowledge/entities/{canon_id}/demote",
            json={"target_novel_id": ids["solo_id"]},
        )
        assert wrong_target.status_code == 422

        removed_overlay = await client.delete(f"/api/knowledge/entities/{overlay.json()['id']}")
        assert removed_overlay.status_code == 204
        removed_edge = await client.delete(f"/api/knowledge/relations/{linked.json()['id']}")
        assert removed_edge.status_code == 204

        demoted = await client.post(
            f"/api/knowledge/entities/{canon_id}/demote",
            json={"target_novel_id": ids["vol1_id"]},
        )
        assert demoted.status_code == 200, demoted.text
        assert demoted.json()["novel_id"] == ids["vol1_id"]
        assert demoted.json()["series_id"] is None
        assert demoted.json()["scope"] == "volume"

        plain = await _create_entity(client, ids["vol1_id"], "Delta")
        refused = await client.post(
            f"/api/knowledge/entities/{plain['id']}/demote",
            json={"target_novel_id": ids["vol1_id"]},
        )
        assert refused.status_code == 409


async def test_demote_into_the_overlaying_target_is_refused_409_naming_the_target() -> None:
    """Greptile F2: demoting canon into the volume whose overlay shadows
    it would leave both versions effective there, so the move refuses
    with the target paired in the blockers — clearing the overlay first
    lets the same demote through."""
    async with _client() as client:
        ids = await _series_with_volumes(client)
        canon = await _create_canon(client, ids["series_id"], "Alpha")
        canon_id = str(canon["id"])
        overlay = await client.post(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities/{canon_id}/override",
            json={"content": "Band zwei Fassung."},
        )
        assert overlay.status_code == 201, overlay.text

        blocked = await client.post(
            f"/api/knowledge/entities/{canon_id}/demote",
            json={"target_novel_id": ids["vol2_id"]},
        )
        assert blocked.status_code == 409, blocked.text
        # The detail sentence names the target volume (round 2 minor):
        # the surface renders it instead of an "other volumes" line.
        assert blocked.json()["detail"] == (
            "series canon is still referenced by the demote target volume"
        )
        assert blocked.json()["blockers"] == [
            {
                "novel_id": ids["vol2_id"],
                "count": 1,
                "overlay_count": 1,
                "relation_count": 0,
            }
        ]
        assert _by_name(await _entities(client, ids["vol1_id"]), "Alpha")["scope"] == "series"

        removed = await client.delete(f"/api/knowledge/entities/{overlay.json()['id']}")
        assert removed.status_code == 204
        demoted = await client.post(
            f"/api/knowledge/entities/{canon_id}/demote",
            json={"target_novel_id": ids["vol2_id"]},
        )
        assert demoted.status_code == 200, demoted.text
        assert demoted.json()["novel_id"] == ids["vol2_id"]


async def test_demote_into_a_relation_only_target_stays_allowed() -> None:
    """Greptile F2's other direction: the target's own edges never block
    a demote — an edge into the row stays valid where the row lands in
    the same book, overlay or not standing anywhere."""
    async with _client() as client:
        ids = await _series_with_volumes(client)
        canon = await _create_canon(client, ids["series_id"], "Alpha")
        canon_id = str(canon["id"])
        vol2_entity = await _create_entity(client, ids["vol2_id"], "Gamma")
        linked = await client.post(
            f"/api/knowledge/entities/{vol2_entity['id']}/relations",
            json={"to_entity_id": canon_id, "relation_type": "kennt"},
        )
        assert linked.status_code == 201, linked.text

        demoted = await client.post(
            f"/api/knowledge/entities/{canon_id}/demote",
            json={"target_novel_id": ids["vol2_id"]},
        )
        assert demoted.status_code == 200, demoted.text
        assert demoted.json()["novel_id"] == ids["vol2_id"]
        relations = await client.get(f"/api/knowledge/novels/{ids['vol2_id']}/relations")
        assert relations.status_code == 200, relations.text
        assert [row["id"] for row in relations.json()] == [linked.json()["id"]]


async def _seed_race() -> tuple[UUID, UUID, UUID, UUID]:
    """One series, two volumes and one canon row, direct rows (Greptile F1).

    The race tests drive the service seam on two sessions, like the
    merge race in test_relations.py: the first writer's canon row lock
    (``EntityRepository.locked``) is the window the second writer must
    wait inside.
    """
    async with Session() as session:
        series = Series(user_id=LOCAL_USER_ID, title="Echo")
        vol1 = Novel(user_id=LOCAL_USER_ID, title="Band Eins")
        vol2 = Novel(user_id=LOCAL_USER_ID, title="Band Zwei")
        session.add_all([series, vol1, vol2])
        await session.flush()
        vol1.series_id = series.id
        vol1.series_volume = 1
        vol2.series_id = series.id
        vol2.series_volume = 2
        canon = Entity(
            user_id=LOCAL_USER_ID,
            series_id=series.id,
            name="Alpha",
            type="character",
            content="Kanon.",
        )
        session.add(canon)
        await session.commit()
        return series.id, vol1.id, vol2.id, canon.id


async def _backend_waits_on_a_lock(pid: int, task: asyncio.Task[object]) -> bool:
    """Whether the competing session reached a row-lock wait (the
    test_relations.py probe): polling the backend's wait event is the
    deterministic seam — a finished task ends the wait as failure."""
    async with Session() as probe:
        for _ in range(300):
            if task.done():
                return False
            waiting = await probe.scalar(
                text("SELECT wait_event_type FROM pg_stat_activity WHERE pid = :pid"),
                {"pid": pid},
            )
            if waiting == "Lock":
                return True
            await asyncio.sleep(0.01)
    return False


async def _patch_novel(novel_id: UUID, payload: dict[str, object]) -> tuple[int, dict[str, object]]:
    """One writing-door PATCH, answered as (status, body) inside the client."""
    async with _client() as client:
        response = await client.patch(f"/api/writing/novels/{novel_id}", json=payload)
        raw = response.json()
        body = cast("dict[str, object]", raw) if isinstance(raw, dict) else {}
        return response.status_code, body


async def _backend_waits_on_writer(blocker_pid: int, task: asyncio.Task[object]) -> bool:
    """Find the pool-owned HTTP session by the writer it is waiting for."""
    statement = text(
        """
        SELECT EXISTS (
            SELECT 1 FROM pg_stat_activity
            WHERE datname = current_database()
              AND wait_event_type = 'Lock'
              AND :blocker_pid = ANY(pg_blocking_pids(pid))
        )
        """
    )
    for _ in range(300):
        if task.done():
            return False
        # PostgreSQL keeps the activity snapshot until the probe transaction ends.
        async with Session() as probe:
            waiting = await probe.scalar(statement, {"blocker_pid": blocker_pid})
        if waiting:
            return True
        await asyncio.sleep(0.01)
    return False


async def test_a_demote_blocks_a_concurrent_overlay_create(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Greptile F1: a demote holding the canon row lock serializes a
    concurrent overlay create on the same row. The create waits (it
    never completes inside the demote's locks), then rechecks under the
    lock it finally takes: the row is a volume row now, so the answer
    is the 409 — no overlay points at a demoted row."""
    _series_id, vol1_id, vol2_id, canon_id = await _seed_race()
    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[Entity] | None = None
        original_locked = EntityRepository.locked

        async def racing_locked(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_locked(self, entity_id)
            if self.session is not session_a or task is not None:
                return row
            task = asyncio.create_task(
                service_b.create_volume_overlay(
                    vol2_id, canon_id, EntityOverrideCreate(content="Band zwei.")
                )
            )
            assert await _backend_waits_on_a_lock(pid, task), (
                "the overlay create never waited on the demote's canon lock"
            )
            assert not task.done(), "the overlay create completed inside the demote's lock"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.demote_entity(canon_id, vol1_id)
        assert task is not None, "the demote never took the canon lock"
        with pytest.raises(EntityConflictError):
            await task

    async with Session() as session:
        canon = await session.get(Entity, canon_id)
        assert canon is not None
        assert canon.novel_id == vol1_id and canon.series_id is None
        overlays = (
            await session.scalars(select(Entity).where(Entity.overrides_entity_id == canon_id))
        ).all()
        assert overlays == []


async def test_an_overlay_create_blocks_a_concurrent_demote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Greptile F1, the other direction: an overlay create holding the
    canon row lock serializes a concurrent demote. The demote waits,
    then recounts under its lock and refuses naming the overlay's
    volume — the overlay stands, the canon stays series canon."""
    _series_id, vol1_id, vol2_id, canon_id = await _seed_race()
    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[Entity] | None = None
        original_locked = EntityRepository.locked

        async def racing_locked(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_locked(self, entity_id)
            if self.session is not session_a or task is not None:
                return row
            task = asyncio.create_task(service_b.demote_entity(canon_id, vol1_id))
            assert await _backend_waits_on_a_lock(pid, task), (
                "the demote never waited on the overlay create's canon lock"
            )
            assert not task.done(), "the demote completed inside the overlay create's lock"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.create_volume_overlay(
            vol2_id, canon_id, EntityOverrideCreate(content="Band zwei.")
        )
        assert task is not None, "the overlay create never took the canon lock"
        with pytest.raises(CanonConflictError) as refused:
            await task
        assert refused.value.blockers == [
            {
                "novel_id": str(vol2_id),
                "count": 1,
                "overlay_count": 1,
                "relation_count": 0,
            }
        ]

    async with Session() as session:
        canon = await session.get(Entity, canon_id)
        assert canon is not None
        assert canon.novel_id is None and canon.series_id is not None
        overlays = (
            await session.scalars(select(Entity).where(Entity.overrides_entity_id == canon_id))
        ).all()
        assert len(overlays) == 1 and overlays[0].novel_id == vol2_id


async def _seed_volume_entity_race() -> tuple[UUID, UUID, UUID, UUID]:
    """One series, two volumes and one volume entity of the first (round 2)."""
    async with Session() as session:
        series = Series(user_id=LOCAL_USER_ID, title="Echo")
        vol1 = Novel(user_id=LOCAL_USER_ID, title="Band Eins")
        vol2 = Novel(user_id=LOCAL_USER_ID, title="Band Zwei")
        session.add_all([series, vol1, vol2])
        await session.flush()
        vol1.series_id = series.id
        vol1.series_volume = 1
        vol2.series_id = series.id
        vol2.series_volume = 2
        entity = Entity(
            user_id=LOCAL_USER_ID,
            novel_id=vol1.id,
            name="Heldin",
            type="character",
            content="Mutig.",
        )
        session.add(entity)
        await session.commit()
        return series.id, vol1.id, vol2.id, entity.id


async def test_a_promote_blocks_a_concurrent_overlay_create(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Greptile round 2 pin: a promote holding the row lock serializes a
    concurrent overlay create on the same row. The create waits (never
    completes inside the promote's lock), then rechecks under its own
    lock: the row is series canon now, so the overlay lawfully shadows
    the promotee — created after the move, never stranded by it."""
    _series_id, _vol1_id, vol2_id, entity_id = await _seed_volume_entity_race()
    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[Entity] | None = None
        original_locked = EntityRepository.locked

        async def racing_locked(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_locked(self, entity_id)
            if self.session is not session_a or task is not None:
                return row
            task = asyncio.create_task(
                service_b.create_volume_overlay(
                    vol2_id, entity_id, EntityOverrideCreate(content="Band zwei.")
                )
            )
            assert await _backend_waits_on_a_lock(pid, task), (
                "the overlay create never waited on the promote's row lock"
            )
            assert not task.done(), "the overlay create completed inside the promote's lock"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.promote_entity(entity_id)
        assert task is not None, "the promote never took the row lock"
        overlay = await task
        assert overlay.overrides_entity_id == entity_id and overlay.novel_id == vol2_id

    async with Session() as session:
        promoted = await session.get(Entity, entity_id)
        assert promoted is not None
        assert promoted.series_id is not None and promoted.novel_id is None


async def test_an_overlay_create_blocks_a_concurrent_canon_delete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Greptile round 2 pin: an overlay create holding the canon lock
    serializes a concurrent canon delete. The delete waits, then
    recounts under its lock and refuses — the overlay stands and the
    canon row survives, never deleted past a landed reference."""
    _series_id, _vol1_id, vol2_id, canon_id = await _seed_race()
    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[None] | None = None
        original_locked = EntityRepository.locked

        async def racing_locked(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_locked(self, entity_id)
            if self.session is not session_a or task is not None:
                return row
            task = asyncio.create_task(service_b.delete_entity(canon_id))
            assert await _backend_waits_on_a_lock(pid, task), (
                "the delete never waited on the overlay create's canon lock"
            )
            assert not task.done(), "the delete completed inside the overlay create's lock"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.create_volume_overlay(
            vol2_id, canon_id, EntityOverrideCreate(content="Band zwei.")
        )
        assert task is not None, "the overlay create never took the canon lock"
        with pytest.raises(CanonConflictError):
            await task

    async with Session() as session:
        canon = await session.get(Entity, canon_id)
        assert canon is not None and canon.series_id is not None


async def test_an_unlink_waits_for_a_concurrent_overlay_create(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HeyDeer H2: an overlay create holding the novel row lock serializes
    a concurrent unlink of the same book. The unlink waits (never inside
    the overlay's locks), then recounts under its own novel lock and
    refuses 409 naming the landed overlay — the stale-blocker unlink
    that committed past a landed overlay is gone. The unlink drives
    writing's public HTTP door (fix round 3, L2: no cross-capability
    service import in either suite)."""
    _series_id, _vol1_id, vol2_id, canon_id = await _seed_race()
    async with Session() as session_a, asyncio.TaskGroup() as requests:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        blocker_pid = await session_a.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[tuple[int, dict[str, object]]] | None = None
        original_locked = EntityRepository.locked

        async def racing_locked(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_locked(self, entity_id)
            if self.session is not session_a or task is not None:
                return row
            task = requests.create_task(_patch_novel(vol2_id, {"series_id": None}))
            assert await _backend_waits_on_writer(blocker_pid, task), (
                "the unlink never waited on the overlay create's novel lock"
            )
            assert not task.done(), "the unlink completed inside the overlay create's lock"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.create_volume_overlay(
            vol2_id, canon_id, EntityOverrideCreate(content="Band zwei.")
        )
        assert task is not None, "the overlay create never took the canon lock"
        status, body = await task
        assert status == 409
        assert body["blockers"] == [
            {
                "novel_id": str(vol2_id),
                "count": 1,
                "overlay_count": 1,
                "relation_count": 0,
            }
        ]

    async with Session() as session:
        novel = await session.get(Novel, vol2_id)
        assert novel is not None
        assert novel.series_id == _series_id and novel.series_volume == 2
        overlays = (
            await session.scalars(select(Entity).where(Entity.overrides_entity_id == canon_id))
        ).all()
        assert len(overlays) == 1 and overlays[0].novel_id == vol2_id


async def test_an_overlay_create_waits_for_a_concurrent_unlink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HeyDeer H2, the other direction: an unlink holding the novel row
    lock serializes a concurrent overlay create. The create waits, then
    rechecks membership under the lock it finally takes: the book has
    left the series, so the answer is the 409 — no overlay lands against
    the former series. The unlink drives writing's HTTP door; the
    interleave rides the kernel novel-lock seam it takes (round 3, L2)."""
    _series_id, _vol1_id, vol2_id, canon_id = await _seed_race()
    async with Session() as session_b:
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[Entity] | None = None
        triggered = [False]
        original_locked = EffectiveCanonRepository.locked_novel

        async def racing_locked(self: EffectiveCanonRepository, novel_id: UUID) -> Novel | None:
            nonlocal task
            row = await original_locked(self, novel_id)
            if triggered[0] or novel_id != vol2_id:
                return row
            triggered[0] = True
            task = asyncio.create_task(
                service_b.create_volume_overlay(
                    vol2_id, canon_id, EntityOverrideCreate(content="Band zwei.")
                )
            )
            assert await _backend_waits_on_a_lock(pid, task), (
                "the overlay create never waited on the unlink's novel lock"
            )
            assert not task.done(), "the overlay create completed inside the unlink's lock"
            return row

        monkeypatch.setattr(EffectiveCanonRepository, "locked_novel", racing_locked)
        status, body = await _patch_novel(vol2_id, {"series_id": None})
        assert task is not None, "the unlink never took the novel lock"
        with pytest.raises(EntityConflictError):
            await task
        assert status == 200 and body["series_id"] is None and body["series_volume"] is None

    async with Session() as session:
        novel = await session.get(Novel, vol2_id)
        assert novel is not None
        assert novel.series_id is None and novel.series_volume is None
        overlays = (
            await session.scalars(select(Entity).where(Entity.overrides_entity_id == canon_id))
        ).all()
        assert overlays == []


async def test_a_voice_tier_toggle_waits_for_a_concurrent_overlay_create(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HeyDeer H2, the tier arm: flipping inherit_series_voice takes the
    same novel lock before its recheck, so the toggle (driven through
    writing's HTTP door, round 3 L2) waits for a concurrent overlay
    create's commit and then lands on the committed book —
    membership/tier changes and canon-reference creation share the one
    novel-row serialization."""
    _series_id, _vol1_id, vol2_id, canon_id = await _seed_race()
    async with Session() as session_a, asyncio.TaskGroup() as requests:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        blocker_pid = await session_a.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[tuple[int, dict[str, object]]] | None = None
        original_locked = EntityRepository.locked

        async def racing_locked(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_locked(self, entity_id)
            if self.session is not session_a or task is not None:
                return row
            task = requests.create_task(_patch_novel(vol2_id, {"inherit_series_voice": False}))
            assert await _backend_waits_on_writer(blocker_pid, task), (
                "the tier toggle never waited on the overlay create's novel lock"
            )
            assert not task.done(), "the tier toggle completed inside the overlay create's lock"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.create_volume_overlay(
            vol2_id, canon_id, EntityOverrideCreate(content="Band zwei.")
        )
        assert task is not None, "the overlay create never took the canon lock"
        status, body = await task
        assert status == 200 and body["inherit_series_voice"] is False

    async with Session() as session:
        novel = await session.get(Novel, vol2_id)
        assert novel is not None and novel.inherit_series_voice is False
        overlays = (
            await session.scalars(select(Entity).where(Entity.overrides_entity_id == canon_id))
        ).all()
        assert len(overlays) == 1 and overlays[0].novel_id == vol2_id


async def test_a_merge_serializes_with_a_concurrent_overlay_create_without_deadlock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round 2 NEW-1 pin: a merge holding the series novels and its pair
    serializes a concurrent overlay create on the survivor. The create
    waits on the novel lock (never inside the merge), the fold's touch
    rides novels already held, and the create then lands on the
    survivor — no 40P01 cycle between the merge's touch UPDATE and the
    create's novel lock."""
    async with Session() as session:
        series = Series(user_id=LOCAL_USER_ID, title="Echo")
        vol1 = Novel(user_id=LOCAL_USER_ID, title="Band Eins")
        vol2 = Novel(user_id=LOCAL_USER_ID, title="Band Zwei")
        session.add_all([series, vol1, vol2])
        await session.flush()
        vol1.series_id = series.id
        vol1.series_volume = 1
        vol2.series_id = series.id
        vol2.series_volume = 2
        source = Entity(
            user_id=LOCAL_USER_ID, series_id=series.id, name="Alpha", type="character", content="A."
        )
        target = Entity(
            user_id=LOCAL_USER_ID, series_id=series.id, name="Beta", type="character", content="B."
        )
        session.add_all([source, target])
        await session.commit()
        source_id, target_id, vol2_id = source.id, target.id, vol2.id

    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[Entity] | None = None
        original_locked = EntityRepository.locked
        locks = [0]

        async def racing_locked(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_locked(self, entity_id)
            if self.session is not session_a:
                return row
            locks[0] += 1
            if locks[0] != 1:
                return row
            task = asyncio.create_task(
                service_b.create_volume_overlay(
                    vol2_id, target_id, EntityOverrideCreate(content="Band zwei.")
                )
            )
            assert await _backend_waits_on_a_lock(pid, task), (
                "the overlay create never waited on the merge's novel lock"
            )
            assert not task.done(), "the overlay create completed inside the merge's locks"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.merge_entities(source_id, target_id)
        assert task is not None, "the merge never took its first entity lock"
        overlay = await task
        assert overlay.overrides_entity_id == target_id and overlay.novel_id == vol2_id

    async with Session() as session:
        assert await session.get(Entity, source_id) is None
        survivor = await session.get(Entity, target_id)
        assert survivor is not None
        assert survivor.series_id is not None and survivor.novel_id is None
        overlays = (
            await session.scalars(select(Entity).where(Entity.overrides_entity_id == target_id))
        ).all()
        assert len(overlays) == 1 and overlays[0].novel_id == vol2_id


async def test_a_relation_create_serializes_with_a_concurrent_overlay_create(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round 2 NEW-1 pin, the relation arm: an edge write holding its
    touch novels serializes a concurrent overlay create on the same
    canon. The create waits on the novel lock, the edge commits, and
    the create then lands — both references stand, in order, with no
    deadlock abort on either side."""
    _series_id, vol1_id, vol2_id, canon_id = await _seed_race()
    async with Session() as session:
        plain = Entity(
            user_id=LOCAL_USER_ID,
            novel_id=vol1_id,
            name="Heldin",
            type="character",
            content="Mutig.",
        )
        session.add(plain)
        await session.commit()
        plain_id = plain.id

    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[Entity] | None = None
        original_lock_end = EntityRepository.lock_end
        triggered = [False]

        async def racing_lock_end(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_lock_end(self, entity_id)
            if self.session is not session_a or triggered[0]:
                return row
            triggered[0] = True
            task = asyncio.create_task(
                service_b.create_volume_overlay(
                    vol2_id, canon_id, EntityOverrideCreate(content="Band zwei.")
                )
            )
            assert await _backend_waits_on_a_lock(pid, task), (
                "the overlay create never waited on the relation write's novel lock"
            )
            assert not task.done(), "the overlay create completed inside the relation write"
            return row

        monkeypatch.setattr(EntityRepository, "lock_end", racing_lock_end)
        await service_a.add_relation(plain_id, canon_id, "kennt", None)
        assert task is not None, "the relation write never took an end lock"
        overlay = await task
        assert overlay.overrides_entity_id == canon_id and overlay.novel_id == vol2_id

    async with Session() as session:
        edges = (await session.scalars(select(EntityRelation))).all()
        assert [(e.from_entity_id, e.to_entity_id) for e in edges] == [(plain_id, canon_id)]


async def test_a_relation_create_waits_for_a_concurrent_unlink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round 2 GAP-1 pin: an unlink holding the novel row lock
    serializes a concurrent edge creation into the series canon. The
    edge waits, then rechecks scope under the lock it finally takes:
    the book has left the series, so the placement refuses — no edge
    commits past the unlink recount into foreign canon. The unlink
    drives writing's HTTP door (round 3, L2)."""
    _series_id, _vol1_id, vol2_id, canon_id = await _seed_race()
    async with Session() as session:
        plain = Entity(
            user_id=LOCAL_USER_ID,
            novel_id=vol2_id,
            name="Gamma",
            type="character",
            content="Band 2.",
        )
        session.add(plain)
        await session.commit()
        plain_id = plain.id

    async with Session() as session_b:
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[EntityRelation] | None = None
        triggered = [False]
        original_locked = EffectiveCanonRepository.locked_novel

        async def racing_locked(self: EffectiveCanonRepository, novel_id: UUID) -> Novel | None:
            nonlocal task
            row = await original_locked(self, novel_id)
            if triggered[0] or novel_id != vol2_id:
                return row
            triggered[0] = True
            task = asyncio.create_task(service_b.add_relation(plain_id, canon_id, "kennt", None))
            assert await _backend_waits_on_a_lock(pid, task), (
                "the relation create never waited on the unlink's novel lock"
            )
            assert not task.done(), "the relation create completed inside the unlink's lock"
            return row

        monkeypatch.setattr(EffectiveCanonRepository, "locked_novel", racing_locked)
        status, body = await _patch_novel(vol2_id, {"series_id": None})
        assert task is not None, "the unlink never took the novel lock"
        with pytest.raises(RelationScopeError):
            await task
        assert status == 200 and body["series_id"] is None and body["series_volume"] is None

    async with Session() as session:
        novel = await session.get(Novel, vol2_id)
        assert novel is not None and novel.series_id is None
        assert (await session.scalars(select(EntityRelation))).all() == []


async def test_an_unlink_waits_for_a_concurrent_relation_create(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round 2 GAP-1, the other direction: an edge creation holding the
    novels serializes a concurrent unlink. The unlink waits, then
    recounts under its novel lock and refuses 409 naming the landed
    edge as a relation blocker — the standalone novel with an edge
    into foreign canon can no longer be produced. The unlink drives
    writing's HTTP door (round 3, L2)."""
    _series_id, _vol1_id, vol2_id, canon_id = await _seed_race()
    async with Session() as session:
        plain = Entity(
            user_id=LOCAL_USER_ID,
            novel_id=vol2_id,
            name="Gamma",
            type="character",
            content="Band 2.",
        )
        session.add(plain)
        await session.commit()
        plain_id = plain.id

    async with Session() as session_a, asyncio.TaskGroup() as requests:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        blocker_pid = await session_a.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[tuple[int, dict[str, object]]] | None = None
        original_lock_end = EntityRepository.lock_end
        triggered = [False]

        async def racing_lock_end(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_lock_end(self, entity_id)
            if self.session is not session_a or triggered[0]:
                return row
            triggered[0] = True
            task = requests.create_task(_patch_novel(vol2_id, {"series_id": None}))
            assert await _backend_waits_on_writer(blocker_pid, task), (
                "the unlink never waited on the relation create's novel lock"
            )
            assert not task.done(), "the unlink completed inside the relation create's lock"
            return row

        monkeypatch.setattr(EntityRepository, "lock_end", racing_lock_end)
        await service_a.add_relation(plain_id, canon_id, "kennt", None)
        assert task is not None, "the relation create never took an end lock"
        status, body = await task
        assert status == 409
        assert body["blockers"] == [
            {
                "novel_id": str(vol2_id),
                "count": 1,
                "overlay_count": 0,
                "relation_count": 1,
            }
        ]

    async with Session() as session:
        novel = await session.get(Novel, vol2_id)
        assert novel is not None
        assert novel.series_id == _series_id and novel.series_volume == 2
        edges = (await session.scalars(select(EntityRelation))).all()
        assert [(e.from_entity_id, e.to_entity_id) for e in edges] == [(plain_id, canon_id)]


async def test_relation_scope_invariant_blocks_cross_series_links() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client, "Echo")
        other = await _series_with_volumes(client, "Echo Zwei")
        canon = await _create_canon(client, ids["series_id"], "Alpha")
        other_canon = await _create_canon(client, other["series_id"], "Fremd")
        vol1_entity = await _create_entity(client, ids["vol1_id"], "Heldin")

        ok = await client.post(
            f"/api/knowledge/entities/{vol1_entity['id']}/relations",
            json={"to_entity_id": str(canon["id"]), "relation_type": "kennt"},
        )
        assert ok.status_code == 201, ok.text

        cross = await client.post(
            f"/api/knowledge/entities/{canon['id']}/relations",
            json={"to_entity_id": str(other_canon["id"]), "relation_type": "kennt"},
        )
        assert cross.status_code == 422, cross.text

        vol2_entity = await _create_entity(client, ids["vol2_id"], "Gamma")
        cross_novel = await client.post(
            f"/api/knowledge/entities/{vol1_entity['id']}/relations",
            json={"to_entity_id": str(vol2_entity["id"]), "relation_type": "kennt"},
        )
        assert cross_novel.status_code == 422, cross_novel.text

        solo_entity = await _create_entity(client, ids["solo_id"], "Eigen")
        solo_cross = await client.post(
            f"/api/knowledge/entities/{solo_entity['id']}/relations",
            json={"to_entity_id": str(canon["id"]), "relation_type": "kennt"},
        )
        assert solo_cross.status_code == 422, solo_cross.text


async def _pending_suggestion(novel_id: str, name: str, relations: list[dict[str, str]]) -> str:
    """A pending suggestion row in the novel, return its id (seeded by hand:
    the accept contract, not the extraction job, is under test)."""
    async with Session() as session:
        chapter = Chapter(
            user_id=LOCAL_USER_ID, novel_id=UUID(novel_id), title="Ankunft", position=0
        )
        session.add(chapter)
        await session.flush()
        suggestion = EntitySuggestion(
            user_id=LOCAL_USER_ID,
            novel_id=UUID(novel_id),
            chapter_id=chapter.id,
            name=name,
            type="character",
            description="She appears.",
            relations=relations,
            status="pending",
        )
        session.add(suggestion)
        await session.commit()
        return str(suggestion.id)


async def test_ai_extraction_suggestions_stay_volume_scoped() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client)
        suggestion_id = await _pending_suggestion(ids["vol1_id"], "Neu", [])
        accepted = await client.post(f"/api/knowledge/suggestions/{suggestion_id}/accept")
        assert accepted.status_code == 200, accepted.text
        entity = accepted.json()["entity"]
        assert entity["scope"] == "volume"
        assert entity["novel_id"] == ids["vol1_id"]
        assert entity["series_id"] is None


async def test_suggestion_accept_resolves_series_canon_relation_target() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client)
        canon = await _create_canon(client, ids["series_id"], "Alpha")
        suggestion_id = await _pending_suggestion(
            ids["vol1_id"], "Heldin", [{"target": "Alpha", "type": "kennt"}]
        )
        accepted = await client.post(f"/api/knowledge/suggestions/{suggestion_id}/accept")
        assert accepted.status_code == 200, accepted.text
        body = accepted.json()
        assert body["skipped_relations"] == []
        entity_id = body["entity"]["id"]

        edges = await client.get(f"/api/knowledge/entities/{entity_id}/relations")
        assert edges.status_code == 200
        assert [(row["from_entity_id"], row["to_entity_id"]) for row in edges.json()] == [
            (entity_id, str(canon["id"]))
        ]


async def test_series_entities_distinguish_owned_empty_from_unowned() -> None:
    async with _client() as client:
        await _series_with_volumes(client)
        empty = await client.post("/api/writing/series", json={"title": "Leer"})
        empty_id = empty.json()["id"]
        owned = await client.get(f"/api/knowledge/series/{empty_id}/entities")
        assert owned.status_code == 200
        assert owned.json() == []

        await seed_user(OTHER_USER)
        async with Session() as session:
            foreign = Series(user_id=OTHER_USER, title="Fremd")
            session.add(foreign)
            await session.commit()
            foreign_id = str(foreign.id)

        unowned = await client.get(f"/api/knowledge/series/{foreign_id}/entities")
        assert unowned.status_code == 404
        create_unowned = await client.post(
            f"/api/knowledge/series/{foreign_id}/entities",
            json={"name": "X", "type": "character"},
        )
        assert create_unowned.status_code == 404
        absent = await client.get(f"/api/knowledge/series/{uuid4()}/entities")
        assert absent.status_code == 404


async def test_series_canon_endpoints_isolate_cross_tenant_access() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign_series = Series(user_id=OTHER_USER, title="Fremd")
        foreign_novel = Novel(user_id=OTHER_USER, title="Fremdes Buch")
        session.add_all([foreign_series, foreign_novel])
        await session.flush()
        foreign_series_id = foreign_series.id
        foreign_novel_id = foreign_novel.id
        foreign_canon = Entity(
            user_id=OTHER_USER, series_id=foreign_series_id, name="Fremdkanon", type="character"
        )
        session.add(foreign_canon)
        await session.commit()
        foreign_canon_id = foreign_canon.id

    async with _client() as client:
        ids = await _series_with_volumes(client)
        canon = await _create_canon(client, ids["series_id"], "Alpha")

        promote = await client.post(f"/api/knowledge/entities/{foreign_canon_id}/promote")
        assert promote.status_code == 404
        demote = await client.post(
            f"/api/knowledge/entities/{foreign_canon_id}/demote",
            json={"target_novel_id": ids["vol1_id"]},
        )
        assert demote.status_code == 404
        override = await client.post(
            f"/api/knowledge/novels/{ids['vol1_id']}/entities/{foreign_canon_id}/override",
            json={},
        )
        assert override.status_code == 404
        wrong_target = await client.post(
            f"/api/knowledge/entities/{canon['id']}/demote",
            json={"target_novel_id": str(foreign_novel_id)},
        )
        assert wrong_target.status_code == 422
        listed = await client.get(f"/api/knowledge/novels/{foreign_novel_id}/entities")
        assert listed.status_code == 404
        assert foreign_series_id is not None


async def test_canon_conflict_409_is_typed_in_openapi() -> None:
    """Carry-over (a): the 409 bodies are declared shapes, not detail strings."""

    def declared_names(path: str, method: str, status: int) -> set[str]:
        schema = SPEC["paths"][path][method]["responses"][str(status)]["content"][
            "application/json"
        ]["schema"]
        refs = schema.get("anyOf", [schema])
        return {ref["$ref"].rsplit("/", 1)[-1] for ref in refs}

    assert "SeriesCanonConflictRead" in declared_names(
        "/api/writing/series/{series_id}", "delete", 409
    )
    patch_names = declared_names("/api/writing/novels/{novel_id}", "patch", 409)
    assert "SeriesCanonConflictRead" in patch_names
    demote_names = declared_names("/api/knowledge/entities/{entity_id}/demote", "post", 409)
    assert "KnowledgeCanonConflictRead" in demote_names


async def test_delete_and_merge_guards_for_referenced_canon() -> None:
    """Carry-over (b): a canon row other volumes still reference cannot be
    deleted or folded away silently — the demote guard's semantics."""
    async with _client() as client:
        ids = await _series_with_volumes(client)
        other = await _series_with_volumes(client, "Echo Zwei")
        canon = await _create_canon(client, ids["series_id"], "Alpha")
        canon_id = str(canon["id"])
        overlay = await client.post(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities/{canon_id}/override",
            json={"content": "Overlay."},
        )
        assert overlay.status_code == 201, overlay.text

        refused_delete = await client.delete(f"/api/knowledge/entities/{canon_id}")
        assert refused_delete.status_code == 409, refused_delete.text

        second = await _create_canon(client, ids["series_id"], "Beta")
        refused_merge = await client.post(
            f"/api/knowledge/entities/{canon_id}/merge",
            json={"target_id": str(second["id"])},
        )
        assert refused_merge.status_code == 409, refused_merge.text

        overlay_id = str(overlay.json()["id"])
        plain = await _create_entity(client, ids["vol2_id"], "Gamma")
        refused_overlay_merge = await client.post(
            f"/api/knowledge/entities/{overlay_id}/merge",
            json={"target_id": str(plain["id"])},
        )
        assert refused_overlay_merge.status_code == 409

        foreign_canon = await _create_canon(client, other["series_id"], "Fremd")
        cross_series = await client.post(
            f"/api/knowledge/entities/{canon_id}/merge",
            json={"target_id": str(foreign_canon["id"])},
        )
        assert cross_series.status_code == 422

        cleared = await client.delete(f"/api/knowledge/entities/{overlay_id}")
        assert cleared.status_code == 204
        merged = await client.post(
            f"/api/knowledge/entities/{canon_id}/merge",
            json={"target_id": str(second["id"])},
        )
        assert merged.status_code == 200, merged.text

        vol1_entity = await _create_entity(client, ids["vol1_id"], "Heldin")
        edge = await client.post(
            f"/api/knowledge/entities/{vol1_entity['id']}/relations",
            json={"to_entity_id": str(second["id"]), "relation_type": "kennt"},
        )
        assert edge.status_code == 201, edge.text
        refused_delete = await client.delete(f"/api/knowledge/entities/{second['id']}")
        assert refused_delete.status_code == 409
        await client.delete(f"/api/knowledge/relations/{edge.json()['id']}")
        deleted = await client.delete(f"/api/knowledge/entities/{second['id']}")
        assert deleted.status_code == 204


async def test_series_canon_mutations_touch_affected_volumes() -> None:
    """Carry-over (c): a series-tier write moves every member volume's
    effective canon, so every member's updated_at advances (D8); an
    overlay moves only its own volume's."""
    async with _client() as client:
        ids = await _series_with_volumes(client)
        hero = await _create_entity(client, ids["vol1_id"], "Heldin")

        await _reset_timestamps(ids["vol1_id"], ids["vol2_id"], ids["solo_id"])
        promoted = await client.post(f"/api/knowledge/entities/{hero['id']}/promote")
        assert promoted.status_code == 200, promoted.text
        stamps = await _timestamps(ids["vol1_id"], ids["vol2_id"], ids["solo_id"])
        assert stamps[ids["vol1_id"]] > SENTINEL
        assert stamps[ids["vol2_id"]] > SENTINEL
        assert stamps[ids["solo_id"]] == SENTINEL

        await _reset_timestamps(ids["vol1_id"], ids["vol2_id"], ids["solo_id"])
        overlay = await client.post(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities/{hero['id']}/override",
            json={"content": "Nur Band zwei."},
        )
        assert overlay.status_code == 201, overlay.text
        stamps = await _timestamps(ids["vol1_id"], ids["vol2_id"], ids["solo_id"])
        assert stamps[ids["vol2_id"]] > SENTINEL
        assert stamps[ids["vol1_id"]] == SENTINEL

        await client.delete(f"/api/knowledge/entities/{overlay.json()['id']}")
        await _reset_timestamps(ids["vol1_id"], ids["vol2_id"], ids["solo_id"])
        demoted = await client.post(
            f"/api/knowledge/entities/{hero['id']}/demote",
            json={"target_novel_id": ids["vol1_id"]},
        )
        assert demoted.status_code == 200, demoted.text
        stamps = await _timestamps(ids["vol1_id"], ids["vol2_id"], ids["solo_id"])
        assert stamps[ids["vol1_id"]] > SENTINEL
        assert stamps[ids["vol2_id"]] > SENTINEL
        assert stamps[ids["solo_id"]] == SENTINEL

        # The delete arm: removing a canon row rides the same policy,
        # every member volume's trace advances, the outsider's stands.
        beta = await _create_canon(client, ids["series_id"], "Beta")
        await _reset_timestamps(ids["vol1_id"], ids["vol2_id"], ids["solo_id"])
        removed = await client.delete(f"/api/knowledge/entities/{beta['id']}")
        assert removed.status_code == 204
        stamps = await _timestamps(ids["vol1_id"], ids["vol2_id"], ids["solo_id"])
        assert stamps[ids["vol1_id"]] > SENTINEL
        assert stamps[ids["vol2_id"]] > SENTINEL
        assert stamps[ids["solo_id"]] == SENTINEL


async def test_bulk_demote_on_series_delete_touches_target_volume() -> None:
    """Carry-over (c), the bulk arm: deleting the series with demote moves
    the canon into the target volume — the target's trace advances."""
    async with _client() as client:
        ids = await _series_with_volumes(client)
        await _create_canon(client, ids["series_id"], "Alpha")
        await _reset_timestamps(ids["vol1_id"], ids["vol2_id"])
        deleted = await client.request(
            "DELETE",
            f"/api/writing/series/{ids['series_id']}",
            json={"canon_action": "demote", "demote_to_novel_id": ids["vol1_id"]},
        )
        assert deleted.status_code == 204, deleted.text
        stamps = await _timestamps(ids["vol1_id"], ids["vol2_id"])
        assert stamps[ids["vol1_id"]] > SENTINEL
        assert stamps[ids["vol2_id"]] > SENTINEL
        rows = await _entities(client, ids["vol1_id"])
        seen = _by_name(rows, "Alpha")
        assert seen["scope"] == "volume"
        assert seen["novel_id"] == ids["vol1_id"]
        async with Session() as session:
            assert await session.get(Series, UUID(ids["series_id"])) is None


async def test_promoted_character_keeps_its_voice_when_the_source_volume_is_deleted() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client)
        source_id = ids["vol1_id"]
        novel_url = f"/api/writing/novels/{source_id}"
        hero = await _create_entity(client, source_id, "Mira")
        entity_url = f"/api/knowledge/entities/{hero['id']}"
        profile_url = f"{entity_url}/voice-profile"
        author_url = "/api/settings/voice-profile"
        character = await client.patch(
            profile_url, json={"want": "Find home", "catchphrases": ["Listen."]}
        )
        default = await client.patch(author_url, json={"diction": "Default"})
        override = await client.patch(
            author_url, params={"novel_id": source_id}, json={"diction": "Source only"}
        )
        assert character.status_code == default.status_code == override.status_code == 200
        assert character.json()["novel_id"] == source_id

        promoted = await client.post(f"{entity_url}/promote")
        assert promoted.status_code == 200, promoted.text
        assert (await client.get(f"{author_url}?novel_id={source_id}")).json() == override.json()
        assert (await client.delete(novel_url)).status_code == 204

        listed = await _entities(client, ids["vol2_id"])
        assert _by_name(listed, "Mira")["id"] == hero["id"]
        preserved = await client.get(profile_url)
        assert preserved.status_code == 200, preserved.text
        assert preserved.json() == {**character.json(), "novel_id": None}
        assert (await client.get(author_url)).json() == default.json()
        assert (await client.get(f"{author_url}?novel_id={source_id}")).status_code == 404
        async with Session() as session:
            assert await session.get(VoiceProfile, UUID(override.json()["id"])) is None


@pytest.mark.parametrize("bulk", [False, True], ids=["single", "series-delete"])
async def test_demoted_character_voices_follow_their_entities_to_another_volume(
    bulk: bool,
) -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client)
        source_id, target_id = ids["vol1_id"], ids["vol2_id"]
        profiles: dict[str, dict[str, object]] = {}
        names = ("Mira", "Kavic", "Unvoiced") if bulk else ("Mira", "Unvoiced")
        for name in names:
            entity = await _create_entity(client, source_id, name)
            entity_url = f"/api/knowledge/entities/{entity['id']}"
            if name != "Unvoiced":
                saved = await client.patch(
                    f"{entity_url}/voice-profile",
                    json={"diction": f"{name}'s voice", "example_lines": [f"I am {name}."]},
                )
                assert saved.status_code == 200, saved.text
                profiles[entity_url] = saved.json()
            promoted = await client.post(f"{entity_url}/promote")
            assert promoted.status_code == 200, promoted.text
            if not bulk:
                demoted = await client.post(
                    f"{entity_url}/demote", json={"target_novel_id": target_id}
                )
                assert demoted.status_code == 200, demoted.text
        if bulk:
            demoted = await client.request(
                "DELETE",
                f"/api/writing/series/{ids['series_id']}",
                json={"canon_action": "demote", "demote_to_novel_id": target_id},
            )
            assert demoted.status_code == 204, demoted.text

        assert (await client.delete(f"/api/writing/novels/{source_id}")).status_code == 204
        rows = await _entities(client, target_id)
        for name in names:
            assert _by_name(rows, name)["novel_id"] == target_id
        for entity_url, original in profiles.items():
            saved = await client.get(f"{entity_url}/voice-profile")
            assert saved.status_code == 200, saved.text
            assert saved.json() == {**original, "novel_id": target_id}
        unvoiced = _by_name(rows, "Unvoiced")
        assert (
            await client.get(f"/api/knowledge/entities/{unvoiced['id']}/voice-profile")
        ).status_code == 404
        # The target now owns the profiles along with their entities.
        assert (await client.delete(f"/api/writing/novels/{target_id}")).status_code == 204
        async with Session() as session:
            for original in profiles.values():
                assert await session.get(VoiceProfile, UUID(str(original["id"]))) is None


async def test_first_voice_patch_relocks_the_new_volume_before_locking_a_moved_character(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client() as client, Session() as writer, Session() as blocker:
        ids = await _series_with_volumes(client)
        source_id, target_id = UUID(ids["vol1_id"]), UUID(ids["vol2_id"])
        hero = await _create_entity(client, str(source_id), "Mira")
        hero_id = UUID(str(hero["id"]))
        entity_url = f"/api/knowledge/entities/{hero_id}"
        service = KnowledgeService(writer, LOCAL_USER_ID, FakeEmbeddingProvider())
        # Pause this writer between its unlocked scope peek and the novel locks.
        original_lock = service._lock_novels  # pyright: ignore[reportPrivateUsage]
        blocker_pid = await blocker.scalar(text("SELECT pg_backend_pid()"))

        async def move_after_peek(novel_ids: list[UUID]) -> dict[UUID, Novel | None]:
            if novel_ids == [source_id]:
                assert (await client.post(f"{entity_url}/promote")).status_code == 200
                assert (
                    await client.post(
                        f"{entity_url}/demote", json={"target_novel_id": str(target_id)}
                    )
                ).status_code == 200
                assert (
                    await EffectiveCanonRepository(blocker, LOCAL_USER_ID).locked_novel(target_id)
                    is not None
                )
            return await original_lock(novel_ids)

        monkeypatch.setattr(service, "_lock_novels", move_after_peek)
        task = asyncio.create_task(
            service.upsert_voice_profile(hero_id, VoiceProfileUpdate(want="Find home"))
        )
        try:
            assert await _backend_waits_on_writer(blocker_pid, task)
            # The PATCH is waiting for the new novel. It must not be holding
            # the entity yet: that would deadlock another entity writer.
            entity_locked = await blocker.scalar(
                text("SELECT id FROM entities WHERE id = :id FOR UPDATE SKIP LOCKED"),
                {"id": hero_id},
            )
            assert entity_locked == hero_id, "PATCH holds the entity before locking its new novel"
        finally:
            await blocker.rollback()
            profile = await task
        assert profile.novel_id == target_id
        assert profile.want == "Find home"


async def test_first_canon_voice_patch_touches_a_volume_joined_during_the_profile_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client() as client, Session() as writer, Session() as blocker:
        ids = await _series_with_volumes(client)
        canon = await _create_canon(client, ids["series_id"], "Mira")
        entity_id = UUID(str(canon["id"]))
        joined_id = ids["solo_id"]
        service = KnowledgeService(writer, LOCAL_USER_ID, FakeEmbeddingProvider())
        original_read = service.voice_profiles.by_entity
        blocker_pid = await blocker.scalar(text("SELECT pg_backend_pid()"))
        joined_stamp: datetime | None = None

        async def join_before_read(profile_entity_id: UUID) -> VoiceProfile | None:
            nonlocal joined_stamp
            if joined_stamp is None:
                joined = await client.patch(
                    f"/api/writing/novels/{joined_id}",
                    json={"series_id": ids["series_id"], "series_volume": 3},
                )
                assert joined.status_code == 200, joined.text
                novel = await EffectiveCanonRepository(blocker, LOCAL_USER_ID).locked_novel(
                    UUID(joined_id)
                )
                assert novel is not None
                joined_stamp = novel.updated_at
            row = await original_read(profile_entity_id)
            assert row is None, "the abandoned insert must not survive the retry"
            return row

        monkeypatch.setattr(service.voice_profiles, "by_entity", join_before_read)
        task = asyncio.create_task(
            service.upsert_voice_profile(entity_id, VoiceProfileUpdate(want="Find home"))
        )
        try:
            waiting = await _backend_waits_on_writer(blocker_pid, task)
            if waiting:
                locked = await blocker.scalar(
                    text("SELECT id FROM entities WHERE id = :id FOR UPDATE SKIP LOCKED"),
                    {"id": entity_id},
                )
                assert locked == entity_id, "PATCH holds the entity while waiting for the new novel"
        finally:
            await blocker.rollback()
            profile = await task

        assert joined_stamp is not None
        assert (await _timestamps(joined_id))[joined_id] > joined_stamp
        assert waiting, "PATCH never locked the volume that joined while it was paused"
        assert profile.novel_id is None
        assert profile.want == "Find home"
        assert profile.origin == "user"


async def test_graph_relations_follow_the_both_ends_rule() -> None:
    """Fix round 1 (IMPORTANT 2a): a novel's graph shows an edge exactly
    when both ends stand in its effective canon - canon-canon edges in
    every member volume, a volume's own edge only in its own volume."""
    async with _client() as client:
        ids = await _series_with_volumes(client)
        canon_a = await _create_canon(client, ids["series_id"], "Alpha")
        canon_b = await _create_canon(client, ids["series_id"], "Beta")
        vol1_entity = await _create_entity(client, ids["vol1_id"], "Heldin")
        vol2_entity = await _create_entity(client, ids["vol2_id"], "Gamma")

        def edge(frm: object, to: object) -> tuple[str, str]:
            return (str(frm), str(to))

        canon_edge = await client.post(
            f"/api/knowledge/entities/{canon_a['id']}/relations",
            json={"to_entity_id": str(canon_b["id"]), "relation_type": "kennt"},
        )
        assert canon_edge.status_code == 201, canon_edge.text
        vol1_edge = await client.post(
            f"/api/knowledge/entities/{vol1_entity['id']}/relations",
            json={"to_entity_id": str(canon_a["id"]), "relation_type": "kennt"},
        )
        assert vol1_edge.status_code == 201, vol1_edge.text
        vol2_edge = await client.post(
            f"/api/knowledge/entities/{vol2_entity['id']}/relations",
            json={"to_entity_id": str(canon_a["id"]), "relation_type": "kennt"},
        )
        assert vol2_edge.status_code == 201, vol2_edge.text

        async def graph_edges(novel_id: str) -> set[tuple[str, str]]:
            listed = await client.get(f"/api/knowledge/novels/{novel_id}/relations")
            assert listed.status_code == 200, listed.text
            return {(row["from_entity_id"], row["to_entity_id"]) for row in listed.json()}

        canon_pair = edge(canon_a["id"], canon_b["id"])
        assert await graph_edges(ids["vol1_id"]) == {
            canon_pair,
            edge(vol1_entity["id"], canon_a["id"]),
        }
        assert await graph_edges(ids["vol2_id"]) == {
            canon_pair,
            edge(vol2_entity["id"], canon_a["id"]),
        }
        assert await graph_edges(ids["solo_id"]) == set()


async def test_include_overridden_shows_shadowed_canon_on_both_read_paths() -> None:
    """Fix round 1 (IMPORTANT 2b, spec section 7.3): include_overridden
    keeps the shadowed canon beside its overlay - on the plain list
    read and on the trigram q read alike."""
    async with _client() as client:
        ids = await _series_with_volumes(client)
        canon = await _create_canon(client, ids["series_id"], "Alpha")
        overlay = await client.post(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities/{canon['id']}/override",
            json={"content": "Overlay."},
        )
        assert overlay.status_code == 201, overlay.text
        canon_id, overlay_id = str(canon["id"]), str(overlay.json()["id"])

        def ids_of(rows: list[dict[str, object]]) -> set[str]:
            return {str(row["id"]) for row in rows}

        # Plain effective read: the overlay stands, the canon is shadowed out.
        assert ids_of(await _entities(client, ids["vol2_id"])) == {overlay_id}
        shown = await client.get(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities",
            params={"include_overridden": "true"},
        )
        assert shown.status_code == 200, shown.text
        assert ids_of(shown.json()) == {canon_id, overlay_id}

        # Trigram q read: same shadowing, same opt-in.
        searched = await client.get(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities", params={"q": "Alpha"}
        )
        assert searched.status_code == 200, searched.text
        assert ids_of(searched.json()) == {overlay_id}
        searched_shown = await client.get(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities",
            params={"q": "Alpha", "include_overridden": "true"},
        )
        assert searched_shown.status_code == 200, searched_shown.text
        assert ids_of(searched_shown.json()) == {canon_id, overlay_id}
        # The q tier's kernel order: one term hit both tiers here, the
        # volume's own row first, the surviving canon behind it.
        assert [str(row["id"]) for row in searched_shown.json()] == [overlay_id, canon_id]


async def test_create_series_entity_with_relation_lines_and_scope_rollback() -> None:
    """Fix round 1 (IMPORTANT 2c): a series create carries relation
    lines - canon to canon lands; a line outside the scope refuses by
    row and the whole create rolls back (Rule 3 atomicity)."""
    async with _client() as client:
        ids = await _series_with_volumes(client)
        beta = await _create_canon(client, ids["series_id"], "Beta")
        solo_entity = await _create_entity(client, ids["solo_id"], "Eigen")

        created = await client.post(
            f"/api/knowledge/series/{ids['series_id']}/entities",
            json={
                "name": "Neu",
                "type": "character",
                "relations": [{"to_entity_id": str(beta["id"]), "relation_type": "kennt"}],
            },
        )
        assert created.status_code == 201, created.text
        edges = await client.get(f"/api/knowledge/entities/{created.json()['id']}/relations")
        assert edges.status_code == 200
        assert [(row["from_entity_id"], row["to_entity_id"]) for row in edges.json()] == [
            (str(created.json()["id"]), str(beta["id"]))
        ]

        refused = await client.post(
            f"/api/knowledge/series/{ids['series_id']}/entities",
            json={
                "name": "Kaputt",
                "type": "character",
                "relations": [{"to_entity_id": str(solo_entity["id"]), "relation_type": "kennt"}],
            },
        )
        assert refused.status_code == 422, refused.text
        detail = refused.json()["detail"]
        assert detail["code"] == "relation-target-invalid"
        assert detail["row"] == 0

        # Atomic: the refused create left no row behind.
        listed = await client.get(f"/api/knowledge/series/{ids['series_id']}/entities")
        assert listed.status_code == 200
        assert [row["name"] for row in listed.json()] == ["Beta", "Neu"]


async def test_delete_canon_blocked_by_canon_edge_names_the_relation_count() -> None:
    """Fix round 1 (finding 5): a canon row referenced only by a
    canon-canon edge still refuses deletion - but the typed 409 names
    the canon relation(s) to remove, never an empty \"other volumes\"."""
    async with _client() as client:
        ids = await _series_with_volumes(client)
        canon_a = await _create_canon(client, ids["series_id"], "Alpha")
        canon_b = await _create_canon(client, ids["series_id"], "Beta")
        edge = await client.post(
            f"/api/knowledge/entities/{canon_a['id']}/relations",
            json={"to_entity_id": str(canon_b["id"]), "relation_type": "kennt"},
        )
        assert edge.status_code == 201, edge.text

        refused = await client.delete(f"/api/knowledge/entities/{canon_a['id']}")
        assert refused.status_code == 409, refused.text
        body = refused.json()
        assert body["blockers"] == []
        assert "1 series-canon relation(s)" in body["detail"]

        removed = await client.delete(f"/api/knowledge/relations/{edge.json()['id']}")
        assert removed.status_code == 204
        deleted = await client.delete(f"/api/knowledge/entities/{canon_a['id']}")
        assert deleted.status_code == 204


async def test_touch_scope_never_locks_a_novel_it_does_not_hold() -> None:
    """#1489: the late check refuses to invert the shared lock order.

    The touch set is chosen by an unlocked peek, so a canon move can add a
    member on either side of what this attempt already holds. Acquiring it
    then can deadlock a concurrent move (novels, series row, ends); the
    attempt is abandoned (the door restarts on the new set) instead.
    """
    async with _client() as client, Session() as writer:
        ids = await _series_with_volumes(client)
        canon = await _create_canon(client, ids["series_id"], "Mira")
        members = sorted([UUID(ids["vol1_id"]), UUID(ids["vol2_id"])])
        service = KnowledgeService(writer, LOCAL_USER_ID, FakeEmbeddingProvider())
        # Any missing novel is stale, whichever side of the held max it
        # sorts on: the caller may already hold the series row or entity
        # ends, and those are locked after novels in the shared order.
        for held_id in (members[-1], members[0]):
            held = await service._lock_novels([held_id])  # pyright: ignore[reportPrivateUsage]
            with pytest.raises(TouchScopeMovedError):
                await service._require_touch_locked(  # pyright: ignore[reportPrivateUsage]
                    [UUID(str(canon["id"]))], held
                )
        await writer.rollback()


async def test_a_series_create_restarts_when_a_member_joins_below_its_held_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1489: a membership join under the batch peek restarts the create.

    The door already holds the higher member when the late peek reveals a
    newly joined lower one. It must not acquire it there; the door rolls
    back, re-peeks and retries, and the retry locks the new member first.
    """
    async with _client() as client, Session() as writer, Session() as blocker:
        ids = await _series_with_volumes(client)
        series_id = UUID(ids["series_id"])
        members = sorted([UUID(ids["vol1_id"]), UUID(ids["vol2_id"])])
        joined_id = UUID(int=members[0].int - 1)
        async with Session() as seeder:
            seeder.add(Novel(id=joined_id, user_id=LOCAL_USER_ID, title="Niedrig"))
            await seeder.commit()
        service = KnowledgeService(writer, LOCAL_USER_ID, FakeEmbeddingProvider())
        original_lock = service._lock_novels  # pyright: ignore[reportPrivateUsage]
        original_rollback = writer.rollback
        blocker_pid = await blocker.scalar(text("SELECT pg_backend_pid()"))
        recorded: list[UUID] = []
        joined = False

        async def rollback_and_clear() -> None:
            recorded.clear()
            await original_rollback()

        async def join_after_peek(novel_ids: list[UUID]) -> dict[UUID, Novel | None]:
            nonlocal joined
            if not joined:
                joined = True
                response = await client.patch(
                    f"/api/writing/novels/{joined_id}",
                    json={"series_id": str(series_id), "series_volume": 9},
                )
                assert response.status_code == 200, response.text
                # Hold the new member: a late acquisition would wait here.
                assert (
                    await EffectiveCanonRepository(blocker, LOCAL_USER_ID).locked_novel(joined_id)
                    is not None
                )
            recorded.extend(sorted(set(novel_ids)))
            return await original_lock(novel_ids)

        monkeypatch.setattr(writer, "rollback", rollback_and_clear)
        monkeypatch.setattr(service, "_lock_novels", join_after_peek)
        task = asyncio.create_task(
            service.create_series_entity(
                series_id, SeriesEntityCreate(name="Mira", type="character")
            )
        )
        try:
            assert await _backend_waits_on_writer(blocker_pid, task), (
                "the create never waited on the newly joined member"
            )
        finally:
            await blocker.rollback()
        entity = await task
        assert entity.series_id == series_id
        assert recorded == sorted(recorded), "a novel was locked below one already held"
        assert joined_id in recorded


async def test_a_volume_create_restarts_when_a_member_joins_below_its_held_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1489, the volume door: the per-line ensure restarts instead of inverting.

    A create of a volume entity with a line into series canon holds the
    members it peeked. When a lower member joins before the line's ensure,
    acquiring it would invert the order; the door rolls back and retries.
    """
    async with _client() as client, Session() as writer, Session() as blocker:
        ids = await _series_with_volumes(client)
        series_id = UUID(ids["series_id"])
        vol1_id = UUID(ids["vol1_id"])
        members = sorted([vol1_id, UUID(ids["vol2_id"])])
        canon = await _create_canon(client, ids["series_id"], "Mira")
        joined_id = UUID(int=members[0].int - 1)
        async with Session() as seeder:
            seeder.add(Novel(id=joined_id, user_id=LOCAL_USER_ID, title="Niedrig"))
            await seeder.commit()
        service = KnowledgeService(writer, LOCAL_USER_ID, FakeEmbeddingProvider())
        original_lock = service._lock_novels  # pyright: ignore[reportPrivateUsage]
        original_rollback = writer.rollback
        blocker_pid = await blocker.scalar(text("SELECT pg_backend_pid()"))
        recorded: list[UUID] = []
        joined = False

        async def rollback_and_clear() -> None:
            recorded.clear()
            await original_rollback()

        async def join_after_peek(novel_ids: list[UUID]) -> dict[UUID, Novel | None]:
            nonlocal joined
            if not joined:
                joined = True
                response = await client.patch(
                    f"/api/writing/novels/{joined_id}",
                    json={"series_id": str(series_id), "series_volume": 9},
                )
                assert response.status_code == 200, response.text
                assert (
                    await EffectiveCanonRepository(blocker, LOCAL_USER_ID).locked_novel(joined_id)
                    is not None
                )
            recorded.extend(sorted(set(novel_ids)))
            return await original_lock(novel_ids)

        monkeypatch.setattr(writer, "rollback", rollback_and_clear)
        monkeypatch.setattr(service, "_lock_novels", join_after_peek)
        task = asyncio.create_task(
            service.create_entity(
                EntityCreate(
                    novel_id=vol1_id,
                    name="Neu",
                    type="character",
                    relations=[
                        RelationLine(to_entity_id=UUID(str(canon["id"])), relation_type="kennt")
                    ],
                )
            )
        )
        try:
            assert await _backend_waits_on_writer(blocker_pid, task), (
                "the create never waited on the newly joined member"
            )
        finally:
            await blocker.rollback()
        entity = await task
        assert entity.novel_id == vol1_id
        assert recorded == sorted(recorded), "a novel was locked below one already held"
        assert joined_id in recorded


async def test_an_accept_restarts_when_a_member_joins_below_its_held_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1489, the accept door: a moved member restarts, never locks below."""
    async with _client() as client, Session() as writer, Session() as blocker:
        ids = await _series_with_volumes(client)
        series_id = UUID(ids["series_id"])
        vol1_id = UUID(ids["vol1_id"])
        members = sorted([vol1_id, UUID(ids["vol2_id"])])
        await _create_canon(client, ids["series_id"], "Mira")
        joined_id = UUID(int=members[0].int - 1)
        async with Session() as seeder:
            seeder.add(Novel(id=joined_id, user_id=LOCAL_USER_ID, title="Niedrig"))
            chapter = Chapter(user_id=LOCAL_USER_ID, novel_id=vol1_id, title="Ankunft", position=0)
            seeder.add(chapter)
            await seeder.flush()
            suggestion = EntitySuggestion(
                user_id=LOCAL_USER_ID,
                novel_id=vol1_id,
                chapter_id=chapter.id,
                name="Selma",
                type="character",
                description="Selma erscheint.",
                status="pending",
                relations=[{"target": "Mira", "type": "kennt"}],
            )
            seeder.add(suggestion)
            await seeder.commit()
            suggestion_id = suggestion.id
        service = KnowledgeService(writer, LOCAL_USER_ID, FakeEmbeddingProvider())
        original_lock = service._lock_novels  # pyright: ignore[reportPrivateUsage]
        original_rollback = writer.rollback
        blocker_pid = await blocker.scalar(text("SELECT pg_backend_pid()"))
        recorded: list[UUID] = []
        joined = False

        async def rollback_and_clear() -> None:
            recorded.clear()
            await original_rollback()

        async def join_after_peek(novel_ids: list[UUID]) -> dict[UUID, Novel | None]:
            nonlocal joined
            if not joined:
                joined = True
                response = await client.patch(
                    f"/api/writing/novels/{joined_id}",
                    json={"series_id": str(series_id), "series_volume": 9},
                )
                assert response.status_code == 200, response.text
                assert (
                    await EffectiveCanonRepository(blocker, LOCAL_USER_ID).locked_novel(joined_id)
                    is not None
                )
            recorded.extend(sorted(set(novel_ids)))
            return await original_lock(novel_ids)

        monkeypatch.setattr(writer, "rollback", rollback_and_clear)
        monkeypatch.setattr(service, "_lock_novels", join_after_peek)
        task = asyncio.create_task(service.accept_suggestion(suggestion_id))
        try:
            assert await _backend_waits_on_writer(blocker_pid, task), (
                "the accept never waited on the newly joined member"
            )
        finally:
            await blocker.rollback()
        entity, _skipped = await task
        assert entity.novel_id == vol1_id
        assert recorded == sorted(recorded), "a novel was locked below one already held"
        assert joined_id in recorded


async def test_touch_novel_never_waits_for_another_writers_lock() -> None:
    """#1489: the touch skips a novel another transaction holds.

    Waiting there could close a lock cycle with a concurrent canon move.
    The holder is already writing the row, so the bump is skipped instead
    of queued - and a free row is still bumped.
    """
    async with Session() as holder, Session() as toucher:
        novel = Novel(user_id=LOCAL_USER_ID, title="Der Kanon")
        holder.add(novel)
        await holder.commit()
        novel_id = novel.id
        before = await holder.scalar(select(Novel.updated_at).where(Novel.id == novel_id))
        assert (
            await EffectiveCanonRepository(holder, LOCAL_USER_ID).locked_novel(novel_id) is not None
        )
        await toucher.execute(text("SET LOCAL lock_timeout = '250ms'"))
        await touch_novel(toucher, LOCAL_USER_ID, novel_id)
        # A pending bump would be flushed as an UPDATE and wait here.
        await toucher.flush()
        await toucher.rollback()
        await holder.rollback()

        await toucher.execute(text("SET LOCAL lock_timeout = '250ms'"))
        await touch_novel(toucher, LOCAL_USER_ID, novel_id)
        await toucher.commit()

    async with Session() as reader:
        after = await reader.scalar(select(Novel.updated_at).where(Novel.id == novel_id))
    assert after is not None and before is not None and after > before


async def test_promote_restarts_instead_of_locking_a_moved_novel_below_held(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1489: a promote whose volume moved under the peek restarts.

    The late re-lock of the moved novel is an inversion when it sorts below
    the held members; the door rolls back and re-peeks instead.
    """
    async with _client() as client, Session() as writer:
        ids = await _series_with_volumes(client)
        members = sorted([UUID(ids["vol1_id"]), UUID(ids["vol2_id"])])
        entity = await _create_entity(client, ids["vol1_id"], "Mira")
        entity_id = UUID(str(entity["id"]))
        other = await client.post("/api/writing/series", json={"title": "Anders"})
        assert other.status_code == 201, other.text
        other_series_id = UUID(other.json()["id"])
        other_novel_id = UUID(int=members[0].int - 1)
        async with Session() as seeder:
            seeder.add(
                Novel(
                    id=other_novel_id,
                    user_id=LOCAL_USER_ID,
                    title="Anders Band",
                    series_id=other_series_id,
                    series_volume=1,
                )
            )
            await seeder.commit()
        service = KnowledgeService(writer, LOCAL_USER_ID, FakeEmbeddingProvider())
        original_lock = service._lock_novels  # pyright: ignore[reportPrivateUsage]
        original_rollback = writer.rollback
        recorded: list[UUID] = []
        moved = False

        async def rollback_and_clear() -> None:
            recorded.clear()
            await original_rollback()

        async def move_after_peek(novel_ids: list[UUID]) -> dict[UUID, Novel | None]:
            nonlocal moved
            if not moved:
                moved = True
                async with Session() as mover:
                    row = await mover.get(Entity, entity_id)
                    assert row is not None
                    row.novel_id = other_novel_id
                    await mover.commit()
            recorded.extend(sorted(set(novel_ids)))
            return await original_lock(novel_ids)

        monkeypatch.setattr(writer, "rollback", rollback_and_clear)
        monkeypatch.setattr(service, "_lock_novels", move_after_peek)
        promoted = await service.promote_entity(entity_id)
        assert promoted.series_id == other_series_id
        assert recorded == sorted(recorded), "a novel was locked below one already held"
