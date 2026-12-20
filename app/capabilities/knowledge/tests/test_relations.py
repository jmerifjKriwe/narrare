"""Relations: directed edges between an entity and the rest of the canon.

An edge is free-text typed (the vocabulary is a UI suggestion, not an API
constraint), unique per (owner, from, to, type), listed for both of its
ends, and patchable in type and note only — the ends are immutable, moving
an edge is delete plus create. Self-relations are allowed; flagging them
is the UI's business, not the API's. When an entity goes, its foreign keys
cascade: the delete contract takes the edges along. The scoping answer is
the product's one answer everywhere: another user's row is a 404,
indistinguishable from no row at all.
"""

import asyncio
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.api.main import app
from app.capabilities.knowledge.repository import EntityRepository, RelationRepository
from app.capabilities.knowledge.schemas import EntityCreate, RelationLine, RelationPatch
from app.capabilities.knowledge.service import (
    KnowledgeService,
    NotFoundError,
    RelationExistsError,
    RelationTargetInvalidError,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.canon import EffectiveCanonRepository
from app.kernel.contracts.models import Chapter, Entity, EntityRelation, EntitySuggestion, Novel
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import FakeEmbeddingProvider

if TYPE_CHECKING:
    from collections.abc import Awaitable, Sequence

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _seed(*names: str) -> tuple[Novel, list[Entity]]:
    """A novel with bare entities, seeded straight through the session.

    The relation contract is about rows that exist, not about how they
    were born — review's own tests pin the birth.
    """
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Die Verbindungen")
        session.add(novel)
        await session.flush()
        created = [
            Entity(user_id=LOCAL_USER_ID, novel_id=novel.id, name=name, type="character")
            for name in names
        ]
        session.add_all(created)
        await session.commit()
        return novel, created


async def _rollback_on_failure(session: AsyncSession, work: Awaitable[Any]) -> Any:
    """Run one competing service call and release its row locks on failure.

    An aborted transaction keeps its locks until ROLLBACK; a competing task
    that dies mid-race without one would leave the other transaction waiting
    forever. The re-raise keeps the task's own failure — the deadlock the
    test is looking for — as its answer.
    """
    try:
        return await work
    except BaseException:
        await session.rollback()
        raise


async def _backend_is_waiting_on_a_lock(pid: int, task: asyncio.Task[object] | None = None) -> bool:
    """Whether the competing session has reached a row-lock wait.

    The competing write runs in its own session; this reads its backend
    state, so the test observes the moment it holds every lock it could
    take and waits for one the other transaction holds — the state in which
    lock order alone decides whether the pair deadlocks. Polling a live
    backend is the deterministic seam: a fixed sleep would guess at the
    driver's scheduling. A task that finishes first ends the wait too: that
    is the unserialized path the test is there to catch.
    """
    async with Session() as probe:
        for _ in range(300):
            if task is not None and task.done():
                return False
            waiting = await probe.scalar(
                text("SELECT wait_event_type FROM pg_stat_activity WHERE pid = :pid"),
                {"pid": pid},
            )
            if waiting == "Lock":
                return True
            await asyncio.sleep(0.01)
    return False


async def _a_backend_waits_on_a_lock(task: asyncio.Task[object] | None = None) -> bool:
    """Whether any backend in the test cluster is waiting for a row lock.

    A session may check a connection out again after a commit, so a pid read
    earlier can name a different backend by the time the competing call
    starts; the test DB has one client, so "someone is waiting" is the
    signal. Each probe is its own short session: an open transaction's
    snapshot does not see the wait appear.
    """
    for _ in range(300):
        if task is not None and task.done():
            return False
        async with Session() as probe:
            waiting = await probe.scalar(
                text(
                    "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE wait_event_type = 'Lock')"
                )
            )
        if waiting:
            return True
        await asyncio.sleep(0.01)
    return False


async def test_a_relation_is_created_and_listed_for_both_ends() -> None:
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    async with _client() as client:
        created = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "lebt_in", "note": "Sommer 1893"},
        )
        assert created.status_code == 201
        edge = created.json()
        assert edge["from_entity_id"] == str(mira.id)
        assert edge["to_entity_id"] == str(haus.id)
        assert edge["relation_type"] == "lebt_in"
        assert edge["note"] == "Sommer 1893"

        from_mira = (await client.get(f"/api/knowledge/entities/{mira.id}/relations")).json()
        from_haus = (await client.get(f"/api/knowledge/entities/{haus.id}/relations")).json()
        # both directions: the target's list carries the same edge
        assert [row["id"] for row in from_mira] == [edge["id"]]
        assert [row["id"] for row in from_haus] == [edge["id"]]


async def test_the_list_is_created_at_order_with_both_directions() -> None:
    _novel, [mira, haus, see] = await _seed("Mira", "Haus", "See")
    async with _client() as client:
        outgoing = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(see.id), "relation_type": "lebt_am"},
        )
        incoming = await client.post(
            f"/api/knowledge/entities/{haus.id}/relations",
            json={"to_entity_id": str(mira.id), "relation_type": "erwähnt"},
        )
        assert outgoing.status_code == incoming.status_code == 201

        from_mira = (await client.get(f"/api/knowledge/entities/{mira.id}/relations")).json()
        assert [row["relation_type"] for row in from_mira] == ["lebt_am", "erwähnt"]
        from_see = (await client.get(f"/api/knowledge/entities/{see.id}/relations")).json()
        assert [row["relation_type"] for row in from_see] == ["lebt_am"]
        from_haus = (await client.get(f"/api/knowledge/entities/{haus.id}/relations")).json()
        assert [row["relation_type"] for row in from_haus] == ["erwähnt"]


async def test_a_self_relation_is_allowed() -> None:
    _novel, [mira] = await _seed("Mira")
    async with _client() as client:
        created = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(mira.id), "relation_type": "kennt_sich_selbst"},
        )
        assert created.status_code == 201
        edge = created.json()
        assert edge["from_entity_id"] == edge["to_entity_id"] == str(mira.id)


