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

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, get_args
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pytest import ParameterSet
from sqlalchemy import text

from app.api.main import app
from app.capabilities.writing.scene_repository import SceneCommentRepository
from app.capabilities.writing.schemas import SceneCommentRead
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.interchange import ChapterFile, NovelArchive, serialize_archive, zip_bytes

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


async def test_oversize_context_refused_boundary_accepted() -> None:
    # The context fields cap at the shipped client's 64-char selection
    # window: one char over is a schema refusal (nothing written), the
    # boundary itself creates the comment.
    async with _client() as client:
        scene = await _create_scene(client, "Alpha bravo charlie.")

        for field in ("context_before", "context_after"):
            refused = await client.post(
                f"/api/writing/scenes/{scene['id']}/comments",
                json={"body": "note", "quote": "bravo", field: "x" * 65},
            )
            assert refused.status_code == 422, refused.text
        assert await _comments(client, scene["id"]) == []
        assert await _history(client, scene["id"]) == []

        created = await _comment(
            client,
            scene["id"],
            {
                "body": "at the cap",
                "quote": "bravo",
                "context_before": "x" * 64,
                "context_after": "y" * 64,
            },
        )
        assert created["quote"] == "bravo"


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


# --- Task 5: anchor drift on every landed write -----------------------------


async def _create_book(client: AsyncClient, body: str) -> tuple[str, str, dict[str, Any]]:
    """One novel, chapter and scene -- return (novel_id, chapter_id, scene)."""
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
    return novel.json()["id"], chapter.json()["id"], scene.json()


async def _split_post(client: AsyncClient, scene_id: str, **fields: object) -> dict[str, Any]:
    response = await client.post(f"/api/writing/scenes/{scene_id}/split", json=fields)
    assert response.status_code == 201, response.text
    return response.json()


async def _undo_post(client: AsyncClient, scene_id: str, **fields: object) -> Any:
    return await client.post(f"/api/writing/scenes/{scene_id}/split/undo", json=fields)


async def _scene_read(client: AsyncClient, scene_id: str) -> dict[str, Any]:
    response = await client.get(f"/api/writing/scenes/{scene_id}")
    assert response.status_code == 200, response.text
    return response.json()


async def _ingest_chunk(client: AsyncClient) -> str:
    uploaded = await client.post(
        "/api/knowledge/documents",
        files={"file": ("Notizen.txt", b"Leuchtturm am Horizont.", "text/plain")},
        data={"title": "Notizen"},
    )
    assert uploaded.status_code == 201, uploaded.text
    chunks = await client.get(f"/api/knowledge/documents/{uploaded.json()['id']}/chunks")
    assert chunks.status_code == 200, chunks.text
    return chunks.json()[0]["id"]


async def _passages(client: AsyncClient, scene_id: str) -> list[dict[str, Any]]:
    listed = await client.get(f"/api/writing/scenes/{scene_id}/passages")
    assert listed.status_code == 200, listed.text
    return listed.json()


async def test_autosave_edit_before_passage_shifts_anchor() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "Alpha bravo charlie delta.")
        created = await _comment(
            client,
            scene["id"],
            {
                "body": "note",
                "quote": "bravo",
                "context_before": "Alpha ",
                "context_after": " charlie",
            },
        )
        edited = "Zero prefix. Alpha bravo charlie delta."
        await _edit(client, scene["id"], edited)
        listed = await _comments(client, scene["id"])

    row = listed[0]
    assert row["id"] == created["id"]
    assert row["anchor_state"] == "shifted"
    assert row["start_n"] == created["start_n"]
    assert row["checked_start_n"] == edited.index("bravo")
    assert row["checked_end_n"] == edited.index("bravo") + len("bravo")


async def test_edit_passage_wording_stales_anchor() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "Alpha bravo charlie delta.")
        created = await _comment(
            client,
            scene["id"],
            {
                "body": "note",
                "quote": "bravo",
                "context_before": "Alpha ",
                "context_after": " charlie",
            },
        )
        await _edit(client, scene["id"], "Alpha delta charlie delta.")
        listed = await _comments(client, scene["id"])

    row = listed[0]
    assert row["anchor_state"] == "stale"
    assert row["checked_start_n"] is None
    assert row["checked_end_n"] is None
    assert row["quote"] == "bravo"
    assert row["start_n"] == created["start_n"]


async def test_duplicate_passage_ambiguous() -> None:
    sentence = "Alpha bravo charlie delta echo."
    async with _client() as client:
        scene = await _create_scene(client, sentence)
        await _comment(
            client,
            scene["id"],
            {
                "body": "note",
                "quote": "bravo",
                "context_before": "Alpha ",
                "context_after": " charlie",
            },
        )
        await _edit(client, scene["id"], sentence + " " + sentence)
        listed = await _comments(client, scene["id"])

    assert listed[0]["anchor_state"] == "ambiguous"
    assert listed[0]["checked_start_n"] is None
    assert listed[0]["checked_end_n"] is None


