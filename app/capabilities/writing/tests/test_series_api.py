"""The series HTTP door (W4 Task 19): create and list, user-owned.

The book-settings surface creates a series inline and links the book to
it; the select reads the user's own series. The create trims like a novel
title and refuses a whitespace-only name by field; the list never carries
another user's row.
"""

from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete

from app.api.main import app
from app.capabilities.writing.repository import SeriesRepository
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Entity, EntityRelation, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def test_a_series_is_created_for_the_current_user() -> None:
    async with _client() as client:
        created = await client.post("/api/writing/series", json={"title": "Tiefsee-Chroniken"})
        assert created.status_code == 201
        body = created.json()
        assert body["title"] == "Tiefsee-Chroniken"
        assert body["created_at"] is not None

    # The row belongs to the user the request rode as — rule 4.
    async with Session() as session:
        stored = await SeriesRepository(session, LOCAL_USER_ID).get(UUID(body["id"]))
        assert stored is not None
        assert stored.user_id == LOCAL_USER_ID


async def test_the_title_is_trimmed_like_a_books() -> None:
    async with _client() as client:
        created = await client.post(
            "/api/writing/series", json={"title": "  Die Nebel-Chroniken  "}
        )
        assert created.status_code == 201
        assert created.json()["title"] == "Die Nebel-Chroniken"


@pytest.mark.parametrize("title", ["", "   ", "\t\n"])
async def test_a_nameless_series_is_refused_by_field(title: str) -> None:
    async with _client() as client:
        refused = await client.post("/api/writing/series", json={"title": title})
        assert refused.status_code == 422
        assert any(entry["loc"] == ["body", "title"] for entry in refused.json()["detail"])


async def test_an_over_long_title_is_refused() -> None:
    async with _client() as client:
        refused = await client.post("/api/writing/series", json={"title": "x" * 201})
        assert refused.status_code == 422


async def test_the_list_carries_only_the_users_own_series() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        await SeriesRepository(session, OTHER_USER).create("Fremde Reihe")
        await session.commit()

    async with _client() as client:
        for title in ("Tiefsee-Chroniken", "Erebus-Expeditionen"):
            created = await client.post("/api/writing/series", json={"title": title})
            assert created.status_code == 201
        listed = await client.get("/api/writing/series")
        assert listed.status_code == 200
        # Alphabetical — the select's order, never another user's row.
        assert [row["title"] for row in listed.json()] == [
            "Erebus-Expeditionen",
            "Tiefsee-Chroniken",
        ]


async def test_an_empty_atelier_lists_no_series() -> None:
    async with _client() as client:
        listed = await client.get("/api/writing/series")
        assert listed.status_code == 200
        assert listed.json() == []


async def test_creating_a_series_before_setup_is_refused() -> None:
    async with Session() as session:
        await session.execute(delete(User).where(User.id == LOCAL_USER_ID))
        await session.commit()

    async with _client() as client:
        refused = await client.post("/api/writing/series", json={"title": "Zu früh"})
        assert refused.status_code == 409
        assert refused.json()["detail"] == "setup required"


async def test_a_duplicate_series_name_is_refused_per_user() -> None:
    """The contract (review fix): one atelier, one series per name — the
    settings select resolves the book's link by title, so a duplicate
    would make that resolution ambiguous. The trimmed name is the name."""
    async with _client() as client:
        first = await client.post("/api/writing/series", json={"title": "Tiefsee-Chroniken"})
        assert first.status_code == 201
        again = await client.post("/api/writing/series", json={"title": "Tiefsee-Chroniken"})
        assert again.status_code == 409
        padded = await client.post("/api/writing/series", json={"title": "  Tiefsee-Chroniken  "})
        assert padded.status_code == 409
        listed = await client.get("/api/writing/series")
        assert [row["title"] for row in listed.json()] == ["Tiefsee-Chroniken"]