async def test_a_created_edge_stores_no_note_as_null() -> None:
    """The create path's no-note state is the NULL note: an absent field and
    an explicit ``null`` both answer ``note: null`` — the contract the add
    row's explicit no-note relies on, so an untouched note box never
    becomes an edit's spurious change."""
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    path = f"/api/knowledge/entities/{mira.id}/relations"
    async with _client() as client:
        absent = await client.post(
            path, json={"to_entity_id": str(haus.id), "relation_type": "lebt_in"}
        )
        assert absent.status_code == 201
        assert absent.json()["note"] is None

        explicit = await client.post(
            path,
            json={"to_entity_id": str(haus.id), "relation_type": "besucht", "note": None},
        )
        assert explicit.status_code == 201
        assert explicit.json()["note"] is None


async def test_a_duplicate_edge_conflicts_but_a_new_type_does_not() -> None:
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    path = f"/api/knowledge/entities/{mira.id}/relations"
    async with _client() as client:
        first = await client.post(
            path, json={"to_entity_id": str(haus.id), "relation_type": "lebt_in"}
        )
        assert first.status_code == 201

        same = await client.post(
            path, json={"to_entity_id": str(haus.id), "relation_type": "lebt_in"}
        )
        assert same.status_code == 409

        # the type is part of the identity: another type is another edge,
        # and the reverse direction is its own edge too
        other_type = await client.post(
            path, json={"to_entity_id": str(haus.id), "relation_type": "besucht"}
        )
        assert other_type.status_code == 201
        reverse = await client.post(
            f"/api/knowledge/entities/{haus.id}/relations",
            json={"to_entity_id": str(mira.id), "relation_type": "lebt_in"},
        )
        assert reverse.status_code == 201


async def test_a_relation_needs_both_ends_present_owned_and_local() -> None:
    _novel, [mira] = await _seed("Mira")
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign_novel = Novel(user_id=OTHER_USER, title="Fremder Roman")
        session.add(foreign_novel)
        await session.flush()
        foreign = Entity(
            user_id=OTHER_USER, novel_id=foreign_novel.id, name="Fremde Mira", type="character"
        )
        session.add(foreign)
        # my own second novel: owned, but another story — an edge joins one story
        second_novel = Novel(user_id=LOCAL_USER_ID, title="Zweiter Roman")
        session.add(second_novel)
        await session.flush()
        elsewhere = Entity(
            user_id=LOCAL_USER_ID, novel_id=second_novel.id, name="Andere Mira", type="character"
        )
        session.add(elsewhere)
        await session.commit()

    async with _client() as client:
        unknown_target = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={
                "to_entity_id": "00000000-0000-0000-0000-0000000000ff",
                "relation_type": "kennt",
            },
        )
        assert unknown_target.status_code == 404

        # another user's entity is the same absence
        theirs = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(foreign.id), "relation_type": "kennt"},
        )
        assert theirs.status_code == 404

        # an entity from another novel of mine exists but shares no story
        # world: the scope invariant refuses it by name (422, spec 7.3) -
        # only a missing or foreign row answers the absence's 404
        other_story = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(elsewhere.id), "relation_type": "kennt"},
        )
        assert other_story.status_code == 422

        unknown_source = await client.post(
            f"/api/knowledge/entities/{uuid4()}/relations",
            json={"to_entity_id": str(mira.id), "relation_type": "kennt"},
        )
        assert unknown_source.status_code == 404


async def test_a_patch_changes_only_the_fields_the_body_carries() -> None:
    _novel, [mira, haus, see] = await _seed("Mira", "Haus", "See")
    async with _client() as client:
        created = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "lebt_in", "note": "Sommer 1893"},
        )
        edge_id = created.json()["id"]
        path = f"/api/knowledge/relations/{edge_id}"

        noted = await client.patch(path, json={"note": "Winter 1893"})
        assert noted.status_code == 200
        assert noted.json()["note"] == "Winter 1893"
        assert noted.json()["relation_type"] == "lebt_in"
        assert noted.json()["to_entity_id"] == str(haus.id)

        retyped = await client.patch(path, json={"relation_type": "besucht"})
        assert retyped.status_code == 200
        assert retyped.json()["relation_type"] == "besucht"
        assert retyped.json()["note"] == "Winter 1893"

        # null is a value, not an absence: the note clears
        cleared = await client.patch(path, json={"note": None})
        assert cleared.status_code == 200
        assert cleared.json()["note"] is None

        # the ends are immutable: the body cannot move the edge
        unmoved = await client.patch(path, json={"to_entity_id": str(see.id)})
        assert unmoved.status_code == 200
        assert unmoved.json()["from_entity_id"] == str(mira.id)
        assert unmoved.json()["to_entity_id"] == str(haus.id)


async def test_a_blank_or_over_long_type_is_the_coded_422_on_both_routes() -> None:
    """The sibling relation routes speak the create endpoint's coded shape:
    the schema carries the type without bounds, the service's own check
    raises, and both routes answer ``entity-invalid`` naming the field —
    never FastAPI's framework field list."""
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    async with _client() as client:
        created = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "lebt_in"},
        )
        assert created.status_code == 201
        add_path = f"/api/knowledge/entities/{mira.id}/relations"
        patch_path = f"/api/knowledge/relations/{created.json()['id']}"
        for relation_type in ("   ", "x" * 81):
            added = await client.post(
                add_path, json={"to_entity_id": str(haus.id), "relation_type": relation_type}
            )
            assert added.status_code == 422, relation_type
            added_detail = cast("dict[str, object]", added.json()["detail"])
            assert added_detail["code"] == "entity-invalid"
            assert added_detail["field"] == "relation type"
            assert "relation type" in str(added_detail["detail"])

            patched = await client.patch(patch_path, json={"relation_type": relation_type})
            assert patched.status_code == 422, relation_type
            patched_detail = cast("dict[str, object]", patched.json()["detail"])
            assert patched_detail["code"] == "entity-invalid"
            assert patched_detail["field"] == "relation type"
            assert "relation type" in str(patched_detail["detail"])


