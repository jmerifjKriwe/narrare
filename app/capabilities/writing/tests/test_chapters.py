"""Chapters: creation, ordering, saving the body, and the user boundary."""

from datetime import datetime
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.main import app
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _create_novel(client: AsyncClient, title: str = "Der Nebel") -> str:
    response = await client.post("/api/writing/novels", json={"title": title})
    return response.json()["id"]


async def test_chapters_are_listed_in_creation_order() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        for title in ("Ankunft", "Nacht", "Abfahrt"):
            created = await client.post(
                f"/api/writing/novels/{novel_id}/chapters", json={"title": title}
            )
            assert created.status_code == 201

        listed = await client.get(f"/api/writing/novels/{novel_id}/chapters")
        assert [chapter["title"] for chapter in listed.json()] == [
            "Ankunft",
            "Nacht",
            "Abfahrt",
        ]
        assert [chapter["position"] for chapter in listed.json()] == [0, 1, 2]


async def test_the_chapters_prose_lives_on_its_scenes() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter = (
            await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ankunft"})
        ).json()

        # The chapter is a grouping shell (W4 §5): it carries no prose of its
        # own, the prose lands on a scene, and the chapter read derives its
        # figures from the scenes.
        scene = await client.post(
            f"/api/writing/chapters/{chapter['id']}/scenes",
            json={"body": "Der Nebel kam von See."},
        )
        assert scene.status_code == 201

        reloaded = await client.get(f"/api/writing/chapters/{chapter['id']}")
        assert "body" not in reloaded.json()  # the shell has no prose column
        assert reloaded.json()["word_count"] == 5
        assert reloaded.json()["scene_count"] == 1


async def test_chapter_writes_advance_the_novels_updated_at() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        at_creation = (await client.get(f"/api/writing/novels/{novel_id}")).json()["updated_at"]

        chapter = (
            await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ankunft"})
        ).json()
        after_chapter_create = (await client.get(f"/api/writing/novels/{novel_id}")).json()[
            "updated_at"
        ]
        assert datetime.fromisoformat(after_chapter_create) > datetime.fromisoformat(at_creation)

        saved = await client.post(
            f"/api/writing/chapters/{chapter['id']}/scenes",
            json={"body": "Der Nebel kam von See."},
        )
        assert saved.status_code == 201
        assert saved.json()["updated_at"]

        after_body_save = (await client.get(f"/api/writing/novels/{novel_id}")).json()["updated_at"]
        assert datetime.fromisoformat(after_body_save) > datetime.fromisoformat(
            after_chapter_create
        )


async def test_a_chapter_can_return_to_untitled() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter = (
            await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ankunft"})
        ).json()

        cleared = await client.put(f"/api/writing/chapters/{chapter['id']}", json={"title": ""})
        assert cleared.status_code == 200

        reloaded = await client.get(f"/api/writing/chapters/{chapter['id']}")
        assert reloaded.json()["title"] == ""


async def test_a_title_is_trimmed() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter = (
            await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": ""})
        ).json()

        saved = await client.put(
            f"/api/writing/chapters/{chapter['id']}", json={"title": "  Wald  "}
        )
        assert saved.status_code == 200

        reloaded = await client.get(f"/api/writing/chapters/{chapter['id']}")
        assert reloaded.json()["title"] == "Wald"


async def test_a_created_title_is_trimmed() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        created = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "  Wald  "}
        )
        assert created.status_code == 201
        assert created.json()["title"] == "Wald"


async def test_a_whitespace_title_is_untitled() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter = (
            await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": "Wald"})
        ).json()

        saved = await client.put(f"/api/writing/chapters/{chapter['id']}", json={"title": "   "})
        assert saved.status_code == 200

        reloaded = await client.get(f"/api/writing/chapters/{chapter['id']}")
        assert reloaded.json()["title"] == ""


async def test_a_title_only_update_leaves_the_scenes_alone() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter = (
            await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": ""})
        ).json()
        scene = (
            await client.post(
                f"/api/writing/chapters/{chapter['id']}/scenes",
                json={"body": "Der Nebel kam von See."},
            )
        ).json()

        renamed = await client.put(f"/api/writing/chapters/{chapter['id']}", json={"title": "Wald"})
        assert renamed.status_code == 200

        reloaded = await client.get(f"/api/writing/chapters/{chapter['id']}")
        assert reloaded.json()["title"] == "Wald"
        assert reloaded.json()["word_count"] == 5
        scene_reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
        assert scene_reloaded.json()["body"] == "Der Nebel kam von See."


async def test_a_chapter_cannot_be_added_to_another_users_novel() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        novel_id = uuid4()
        await session.execute(
            text(
                "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                "VALUES (:id, :user_id, :title, now(), now())"
            ),
            {"id": novel_id, "user_id": OTHER_USER, "title": "Fremd"},
        )
        await session.commit()

    async with _client() as client:
        created = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "Eindringen"}
        )
        assert created.status_code == 404


async def test_another_users_chapter_cannot_be_saved() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        novel_id, chapter_id = uuid4(), uuid4()
        await session.execute(
            text(
                "INSERT INTO novels (id, user_id, title, created_at, updated_at) "
                "VALUES (:id, :user_id, :title, now(), now())"
            ),
            {"id": novel_id, "user_id": OTHER_USER, "title": "Fremd"},
        )
        await session.execute(
            text(
                "INSERT INTO chapters "
                "(id, user_id, novel_id, title, position, created_at, updated_at) "
                "VALUES (:id, :user_id, :novel_id, :title, 0, now(), now())"
            ),
            {
                "id": chapter_id,
                "user_id": OTHER_USER,
                "novel_id": novel_id,
                "title": "Fremd",
            },
        )
        await session.commit()

    async with _client() as client:
        saved = await client.put(
            f"/api/writing/chapters/{chapter_id}", json={"title": "Überschrieben"}
        )
        assert saved.status_code == 404
