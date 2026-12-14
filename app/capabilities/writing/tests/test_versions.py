"""Scene versions: append-only snapshots, history order, restore (2.4 Task 2).

The contract under test is design section 6.1/6.2: one writer appends a version
of the live stored body, consecutive snapshots of unchanged text answer the
latest row instead of duplicating it, A-B-A is three history rows, and
restore is a compare-and-swap body write that appends a restore row and
moves no existing row. Every version answer is scoped to the owning user
and to the scene in the path; anything else is a 404.
"""

import hashlib
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.main import app
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")

ALPHA = "Alpha scene text."
BRAVO = "Bravo replaces the alpha text."


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _create_scene(client: AsyncClient, body: str = ALPHA) -> dict[str, Any]:
    novel = await client.post("/api/writing/novels", json={"title": "Versions"})
    assert novel.status_code == 201
    chapter = await client.post(
        f"/api/writing/novels/{novel.json()['id']}/chapters", json={"title": "One"}
    )
    assert chapter.status_code == 201
    scene = await client.post(
        f"/api/writing/chapters/{chapter.json()['id']}/scenes",
        json={"title": "Scene", "body": body},
    )
    assert scene.status_code == 201
    return scene.json()


async def _snapshot(client: AsyncClient, scene_id: str, label: str | None = None) -> dict[str, Any]:
    payload = {} if label is None else {"label": label}
    response = await client.post(f"/api/writing/scenes/{scene_id}/versions", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def _history(client: AsyncClient, scene_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/writing/scenes/{scene_id}/versions")
    assert response.status_code == 200, response.text
    return response.json()


async def _edit(client: AsyncClient, scene_id: str, body: str) -> dict[str, Any]:
    response = await client.put(f"/api/writing/scenes/{scene_id}", json={"body": body})
    assert response.status_code == 200, response.text
    return response.json()


async def _detail(client: AsyncClient, scene_id: str, version_id: str) -> dict[str, Any]:
    response = await client.get(f"/api/writing/scenes/{scene_id}/versions/{version_id}")
    assert response.status_code == 200, response.text
    return response.json()


async def test_snapshot_unchanged_answers_latest_row() -> None:
    async with _client() as client:
        scene = await _create_scene(client)
        first = await _snapshot(client, scene["id"], "first")
        again = await _snapshot(client, scene["id"], "again")

        assert again["id"] == first["id"]
        assert again["kind"] == "manual"
        assert again["label"] == "first"
        assert again["scene_id"] == scene["id"]
        assert again["char_count"] == len(ALPHA)
        assert again["content_hash"] == hashlib.sha256(ALPHA.encode()).hexdigest()
        assert again["is_live"] is True
        assert again["restored_from_version_id"] is None

        history = await _history(client, scene["id"])
        assert [row["id"] for row in history] == [first["id"]]

        detail = await _detail(client, scene["id"], first["id"])
        assert detail["text"] == ALPHA


async def test_snapshot_after_edit_appends() -> None:
    async with _client() as client:
        scene = await _create_scene(client)
        first = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], BRAVO)
        second = await _snapshot(client, scene["id"], "bravo")

        assert second["id"] != first["id"]
        assert second["kind"] == "manual"
        assert second["label"] == "bravo"
        assert second["char_count"] == len(BRAVO)
        assert second["is_live"] is True

        history = await _history(client, scene["id"])
        assert [row["id"] for row in history] == [second["id"], first["id"]]
        assert history[0]["is_live"] is True
        assert history[1]["is_live"] is False


async def test_history_a_b_a_is_three_rows_newest_first() -> None:
    async with _client() as client:
        scene = await _create_scene(client, ALPHA)
        first_a = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], BRAVO)
        the_b = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], ALPHA)
        second_a = await _snapshot(client, scene["id"])

        history = await _history(client, scene["id"])
        assert [row["id"] for row in history] == [second_a["id"], the_b["id"], first_a["id"]]
        texts = [(await _detail(client, scene["id"], row["id"]))["text"] for row in history]
        assert texts == [ALPHA, BRAVO, ALPHA]