async def test_marker_only_edit_stays_current() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "Alpha *bravo* charlie delta.")
        created = await _comment(
            client,
            scene["id"],
            {
                "body": "note",
                "quote": "bravo",
                "context_before": "Alpha ",
                "context_after": " charlie",
            },
        )
        await _edit(client, scene["id"], "Alpha **bravo** charlie delta.")
        listed = await _comments(client, scene["id"])

    row = listed[0]
    assert row["anchor_state"] == "current"
    assert row["checked_start_n"] == created["start_n"] == 6
    assert row["checked_end_n"] == created["end_n"] == 11


async def test_comment_free_scene_save_pays_no_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.capabilities.writing.scenes as scenes_module

    def _boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("the anchor seam ran on a save without passage comments")

    monkeypatch.setattr(scenes_module, "scene_anchors", _boom)
    async with _client() as client:
        scene = await _create_scene(client, "Alpha bravo charlie delta.")
        await _comment(client, scene["id"], {"body": "scene note"})
        edited = await _edit(client, scene["id"], "Zero. Alpha bravo charlie delta.")
        listed = await _comments(client, scene["id"])

    assert edited["body"] == "Zero. Alpha bravo charlie delta."
    assert listed[0]["quote"] is None
    assert listed[0]["anchor_state"] is None
    assert listed[0]["scene_moved"] is True


async def test_split_rehomes_second_half_comment() -> None:
    whole = "Anfang bravo charlie shared welt.\n\nEnde delta echo shared welt."
    before = "Anfang bravo charlie shared welt."
    after = "Ende delta echo shared welt."
    async with _client() as client:
        scene = await _create_scene(client, whole)
        c_first = await _comment(
            client,
            scene["id"],
            {
                "body": "first",
                "quote": "bravo",
                "context_before": "Anfang ",
                "context_after": " charlie",
            },
        )
        c_shared = await _comment(
            client,
            scene["id"],
            {
                "body": "shared",
                "quote": "shared",
                "context_before": "charlie ",
                "context_after": " welt",
            },
        )
        c_second = await _comment(
            client,
            scene["id"],
            {
                "body": "second",
                "quote": "delta",
                "context_before": "Ende ",
                "context_after": " echo",
            },
        )
        c_bridge = await _comment(
            client,
            scene["id"],
            {
                "body": "bridge",
                "quote": "welt. Ende",
                "context_before": "shared ",
                "context_after": " delta",
            },
        )
        halves = await _split_post(client, scene["id"], title="Zweite", before=before, after=after)
        old_id, new_id = halves["scene"]["id"], halves["created"]["id"]
        old_comments = {row["id"]: row for row in await _comments(client, old_id)}
        new_comments = await _comments(client, new_id)
        old_history = await _history(client, old_id)
        new_history = await _history(client, new_id)
        pre_split_text = await _version_text(
            client, old_id, next(r["id"] for r in old_history if r["kind"] == "split")
        )
        cited_text = await _version_text(client, new_id, new_comments[0]["scene_version_id"])

    assert old_id == scene["id"]
    assert pre_split_text == whole
    assert set(old_comments) == {c_first["id"], c_shared["id"], c_bridge["id"]}
    assert old_comments[c_first["id"]]["anchor_state"] == "current"
    assert old_comments[c_shared["id"]]["scene_id"] == old_id
    assert old_comments[c_shared["id"]]["anchor_state"] == "current"
    assert old_comments[c_bridge["id"]]["anchor_state"] == "stale"
    assert old_comments[c_bridge["id"]]["checked_start_n"] is None
    assert [row["id"] for row in new_comments] == [c_second["id"]]
    moved = new_comments[0]
    assert moved["scene_id"] == new_id
    assert moved["anchor_state"] == "current"
    assert cited_text == after
    assert [r["kind"] for r in new_history if r["id"] == moved["scene_version_id"]] == ["split"]
    assert moved["start_n"] == after.index("delta")
    assert moved["checked_start_n"] == after.index("delta")


async def test_split_first_half_comment_stays() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "Alpha bravo charlie.\n\nDelta echo foxtrot.")
        created = await _comment(
            client,
            scene["id"],
            {
                "body": "note",
                "quote": "bravo",
                "context_before": "Alpha ",
                "context_after": " charlie",
            },
        )
        halves = await _split_post(
            client,
            scene["id"],
            title="Neu",
            before="Alpha bravo charlie.",
            after="Delta echo foxtrot.",
        )
        old_comments = await _comments(client, halves["scene"]["id"])
        new_comments = await _comments(client, halves["created"]["id"])

    assert [row["id"] for row in old_comments] == [created["id"]]
    assert old_comments[0]["anchor_state"] == "current"
    assert old_comments[0]["checked_start_n"] == 6
    assert new_comments == []