async def test_a_patched_type_cannot_collide_with_a_sibling_edge() -> None:
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    async with _client() as client:
        path = f"/api/knowledge/entities/{mira.id}/relations"
        first = await client.post(
            path, json={"to_entity_id": str(haus.id), "relation_type": "lebt_in"}
        )
        second = await client.post(
            path, json={"to_entity_id": str(haus.id), "relation_type": "besucht"}
        )
        assert first.status_code == second.status_code == 201

        collided = await client.patch(
            f"/api/knowledge/relations/{second.json()['id']}",
            json={"relation_type": "lebt_in"},
        )
        assert collided.status_code == 409

        # a free type still goes through, and stays its own edge
        free = await client.patch(
            f"/api/knowledge/relations/{second.json()['id']}",
            json={"relation_type": "kennt"},
        )
        assert free.status_code == 200
        assert free.json()["relation_type"] == "kennt"


async def test_a_retype_colliding_with_a_concurrent_sibling_answers_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The race backstop: a sibling created between this request's duplicate
    look and its commit falls to the unique constraint, and the answer is the
    duplicate's 409 — a concurrent PATCH is a conflict, never a 500.
    """
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    async with _client() as client:
        second = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "besucht"},
        )
        assert second.status_code == 201

        original_edge = RelationRepository.edge

        async def racing_edge(
            self: RelationRepository, from_id: UUID, to_id: UUID, relation_type: str
        ) -> EntityRelation | None:
            found = await original_edge(self, from_id, to_id, relation_type)
            if found is None:
                # The concurrent writer's insert lands in the window between
                # this request's look and its commit. The row enters the
                # session unflushed, so the constraint's verdict falls on the
                # commit — exactly where a committed concurrent insert puts it.
                self.session.add(
                    EntityRelation(
                        user_id=self.user_id,
                        from_entity_id=from_id,
                        to_entity_id=to_id,
                        relation_type=relation_type,
                    )
                )
            return found

        monkeypatch.setattr(RelationRepository, "edge", racing_edge)
        collided = await client.patch(
            f"/api/knowledge/relations/{second.json()['id']}",
            json={"relation_type": "kennt"},
        )
        assert collided.status_code == 409


async def test_a_duplicate_created_in_a_race_answers_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The unique-violation branch of the create backstop: a concurrent create
    of the same edge is the duplicate's 409 — the branch the FK race must not
    take (its own test pins the 404)."""
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    original_edge = RelationRepository.edge

    async def racing_edge(
        self: RelationRepository, from_id: UUID, to_id: UUID, relation_type: str
    ) -> EntityRelation | None:
        found = await original_edge(self, from_id, to_id, relation_type)
        if found is None:
            self.session.add(
                EntityRelation(
                    user_id=self.user_id,
                    from_entity_id=from_id,
                    to_entity_id=to_id,
                    relation_type=relation_type,
                )
            )
        return found

    monkeypatch.setattr(RelationRepository, "edge", racing_edge)
    async with _client() as client:
        created = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "kennt"},
        )
        assert created.status_code == 409