async def test_restore_stale_stamp_409_carries_stored_scene() -> None:
    async with _client() as client:
        scene = await _create_scene(client, ALPHA)
        first = await _snapshot(client, scene["id"])
        edited = await _edit(client, scene["id"], BRAVO)
        history_before = await _history(client, scene["id"])

        response = await client.post(
            f"/api/writing/scenes/{scene['id']}/versions/{first['id']}/restore",
            json={"expected_version": scene["body_version"]},
        )

        assert response.status_code == 409, response.text
        detail = response.json()["detail"]
        assert detail["scene"]["id"] == scene["id"]
        assert detail["scene"]["body"] == BRAVO
        assert detail["scene"]["body_version"] == edited["body_version"]

        live = await client.get(f"/api/writing/scenes/{scene['id']}")
        assert live.json()["body"] == BRAVO
        assert await _history(client, scene["id"]) == history_before


async def test_restore_appends_row_and_touches_no_other() -> None:
    async with _client() as client:
        scene = await _create_scene(client, ALPHA)
        first = await _snapshot(client, scene["id"], "alpha")
        await _snapshot(client, scene["id"])
        edited = await _edit(client, scene["id"], BRAVO)
        bravo_row = await _snapshot(client, scene["id"], "bravo")
        before = await _history(client, scene["id"])
        before_details = {
            row["id"]: await _detail(client, scene["id"], row["id"]) for row in before
        }

        async with Session() as session:
            novel_id = await session.scalar(
                text("SELECT novel_id FROM chapters WHERE id = :chapter_id"),
                {"chapter_id": UUID(scene["chapter_id"])},
            )
        assert novel_id is not None
        novel_before = (await client.get(f"/api/writing/novels/{novel_id}")).json()
        activity_before = (await client.get("/api/writing/activity")).json()["today_words"]

        response = await client.post(
            f"/api/writing/scenes/{scene['id']}/versions/{first['id']}/restore",
            json={"expected_version": edited["body_version"]},
        )
        assert response.status_code == 200, response.text
        assert response.json()["body"] == ALPHA

        activity_after = (await client.get("/api/writing/activity")).json()["today_words"]
        assert activity_before == 5, activity_before
        assert activity_after == activity_before - 2
        novel_after = (await client.get(f"/api/writing/novels/{novel_id}")).json()
        assert datetime.fromisoformat(novel_after["updated_at"]) > datetime.fromisoformat(
            novel_before["updated_at"]
        )

        history = await _history(client, scene["id"])
        assert len(history) == len(before) + 1
        restored = history[0]
        assert restored["kind"] == "restore"
        assert restored["restored_from_version_id"] == first["id"]
        assert restored["label"] is None
        assert restored["is_live"] is True
        assert [row["id"] for row in history[1:]] == [row["id"] for row in before]
        for row in before:
            after = await _detail(client, scene["id"], row["id"])
            assert after["text"] == before_details[row["id"]]["text"]
            assert after["kind"] == before_details[row["id"]]["kind"]
            assert after["created_at"] == before_details[row["id"]]["created_at"]
        assert restored["id"] != bravo_row["id"]
        assert (await _detail(client, scene["id"], restored["id"]))["text"] == ALPHA

        live = await client.get(f"/api/writing/scenes/{scene['id']}")
        again = await client.post(
            f"/api/writing/scenes/{scene['id']}/versions/{first['id']}/restore",
            json={"expected_version": live.json()["body_version"]},
        )
        assert again.status_code == 200, again.text
        assert again.json()["body"] == ALPHA
        assert len(await _history(client, scene["id"])) == len(before) + 1