async def _split_two_halves(
    client: AsyncClient,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, dict[str, Any]]]:
    """One scene split in two, comments on both halves."""
    scene = await _create_scene(client, "Anfang bravo charlie.\n\nEnde delta echo foxtrot.")
    made = {
        "first": await _comment(
            client,
            scene["id"],
            {
                "body": "first",
                "quote": "bravo",
                "context_before": "Anfang ",
                "context_after": " charlie",
            },
        ),
        "delta": await _comment(
            client,
            scene["id"],
            {
                "body": "delta",
                "quote": "delta",
                "context_before": "Ende ",
                "context_after": " echo",
            },
        ),
        "foxtrot": await _comment(
            client,
            scene["id"],
            {
                "body": "foxtrot",
                "quote": "foxtrot",
                "context_before": "echo ",
                "context_after": ".",
            },
        ),
    }
    halves = await _split_post(
        client,
        scene["id"],
        title="Neu",
        before="Anfang bravo charlie.",
        after="Ende delta echo foxtrot.",
    )
    return scene, halves, made


async def _undo_payload(
    client: AsyncClient, scene_id: str, created_id: str, body: str
) -> dict[str, Any]:
    old_now = await _scene_read(client, scene_id)
    new_now = await _scene_read(client, created_id)
    return {
        "body": body,
        "next_scene_id": created_id,
        "expected_version": old_now["body_version"],
        "next_expected_version": new_now["body_version"],
    }


async def test_undo_split_refused_when_successor_has_passages() -> None:
    async with _client() as client:
        scene, halves, made = await _split_two_halves(client)
        created_id = halves["created"]["id"]
        chunk_id = await _ingest_chunk(client)
        attached = await client.post(
            f"/api/writing/scenes/{created_id}/passages", json={"chunk_id": chunk_id}
        )
        assert attached.status_code == 201, attached.text
        before_old = await _comments(client, scene["id"])
        before_new = await _comments(client, created_id)
        before_old_history = await _history(client, scene["id"])
        before_new_history = await _history(client, created_id)
        payload = await _undo_payload(
            client,
            scene["id"],
            created_id,
            "Anfang bravo charlie.\n\nEnde delta echo foxtrot.",
        )
        refused = await _undo_post(client, scene["id"], **payload)
        detail = refused.json()["detail"]
        after_old = await _scene_read(client, scene["id"])
        after_new = await _scene_read(client, created_id)
        after_old_comments = await _comments(client, scene["id"])
        after_new_comments = await _comments(client, created_id)
        after_old_history = await _history(client, scene["id"])
        after_new_history = await _history(client, created_id)
        links = await _passages(client, created_id)

    assert refused.status_code == 409, refused.text
    assert detail["code"] == "scene_conflict"
    assert detail["scene"]["id"] == created_id
    assert after_old["body"] == "Anfang bravo charlie."
    assert after_new["body"] == "Ende delta echo foxtrot."
    assert after_old_comments == before_old
    assert after_new_comments == before_new
    assert [r["id"] for r in after_old_history] == [r["id"] for r in before_old_history]
    assert [r["id"] for r in after_new_history] == [r["id"] for r in before_new_history]
    assert len(links) == 1
    assert made["delta"]["id"] in [r["id"] for r in before_new]


async def test_undo_split_rehomes_or_parks_stale() -> None:
    merged = "Anfang bravo charlie.\n\nEnde delta echo golf."
    async with _client() as client:
        scene, halves, made = await _split_two_halves(client)
        created_id = halves["created"]["id"]
        level = await _comment(client, created_id, {"body": "successor level"})
        payload = await _undo_payload(client, scene["id"], created_id, merged)
        undone = await _undo_post(client, scene["id"], **payload)
        assert undone.status_code == 200, undone.text
        survivor = await _scene_read(client, scene["id"])
        comments = {row["id"]: row for row in await _comments(client, scene["id"])}
        history = await _history(client, scene["id"])
        merged_rows = [r for r in history if r["kind"] == "split"]
        split_texts = {
            r["id"]: await _version_text(client, scene["id"], r["id"]) for r in merged_rows
        }
        gone = await client.get(f"/api/writing/scenes/{created_id}")
        gone_comments = await client.get(f"/api/writing/scenes/{created_id}/comments")

    assert survivor["body"] == merged
    assert gone.status_code == 404
    assert gone_comments.status_code == 404
    # Two split rows stand on the survivor: the pre-split whole body and
    # the merged body. The re-homed comment cites the merged row only --
    # discriminatingly not the pre-split row.
    whole = "Anfang bravo charlie.\n\nEnde delta echo foxtrot."
    assert set(split_texts.values()) == {whole, merged}
    pre_split_id = next(rid for rid, txt in split_texts.items() if txt == whole)
    assert comments[made["first"]["id"]]["anchor_state"] == "current"
    delta = comments[made["delta"]["id"]]
    assert delta["scene_id"] == scene["id"]
    assert delta["anchor_state"] == "current"
    assert delta["scene_version_id"] != pre_split_id
    assert split_texts[delta["scene_version_id"]] == merged
    # The successor's scene-level note moved to the survivor with it.
    moved_level = comments[level["id"]]
    assert moved_level["scene_id"] == scene["id"]
    assert moved_level["quote"] is None
    assert moved_level["anchor_state"] is None
    parked = comments[made["foxtrot"]["id"]]
    assert parked["scene_id"] == scene["id"]
    assert parked["anchor_state"] == "stale"
    assert parked["checked_start_n"] is None
    assert parked["checked_end_n"] is None