async def test_a_target_deleted_in_a_race_is_an_absence_not_a_duplicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A target deleted between this request's reads and its end lock is the
    scoped absence's 404, not the duplicate's 409.

    The end lock is the existence check the earlier plain read cannot be:
    the delete either commits before the lock — the row is gone, the request
    refuses — or it waits for this transaction and cascades the edge after
    the commit. The insert's foreign-key refusal stays the backstop beneath
    both, but no committed delete can reach it now.
    """
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    original_lock_end = EntityRepository.lock_end

    async def racing_lock_end(self: EntityRepository, entity_id: UUID) -> Entity | None:
        if entity_id == haus.id:
            async with Session() as other:
                target = await other.get(Entity, entity_id)
                if target is not None:
                    await other.delete(target)
                    await other.commit()
        return await original_lock_end(self, entity_id)

    monkeypatch.setattr(EntityRepository, "lock_end", racing_lock_end)
    async with _client() as client:
        created = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "kennt"},
        )
        assert created.status_code == 404


async def test_a_relation_type_is_stripped_before_the_duplicate_check() -> None:
    """A padded type is stored trimmed: the stored form is the edge's identity,
    so its trimmed twin is the duplicate the constraint would catch — not a
    second edge that dodges the check by its whitespace."""
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    path = f"/api/knowledge/entities/{mira.id}/relations"
    async with _client() as client:
        padded = await client.post(
            path, json={"to_entity_id": str(haus.id), "relation_type": "lebt_in "}
        )
        assert padded.status_code == 201
        assert padded.json()["relation_type"] == "lebt_in"

        again = await client.post(
            path, json={"to_entity_id": str(haus.id), "relation_type": "lebt_in"}
        )
        assert again.status_code == 409


async def test_a_delete_removes_exactly_the_edge() -> None:
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    async with _client() as client:
        created = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "lebt_in"},
        )
        edge_id = created.json()["id"]

        gone = await client.delete(f"/api/knowledge/relations/{edge_id}")
        assert gone.status_code == 204

        from_mira = (await client.get(f"/api/knowledge/entities/{mira.id}/relations")).json()
        assert from_mira == []

        again = await client.delete(f"/api/knowledge/relations/{edge_id}")
        assert again.status_code == 404


async def test_an_entity_delete_takes_its_edges_along() -> None:
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    async with _client() as client:
        created = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "lebt_in"},
        )
        assert created.status_code == 201

        deleted = await client.delete(f"/api/knowledge/entities/{mira.id}")
        assert deleted.status_code == 204

        # the foreign keys cascade: no edge outlives its end
        from_haus = (await client.get(f"/api/knowledge/entities/{haus.id}/relations")).json()
        assert from_haus == []
        async with Session() as session:
            edges = (await session.scalars(select(EntityRelation))).all()
        assert edges == []


async def test_another_users_relation_is_absent() -> None:
    _novel, _mira = await _seed("Mira")
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign_novel = Novel(user_id=OTHER_USER, title="Fremder Roman")
        session.add(foreign_novel)
        await session.flush()
        theirs = Entity(
            user_id=OTHER_USER, novel_id=foreign_novel.id, name="Fremde Mira", type="character"
        )
        session.add(theirs)
        await session.flush()
        edge = EntityRelation(
            user_id=OTHER_USER,
            from_entity_id=theirs.id,
            to_entity_id=theirs.id,
            relation_type="kennt",
        )
        session.add(edge)
        await session.commit()

    async with _client() as client:
        patched = await client.patch(
            f"/api/knowledge/relations/{edge.id}", json={"note": "Übernommen"}
        )
        assert patched.status_code == 404
        deleted = await client.delete(f"/api/knowledge/relations/{edge.id}")
        assert deleted.status_code == 404
        listed = await client.get(f"/api/knowledge/entities/{theirs.id}/relations")
        assert listed.status_code == 404

    async with Session() as session:
        row = await session.get(EntityRelation, edge.id)
    assert row is not None
    assert row.note is None  # the refusals wrote nothing


async def test_a_novel_lists_its_whole_relation_set() -> None:
    """The graph canvas's read path: one call for the novel's whole edge set.

    Two entities and one edge in this novel, plus another novel's own
    entities and edge as noise — the answer is exactly this novel's edge.
    An unknown novel is the scoped absence's 404, like every novel list.
    """
    novel, [mira, haus] = await _seed("Mira", "Haus")
    async with Session() as session:
        other_novel = Novel(user_id=LOCAL_USER_ID, title="Anderer Roman")
        session.add(other_novel)
        await session.flush()
        others = [
            Entity(user_id=LOCAL_USER_ID, novel_id=other_novel.id, name=name, type="character")
            for name in ("Fremde Mira", "Fremdes Haus")
        ]
        session.add_all(others)
        await session.flush()
        noise = EntityRelation(
            user_id=LOCAL_USER_ID,
            from_entity_id=others[0].id,
            to_entity_id=others[1].id,
            relation_type="kennt",
        )
        session.add(noise)
        await session.commit()
    async with _client() as client:
        created = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "lebt_in"},
        )
        assert created.status_code == 201
        edge = created.json()

        listed = await client.get(f"/api/knowledge/novels/{novel.id}/relations")
        assert listed.status_code == 200
        assert [row["id"] for row in listed.json()] == [edge["id"]]

        # the other novel's edge is not in this novel's answer, nor vice versa
        other_listed = await client.get(f"/api/knowledge/novels/{other_novel.id}/relations")
        assert other_listed.status_code == 200
        assert [row["id"] for row in other_listed.json()] == [str(noise.id)]

        unknown = await client.get(f"/api/knowledge/novels/{uuid4()}/relations")
        assert unknown.status_code == 404


async def test_a_merge_blocks_a_concurrent_edge_write_and_refuses_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A concurrent edge write naming the merged-away source waits for
    the merge, then answers the scoped absence.

    The add takes ``FOR KEY SHARE`` on both entity ends, ascending, before
    its insert; the merge holds ``FOR UPDATE`` on the same pair and the
    two modes conflict — so no edge write can pass the merge's locks.
    Naming only the survivor, an add lands after the commit and stands
    (serialized, not cascaded); naming the merged-away source, it waits
    here and is refused as the scoped absence once the source row is gone:
    a concurrent add is never an edge the merge cascades away unnoticed.
    One that lands before the merge's ``FOR UPDATE`` never waits at all:
    the fold re-points it with the source's edges, and it surfaces as a
    survivor edge, not a refusal. The race is driven at the service seam,
    like the merge race tests: the merge's second row lock is the window,
    and the add (a fresh session, a second service) runs inside it.
    """
    _novel, [see, haus, x] = await _seed("See", "Haus", "X")
    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[EntityRelation] | None = None
        original_locked = EntityRepository.locked
        locks = [0]

        async def racing_locked(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_locked(self, entity_id)
            if self.session is not session_a:
                return row
            locks[0] += 1
            if locks[0] != 2:
                return row
            # The merge holds both row locks: the add reaches its end lock
            # and must still be waiting there — not finished. The refusal
            # after the merge is the causal proof: this observes the window.
            task = asyncio.create_task(service_b.add_relation(see.id, x.id, "kennt", None))
            assert await _backend_is_waiting_on_a_lock(pid, task), (
                "the add never waited on the merge's end lock"
            )
            assert not task.done(), "the add completed inside the merge's locks"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.merge_entities(see.id, haus.id)
        assert task is not None, "the merge never took the second lock"
        with pytest.raises(NotFoundError):
            await task

    async with Session() as session:
        survivor = await session.get(Entity, haus.id)
        assert survivor is not None
        # the fold's own outcome: the source's name rides as the
        # survivor's alias
        assert survivor.aliases == ["See"]
        assert await session.get(Entity, see.id) is None
        # no edge survived the refusal — in particular none of the
        # concurrent add's
        assert (await session.scalars(select(EntityRelation))).all() == []


async def test_a_retype_in_the_fold_window_waits_and_answers_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A retype that arrives while the merge holds both ends waits for the
    fold, then answers the duplicate's named refusal.

    The retype targets the survivor's own edge and gives it the type of a
    source edge the merge is about to re-point onto the same pair: if the
    retype is not serialized, it commits inside the merge's window, the
    merge's duplicate snapshot is stale, and its re-point meets the unique
    constraint — an unhandled 500 on the merge's commit path. With the ends
    locked key-share ascending before the edge row, the retype waits, the
    fold lands, and the retype's look finds the folded edge and refuses it
    as the duplicate's 409.
    """
    _novel, [source, target, third] = await _seed("Quelle", "Ziel", "Drittes")
    async with Session() as session:
        moved = EntityRelation(
            user_id=LOCAL_USER_ID,
            from_entity_id=source.id,
            to_entity_id=third.id,
            relation_type="kennt",
        )
        sibling = EntityRelation(
            user_id=LOCAL_USER_ID,
            from_entity_id=target.id,
            to_entity_id=third.id,
            relation_type="mag",
        )
        session.add_all([moved, sibling])
        await session.commit()
    sibling_id = sibling.id

    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[EntityRelation] | None = None
        original_edges = RelationRepository.list_for_entity
        serialized = [False]

        async def racing_edges(
            self: RelationRepository, entity_id: UUID
        ) -> Sequence[EntityRelation]:
            nonlocal task
            rows = await original_edges(self, entity_id)
            if self.session is not session_a or entity_id != target.id or task is not None:
                return rows
            # The merge has its duplicate snapshot: the retype is sent now
            # and must wait for the merge's own ends, not commit inside the
            # fold's window with the snapshot left stale.
            task = asyncio.create_task(
                service_b.update_relation(sibling_id, RelationPatch(relation_type="kennt"))
            )
            serialized[0] = await _backend_is_waiting_on_a_lock(pid, task)
            return rows

        monkeypatch.setattr(RelationRepository, "list_for_entity", racing_edges)
        await service_a.merge_entities(source.id, target.id)
        assert task is not None, "the merge never read the target's edges"
        assert serialized[0], "the retype completed inside the merge's locks"
        with pytest.raises(RelationExistsError):
            await task

    async with Session() as session:
        assert await session.get(Entity, source.id) is None
        edges = (await session.scalars(select(EntityRelation))).all()
        # the fold re-pointed the source edge; the refused retype left the
        # survivor's own edge as it was — one edge per type, no duplicate
        folded = sorted(
            (edge.from_entity_id, edge.to_entity_id, edge.relation_type) for edge in edges
        )
        assert folded == [
            (target.id, third.id, "kennt"),
            (target.id, third.id, "mag"),
        ]


async def test_an_edge_insert_between_a_merges_ends_waits_in_id_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An insert naming the higher-id end as its ``from`` waits for the
    merge instead of deadlocking with it, then answers the scoped absence.

    The insert's foreign-key check takes key-share locks on both ends in
    column order; naming the higher id as ``from`` puts that order opposite
    the merge's lower-id-first ``FOR UPDATE``. Left implicit, the two wait
    on each other and PostgreSQL aborts one — neither path maps that. The
    add takes both key-share locks itself, ascending, before the insert:
    the merge's own order, so one waits for the other and the merged-away
    end is the scoped absence's 404, never a deadlock's 500.
    """
    _novel, [a, b] = await _seed("Quelle", "Ziel")
    low, high = sorted((a, b), key=lambda entity: entity.id)

    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[EntityRelation] | None = None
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
            # The merge holds the lower end; the insert names the higher end
            # as its from and the lower as its to, reaches its lock wait,
            # and the merge then takes the second end.
            task = asyncio.create_task(service_b.add_relation(high.id, low.id, "kennt", None))
            assert await _backend_is_waiting_on_a_lock(pid, task), (
                "the add never waited on the merge's end lock"
            )
            assert not task.done(), "the add completed inside the merge's locks"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.merge_entities(low.id, high.id)
        assert task is not None, "the merge never took its first lock"
        with pytest.raises(NotFoundError):
            await task

    async with Session() as session:
        assert await session.get(Entity, low.id) is None
        assert (await session.scalars(select(EntityRelation))).all() == []


async def _seed_merge_pair() -> tuple[Novel, Entity, Entity]:
    """One novel with two entities, returned lower id first.

    The merge walks the pair lower id first; the tests below use that order
    to put a competing writer's payload opposite it.
    """
    novel, [one, two] = await _seed("Quelle", "Ziel")
    low, high = sorted((one, two), key=lambda entity: entity.id)
    return novel, low, high


async def test_a_multi_edge_create_locks_its_whole_end_set_before_writing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A create whose relation lines name two ends in payload order locks
    the whole set ascending once, so a merge is never caught holding one end.

    Per pair, the ascending rule is not enough: lines [->high, ->low] lock
    {new, high} and then {new, low}, while a merge of low into high holds
    low and then wants high — the create holds high and waits for low, the
    merge holds low and waits for high, and the pair deadlocks. Locking
    {new, low, high} ascending before the first line makes the create meet
    the merge on low first and never hold high; the fold lands, and the line
    naming the folded-away end is the invalid target's refusal.
    """
    novel, low, high = await _seed_merge_pair()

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
            # The merge holds the lower end. The create names the higher end
            # first in its payload, the lower end second.
            task = asyncio.create_task(
                _rollback_on_failure(
                    session_b,
                    service_b.create_entity(
                        EntityCreate(
                            novel_id=novel.id,
                            name="Neue",
                            type="character",
                            relations=[
                                RelationLine(to_entity_id=high.id, relation_type="kennt"),
                                RelationLine(to_entity_id=low.id, relation_type="kennt"),
                            ],
                        )
                    ),
                )
            )
            assert await _backend_is_waiting_on_a_lock(pid, task), (
                "the create never waited on the merge's end lock"
            )
            assert not task.done(), "the create completed inside the merge's locks"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.merge_entities(low.id, high.id)
        assert task is not None, "the merge never took its first lock"
        with pytest.raises(RelationTargetInvalidError) as refused:
            await task
        assert refused.value.index == 1


async def test_a_multi_target_accept_locks_its_whole_end_set_before_placing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An accept whose proposals name two ends locks the whole set ascending
    once, so a merge cannot deadlock with it across two proposals.

    The proposals resolve before anything is locked; then {new, low, high}
    is locked in one ascending walk and the edges are placed. Per proposal
    the order was {new, high} then {new, low}, the merge's opposite, and the
    same deadlock as the multi-edge create. After the fold the proposal that
    named the merged-away end skips like any target the novel cannot resolve.
    Round 3: planning now precedes the insert (M1), so proposals
    resolve against the pre-fold names exactly as round 1 — the
    merged-away proposal skips at its end lock, while the accept
    still waits out the merge at the novel lock and locks the whole
    end set once, ascending, before placing.
    """
    novel, low, high = await _seed_merge_pair()
    async with Session() as session:
        chapter = Chapter(user_id=LOCAL_USER_ID, novel_id=novel.id, title="Ankunft", position=0)
        session.add(chapter)
        await session.flush()
        suggestion = EntitySuggestion(
            user_id=LOCAL_USER_ID,
            novel_id=novel.id,
            chapter_id=chapter.id,
            name="Neue",
            type="character",
            description="Sie erscheint.",
            relations=[
                {"target": high.name, "type": "kennt"},
                {"target": low.name, "type": "kennt"},
            ],
            status="pending",
        )
        session.add(suggestion)
        await session.commit()
    suggestion_id = suggestion.id
    low_name = low.name

    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[tuple[Entity, list[object]]] | None = None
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
            # The merge holds the lower end; the proposals name the higher
            # end first, the lower end second.
            task = asyncio.create_task(
                _rollback_on_failure(session_b, service_b.accept_suggestion(suggestion_id))
            )
            assert await _backend_is_waiting_on_a_lock(pid, task), (
                "the accept never waited on the merge's locks"
            )
            assert not task.done(), "the accept completed inside the merge's locks"
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.merge_entities(low.id, high.id)
        assert task is not None, "the merge never took its first lock"
        entity, skipped = await task
        assert [item.target_name for item in skipped] == [low_name]
        placed = (await session_b.scalars(select(EntityRelation))).all()
        assert [(edge.from_entity_id, edge.to_entity_id) for edge in placed] == [
            (entity.id, high.id)
        ]


async def test_a_retype_of_an_edge_the_fold_dropped_is_an_absence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A retype that waits for the fold and finds its edge dropped as a
    duplicate answers the scoped absence, not a stale rewrite of a dead row."""
    novel, low, high = await _seed_merge_pair()

    async with Session() as session:
        third = Entity(user_id=LOCAL_USER_ID, novel_id=novel.id, name="Drittes", type="character")
        session.add(third)
        await session.flush()
        moved = EntityRelation(
            user_id=LOCAL_USER_ID,
            from_entity_id=low.id,
            to_entity_id=third.id,
            relation_type="kennt",
        )
        session.add(moved)
        session.add(
            EntityRelation(
                user_id=LOCAL_USER_ID,
                from_entity_id=high.id,
                to_entity_id=third.id,
                relation_type="kennt",
            )
        )
        await session.commit()
    moved_id = moved.id

    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[EntityRelation] | None = None
        original_locked = EntityRepository.locked
        locks = [0]

        async def racing_locked(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_locked(self, entity_id)
            if self.session is not session_a:
                return row
            locks[0] += 1
            if locks[0] != 2:
                return row
            task = asyncio.create_task(
                service_b.update_relation(moved_id, RelationPatch(relation_type="mag"))
            )
            assert await _backend_is_waiting_on_a_lock(pid, task), (
                "the retype never waited on the merge's end lock"
            )
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.merge_entities(low.id, high.id)
        assert task is not None, "the merge never took the second lock"
        with pytest.raises(NotFoundError):
            await task


async def test_a_delete_of_an_edge_the_fold_dropped_is_an_absence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A delete that waits for the fold and finds its edge dropped as a
    duplicate answers the scoped absence instead of deleting a dead row."""
    novel, low, high = await _seed_merge_pair()

    async with Session() as session:
        third = Entity(user_id=LOCAL_USER_ID, novel_id=novel.id, name="Drittes", type="character")
        session.add(third)
        await session.flush()
        moved = EntityRelation(
            user_id=LOCAL_USER_ID,
            from_entity_id=low.id,
            to_entity_id=third.id,
            relation_type="kennt",
        )
        session.add(moved)
        session.add(
            EntityRelation(
                user_id=LOCAL_USER_ID,
                from_entity_id=high.id,
                to_entity_id=third.id,
                relation_type="kennt",
            )
        )
        await session.commit()
    moved_id = moved.id

    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[None] | None = None
        original_locked = EntityRepository.locked
        locks = [0]

        async def racing_locked(self: EntityRepository, entity_id: UUID) -> Entity | None:
            nonlocal task
            row = await original_locked(self, entity_id)
            if self.session is not session_a:
                return row
            locks[0] += 1
            if locks[0] != 2:
                return row
            task = asyncio.create_task(service_b.delete_relation(moved_id))
            assert await _backend_is_waiting_on_a_lock(pid, task), (
                "the delete never waited on the merge's end lock"
            )
            return row

        monkeypatch.setattr(EntityRepository, "locked", racing_locked)
        await service_a.merge_entities(low.id, high.id)
        assert task is not None, "the merge never took the second lock"
        with pytest.raises(NotFoundError):
            await task


async def test_an_end_lock_is_key_share_not_a_key_update(monkeypatch: pytest.MonkeyPatch) -> None:
    """The relation write's end lock is ``FOR KEY SHARE``, the compatible mode.

    SQLAlchemy emits ``FOR NO KEY UPDATE`` for ``key_share=True`` alone and
    only ``FOR KEY SHARE`` when ``read=True`` rides along. The documented
    contract is that two edge writes sharing an end run together, so the
    weaker mode is the one that must reach the database.
    """
    _novel, [mira, haus] = await _seed("Mira", "Haus")
    statements: list[str] = []
    async with Session() as session:
        engine = session.get_bind()

        def on_before_cursor_execute(
            conn: object,
            cursor: object,
            statement: str,
            parameters: object,
            context: object,
            executemany: bool,
        ) -> None:
            if "FROM entities" in statement:
                statements.append(statement)

        event.listen(engine, "before_cursor_execute", on_before_cursor_execute)
        try:
            service = KnowledgeService(session, LOCAL_USER_ID, FakeEmbeddingProvider())
            await service.add_relation(mira.id, haus.id, "kennt", None)
        finally:
            event.remove(engine, "before_cursor_execute", on_before_cursor_execute)

    locking = [statement for statement in statements if " FOR " in statement]
    assert any("FOR KEY SHARE" in statement for statement in locking)
    assert not any("FOR NO KEY UPDATE" in statement for statement in locking)


async def test_list_for_both_ends_binds_the_set_as_bounded_array_parameters() -> None:
    """HeyDeer H4: list_for_both_ends binds the id set as one array per
    end (ANY), never one parameter per id twice over. The set here is
    67 ids — small as data, large enough that the old double IN list
    would already show 135 parameters; the captured statement must
    carry a bounded count (user scope plus the two arrays) while the
    both-ends semantics and the empty-set shortcut stay identical."""
    _novel, [anna, bert, clara] = await _seed("Anna", "Bert", "Clara")
    async with Session() as session:
        session.add_all(
            [
                EntityRelation(
                    user_id=LOCAL_USER_ID,
                    from_entity_id=anna.id,
                    to_entity_id=bert.id,
                    relation_type="kennt",
                ),
                EntityRelation(
                    user_id=LOCAL_USER_ID,
                    from_entity_id=anna.id,
                    to_entity_id=clara.id,
                    relation_type="kennt",
                ),
                EntityRelation(
                    user_id=LOCAL_USER_ID,
                    from_entity_id=clara.id,
                    to_entity_id=bert.id,
                    relation_type="kennt",
                ),
            ]
        )
        await session.commit()

    async with Session() as session:
        engine = session.get_bind()
        captured: list[tuple[str, object]] = []

        def record(
            conn: object,
            cursor: object,
            statement: str,
            parameters: object,
            context: object,
            executemany: bool,
        ) -> None:
            if "FROM entity_relations" in statement:
                captured.append((statement, parameters))

        event.listen(engine, "before_cursor_execute", record)
        try:
            repo = RelationRepository(session, LOCAL_USER_ID)
            both = await repo.list_for_both_ends(
                [anna.id, bert.id, clara.id, *[uuid4() for _ in range(64)]]
            )
            only_pair = await repo.list_for_both_ends([anna.id, bert.id])
            empty = await repo.list_for_both_ends([])
        finally:
            event.remove(engine, "before_cursor_execute", record)

    assert {(row.from_entity_id, row.to_entity_id) for row in both} == {
        (anna.id, bert.id),
        (anna.id, clara.id),
        (clara.id, bert.id),
    }
    assert [(row.from_entity_id, row.to_entity_id) for row in only_pair] == [(anna.id, bert.id)]
    assert empty == []
    assert len(captured) == 2
    for statement, parameters in captured:
        assert "ANY" in statement
        # User scope + one array per end, whatever the set size. An IN
        # list would bind one parameter per id per end instead.
        assert len(parameters) <= 3  # type: ignore[arg-type]


async def test_two_concurrent_creates_in_one_novel_both_succeed_serially(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round 3 M1/#1463 pin: two creates in one novel serialize on the
    novel lock taken BEFORE either insert. The second create waits on
    FOR UPDATE (never holding KEY SHARE from its insert's FK check),
    lands after the first commits, and both rows stand — where the
    insert-first order deadlocked both upgrading (40P01 abort)."""
    novel, _targets = await _seed("Station", "Chen")
    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        pid = await session_b.scalar(text("SELECT pg_backend_pid()"))
        task: asyncio.Task[Entity] | None = None
        triggered = [False]
        original_locked_novel = EffectiveCanonRepository.locked_novel

        async def racing_locked_novel(
            self: EffectiveCanonRepository, novel_id: UUID
        ) -> Novel | None:
            nonlocal task
            row = await original_locked_novel(self, novel_id)
            if self.session is not session_a or triggered[0]:
                return row
            triggered[0] = True
            task = asyncio.create_task(
                service_b.create_entity(
                    EntityCreate(novel_id=novel.id, name="Zweite", type="character", content="")
                )
            )
            assert await _backend_is_waiting_on_a_lock(pid, task), (
                "the second create never waited on the first create's novel lock"
            )
            assert not task.done(), "the second create completed inside the first create's lock"
            return row

        monkeypatch.setattr(EffectiveCanonRepository, "locked_novel", racing_locked_novel)
        first = await service_a.create_entity(
            EntityCreate(novel_id=novel.id, name="Erste", type="character", content="")
        )
        assert task is not None, "the first create never took the novel lock"
        second = await task
        assert first.id != second.id

    async with Session() as session:
        names = (
            await session.scalars(select(Entity.name).where(Entity.novel_id == novel.id))
        ).all()
        assert {"Erste", "Zweite"} <= set(names)


async def test_batch_create_locks_its_novel_once_for_all_relation_lines() -> None:
    """Round 3 L1 pin: a batch create with relation lines issues one
    novel-lock statement for the whole create — the pre-locked map is
    threaded through every line, so locking costs O(novels), not
    O(lines x series), while still holding write locks."""
    novel, [station, chen] = await _seed("Station", "Chen")
    async with Session() as session:
        engine = session.get_bind()
        statements: list[str] = []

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
            service = KnowledgeService(session, LOCAL_USER_ID, FakeEmbeddingProvider())
            created = await service.create_entity(
                EntityCreate(
                    novel_id=novel.id,
                    name="Feld",
                    type="location",
                    content="",
                    relations=[
                        RelationLine(to_entity_id=station.id, relation_type="liegt_in"),
                        RelationLine(to_entity_id=chen.id, relation_type="kennt"),
                    ],
                )
            )
        finally:
            event.remove(engine, "before_cursor_execute", record)

    novel_locks = [
        s for s in statements if "FROM novels" in s and "FOR UPDATE" in s and "SKIP LOCKED" not in s
    ]
    assert len(novel_locks) == 1
    touches = [s for s in statements if "FROM novels" in s and "FOR UPDATE SKIP LOCKED" in s]
    assert len(touches) == 1, "the touch stays one statement per create, and never waits"
    async with Session() as session:
        edges = (
            await session.scalars(
                select(EntityRelation).where(EntityRelation.from_entity_id == created.id)
            )
        ).all()
        assert {(e.to_entity_id, e.relation_type) for e in edges} == {
            (station.id, "liegt_in"),
            (chen.id, "kennt"),
        }


async def test_a_retype_restarts_when_a_merge_moves_the_edge_before_its_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A retype whose ends moved under its plain read walks the current ends.

    The edge starts as A→C; a merge of A into B commits between the retype's
    read and its lock walk, so the pair it locks is stale. Without the
    restart a second merge (B into D) reads the retype's old type, waits only
    for the edge row, and re-points it onto an existing D→C edge of the new
    type — an unhandled unique violation at the merge's flush. The restart
    drops the stale pair through a savepoint, locks the current ends, and the
    second merge then reads the retyped row and deletes the duplicate.
    """
    novel, [a, b] = await _seed("A", "B")
    async with Session() as session:
        third = Entity(user_id=LOCAL_USER_ID, novel_id=novel.id, name="C", type="character")
        fourth = Entity(user_id=LOCAL_USER_ID, novel_id=novel.id, name="D", type="character")
        session.add_all([third, fourth])
        await session.flush()
        moved = EntityRelation(
            user_id=LOCAL_USER_ID,
            from_entity_id=a.id,
            to_entity_id=third.id,
            relation_type="x",
        )
        session.add(moved)
        session.add(
            EntityRelation(
                user_id=LOCAL_USER_ID,
                from_entity_id=fourth.id,
                to_entity_id=third.id,
                relation_type="y",
            )
        )
        await session.commit()
    moved_id = moved.id
    third_id, fourth_id = third.id, fourth.id

    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        second_merge: asyncio.Task[Entity] | None = None
        original_get = RelationRepository.get
        original_edge = RelationRepository.edge
        moved_merge_done = [False]

        async def racing_get(self: RelationRepository, relation_id: UUID) -> EntityRelation | None:
            # The retype's plain read (round 2: the moved merge can no
            # longer commit inside the lock walk — novels lock before
            # ends — so it commits right after the read, leaving the
            # A→C read stale before any lock is taken).
            found = await original_get(self, relation_id)
            if self.session is session_b and not moved_merge_done[0]:
                moved_merge_done[0] = True
                await service_a.merge_entities(a.id, b.id)
            return found

        async def racing_edge(
            self: RelationRepository, from_id: UUID, to_id: UUID, relation_type: str
        ) -> EntityRelation | None:
            nonlocal second_merge
            found = await original_edge(self, from_id, to_id, relation_type)
            if (
                self.session is session_b
                and second_merge is None
                and relation_type == "y"
                and from_id == b.id
                and to_id == third_id
            ):
                # The retype holds its edge (and, after the restart, its
                # current end): merge B into D now and let it reach its wait.
                second_merge = asyncio.create_task(
                    _rollback_on_failure(session_a, service_a.merge_entities(b.id, fourth_id))
                )
                assert await _a_backend_waits_on_a_lock(second_merge), (
                    "the second merge never waited on the edge row"
                )
            return found

        monkeypatch.setattr(RelationRepository, "get", racing_get)
        monkeypatch.setattr(RelationRepository, "edge", racing_edge)
        retyped = await service_b.update_relation(moved_id, RelationPatch(relation_type="y"))
        assert second_merge is not None, "the second merge never started"
        await second_merge

    assert retyped.relation_type == "y"
    async with Session() as session:
        edges = (await session.scalars(select(EntityRelation))).all()
        # the retyped edge became the duplicate of D→C y and the fold dropped
        # it; no unique violation reached the merge's commit path
        assert [(edge.from_entity_id, edge.to_entity_id, edge.relation_type) for edge in edges] == [
            (fourth_id, third_id, "y")
        ]


async def test_a_delete_restarts_when_a_merge_moves_the_edge_before_its_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A delete whose ends moved under its first lock walks the current ends.

    The edge starts as A→C; a merge of A into B commits between the delete's
    read and its lock walk, so the pair it holds is stale. Without the
    restart a second merge (B into D) waits only for the edge row, reads the
    old endpoints, and then flushes its re-point onto a row the delete has
    removed — an unhandled ``StaleDataError`` on the merge. The restart
    drops the stale pair through a savepoint, locks the current ends, and the
    merge reads and folds the row before the delete touches it.
    """
    novel, [a, b] = await _seed("A", "B")
    async with Session() as session:
        third = Entity(user_id=LOCAL_USER_ID, novel_id=novel.id, name="C", type="character")
        fourth = Entity(user_id=LOCAL_USER_ID, novel_id=novel.id, name="D", type="character")
        session.add_all([third, fourth])
        await session.flush()
        moved = EntityRelation(
            user_id=LOCAL_USER_ID,
            from_entity_id=a.id,
            to_entity_id=third.id,
            relation_type="x",
        )
        session.add(moved)
        session.add(
            EntityRelation(
                user_id=LOCAL_USER_ID,
                from_entity_id=fourth.id,
                to_entity_id=third.id,
                relation_type="y",
            )
        )
        await session.commit()
    moved_id = moved.id
    third_id, fourth_id = third.id, fourth.id

    async with Session() as session_a, Session() as session_b:
        service_a = KnowledgeService(session_a, LOCAL_USER_ID, FakeEmbeddingProvider())
        service_b = KnowledgeService(session_b, LOCAL_USER_ID, FakeEmbeddingProvider())
        second_merge: asyncio.Task[Entity] | None = None
        original_get = RelationRepository.get
        original_relation_locked = RelationRepository.locked
        moved_merge_done = [False]

        async def racing_get(self: RelationRepository, relation_id: UUID) -> EntityRelation | None:
            # The delete's plain read (round 2: the moved merge can no
            # longer commit inside the lock walk — novels lock before
            # ends — so it commits right after the read, leaving the
            # A→C read stale before any lock is taken).
            found = await original_get(self, relation_id)
            if self.session is session_b and not moved_merge_done[0]:
                moved_merge_done[0] = True
                await service_a.merge_entities(a.id, b.id)
            return found

        async def racing_relation_locked(
            self: RelationRepository, relation_id: UUID
        ) -> EntityRelation | None:
            nonlocal second_merge
            found = await original_relation_locked(self, relation_id)
            if self.session is session_b and second_merge is None:
                # The delete holds the edge row on its stale pair: merge B
                # into D now and let it reach its wait.
                second_merge = asyncio.create_task(
                    _rollback_on_failure(session_a, service_a.merge_entities(b.id, fourth_id))
                )
                assert await _a_backend_waits_on_a_lock(second_merge), (
                    "the second merge never waited on the edge row"
                )
            return found

        monkeypatch.setattr(RelationRepository, "get", racing_get)
        monkeypatch.setattr(RelationRepository, "locked", racing_relation_locked)
        await service_b.delete_relation(moved_id)
        assert second_merge is not None, "the second merge never started"
        await second_merge

    async with Session() as session:
        edges = (await session.scalars(select(EntityRelation))).all()
        # the merge re-pointed the edge to D→C x and the delete took it after
        # the fold; the untouched D→C y survives
        assert [(edge.from_entity_id, edge.to_entity_id, edge.relation_type) for edge in edges] == [
            (fourth_id, third_id, "y")
        ]
