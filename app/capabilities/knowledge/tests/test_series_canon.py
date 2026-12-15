"""Series canon through the knowledge API (Contract 2.6 Task 3).

The two-tier canon the kernel resolves (Task 2) becomes user-visible here:
series canon listed and created on the series, a volume entity promoted,
a canon entity demoted with its 409 blocker guard, a volume overlay
shadowing canon for one book only, and the relation scope invariant that
keeps edges inside one story world. Another user's series and canon
answer as absent everywhere (Rule 4), and a series-canon write touches
every member volume whose effective canon it moves (D8).
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import (
    Chapter,
    Entity,
    EntitySuggestion,
    Novel,
    Series,
)
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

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
