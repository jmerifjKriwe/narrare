"""Scene comments: passage anchors, scene-level notes, editorial state (2.4 Task 4).

The contract under test is design section 6.3: a comment cites a concrete
SceneVersion (creation snapshots by reference through the Task 2 writer,
consulting only the latest row), a passage anchor stores the server-cut
quote and 32-char context in normal-form coordinates against that cited
version, and the two state axes -- editorial ``open``/``resolved`` and the
resolver's ``anchor_state`` -- never move each other. Scene-level comments
carry NULL anchor fields and derive ``scene_moved`` from the live hash.
Every comment answer is scoped to the owning user and the scene in the
path; anything else is a 404.
"""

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

ALPHA = "Alpha scene text follows here."
BRAVO = "Bravo replaces the alpha text entirely."


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _create_scene(client: AsyncClient, body: str = ALPHA) -> dict[str, Any]:
    novel = await client.post("/api/writing/novels", json={"title": "Comments"})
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


async def _create_second_scene(client: AsyncClient, scene: dict[str, Any]) -> dict[str, Any]:
    created = await client.post(
        f"/api/writing/chapters/{scene['chapter_id']}/scenes",
        json={"title": "Second", "body": BRAVO},
    )
    assert created.status_code == 201
    return created.json()


async def _snapshot(client: AsyncClient, scene_id: str) -> dict[str, Any]:
    response = await client.post(f"/api/writing/scenes/{scene_id}/versions", json={})
    assert response.status_code == 201, response.text
    return response.json()