async def test_import_rehomes_unique_and_reports_unanchored() -> None:
    old_body = "Alpha bravo charlie. Delta echo foxtrot. Golf hotel india."
    async with _client() as client:
        novel_id, chapter_id, scene = await _create_book(client, old_body)
        keep = await _comment(
            client,
            scene["id"],
            {
                "body": "keep",
                "quote": "bravo",
                "context_before": "Alpha ",
                "context_after": " charlie",
            },
        )
        lose = await _comment(
            client,
            scene["id"],
            {
                "body": "lose",
                "quote": "echo",
                "context_before": "Delta ",
                "context_after": " foxtrot",
            },
        )
        multi = await _comment(
            client,
            scene["id"],
            {
                "body": "multi",
                "quote": "hotel",
                "context_before": "Golf ",
                "context_after": " india",
            },
        )
        level = await _comment(client, scene["id"], {"body": "level"})
        archive = NovelArchive(
            title="Comments",
            chapters=[
                ChapterFile(
                    title="One",
                    position=0,
                    body=(
                        "## One\n\nGamma bravo charlie hotel changed.\n\n"
                        "## Two\n\nDelta hotel india changed.\n"
                    ),
                    id=UUID(chapter_id),
                    updated=datetime.now(UTC) + timedelta(days=1),
                )
            ],
            entities=[],
        )
        data = zip_bytes(serialize_archive(archive))
        imported = await client.post(
            "/api/writing/novels/import",
            data={"novel_id": novel_id},
            files={"archive": ("revision.zip", data)},
        )
        assert imported.status_code == 201, imported.text
        report = imported.json()
        scenes = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()
        assert len(scenes) == 2
        first_id, second_id = scenes[0]["id"], scenes[1]["id"]
        first_comments = await _comments(client, first_id)
        second_comments = await _comments(client, second_id)
        new_history = await _history(client, first_id)
        displaced_response = await client.get(f"/api/writing/novels/{novel_id}/displaced-scenes")
        assert displaced_response.status_code == 200, displaced_response.text
        displaced = displaced_response.json()
        async with Session() as session:
            old_versions = (
                await session.execute(
                    text(
                        "SELECT kind, text, import_id, source_title, source_chapter_id, "
                        "source_chapter_title, source_position "
                        "FROM scene_versions WHERE scene_id = :sid "
                        "AND kind = 'import-replace'"
                    ),
                    {"sid": UUID(scene["id"])},
                )
            ).all()
            stranded = (
                await session.execute(
                    text(
                        "SELECT id, scene_id FROM scene_comments "
                        "WHERE id IN (:lose, :multi, :level)"
                    ),
                    {
                        "lose": UUID(lose["id"]),
                        "multi": UUID(multi["id"]),
                        "level": UUID(level["id"]),
                    },
                )
            ).all()

    assert report["chapters_revised"] == 1
    # lose (absent everywhere), multi (a hit in each new scene) and the
    # scene-level note (no quote to resolve) all stay on the dead id,
    # tallied: reported, never dropped silently (OD-11 A).
    assert report["unanchored_comments"] == 3
    assert first_id != scene["id"]
    assert second_id != scene["id"]
    assert [row["id"] for row in first_comments] == [keep["id"]]
    assert second_comments == []
    moved = first_comments[0]
    assert moved["scene_id"] == first_id
    assert moved["anchor_state"] == "current"
    assert [r["kind"] for r in new_history if r["id"] == moved["scene_version_id"]] == [
        "import-replace"
    ]
    assert len(old_versions) == 1
    kind, txt, import_id, source_title, source_chapter_id, source_chapter_title, source_position = (
        old_versions[0]
    )
    assert kind == "import-replace"
    assert txt == scene["body"]
    assert import_id is not None
    assert source_title == "Scene"
    assert source_chapter_id == UUID(chapter_id)
    assert source_chapter_title == "One"
    assert source_position == 1
    # The comment's new-scene snapshot is not a displaced-scene rescue row.
    assert len(displaced) == 1
    assert displaced[0]["source_scene_id"] == scene["id"]
    assert {str(cid) for cid, _sid in stranded} == {lose["id"], multi["id"], level["id"]}
    assert {str(sid) for _cid, sid in stranded} == {scene["id"]}