async def test_restore_to_latest_version_text_appends_restore_row() -> None:
    """The everyday restore: the only version is also the newest row.

    Snapshot, edit without snapshotting, restore that sole version --
    the restore row must still append (dedup answers consecutive
    snapshots, never a restore), newest first, naming its source.
    """
    async with _client() as client:
        scene = await _create_scene(client, ALPHA)
        only = await _snapshot(client, scene["id"], "alpha")
        edited = await _edit(client, scene["id"], BRAVO)

        response = await client.post(
            f"/api/writing/scenes/{scene['id']}/versions/{only['id']}/restore",
            json={"expected_version": edited["body_version"]},
        )
        assert response.status_code == 200, response.text
        assert response.json()["body"] == ALPHA

        history = await _history(client, scene["id"])
        assert [row["kind"] for row in history] == ["restore", "manual"]
        assert history[0]["restored_from_version_id"] == only["id"]
        assert history[1]["id"] == only["id"]
        assert (await _detail(client, scene["id"], history[0]["id"]))["text"] == ALPHA


async def _seed_foreign_version(scene_id: UUID) -> str:
    await seed_user(OTHER_USER)
    version_id = uuid4()
    async with Session() as session:
        novel_id = await session.scalar(
            text(
                "SELECT c.novel_id FROM scenes s JOIN chapters c "
                "ON c.id = s.chapter_id WHERE s.id = :scene_id"
            ),
            {"scene_id": scene_id},
        )
        assert novel_id is not None
        await session.execute(
            text(
                "INSERT INTO scene_versions "
                "(id, user_id, novel_id, scene_id, content_hash, "
                "text, char_count, kind, created_at) "
                "VALUES (:id, :user_id, :novel_id, :scene_id, "
                "'foreign-hash', 'Foreign text.', 13, 'manual', now())"
            ),
            {
                "id": version_id,
                "user_id": OTHER_USER,
                "novel_id": novel_id,
                "scene_id": scene_id,
            },
        )
        await session.commit()
    return str(version_id)


async def test_other_users_version_404() -> None:
    async with _client() as client:
        scene = await _create_scene(client)
        own = await _snapshot(client, scene["id"])
        foreign_id = await _seed_foreign_version(UUID(scene["id"]))

        detail = await client.get(f"/api/writing/scenes/{scene['id']}/versions/{foreign_id}")
        assert detail.status_code == 404

        restore = await client.post(
            f"/api/writing/scenes/{scene['id']}/versions/{foreign_id}/restore",
            json={"expected_version": scene["body_version"]},
        )
        assert restore.status_code == 404

        listing = await client.get(f"/api/writing/scenes/{uuid4()}/versions")
        assert listing.status_code == 404

        history = await _history(client, scene["id"])
        history_ids = [row["id"] for row in history]
        assert foreign_id not in history_ids
        assert own["id"] in history_ids


async def test_version_under_wrong_scene_404() -> None:
    async with _client() as client:
        novel = await client.post("/api/writing/novels", json={"title": "Wrong scene"})
        assert novel.status_code == 201
        chapter = await client.post(
            f"/api/writing/novels/{novel.json()['id']}/chapters", json={"title": "One"}
        )
        assert chapter.status_code == 201
        first_scene = await client.post(
            f"/api/writing/chapters/{chapter.json()['id']}/scenes",
            json={"title": "First", "body": ALPHA},
        )
        assert first_scene.status_code == 201
        second_scene = await client.post(
            f"/api/writing/chapters/{chapter.json()['id']}/scenes",
            json={"title": "Second", "body": BRAVO},
        )
        assert second_scene.status_code == 201
        first_id = first_scene.json()["id"]
        second_id = second_scene.json()["id"]
        version = await _snapshot(client, first_id)

        detail = await client.get(f"/api/writing/scenes/{second_id}/versions/{version['id']}")
        assert detail.status_code == 404

        restore = await client.post(
            f"/api/writing/scenes/{second_id}/versions/{version['id']}/restore",
            json={"expected_version": second_scene.json()["body_version"]},
        )
        assert restore.status_code == 404

        assert (await _detail(client, first_id, version["id"]))["text"] == ALPHA