async def _history(client: AsyncClient, scene_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/writing/scenes/{scene_id}/versions")
    assert response.status_code == 200, response.text
    return response.json()


async def _version_text(client: AsyncClient, scene_id: str, version_id: str) -> str:
    response = await client.get(f"/api/writing/scenes/{scene_id}/versions/{version_id}")
    assert response.status_code == 200, response.text
    return response.json()["text"]


async def _edit(client: AsyncClient, scene_id: str, body: str) -> dict[str, Any]:
    response = await client.put(f"/api/writing/scenes/{scene_id}", json={"body": body})
    assert response.status_code == 200, response.text
    return response.json()


async def _comment(client: AsyncClient, scene_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    response = await client.post(f"/api/writing/scenes/{scene_id}/comments", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def _comments(client: AsyncClient, scene_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/writing/scenes/{scene_id}/comments")
    assert response.status_code == 200, response.text
    return response.json()


async def test_passage_comment_stores_cited_anchor() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "Alpha *bravo* charlie delta echo.")
        created = await _comment(
            client,
            scene["id"],
            {
                "body": "this word rushes",
                "quote": "bravo",
                "context_before": "Alpha ",
                "context_after": " charlie",
            },
        )

        # The cited version is the comment-anchor snapshot of the live
        # stored text (markers byte for byte), created by reference.
        cited_id = created["scene_version_id"]
        assert await _version_text(client, scene["id"], cited_id) == (
            "Alpha *bravo* charlie delta echo."
        )
        history = await _history(client, scene["id"])
        assert [row["id"] for row in history] == [cited_id]
        assert history[0]["kind"] == "comment-anchor"

        # Anchor fields are server-cut in NORMAL-form coordinates: the
        # markers around the quote never enter them, the client context
        # is an input only, and the checked half starts at the cited half.
        assert created["scene_id"] == scene["id"]
        assert created["novel_id"]
        assert created["quote"] == "bravo"
        assert created["prefix"] == "Alpha "
        assert created["suffix"] == " charlie delta echo."
        assert created["start_n"] == 6
        assert created["end_n"] == 11
        assert created["checked_start_n"] == 6
        assert created["checked_end_n"] == 11
        assert created["anchor_state"] == "current"
        assert created["state"] == "open"
        assert created["scene_moved"] is False

        listed = await _comments(client, scene["id"])
        assert [row["id"] for row in listed] == [created["id"]]

        # A quote the saved text does not carry refuses 422 naming the
        # saved text -- and writes no comment and no snapshot row.
        refused = await client.post(
            f"/api/writing/scenes/{scene['id']}/comments",
            json={"body": "ghost", "quote": "not in the scene at all"},
        )
        assert refused.status_code == 422, refused.text
        assert "passage not in saved text" in refused.text
        assert len(await _comments(client, scene["id"])) == 1
        assert len(await _history(client, scene["id"])) == 1

        # The schema caps refuse before any write: quote over 2000 and
        # body over 10000 are both 422.
        over_quote = await client.post(
            f"/api/writing/scenes/{scene['id']}/comments",
            json={"body": "x", "quote": "y" * 2001},
        )
        assert over_quote.status_code == 422
        over_body = await client.post(
            f"/api/writing/scenes/{scene['id']}/comments",
            json={"body": "x" * 10001},
        )
        assert over_body.status_code == 422


async def test_comment_snapshots_only_when_latest_hash_differs() -> None:
    async with _client() as client:
        scene = await _create_scene(client, ALPHA)
        manual = await _snapshot(client, scene["id"])

        # Unchanged text: the latest row is the cited version, no new row.
        first = await _comment(client, scene["id"], {"body": "one", "quote": "scene text"})
        assert first["scene_version_id"] == manual["id"]
        assert len(await _history(client, scene["id"])) == 1

        # Edited text: the comment appends one comment-anchor row.
        await _edit(client, scene["id"], BRAVO)
        second = await _comment(client, scene["id"], {"body": "two", "quote": "replaces"})
        assert second["scene_version_id"] != manual["id"]
        history = await _history(client, scene["id"])
        assert [row["kind"] for row in history] == ["comment-anchor", "manual"]
        assert await _version_text(client, scene["id"], second["scene_version_id"]) == BRAVO

        # Unchanged again: the comment-anchor row is cited, nothing appends.
        third = await _comment(client, scene["id"], {"body": "three", "quote": "entirely"})
        assert third["scene_version_id"] == second["scene_version_id"]
        assert len(await _history(client, scene["id"])) == 2

        # A-B-A: consulting only the latest row appends a fresh
        # comment-anchor A row even though the manual A stands older.
        await _edit(client, scene["id"], ALPHA)
        fourth = await _comment(client, scene["id"], {"body": "four", "quote": "follows"})
        assert fourth["scene_version_id"] not in {manual["id"], second["scene_version_id"]}
        history = await _history(client, scene["id"])
        assert [row["kind"] for row in history] == [
            "comment-anchor",
            "comment-anchor",
            "manual",
        ]
        assert await _version_text(client, scene["id"], fourth["scene_version_id"]) == ALPHA


async def test_ambiguous_after_context_refuses_422() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "Alpha bravo charlie. Delta bravo echo.")

        refused = await client.post(
            f"/api/writing/scenes/{scene['id']}/comments",
            json={"body": "which one?", "quote": "bravo"},
        )
        assert refused.status_code == 422, refused.text
        # The refusal names the candidate count -- never a guess.
        assert "2" in refused.text
        assert "ambiguous" in refused.text.lower()
        # Nothing was written: no comment, and no orphan snapshot row the
        # refused creation would have cited.
        assert await _comments(client, scene["id"]) == []
        assert await _history(client, scene["id"]) == []


async def test_context_disambiguates_repeated_quote() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "Alpha bravo charlie. Delta bravo echo.")

        second_hit = await _comment(
            client,
            scene["id"],
            {
                "body": "the second bravo",
                "quote": "bravo",
                "context_before": "Delta ",
                "context_after": " echo.",
            },
        )
        normal = "Alpha bravo charlie. Delta bravo echo."
        assert normal[second_hit["start_n"] : second_hit["end_n"]] == "bravo"
        assert second_hit["start_n"] == normal.index("Delta ") + len("Delta ")
        # The stored context is the server's own 32-char cut from the
        # cited normal text, not the client's disambiguation inputs.
        assert (
            second_hit["prefix"]
            == normal[max(0, second_hit["start_n"] - 32) : second_hit["start_n"]]
        )
        assert second_hit["suffix"] == normal[second_hit["end_n"] : second_hit["end_n"] + 32]

        first_hit = await _comment(
            client,
            scene["id"],
            {
                "body": "the first bravo",
                "quote": "bravo",
                "context_before": "Alpha ",
                "context_after": " charlie",
            },
        )
        assert first_hit["start_n"] == len("Alpha ")
        assert first_hit["scene_version_id"] == second_hit["scene_version_id"]


async def test_scene_level_comment_null_anchor_and_scene_moved_derived() -> None:
    async with _client() as client:
        scene = await _create_scene(client, ALPHA)
        created = await _comment(client, scene["id"], {"body": "this scene rushes"})

        assert created["quote"] is None
        assert created["prefix"] is None
        assert created["suffix"] is None
        assert created["start_n"] is None
        assert created["end_n"] is None
        assert created["checked_start_n"] is None
        assert created["checked_end_n"] is None
        assert created["anchor_state"] is None
        assert created["state"] == "open"
        assert created["scene_moved"] is False

        # Editing the scene derives scene_moved on read; no anchor verdict
        # is ever stored for a scene-level note.
        await _edit(client, scene["id"], BRAVO)
        listed = await _comments(client, scene["id"])
        assert len(listed) == 1
        assert listed[0]["id"] == created["id"]
        assert listed[0]["scene_moved"] is True
        assert listed[0]["anchor_state"] is None
        assert listed[0]["quote"] is None


async def test_resolve_reopen_flip_only_state() -> None:
    async with _client() as client:
        scene = await _create_scene(client)
        created = await _comment(client, scene["id"], {"body": "note", "quote": "scene text"})

        resolved = await client.post(
            f"/api/writing/scenes/{scene['id']}/comments/{created['id']}/resolve"
        )
        assert resolved.status_code == 200, resolved.text
        body = resolved.json()
        assert body["state"] == "resolved"
        # The anchor half is untouched by the editorial flip.
        assert body["anchor_state"] == created["anchor_state"]
        assert body["quote"] == created["quote"]
        assert body["start_n"] == created["start_n"]
        assert body["checked_start_n"] == created["checked_start_n"]
        assert body["scene_version_id"] == created["scene_version_id"]
        assert body["body"] == created["body"]

        reopened = await client.post(
            f"/api/writing/scenes/{scene['id']}/comments/{created['id']}/reopen"
        )
        assert reopened.status_code == 200, reopened.text
        assert reopened.json()["state"] == "open"
        assert reopened.json()["anchor_state"] == created["anchor_state"]


async def test_patch_body_never_moves_cited_half() -> None:
    async with _client() as client:
        scene = await _create_scene(client)
        created = await _comment(
            client, scene["id"], {"body": "first wording", "quote": "scene text"}
        )

        patched = await client.patch(
            f"/api/writing/scenes/{scene['id']}/comments/{created['id']}",
            json={"body": "second wording"},
        )
        assert patched.status_code == 200, patched.text
        body = patched.json()
        assert body["body"] == "second wording"
        for field in (
            "scene_version_id",
            "quote",
            "prefix",
            "suffix",
            "start_n",
            "end_n",
            "anchor_state",
            "checked_start_n",
            "checked_end_n",
            "state",
        ):
            assert body[field] == created[field], field


async def test_delete_comment_keeps_cited_version() -> None:
    async with _client() as client:
        scene = await _create_scene(client)
        created = await _comment(client, scene["id"], {"body": "note", "quote": "scene text"})
        cited_id = created["scene_version_id"]

        deleted = await client.delete(f"/api/writing/scenes/{scene['id']}/comments/{created['id']}")
        assert deleted.status_code == 204, deleted.text
        assert await _comments(client, scene["id"]) == []

        # The cited version row stands -- the history may name it still.
        assert await _version_text(client, scene["id"], cited_id) == ALPHA
        assert [row["id"] for row in await _history(client, scene["id"])] == [cited_id]


async def _seed_foreign_comment(scene_id: UUID, version_id: UUID) -> str:
    await seed_user(OTHER_USER)
    comment_id = uuid4()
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
                "INSERT INTO scene_comments "
                "(id, user_id, novel_id, scene_id, scene_version_id, body, "
                "state, created_at, updated_at) "
                "VALUES (:id, :user_id, :novel_id, :scene_id, :version_id, "
                "'foreign note', 'open', now(), now())"
            ),
            {
                "id": comment_id,
                "user_id": OTHER_USER,
                "novel_id": novel_id,
                "scene_id": scene_id,
                "version_id": version_id,
            },
        )
        await session.commit()
    return str(comment_id)