async def test_deleted_scene_comment_reads_derived_stale() -> None:
    from app.capabilities.writing.scenes import effective_anchor_state

    async with _client() as client:
        scene = await _create_scene(client, "Alpha bravo charlie delta.")
        passage = await _comment(
            client,
            scene["id"],
            {
                "body": "note",
                "quote": "bravo",
                "context_before": "Alpha ",
                "context_after": " charlie",
            },
        )
        level = await _comment(client, scene["id"], {"body": "scene note"})
        deleted = await client.delete(f"/api/writing/scenes/{scene['id']}")
        assert deleted.status_code == 204, deleted.text
        listed = await client.get(f"/api/writing/scenes/{scene['id']}/comments")
        gone = await client.get(f"/api/writing/scenes/{scene['id']}")
        async with Session() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT id, quote, anchor_state FROM scene_comments "
                        "WHERE scene_id = :sid ORDER BY created_at"
                    ),
                    {"sid": UUID(scene["id"])},
                )
            ).all()

    assert listed.status_code == 404
    assert gone.status_code == 404
    assert len(rows) == 2
    by_id = {str(row[0]): row for row in rows}
    assert (
        effective_anchor_state(by_id[passage["id"]][1], by_id[passage["id"]][2], scene_live=False)
        == "stale"
    )
    assert (
        effective_anchor_state(by_id[level["id"]][1], by_id[level["id"]][2], scene_live=False)
        is None
    )


# --- Finding 25a: today's stored anchor per path, as tables -------------------
#
# The anchor code was rebuilt behind one pure seam (anchors.py). These tables
# hold what the service stored on 2026-12-25 for each path, before the seam
# existed, as literals read off the running service and pasted -- never derived
# in the test -- so the seam proves "unchanged" against them. An anchor has two halves
# (design 6.3): the checked half is the verdict of the last re-check, the cited
# half is what the comment was created against and never moves on a re-check.
# A table cell of None reads "as the step before left it".

MARKED = "Alpha *bravo* charlie."
LEAD = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
TAIL32 = "FGHIJKLMNOPQRSTUVWXYZ0123456789 "
TWO_HITS = "Alpha bravo charlie. Delta bravo echo."
DOUBLED = "Alpha bravo charlie. Alpha bravo charlie."
SPLIT_WHOLE = "Anfang bravo charlie bruecke welt.\n\nEnde delta echo foxtrot welt."
SPLIT_BEFORE = "Anfang bravo charlie bruecke welt."
SPLIT_AFTER = "Ende delta echo foxtrot welt."
MERGED = "Anfang bravo charlie bruecke welt.\n\nEnde welt delta."
REVISED = "## One\n\nGamma bravo hotel.\n\n## Two\n\nDelta hotel india india.\n"
IMPORTED_FROM = "Alpha bravo charlie. Delta echo foxtrot. Golf hotel india."


def _checked(row: dict[str, Any]) -> tuple[Any, ...]:
    """The half a re-check writes: the verdict and its offsets in the live text."""
    return (row["anchor_state"], row["checked_start_n"], row["checked_end_n"])


def _cited(row: dict[str, Any]) -> tuple[Any, ...]:
    """The half a re-check never moves: the cited offsets and the server's cut."""
    return (row["start_n"], row["end_n"], row["quote"], row["prefix"], row["suffix"])


def _assert_anchor(
    case: object, row: dict[str, Any], before: dict[str, Any], expected: tuple[Any, ...]
) -> None:
    """``expected`` is the (checked half, cited half) the row must carry now."""
    checked, cited = expected
    assert _checked(row) == (_checked(before) if checked is None else checked), case
    assert _cited(row) == (_cited(before) if cited is None else cited), case


def _rows(table: list[tuple[Any, ...]]) -> list[ParameterSet]:
    """One parameter set per table row, named by the row's first column."""
    return [pytest.param(*row[1:], id=row[0]) for row in table]


CREATED: list[tuple[Any, ...]] = [
    # case, body, quote -> cited half as stored, or the refusal
    ("unique", MARKED, "bravo", (6, 11, "bravo", "Alpha ", " charlie.")),
    ("cut-at-32", LEAD + " bravo charlie.", "bravo", (37, 42, "bravo", TAIL32, " charlie.")),
    ("own-cut", "Eins bravo  charlie.", "bravo charlie", (5, 19, "bravo  charlie", "Eins ", ".")),
    ("ambiguous", TWO_HITS, "bravo", ("refused", 422, "ambiguous passage: 2 candidates match")),
    ("absent", "Alpha bravo charlie.", "ghost", ("refused", 422, "passage not in saved text")),
    ("scene-level", "Alpha bravo charlie.", "  ", (None, None, None, None, None)),
]


