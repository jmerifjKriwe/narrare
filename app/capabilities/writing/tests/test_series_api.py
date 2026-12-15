"""The series HTTP door (W4 Task 19): create and list, user-owned.

The book-settings surface creates a series inline and links the book to
it; the select reads the user's own series. The create trims like a novel
title and refuses a whitespace-only name by field; the list never carries
another user's row.
"""

from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete

from app.api.main import app
from app.capabilities.writing.repository import SeriesRepository
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import User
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