async def test_other_users_comment_404() -> None:
    async with _client() as client:
        scene = await _create_scene(client)
        second_scene = await _create_second_scene(client, scene)
        own = await _comment(client, scene["id"], {"body": "mine", "quote": "scene text"})
        foreign_id = await _seed_foreign_comment(UUID(scene["id"]), UUID(own["scene_version_id"]))

        # Another user's comment under this scene answers 404 on every door.
        for method, path, json_body in (
            ("PATCH", f"/api/writing/scenes/{scene['id']}/comments/{foreign_id}", {"body": "x"}),
            ("POST", f"/api/writing/scenes/{scene['id']}/comments/{foreign_id}/resolve", None),
            ("POST", f"/api/writing/scenes/{scene['id']}/comments/{foreign_id}/reopen", None),
            ("DELETE", f"/api/writing/scenes/{scene['id']}/comments/{foreign_id}", None),
        ):
            response = await client.request(method, path, json=json_body)
            assert response.status_code == 404, (method, path, response.text)

        # An absent scene answers 404 for list and create alike.
        assert (await client.get(f"/api/writing/scenes/{uuid4()}/comments")).status_code == 404
        create_absent = await client.post(
            f"/api/writing/scenes/{uuid4()}/comments", json={"body": "x"}
        )
        assert create_absent.status_code == 404

        # My own comment addressed under the wrong scene is 404 everywhere,
        # and the comment itself stands untouched under its own scene.
        wrong = second_scene["id"]
        for method, path, json_body in (
            ("PATCH", f"/api/writing/scenes/{wrong}/comments/{own['id']}", {"body": "x"}),
            ("POST", f"/api/writing/scenes/{wrong}/comments/{own['id']}/resolve", None),
            ("POST", f"/api/writing/scenes/{wrong}/comments/{own['id']}/reopen", None),
            ("DELETE", f"/api/writing/scenes/{wrong}/comments/{own['id']}", None),
        ):
            response = await client.request(method, path, json=json_body)
            assert response.status_code == 404, (method, path, response.text)
        assert await _comments(client, wrong) == []
        listed = await _comments(client, scene["id"])
        assert [row["id"] for row in listed] == [own["id"]]
        assert foreign_id not in [row["id"] for row in listed]