@pytest.mark.parametrize(("body", "quote", "expected"), _rows(CREATED))
async def test_table_created_anchor(body: str, quote: str, expected: tuple[Any, ...]) -> None:
    """Today's anchor a new passage comment is stored with, or its refusal."""
    async with _client() as client:
        scene = await _create_scene(client, body)
        response = await client.post(
            f"/api/writing/scenes/{scene['id']}/comments", json={"body": "note", "quote": quote}
        )
        if expected[0] == "refused":
            assert response.status_code == expected[1], response.text
            assert expected[2] in response.text
            # A refusal writes neither a comment nor the snapshot row it would cite.
            assert await _comments(client, scene["id"]) == []
            assert await _history(client, scene["id"]) == []
            return
        assert response.status_code == 201, response.text
        created = response.json()
        assert _cited(created) == expected
        # A new passage comment reads current, its checked half equal to its
        # cited half; a scene-level note carries no anchor at all.
        state = (None, None, None) if expected[0] is None else ("current", *expected[:2])
        assert _checked(created) == state


RECHECKED: list[tuple[Any, ...]] = [
    # case, saved body -> checked half of the passage comment on "bravo"
    ("shifted", "Zero prefix. Alpha bravo charlie.", ("shifted", 19, 24)),
    ("stale", "Alpha delta charlie.", ("stale", None, None)),
    ("ambiguous", DOUBLED, ("ambiguous", None, None)),
    ("marker-only-edit", "Alpha **bravo** charlie.", ("current", 6, 11)),
]


@pytest.mark.parametrize(("saved", "expected"), _rows(RECHECKED))
async def test_table_landed_write_rechecks_anchor(saved: str, expected: tuple[Any, ...]) -> None:
    """Today's verdict of a landed body write for one passage comment."""
    async with _client() as client:
        scene = await _create_scene(client, MARKED)
        created = await _comment(client, scene["id"], {"body": "note", "quote": "bravo"})
        await _edit(client, scene["id"], saved)
        listed = await _comments(client, scene["id"])
    assert [row["id"] for row in listed] == [created["id"]]
    # The cited half never moves on a re-check; the checked half is the verdict.
    assert _cited(listed[0]) == (6, 11, "bravo", "Alpha ", " charlie.")
    assert _checked(listed[0]) == expected


SPLIT_ROWS: list[tuple[Any, ...]] = [
    # comment quote, context_before -> scene it lives on, checked half, cited half
    ("bravo", None, "old", ("current", 7, 12), None),
    ("delta", None, "new", ("current", 5, 10), (5, 10, "delta", "Ende ", " echo foxtrot welt.")),
    ("welt", "foxtrot ", "old", ("shifted", 29, 33), None),
    ("bruecke welt. Ende", None, "old", ("stale", None, None), None),
    (None, None, "old", (None, None, None), None),
]
STRANDED = ["foxtrot", "welt"]


async def _split_with_comments(client: AsyncClient) -> tuple[str, str, list[dict[str, Any]]]:
    """The split table's scene, split into its halves with its comments:
    (old scene id, new scene id, the comments as created, in table order)."""
    scene = await _create_scene(client, SPLIT_WHOLE)
    made: list[dict[str, Any]] = []
    for quote, before, *_ in SPLIT_ROWS:
        payload = {"body": "note", "quote": quote, "context_before": before}
        made.append(await _comment(client, scene["id"], payload))
    halves = await _split_post(
        client, scene["id"], title="Zweite", before=SPLIT_BEFORE, after=SPLIT_AFTER
    )
    return scene["id"], halves["created"]["id"], made


async def _rows_by_id(client: AsyncClient, *scene_ids: str) -> dict[str, dict[str, Any]]:
    return {row["id"]: row for scene_id in scene_ids for row in await _comments(client, scene_id)}


async def test_table_split_reanchors_each_comment() -> None:
    """Today's anchor of every comment of a split scene: where it lives, both halves."""
    async with _client() as client:
        old_id, new_id, made = await _split_with_comments(client)
        rows = await _rows_by_id(client, old_id, new_id)
    ids = {"old": old_id, "new": new_id}
    assert len(rows) == len(SPLIT_ROWS)
    for (quote, _before, where, checked, cited), before in zip(SPLIT_ROWS, made, strict=True):
        row = rows[before["id"]]
        assert row["scene_id"] == ids[where], quote
        _assert_anchor(quote, row, before, (checked, cited))