async def test_a_duplicate_series_name_is_refused_regardless_of_case() -> None:
    """#902: the database owns the uniqueness, so a create the service's
    exact-title check cannot see still lands on the constraint — and the
    service maps it to the same 409. Never a 500, never a second row the
    settings select would show as an indistinguishable pair."""
    async with _client() as client:
        first = await client.post("/api/writing/series", json={"title": "Tiefsee-Chroniken"})
        assert first.status_code == 201
        again = await client.post("/api/writing/series", json={"title": "tiefsee-chroniken"})
        assert again.status_code == 409
        assert again.json()["detail"] == "series title already exists"
        listed = await client.get("/api/writing/series")
        assert [row["title"] for row in listed.json()] == ["Tiefsee-Chroniken"]


async def test_another_user_may_carry_the_same_series_name() -> None:
    """The uniqueness is per user — two ateliers, two independent shelves."""
    await seed_user(OTHER_USER)
    async with Session() as session:
        await SeriesRepository(session, OTHER_USER).create("Tiefsee-Chroniken")
        await session.commit()

    async with _client() as client:
        created = await client.post("/api/writing/series", json={"title": "Tiefsee-Chroniken"})
        assert created.status_code == 201


async def _create_novel(client: AsyncClient, title: str) -> dict[str, object]:
    created = await client.post("/api/writing/novels", json={"title": title})
    assert created.status_code == 201
    return created.json()


async def _link_volume(
    client: AsyncClient, novel_id: object, series_id: object, volume: int | None = None
) -> Response:
    body: dict[str, object] = {"series_id": series_id}
    if volume is not None:
        body["series_volume"] = volume
    return await client.patch(f"/api/writing/novels/{novel_id}", json=body)


async def _add_words(client: AsyncClient, novel_id: object, body: str) -> None:
    chapter = await client.post(
        f"/api/writing/novels/{novel_id}/chapters", json={"title": "Kapitel"}
    )
    assert chapter.status_code == 201
    scene = await client.post(
        f"/api/writing/chapters/{chapter.json()['id']}/scenes", json={"body": body}
    )
    assert scene.status_code == 201