UNDONE: list[tuple[Any, ...]] = [
    # comment -> checked half after the undo, cited half where the undo rebaselines it
    ("first-half", ("current", 7, 12), None),
    (
        "second-half",
        ("current", 46, 51),
        (46, 51, "delta", "harlie bruecke welt.\n\nEnde welt ", "."),
    ),
    ("shared-second-occurrence", ("ambiguous", None, None), None),
    ("bridge", ("current", 21, 40), None),
    ("scene-level", (None, None, None), None),
    ("stranded-absent", ("stale", None, None), None),
    ("stranded-ambiguous", ("stale", None, None), None),
    ("successor-level", (None, None, None), None),
]


async def test_table_undo_split_reanchors_or_parks() -> None:
    """Today's anchor of every comment after an undo split: the split table's
    comments first, then the ones that stranded on the deleted scene."""
    async with _client() as client:
        scene_id, created_id, made = await _split_with_comments(client)
        for quote in [*STRANDED, None]:
            made.append(await _comment(client, created_id, {"body": "note", "quote": quote}))
        payload = await _undo_payload(client, scene_id, created_id, MERGED)
        assert (await _undo_post(client, scene_id, **payload)).status_code == 200
        rows = await _rows_by_id(client, scene_id)
    assert len(rows) == len(UNDONE)
    for (case, checked, cited), before in zip(UNDONE, made, strict=True):
        row = rows[before["id"]]
        assert row["scene_id"] == scene_id, case
        _assert_anchor(case, row, before, (checked, cited))


IMPORT_ROWS: list[tuple[Any, ...]] = [
    # comment quote -> index of the new scene it lives on, checked half, cited half
    ("bravo", 0, ("current", 6, 11), (6, 11, "bravo", "Gamma ", " hotel.")),
    ("echo", None, None, None),
    ("hotel", None, None, None),
    ("india", None, None, None),
    (None, None, None, None),
]


async def _revise(client: AsyncClient, novel_id: str, chapter_id: str) -> dict[str, Any]:
    """Import a revision that replaces the chapter's one scene with two."""
    archive = NovelArchive(
        title="Comments",
        chapters=[
            ChapterFile(
                title="One",
                position=0,
                body=REVISED,
                id=UUID(chapter_id),
                updated=datetime.now(UTC) + timedelta(days=1),
            )
        ],
        entities=[],
    )
    imported = await client.post(
        "/api/writing/novels/import",
        data={"novel_id": novel_id},
        files={"archive": ("revision.zip", zip_bytes(serialize_archive(archive)))},
    )
    assert imported.status_code == 201, imported.text
    return imported.json()


async def test_table_import_replace_rehomes_or_tallies() -> None:
    """Today's anchor of every comment of a chapter an import revises."""
    async with _client() as client:
        novel_id, chapter_id, scene = await _create_book(client, IMPORTED_FROM)
        made = [
            await _comment(client, scene["id"], {"body": "note", "quote": quote})
            for quote, *_ in IMPORT_ROWS
        ]
        report = await _revise(client, novel_id, chapter_id)
        scenes = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()
        rows = await _rows_by_id(client, *(new["id"] for new in scenes))
        # A comment that did not re-home sits on the dead scene id: no route
        # lists it, so its stored halves are read through the scoped repository,
        # which lists by user and scene and needs no living parent scene.
        async with Session() as session:
            scene_comments = SceneCommentRepository(session, LOCAL_USER_ID)
            stored = {
                str(row.id): SceneCommentRead.model_validate(row).model_dump(mode="json")
                for row in await scene_comments.list_for_scene(UUID(scene["id"]))
            }
    assert report["unanchored_comments"] == 4
    for (quote, index, checked, cited), before in zip(IMPORT_ROWS, made, strict=True):
        row = rows.get(before["id"]) or stored[before["id"]]
        assert row["scene_id"] == (scene["id"] if index is None else scenes[index]["id"]), quote
        _assert_anchor(quote, row, before, (checked, cited))


AnchorPath = Literal["create", "landed write", "split", "undo split", "import replace"]


@pytest.mark.parametrize("path", list(get_args(AnchorPath)))
async def test_every_anchor_path_goes_through_the_seam(
    monkeypatch: pytest.MonkeyPatch, path: AnchorPath
) -> None:
    """25a's red proof (the precedent is ``test_comment_free_scene_save_pays_no_resolution``
    above): once the pure seam exists, every path that resolves a passage anchor
    looks it up in the scenes module -- ``scene_anchors`` -- so a patched seam
    is paid. The set-up runs before the patch; only the path's own action
    runs against the boom."""
    import app.capabilities.writing.scenes as scenes_module

    def _boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("the anchor path did not go through the seam")

    async with _client() as client:
        novel_id, chapter_id, scene = await _create_book(client, SPLIT_WHOLE)
        scene_id = scene["id"]
        new: dict[str, Any] = {}
        if path != "create":
            await _comment(client, scene_id, {"body": "note", "quote": "bravo"})
        if path == "undo split":
            scene_id, new["id"], _made = await _split_with_comments(client)
        monkeypatch.setattr(scenes_module, "scene_anchors", _boom)
        with pytest.raises(AssertionError, match="seam"):
            match path:
                case "create":
                    await _comment(client, scene_id, {"body": "note", "quote": "delta"})
                case "landed write":
                    await _edit(client, scene_id, "Zero. " + SPLIT_WHOLE)
                case "split":
                    await _split_post(
                        client, scene_id, title="Zweite", before=SPLIT_BEFORE, after=SPLIT_AFTER
                    )
                case "undo split":
                    payload = await _undo_payload(client, scene_id, new["id"], MERGED)
                    await _undo_post(client, scene_id, **payload)
                case "import replace":
                    await _revise(client, novel_id, chapter_id)