async def test_get_patch_delete_series_lifecycle() -> None:
    """Contract 2.6 Task 1: detail with ordered volumes, rename rules, safe delete."""
    async with _client() as client:
        created = await client.post("/api/writing/series", json={"title": "echo"})
        assert created.status_code == 201
        series_id = created.json()["id"]

        first = await _create_novel(client, "Band Eins")
        second = await _create_novel(client, "Band Zwei")
        assert (await _link_volume(client, second["id"], series_id, 2)).status_code == 200
        assert (await _link_volume(client, first["id"], series_id, 1)).status_code == 200
        await _add_words(client, first["id"], "eins zwei")
        await _add_words(client, second["id"], "eins zwei drei vier fünf")

        detail = await client.get(f"/api/writing/series/{series_id}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["title"] == "echo"
        assert body["description"] is None
        assert body["volume_count"] == 2
        assert body["canon_count"] == 0
        assert body["updated_at"] is not None
        assert [v["title"] for v in body["volumes"]] == ["Band Eins", "Band Zwei"]
        assert [v["series_volume"] for v in body["volumes"]] == [1, 2]
        assert [v["word_count"] for v in body["volumes"]] == [2, 5]
        assert all("target_words" in v and "status" in v and "blurb" in v for v in body["volumes"])

        renamed = await client.patch(
            f"/api/writing/series/{series_id}",
            json={"title": "Echo", "description": "Die Nebel über dem Meer."},
        )
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "Echo"
        assert renamed.json()["description"] == "Die Nebel über dem Meer."

        other = await client.post("/api/writing/series", json={"title": "Andere Reihe"})
        assert other.status_code == 201
        conflict = await client.patch(
            f"/api/writing/series/{series_id}", json={"title": "andere reihe"}
        )
        assert conflict.status_code == 409
        still = await client.get(f"/api/writing/series/{series_id}")
        assert still.json()["title"] == "Echo"

        deleted = await client.delete(f"/api/writing/series/{series_id}")
        assert deleted.status_code == 204
        assert (await client.get(f"/api/writing/series/{series_id}")).status_code == 404
        for novel in (first, second):
            row = (await client.get(f"/api/writing/novels/{novel['id']}")).json()
            assert row["series_id"] is None
            assert row["series_volume"] is None


async def test_a_blank_title_patch_is_refused_naming_the_title() -> None:
    """The PATCH door names the field like the create door: a whitespace-only

    title is a 422 whose detail loc is the title field, and nothing moves."""
    async with _client() as client:
        created = await client.post("/api/writing/series", json={"title": "Echo"})
        assert created.status_code == 201
        series_id = created.json()["id"]
        refused = await client.patch(f"/api/writing/series/{series_id}", json={"title": "   "})
        assert refused.status_code == 422, refused.text
        assert any(entry["loc"] == ["body", "title"] for entry in refused.json()["detail"]), (
            refused.json()
        )
        still = await client.get(f"/api/writing/series/{series_id}")
        assert still.json()["title"] == "Echo"


async def test_a_carried_description_null_clears_it() -> None:
    """Only the carried fields change: a carried null description clears the

    stored one while the title stands untouched."""
    async with _client() as client:
        created = await client.post("/api/writing/series", json={"title": "Echo"})
        assert created.status_code == 201
        series_id = created.json()["id"]
        described = await client.patch(
            f"/api/writing/series/{series_id}", json={"description": "Die Nebel."}
        )
        assert described.status_code == 200, described.text
        assert described.json()["description"] == "Die Nebel."
        cleared = await client.patch(f"/api/writing/series/{series_id}", json={"description": None})
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["description"] is None
        assert cleared.json()["title"] == "Echo"
        stored = (await client.get(f"/api/writing/series/{series_id}")).json()
        assert stored["description"] is None


async def test_a_single_field_patch_carries_only_that_field() -> None:
    """A one-field PATCH moves that field alone: a title patch keeps the

    description, a description patch keeps the title."""
    async with _client() as client:
        created = await client.post("/api/writing/series", json={"title": "Echo"})
        assert created.status_code == 201
        series_id = created.json()["id"]
        await client.patch(f"/api/writing/series/{series_id}", json={"description": "Die Nebel."})
        renamed = await client.patch(f"/api/writing/series/{series_id}", json={"title": "Echo II"})
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["title"] == "Echo II"
        assert renamed.json()["description"] == "Die Nebel."
        redescribed = await client.patch(
            f"/api/writing/series/{series_id}", json={"description": "Weniger Nebel."}
        )
        assert redescribed.status_code == 200, redescribed.text
        assert redescribed.json()["title"] == "Echo II"
        assert redescribed.json()["description"] == "Weniger Nebel."


async def test_duplicate_series_volume_returns_409() -> None:
    """One number per series (Decision 4 = A): duplicates refuse, gaps and
    unnumbered spin-offs stand."""
    async with _client() as client:
        series_id = (await client.post("/api/writing/series", json={"title": "Reihe"})).json()["id"]
        first = await _create_novel(client, "Erster Band")
        second = await _create_novel(client, "Zweiter Band")
        third = await _create_novel(client, "Spin-off")

        assert (await _link_volume(client, first["id"], series_id, 1)).status_code == 200
        duplicate = await _link_volume(client, second["id"], series_id, 1)
        assert duplicate.status_code == 409
        row = (await client.get(f"/api/writing/novels/{second['id']}")).json()
        assert row["series_id"] is None

        assert (await _link_volume(client, second["id"], series_id, 3)).status_code == 200
        assert (await _link_volume(client, third["id"], series_id)).status_code == 200

        other_series = (
            await client.post("/api/writing/series", json={"title": "Andere Reihe"})
        ).json()["id"]
        fourth = await _create_novel(client, "Anderer erster Band")
        assert (await _link_volume(client, fourth["id"], other_series, 1)).status_code == 200


async def test_novel_read_exposes_series_id() -> None:
    async with _client() as client:
        series_id = (await client.post("/api/writing/series", json={"title": "Reihe"})).json()["id"]
        novel = await _create_novel(client, "Band Eins")
        standalone = await client.get(f"/api/writing/novels/{novel['id']}")
        assert standalone.json()["series_id"] is None

        assert (await _link_volume(client, novel["id"], series_id, 1)).status_code == 200
        linked = await client.get(f"/api/writing/novels/{novel['id']}")
        assert linked.json()["series_id"] == series_id
        assert linked.json()["series_title"] == "Reihe"


async def test_series_endpoints_isolate_cross_tenant_access() -> None:
    """Rule 4: another user's series reads as absent on every verb."""
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign = await SeriesRepository(session, OTHER_USER).create("Fremde Reihe")
        await session.commit()

    async with _client() as client:
        assert (await client.get(f"/api/writing/series/{foreign.id}")).status_code == 404
        patched = await client.patch(f"/api/writing/series/{foreign.id}", json={"title": "Geklaut"})
        assert patched.status_code == 404
        assert (await client.delete(f"/api/writing/series/{foreign.id}")).status_code == 404

    async with Session() as session:
        stored = await SeriesRepository(session, OTHER_USER).get(foreign.id)
        assert stored is not None
        assert stored.title == "Fremde Reihe"


async def _seed_entity(
    *,
    name: str,
    novel_id: UUID | None = None,
    series_id: UUID | None = None,
    overrides_entity_id: UUID | None = None,
    content: str = "Kanone.\n",
) -> UUID:
    """One canon row straight into the table — the series-canon write doors
    are Task 3's; Task 2's delete/unlink wiring reads and moves rows."""
    async with Session() as session:
        entity = Entity(
            user_id=LOCAL_USER_ID,
            novel_id=novel_id,
            series_id=series_id,
            overrides_entity_id=overrides_entity_id,
            name=name,
            type="character",
            content=content,
        )
        session.add(entity)
        await session.flush()
        entity_id = entity.id
        await session.commit()
        return entity_id


async def _seed_relation(from_entity_id: UUID, to_entity_id: UUID) -> UUID:
    async with Session() as session:
        relation = EntityRelation(
            user_id=LOCAL_USER_ID,
            from_entity_id=from_entity_id,
            to_entity_id=to_entity_id,
            relation_type="kennt",
            note=None,
        )
        session.add(relation)
        await session.flush()
        relation_id = relation.id
        await session.commit()
        return relation_id


async def _entity_row(entity_id: UUID) -> Entity | None:
    async with Session() as session:
        return await session.get(Entity, entity_id)


async def _delete_row(model: type[Entity] | type[EntityRelation], row_id: UUID) -> None:
    async with Session() as session:
        row = await session.get(model, row_id)
        assert row is not None
        await session.delete(row)
        await session.commit()


async def test_delete_series_with_canon_requires_explicit_action() -> None:
    """Decision 3 = A at the HTTP door: bare delete refuses (409 with the
    real count), a demote to a stranger refuses by field (422), a demote
    past another volume's overlay refuses with blockers and mutates
    nothing, a cleared demote moves the canon and deletes the series, and
    an explicit delete takes the canon while overlays keep their content
    as standalone volume entities."""
    async with _client() as client:
        series_id = (await client.post("/api/writing/series", json={"title": "Echo"})).json()["id"]
        vol1 = await _create_novel(client, "Band Eins")
        vol2 = await _create_novel(client, "Band Zwei")
        assert (await _link_volume(client, vol1["id"], series_id, 1)).status_code == 200
        assert (await _link_volume(client, vol2["id"], series_id, 2)).status_code == 200

        canon_id = await _seed_entity(name="Alpha Canon", series_id=UUID(str(series_id)))
        overlay_id = await _seed_entity(
            name="Alpha Canon (Band 2)",
            novel_id=UUID(str(vol2["id"])),
            overrides_entity_id=canon_id,
            content="Verletzt.\n",
        )

        detail = await client.get(f"/api/writing/series/{series_id}")
        assert detail.json()["canon_count"] == 1
        listed = await client.get("/api/writing/series")
        assert listed.json()[0]["canon_count"] == 1

        bare = await client.delete(f"/api/writing/series/{series_id}")
        assert bare.status_code == 409
        assert bare.json()["canon_count"] == 1
        assert (await client.get(f"/api/writing/series/{series_id}")).status_code == 200

        stranger = await client.request(
            "DELETE",
            f"/api/writing/series/{series_id}",
            json={"canon_action": "demote", "demote_to_novel_id": str(uuid4())},
        )
        assert stranger.status_code == 422
        targetless = await client.request(
            "DELETE", f"/api/writing/series/{series_id}", json={"canon_action": "demote"}
        )
        assert targetless.status_code == 422

        blocked = await client.request(
            "DELETE",
            f"/api/writing/series/{series_id}",
            json={"canon_action": "demote", "demote_to_novel_id": vol1["id"]},
        )
        assert blocked.status_code == 409
        assert blocked.json()["canon_count"] == 1
        assert blocked.json()["blockers"] == [
            {
                "novel_id": vol2["id"],
                "count": 1,
                "overlay_count": 1,
                "relation_count": 0,
            }
        ]
        # Nothing mutated: series, canon, overlay and links all stand.
        assert (await client.get(f"/api/writing/series/{series_id}")).json()["canon_count"] == 1
        overlay = await _entity_row(overlay_id)
        assert overlay is not None and overlay.overrides_entity_id == canon_id
        assert (await client.get(f"/api/writing/novels/{vol2['id']}")).json()[
            "series_id"
        ] == series_id

        await _delete_row(Entity, overlay_id)
        demoted = await client.request(
            "DELETE",
            f"/api/writing/series/{series_id}",
            json={"canon_action": "demote", "demote_to_novel_id": vol1["id"]},
        )
        assert demoted.status_code == 204
        assert (await client.get(f"/api/writing/series/{series_id}")).status_code == 404
        canon = await _entity_row(canon_id)
        assert canon is not None
        assert canon.novel_id == UUID(str(vol1["id"]))
        assert canon.series_id is None
        for volume in (vol1, vol2):
            row = (await client.get(f"/api/writing/novels/{volume['id']}")).json()
            assert row["series_id"] is None
            assert row["series_volume"] is None

        # The explicit delete: canon goes, the overlay keeps its content as
        # a standalone volume entity, the books stay standalone.
        second_series = (
            await client.post("/api/writing/series", json={"title": "Zweite Reihe"})
        ).json()["id"]
        assert (await _link_volume(client, vol1["id"], second_series, 1)).status_code == 200
        assert (await _link_volume(client, vol2["id"], second_series, 2)).status_code == 200
        second_canon = await _seed_entity(name="Beta Canon", series_id=UUID(str(second_series)))
        second_overlay = await _seed_entity(
            name="Beta Canon (Band 2)",
            novel_id=UUID(str(vol2["id"])),
            overrides_entity_id=second_canon,
            content="Bleibt.\n",
        )
        deleted = await client.request(
            "DELETE", f"/api/writing/series/{second_series}", json={"canon_action": "delete"}
        )
        assert deleted.status_code == 204
        assert await _entity_row(second_canon) is None
        kept = await _entity_row(second_overlay)
        assert kept is not None
        assert kept.novel_id == UUID(str(vol2["id"]))
        assert kept.overrides_entity_id is None
        assert kept.content == "Bleibt.\n"
        for volume in (vol1, vol2):
            row = (await client.get(f"/api/writing/novels/{volume['id']}")).json()
            assert row["series_id"] is None


async def test_unlinking_a_novel_that_references_series_canon_returns_409() -> None:
    """The unlink invariant at the HTTP door: while this volume's overlay
    or its edge into the old series's canon stands, leaving the series
    refuses with blockers and changes nothing; cleared, it proceeds."""
    async with _client() as client:
        series_id = (await client.post("/api/writing/series", json={"title": "Echo"})).json()["id"]
        vol1 = await _create_novel(client, "Band Eins")
        vol2 = await _create_novel(client, "Band Zwei")
        assert (await _link_volume(client, vol1["id"], series_id, 1)).status_code == 200
        assert (await _link_volume(client, vol2["id"], series_id, 2)).status_code == 200

        canon_id = await _seed_entity(name="Alpha Canon", series_id=UUID(str(series_id)))
        overlay_id = await _seed_entity(
            name="Alpha Canon (Band 2)",
            novel_id=UUID(str(vol2["id"])),
            overrides_entity_id=canon_id,
        )
        plain_id = await _seed_entity(name="Gamma Volume", novel_id=UUID(str(vol2["id"])))
        relation_id = await _seed_relation(plain_id, canon_id)

        refused = await client.patch(f"/api/writing/novels/{vol2['id']}", json={"series_id": None})
        assert refused.status_code == 409
        assert refused.json()["blockers"] == [
            {
                "novel_id": vol2["id"],
                "count": 2,
                "overlay_count": 1,
                "relation_count": 1,
            }
        ]
        row = (await client.get(f"/api/writing/novels/{vol2['id']}")).json()
        assert row["series_id"] == series_id
        assert row["series_volume"] == 2

        await _delete_row(Entity, overlay_id)
        await _delete_row(EntityRelation, relation_id)
        unlinked = await client.patch(f"/api/writing/novels/{vol2['id']}", json={"series_id": None})
        assert unlinked.status_code == 200
        assert unlinked.json()["series_id"] is None
        assert unlinked.json()["series_volume"] is None


async def test_delete_series_demoted_into_its_overlaying_target_names_the_target() -> None:
    """Greptile round 3 minor 1: the bulk analogue of knowledge's
    single-demote pin. Demoting the series canon into the very volume
    whose overlay shadows it refuses 409 with the shared target
    sentence (kernel ``demote_blocked_detail``) and the target paired
    in the blockers; clearing the overlay lets the same demote land
    the canon in that volume."""
    async with _client() as client:
        series_id = (await client.post("/api/writing/series", json={"title": "Echo"})).json()["id"]
        vol1 = await _create_novel(client, "Band Eins")
        vol2 = await _create_novel(client, "Band Zwei")
        assert (await _link_volume(client, vol1["id"], series_id, 1)).status_code == 200
        assert (await _link_volume(client, vol2["id"], series_id, 2)).status_code == 200
        canon_id = await _seed_entity(name="Alpha Canon", series_id=UUID(str(series_id)))
        overlay_id = await _seed_entity(
            name="Alpha Canon (Band 2)",
            novel_id=UUID(str(vol2["id"])),
            overrides_entity_id=canon_id,
            content="Verletzt.\n",
        )

        blocked = await client.request(
            "DELETE",
            f"/api/writing/series/{series_id}",
            json={"canon_action": "demote", "demote_to_novel_id": vol2["id"]},
        )
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["detail"] == (
            "series canon is still referenced by the demote target volume"
        )
        assert blocked.json()["blockers"] == [
            {
                "novel_id": vol2["id"],
                "count": 1,
                "overlay_count": 1,
                "relation_count": 0,
            }
        ]
        assert (await client.get(f"/api/writing/series/{series_id}")).status_code == 200

        await _delete_row(Entity, overlay_id)
        demoted = await client.request(
            "DELETE",
            f"/api/writing/series/{series_id}",
            json={"canon_action": "demote", "demote_to_novel_id": vol2["id"]},
        )
        assert demoted.status_code == 204, demoted.text
        canon = await _entity_row(canon_id)
        assert canon is not None
        assert canon.novel_id == UUID(str(vol2["id"]))
        assert canon.series_id is None