AnchorAction = Callable[[dict[str, Any]], Awaitable[None]]


async def _comment_on(book: dict[str, Any], quote: str | None) -> None:
    await _comment(book["client"], book["scene_id"], {"body": "note", "quote": quote})


async def _create_passage(book: dict[str, Any]) -> None:
    await _comment_on(book, "bravo")


async def _create_note(book: dict[str, Any]) -> None:
    await _comment_on(book, None)


async def _two_more_comments(book: dict[str, Any]) -> None:
    for quote in ("delta", "charlie"):
        await _comment_on(book, quote)


async def _landed_write(book: dict[str, Any]) -> None:
    await _edit(book["client"], book["scene_id"], "Zero. " + SPLIT_WHOLE)


async def _landed_write_again(book: dict[str, Any]) -> None:
    await _edit(book["client"], book["scene_id"], "Noch ein Satz. Zero. " + SPLIT_WHOLE)


async def _split_scene(book: dict[str, Any]) -> None:
    halves = await _split_post(
        book["client"], book["scene_id"], title="Zweite", before=SPLIT_BEFORE, after=SPLIT_AFTER
    )
    book["created_id"] = halves["created"]["id"]


async def _stranded_comments(book: dict[str, Any]) -> None:
    for quote in (*STRANDED, None):
        await _comment(book["client"], book["created_id"], {"body": "note", "quote": quote})


async def _undo_split(book: dict[str, Any]) -> None:
    """Two batches on one text: the survivor's own passage comments are
    re-resolved against its body ``restored`` (``_reresolve_scene``), then the
    comments stranded on the deleted scene against ``merged_text`` -- the same
    value (``_undo_reanchor``)."""
    payload = await _undo_payload(book["client"], book["scene_id"], book["created_id"], MERGED)
    assert (await _undo_post(book["client"], book["scene_id"], **payload)).status_code == 200


async def _import_book(book: dict[str, Any]) -> None:
    novel_id, chapter_id, scene = await _create_book(book["client"], IMPORTED_FROM)
    for quote in ("bravo", "echo", "hotel"):
        await _comment(book["client"], scene["id"], {"body": "note", "quote": quote})
    book.update(novel_id=novel_id, chapter_id=chapter_id, scene_id=scene["id"])


async def _revise_book(book: dict[str, Any]) -> None:
    await _revise(book["client"], book["novel_id"], book["chapter_id"])


PROJECTION_STEPS: list[tuple[str, int, AnchorAction | None, AnchorAction]] = [
    # action -> projections it costs, one per resolution batch; a set-up runs uncounted first.
    # Counted on 2026-12-26 on the service before the seam existed; they must not rise.
    ("create one passage comment", 1, None, _create_passage),
    ("create a scene-level note", 0, None, _create_note),
    ("landed write, three passage comments", 1, _two_more_comments, _landed_write),
    ("landed write again, three passage comments", 1, None, _landed_write_again),
    ("split, three passage comments", 2, None, _split_scene),
    ("undo split: restored, then merged_text", 2, _stranded_comments, _undo_split),
    ("import replace, two new scenes", 2, _import_book, _revise_book),
]


async def test_table_projections_per_action(monkeypatch: pytest.MonkeyPatch) -> None:
    """The seam's cost, pinned: a text is projected once per resolution batch
    that resolves against it, never once per comment. A batch is one pass of
    comments against one text; the undo of a split has two on the same text,
    ``restored`` then ``merged_text``, when the survivor has passage comments."""
    import app.capabilities.writing.anchors as anchors_module

    projections: list[str] = []
    real = anchors_module.project_text

    def counting(*args: Any, **kwargs: Any) -> str:
        projections.append(args[0])
        return real(*args, **kwargs)

    monkeypatch.setattr(anchors_module, "project_text", counting)
    async with _client() as client:
        _novel_id, _chapter_id, scene = await _create_book(client, SPLIT_WHOLE)
        book: dict[str, Any] = {"client": client, "scene_id": scene["id"]}
        for case, expected, set_up, act in PROJECTION_STEPS:
            if set_up is not None:
                await set_up(book)
            projections.clear()
            await act(book)
            assert len(projections) == expected, (case, projections)
