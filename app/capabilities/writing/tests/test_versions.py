"""Scene versions: append-only snapshots, history order, restore (2.4 Task 2).

The contract under test is design section 6.1/6.2: one writer appends a version
of the live stored body, consecutive snapshots of unchanged text answer the
latest row instead of duplicating it, A-B-A is three history rows, and
restore is a compare-and-swap body write that appends a restore row and
moves no existing row. Every version answer is scoped to the owning user
and to the scene in the path; anything else is a 404.
"""

import asyncio
import hashlib
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.api.main import app
from app.capabilities.writing import scenes
from app.capabilities.writing.errors import NotFoundError
from app.capabilities.writing.models import SceneVersion
from app.capabilities.writing.repository import SceneVersionRepository
from app.capabilities.writing.service import WritingService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Chapter, Novel, Scene
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.interchange import ChapterFile, NovelArchive, serialize_archive, zip_bytes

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


async def test_version_list_projects_metadata_without_loading_text() -> None:
    """The history list loads metadata columns only: text is deferred on every
    row and the endpoint keeps its metadata-only payload and order."""
    async with _client() as client:
        scene = await _create_scene(client, ALPHA)
        first = await _snapshot(client, scene["id"], "alpha")
        await _edit(client, scene["id"], BRAVO)
        second = await _snapshot(client, scene["id"], "bravo")
        response = await client.get(f"/api/writing/scenes/{scene['id']}/versions")

    assert response.status_code == 200, response.text
    history = response.json()
    expected_keys = {
        "id",
        "scene_id",
        "novel_id",
        "kind",
        "label",
        "restored_from_version_id",
        "char_count",
        "content_hash",
        "created_at",
        "is_live",
    }
    assert [set(row) for row in history] == [expected_keys, expected_keys]
    assert [row["id"] for row in history] == [second["id"], first["id"]]
    assert [row["label"] for row in history] == ["bravo", "alpha"]
    assert [row["is_live"] for row in history] == [True, False]
    assert [row["char_count"] for row in history] == [len(BRAVO), len(ALPHA)]

    async with Session() as session:
        rows = await SceneVersionRepository(session, LOCAL_USER_ID).list_for_scene(
            UUID(scene["id"])
        )

    assert [str(row.id) for row in rows] == [second["id"], first["id"]]
    for row in rows:
        assert "text" in inspect(row).unloaded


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


async def test_restore_equal_body_with_different_latest_version_writes_nothing() -> None:
    async with _client() as client:
        scene = await _create_scene(client)
        first = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], BRAVO)
        await _snapshot(client, scene["id"])
        live = await _edit(client, scene["id"], ALPHA)
        before = await _history(client, scene["id"])

        response = await client.post(
            f"/api/writing/scenes/{scene['id']}/versions/{first['id']}/restore",
            json={"expected_version": live["body_version"]},
        )
        assert response.status_code == 200, response.text
        assert response.json()["body"] == ALPHA
        assert await _history(client, scene["id"]) == before


async def test_failed_restore_rolls_back_preserved_body_and_restore() -> None:
    from app.capabilities.writing.schemas import SceneRestore
    from app.capabilities.writing.service import WritingService

    class FailingRestore(WritingService):
        async def _reresolve_scene(self, scene: Scene) -> None:
            rows = list(
                await self.session.scalars(
                    self.scene_versions.query()
                    .where(SceneVersion.scene_id == scene.id)
                    .order_by(SceneVersion.created_at.desc(), SceneVersion.id.desc())
                )
            )
            assert [(row.kind, row.text) for row in rows] == [
                ("restore", ALPHA),
                ("manual", BRAVO),
                ("manual", ALPHA),
            ]
            raise RuntimeError("anchor resolution failed")

    async with _client() as client:
        scene = await _create_scene(client)
        first = await _snapshot(client, scene["id"])
        edited = await _edit(client, scene["id"], BRAVO)
        before = await _history(client, scene["id"])
        url = f"/api/writing/scenes/{scene['id']}"
        stored = (await client.get(url)).json()
        assert stored["body"] == BRAVO

        with pytest.raises(RuntimeError, match="anchor resolution failed"):
            async with Session() as session:
                service = FailingRestore(session, UUID("00000000-0000-0000-0000-000000000001"))
                await service.restore_scene_version(
                    UUID(scene["id"]),
                    UUID(first["id"]),
                    SceneRestore(expected_version=edited["body_version"]),
                )

        assert (await client.get(url)).json() == stored
        assert await _history(client, scene["id"]) == before


async def test_restore_preserves_autosaved_text() -> None:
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
        live = (await client.get(f"/api/writing/scenes/{scene['id']}")).json()
        assert live["body"] == ALPHA
        details = [await _detail(client, scene["id"], row["id"]) for row in history]
        assert [row["text"] for row in details] == [ALPHA, BRAVO, ALPHA]
        assert [row["kind"] for row in history] == ["restore", "manual", "manual"]
        assert history[0]["restored_from_version_id"] == only["id"]
        assert history[2]["id"] == only["id"]

        saved = next(row for row in details if row["text"] == BRAVO)
        recovered = await client.post(
            f"/api/writing/scenes/{scene['id']}/versions/{saved['id']}/restore",
            json={"expected_version": live["body_version"]},
        )
        assert recovered.status_code == 200, recovered.text
        assert (await client.get(f"/api/writing/scenes/{scene['id']}")).json()["body"] == BRAVO
        final = await _history(client, scene["id"])
        assert final[0]["restored_from_version_id"] == saved["id"]
        assert [row["id"] for row in final[1:]] == [row["id"] for row in history]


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


# --- Derived diff (2.4 Task 3, design 5.3A/6.2) -----------------------------
#
# The caps are pinned here against the largest scene fixture the tree
# already tests: 8 paragraphs of ~91 tokens each
# (test_scene_passages.py). The paragraph cap (1000) and the
# per-paragraph token cap (1000) sit an order of magnitude above it;
# a pair over the paragraph cap answers the honest too-large shape
# (no hunks, no counts), and a changed pair over the token cap answers
# word_pairs=None -- never a truncated diff.

DIFF_MAX_PARAGRAPHS = 1000
DIFF_MAX_PARAGRAPH_TOKENS = 1000


async def _diff(
    client: AsyncClient, scene_id: str, version_id: str, against: str
) -> dict[str, Any]:
    response = await client.get(
        f"/api/writing/scenes/{scene_id}/versions/{version_id}/diff",
        params={"against": against},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_diff_identical_one_equal_hunk() -> None:
    async with _client() as client:
        body = "Alpha one.\n\nAlpha two."
        scene = await _create_scene(client, body)
        version = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], version["id"], version["id"])

        assert diff["too_large"] is False
        assert diff["paragraphs_added"] == 0
        assert diff["paragraphs_removed"] == 0
        assert diff["hunks"] == [
            {
                "kind": "equal",
                "old_start": 0,
                "old_end": 2,
                "new_start": 0,
                "new_end": 2,
                "old_texts": ["Alpha one.", "Alpha two."],
                "new_texts": ["Alpha one.", "Alpha two."],
                "word_pairs": None,
            }
        ]


async def test_diff_paragraph_insert_delete() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "One.\n\nTwo.\n\nThree.")
        before = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], "One.\n\nInserted.\n\nTwo.")
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])

        assert diff["too_large"] is False
        assert diff["paragraphs_added"] == 1
        assert diff["paragraphs_removed"] == 1
        assert [(h["kind"], h["old_texts"], h["new_texts"]) for h in diff["hunks"]] == [
            ("equal", ["One."], ["One."]),
            ("insert", [], ["Inserted."]),
            ("equal", ["Two."], ["Two."]),
            ("delete", ["Three."], []),
        ]
        insert = diff["hunks"][1]
        assert (insert["old_start"], insert["old_end"]) == (1, 1)
        assert (insert["new_start"], insert["new_end"]) == (1, 2)
        assert insert["word_pairs"] is None
        delete = diff["hunks"][3]
        assert (delete["old_start"], delete["old_end"]) == (2, 3)
        assert (delete["new_start"], delete["new_end"]) == (3, 3)
        assert delete["word_pairs"] is None


async def test_diff_word_pairs_mark_only_changed_words() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "The quick brown fox jumps.")
        before = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], "The *swift* brown fox jumps.")
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])

        # A replaced paragraph counts as one removed and one added at
        # paragraph granularity; the word highlight inside it is finer.
        assert diff["paragraphs_added"] == 1
        assert diff["paragraphs_removed"] == 1
        assert len(diff["hunks"]) == 1
        hunk = diff["hunks"][0]
        assert hunk["kind"] == "replace"
        assert (hunk["old_start"], hunk["old_end"]) == (0, 1)
        assert (hunk["new_start"], hunk["new_end"]) == (0, 1)
        # The rendered stored text keeps its markers.
        assert hunk["old_texts"] == ["The quick brown fox jumps."]
        assert hunk["new_texts"] == ["The *swift* brown fox jumps."]
        # Word pairs are per paired paragraph; only the changed word's
        # pair differs, and it carries the stored (marked) tokens.
        assert hunk["word_pairs"] == [
            [
                {
                    "old": "The",
                    "new": "The",
                    "kind": "equal",
                    "old_sep_before": "",
                    "new_sep_before": "",
                },
                {
                    "old": "quick",
                    "new": "*swift*",
                    "kind": "replace",
                    "old_sep_before": " ",
                    "new_sep_before": " ",
                },
                {
                    "old": "brown",
                    "new": "brown",
                    "kind": "equal",
                    "old_sep_before": " ",
                    "new_sep_before": " ",
                },
                {
                    "old": "fox",
                    "new": "fox",
                    "kind": "equal",
                    "old_sep_before": " ",
                    "new_sep_before": " ",
                },
                {
                    "old": "jumps.",
                    "new": "jumps.",
                    "kind": "equal",
                    "old_sep_before": " ",
                    "new_sep_before": " ",
                },
            ]
        ]
        # Marked by the normal-form kind, never by stored equality.
        changed = [p for p in hunk["word_pairs"][0] if p["kind"] != "equal"]
        assert [(p["old"], p["new"]) for p in changed] == [("quick", "*swift*")]


async def test_diff_marker_only_change_is_equal() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "The quick brown fox.")
        before = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], "The *quick* **brown** fox.")
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])

        # Comparison is in the normal form: markers alone are no hunk.
        # The rendered stored texts still differ by their markers.
        assert diff["paragraphs_added"] == 0
        assert diff["paragraphs_removed"] == 0
        assert len(diff["hunks"]) == 1
        hunk = diff["hunks"][0]
        assert hunk["kind"] == "equal"
        assert hunk["old_texts"] == ["The quick brown fox."]
        assert hunk["new_texts"] == ["The *quick* **brown** fox."]
        assert hunk["word_pairs"] is None


async def test_diff_empty_vs_filled() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "")
        empty = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], "Filled text here.")
        filled = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], empty["id"], filled["id"])

        assert diff["too_large"] is False
        assert diff["paragraphs_added"] == 1
        assert diff["paragraphs_removed"] == 0
        assert diff["hunks"] == [
            {
                "kind": "insert",
                "old_start": 0,
                "old_end": 0,
                "new_start": 0,
                "new_end": 1,
                "old_texts": [],
                "new_texts": ["Filled text here."],
                "word_pairs": None,
            }
        ]

        reverse = await _diff(client, scene["id"], filled["id"], empty["id"])
        assert reverse["paragraphs_added"] == 0
        assert reverse["paragraphs_removed"] == 1
        assert reverse["hunks"][0]["kind"] == "delete"
        assert reverse["hunks"][0]["old_texts"] == ["Filled text here."]
        assert reverse["hunks"][0]["new_texts"] == []


async def test_diff_over_paragraph_cap_too_large_shape() -> None:
    async with _client() as client:
        paragraphs = [f"Paragraph {index}." for index in range(DIFF_MAX_PARAGRAPHS + 1)]
        scene = await _create_scene(client, "\n\n".join(paragraphs))
        before = await _snapshot(client, scene["id"])
        paragraphs[0] = "Paragraph changed."
        await _edit(client, scene["id"], "\n\n".join(paragraphs))
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])

        # Over the cap the answer refuses honestly: no hunks, no counts,
        # never a truncated diff dressed as a whole one.
        assert diff == {
            "hunks": [],
            "paragraphs_added": None,
            "paragraphs_removed": None,
            "too_large": True,
        }


async def test_diff_over_token_cap_word_pairs_null() -> None:
    async with _client() as client:
        old_tokens = ["word"] * DIFF_MAX_PARAGRAPH_TOKENS + ["end"]
        scene = await _create_scene(client, " ".join(old_tokens))
        before = await _snapshot(client, scene["id"])
        new_tokens = ["word"] * DIFF_MAX_PARAGRAPH_TOKENS + ["finish"]
        await _edit(client, scene["id"], " ".join(new_tokens))
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])

        assert diff["too_large"] is False
        assert len(diff["hunks"]) == 1
        hunk = diff["hunks"][0]
        assert hunk["kind"] == "replace"
        # Over the per-paragraph token cap the hunk stays an honest
        # paragraph-level replace: word_pairs is null, not partial.
        assert hunk["word_pairs"] is None
        assert hunk["old_texts"] == [" ".join(old_tokens)]
        assert hunk["new_texts"] == [" ".join(new_tokens)]


async def test_diff_against_live_uses_saved_body() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "Saved alpha text.")
        version = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], "Saved bravo text.")
        history_before = await _history(client, scene["id"])

        diff = await _diff(client, scene["id"], version["id"], "live")

        assert diff["too_large"] is False
        assert len(diff["hunks"]) == 1
        hunk = diff["hunks"][0]
        assert hunk["kind"] == "replace"
        assert hunk["old_texts"] == ["Saved alpha text."]
        assert hunk["new_texts"] == ["Saved bravo text."]
        assert hunk["word_pairs"] == [
            [
                {
                    "old": "Saved",
                    "new": "Saved",
                    "kind": "equal",
                    "old_sep_before": "",
                    "new_sep_before": "",
                },
                {
                    "old": "alpha",
                    "new": "bravo",
                    "kind": "replace",
                    "old_sep_before": " ",
                    "new_sep_before": " ",
                },
                {
                    "old": "text.",
                    "new": "text.",
                    "kind": "equal",
                    "old_sep_before": " ",
                    "new_sep_before": " ",
                },
            ]
        ]
        # The read is derived: it writes nothing and flushes nothing.
        assert await _history(client, scene["id"]) == history_before
        live = await client.get(f"/api/writing/scenes/{scene['id']}")
        assert live.json()["body"] == "Saved bravo text."


async def test_diff_wrong_scene_or_version_404() -> None:
    async with _client() as client:
        scene = await _create_scene(client, ALPHA)
        version = await _snapshot(client, scene["id"])
        other = await _create_scene(client, BRAVO)

        wrong_scene = await client.get(
            f"/api/writing/scenes/{other['id']}/versions/{version['id']}/diff",
            params={"against": "live"},
        )
        assert wrong_scene.status_code == 404

        wrong_version = await client.get(
            f"/api/writing/scenes/{scene['id']}/versions/{uuid4()}/diff",
            params={"against": "live"},
        )
        assert wrong_version.status_code == 404

        wrong_against = await client.get(
            f"/api/writing/scenes/{scene['id']}/versions/{version['id']}/diff",
            params={"against": str(uuid4())},
        )
        assert wrong_against.status_code == 404

        foreign_id = await _seed_foreign_version(UUID(scene["id"]))
        foreign = await client.get(
            f"/api/writing/scenes/{scene['id']}/versions/{foreign_id}/diff",
            params={"against": "live"},
        )
        assert foreign.status_code == 404


async def test_diff_marker_growth_only_softly_marked() -> None:
    """A marker moved by inserted words marks only the insertion.

    The normal-form diff decides ``kind``: goodbye is equal on both
    sides (stored ``goodbye*`` vs ``goodbye`` differs only by the
    closing marker the insertion displaced), softly is the insert.
    """
    async with _client() as client:
        scene = await _create_scene(client, "*She said goodbye*")
        before = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], "*She said goodbye softly*")
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])
        hunk = diff["hunks"][0]
        assert hunk["kind"] == "replace"
        assert hunk["word_pairs"] == [
            [
                {
                    "old": "*She",
                    "new": "*She",
                    "kind": "equal",
                    "old_sep_before": "",
                    "new_sep_before": "",
                },
                {
                    "old": "said",
                    "new": "said",
                    "kind": "equal",
                    "old_sep_before": " ",
                    "new_sep_before": " ",
                },
                {
                    "old": "goodbye*",
                    "new": "goodbye",
                    "kind": "equal",
                    "old_sep_before": " ",
                    "new_sep_before": " ",
                },
                {
                    "old": "",
                    "new": "softly*",
                    "kind": "insert",
                    "old_sep_before": "",
                    "new_sep_before": " ",
                },
            ]
        ]
        pairs = hunk["word_pairs"][0]
        marked_old = [p["old"] for p in pairs if p["kind"] != "equal" and p["old"]]
        marked_new = [p["new"] for p in pairs if p["kind"] != "equal" and p["new"]]
        assert marked_old == []
        assert marked_new == ["softly*"]


async def test_diff_emphasis_change_marks_pair_not_neighbours() -> None:
    async with _client() as client:
        scene = await _create_scene(client, "He *loved* the rain.")
        before = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], "He *adored* the *rain*.")
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])
        pairs = diff["hunks"][0]["word_pairs"][0]
        assert [(p["old"], p["new"], p["kind"]) for p in pairs] == [
            ("He", "He", "equal"),
            ("*loved*", "*adored*", "replace"),
            ("the", "the", "equal"),
            ("rain.", "*rain*.", "equal"),
        ]


async def test_diff_replace_unequal_run_word_pairs_null() -> None:
    """A 2->3 replace run (interior insert inside a change) has no
    honest position pairing: word_pairs null for the whole hunk."""
    async with _client() as client:
        scene = await _create_scene(client, "Alpha red fox runs.\n\nBravo blue hen lays.")
        before = await _snapshot(client, scene["id"])
        await _edit(
            client,
            scene["id"],
            "Alpha crimson fox runs.\n\nInserted middle para.\n\nBravo azure hen lays.",
        )
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])
        assert len(diff["hunks"]) == 1
        hunk = diff["hunks"][0]
        assert hunk["kind"] == "replace"
        assert hunk["old_texts"] == ["Alpha red fox runs.", "Bravo blue hen lays."]
        assert hunk["new_texts"] == [
            "Alpha crimson fox runs.",
            "Inserted middle para.",
            "Bravo azure hen lays.",
        ]
        assert hunk["word_pairs"] is None


async def test_diff_dissimilar_pair_word_pairs_null() -> None:
    """Two unrelated paragraphs position-paired by a replace run are
    below the similarity threshold (0.35): no invented word diff."""
    async with _client() as client:
        scene = await _create_scene(client, "Cats sleep quietly all day long.")
        before = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], "Quantum zebras orbit Jupiter silently tonight.")
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])
        hunk = diff["hunks"][0]
        assert hunk["kind"] == "replace"
        assert hunk["word_pairs"] is None


async def test_diff_largest_fixture_shape_under_caps_full_pairs() -> None:
    """The largest scene shape the tree tests (8 paragraphs x ~92
    tokens, test_scene_passages) diffs with full word pairs, well
    under both caps and the cumulative budget."""
    async with _client() as client:
        paragraphs = [f"Absatz {index}. " + "Wort " * 90 for index in range(8)]
        scene = await _create_scene(client, "\n\n".join(paragraphs))
        before = await _snapshot(client, scene["id"])
        paragraphs[0] = "Absatz 0. Changed " + "Wort " * 89
        await _edit(client, scene["id"], "\n\n".join(paragraphs))
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])
        assert diff["too_large"] is False
        assert [h["kind"] for h in diff["hunks"]] == ["replace", "equal"]
        pairs = diff["hunks"][0]["word_pairs"]
        assert pairs is not None
        assert len(pairs) == 1
        # 92 tokens a side; the matcher aligns the one-word change as
        # an insert plus a delete, so the pair list runs one long.
        assert len(pairs[0]) == 93
        changed = [(p["old"], p["new"], p["kind"]) for p in pairs[0] if p["kind"] != "equal"]
        assert changed == [("", "Changed", "insert"), ("Wort", "", "delete")]


async def test_diff_paragraph_cap_boundary_1000_still_compares() -> None:
    async with _client() as client:
        paragraphs = [f"Paragraph {index}." for index in range(1000)]
        scene = await _create_scene(client, "\n\n".join(paragraphs))
        before = await _snapshot(client, scene["id"])
        paragraphs[999] = "Paragraph changed."
        await _edit(client, scene["id"], "\n\n".join(paragraphs))
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])
        assert diff["too_large"] is False
        assert diff["hunks"][-1]["kind"] == "replace"
        assert diff["hunks"][-1]["word_pairs"] is not None


async def test_diff_token_cap_boundary_1000_still_highlighted() -> None:
    async with _client() as client:
        old_tokens = ["word"] * 999 + ["end"]
        scene = await _create_scene(client, " ".join(old_tokens))
        before = await _snapshot(client, scene["id"])
        new_tokens = ["word"] * 999 + ["finish"]
        await _edit(client, scene["id"], " ".join(new_tokens))
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])
        hunk = diff["hunks"][0]
        assert hunk["kind"] == "replace"
        assert hunk["word_pairs"] is not None
        assert len(hunk["word_pairs"][0]) == 1000
        assert hunk["word_pairs"][0][-1] == {
            "old": "end",
            "new": "finish",
            "kind": "replace",
            "old_sep_before": " ",
            "new_sep_before": " ",
        }


async def test_diff_word_budget_exhausts_later_hunks_null() -> None:
    """Ten changed paragraphs of 600 tokens each (1200 budget cost per
    pair) against the 10000 cumulative budget: eight hunks highlight,
    the rest and every later replace read word_pairs null."""
    async with _client() as client:
        old_paras: list[str] = []
        new_paras: list[str] = []
        for index in range(10):
            old_paras.append(" ".join(["word"] * 599 + [f"old{index}"]))
            new_paras.append(" ".join(["word"] * 599 + [f"new{index}"]))
            if index < 9:
                old_paras.append(f"Separator {index} stays.")
                new_paras.append(f"Separator {index} stays.")
        scene = await _create_scene(client, "\n\n".join(old_paras))
        before = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], "\n\n".join(new_paras))
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])
        replaces = [h for h in diff["hunks"] if h["kind"] == "replace"]
        assert len(replaces) == 10
        assert all(h["word_pairs"] is not None for h in replaces[:8])
        assert all(h["word_pairs"] is None for h in replaces[8:])


async def test_diff_word_pairs_preserve_hard_break_separator() -> None:
    """A hard break inside a highlighted paragraph rides the pair's
    separator: the stored whitespace before the changed token is the
    break itself, and sep+token spans rebuild both stored texts."""
    async with _client() as client:
        scene = await _create_scene(client, "She said\ngoodbye softly now.")
        before = await _snapshot(client, scene["id"])
        await _edit(client, scene["id"], "She said\ngoodbye loudly now.")
        after = await _snapshot(client, scene["id"])

        diff = await _diff(client, scene["id"], before["id"], after["id"])
        hunk = diff["hunks"][0]
        pairs = hunk["word_pairs"][0]
        assert [(p["old"], p["new"], p["kind"]) for p in pairs] == [
            ("She", "She", "equal"),
            ("said", "said", "equal"),
            ("goodbye", "goodbye", "equal"),
            ("softly", "loudly", "replace"),
            ("now.", "now.", "equal"),
        ]
        # The break rides the separator of the token that follows it.
        after_break = next(p for p in pairs if p["old"] == "goodbye")
        assert after_break["old_sep_before"] == "\n"
        assert after_break["new_sep_before"] == "\n"
        rebuilt_old = "".join(p["old_sep_before"] + p["old"] for p in pairs if p["old"])
        rebuilt_new = "".join(p["new_sep_before"] + p["new"] for p in pairs if p["new"])
        assert rebuilt_old == hunk["old_texts"][0]
        assert rebuilt_new == hunk["new_texts"][0]


async def _comment(client: AsyncClient, scene_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    response = await client.post(f"/api/writing/scenes/{scene_id}/comments", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def _comments(client: AsyncClient, scene_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/writing/scenes/{scene_id}/comments")
    assert response.status_code == 200, response.text
    return response.json()


async def test_restore_reresolves_anchor_to_current() -> None:
    """Design 6.3/6.6: a landed restore re-resolves anchors in its own
    transaction -- a passage the edit shifted answers current again at
    the cited offsets once its text is back, beside the restore row."""
    async with _client() as client:
        scene = await _create_scene(client, ALPHA)
        created = await _comment(
            client,
            scene["id"],
            {
                "body": "note",
                "quote": "scene text",
                "context_before": "Alpha ",
                "context_after": ".",
            },
        )
        cited_id = created["scene_version_id"]
        edited = await _edit(client, scene["id"], "Zero. " + ALPHA)
        shifted = (await _comments(client, scene["id"]))[0]
        assert shifted["anchor_state"] == "shifted", shifted

        restored = await client.post(
            f"/api/writing/scenes/{scene['id']}/versions/{cited_id}/restore",
            json={"expected_version": edited["body_version"]},
        )
        assert restored.status_code == 200, restored.text
        row = (await _comments(client, scene["id"]))[0]
        history = await _history(client, scene["id"])

    assert row["anchor_state"] == "current"
    assert row["checked_start_n"] == created["start_n"]
    assert row["checked_end_n"] == created["end_n"]
    assert row["scene_version_id"] == cited_id
    assert history[0]["kind"] == "restore"
    assert history[0]["restored_from_version_id"] == cited_id


async def test_restore_without_expected_version_writes_over_concurrent_body() -> None:
    # F3 (PR #1435): the restore service reads the scene into its
    # identity map before taking the book lock; a concurrent commit
    # landing in between must not be silently skipped by an A->A
    # assignment that emits no UPDATE. The restore refreshes under
    # the lock, so the explicit overwrite (no expected_version)
    # really writes the target over the concurrent body.
    from app.capabilities.writing.schemas import SceneRestore
    from app.capabilities.writing.service import WritingService
    from app.kernel.contracts.novel import Scene

    async with _client() as client:
        scene = await _create_scene(client, ALPHA)
        version = await _snapshot(client, scene["id"])
        scene_id = UUID(scene["id"])

        async with Session() as s1:
            svc1 = WritingService(s1, UUID("00000000-0000-0000-0000-000000000001"))
            loaded = await svc1.get_scene(scene_id)
            assert loaded is not None and loaded.body == ALPHA
            owner_id = loaded.user_id
            svc1 = WritingService(s1, owner_id)
            async with Session() as s2:
                concurrent = await s2.get(Scene, scene_id)
                assert concurrent is not None
                concurrent.body = BRAVO
                await s2.commit()
            await svc1.restore_scene_version(
                scene_id, UUID(version["id"]), SceneRestore(expected_version=None)
            )

        after = (await client.get(f"/api/writing/scenes/{scene_id}")).json()
        assert after["body"] == ALPHA
        history = await _history(client, scene["id"])
        assert [row["kind"] for row in history] == ["restore", "manual", "manual"]
        assert history[0]["restored_from_version_id"] == version["id"]
        assert (await _detail(client, scene["id"], history[1]["id"]))["text"] == BRAVO
        assert history[2]["id"] == version["id"]


async def test_the_recovery_apply_preserves_the_replaced_text() -> None:
    """The recovery apply is its own endpoint: the replaced text keeps its
    version in the write's own transaction — the snapshot-first contract the
    design promises the recovery reader."""
    async with _client() as client:
        scene = await _create_scene(client)
        stamp = (await client.get(f"/api/writing/scenes/{scene['id']}")).json()["body_version"]
        response = await client.post(
            f"/api/writing/scenes/{scene['id']}/recovery-apply",
            json={"body": BRAVO, "expected_version": stamp},
        )
        assert response.status_code == 200, response.text
        history = await _history(client, scene["id"])
        alpha_hash = hashlib.sha256(ALPHA.encode()).hexdigest()
        preserved = [row for row in history if row["content_hash"] == alpha_hash]
        assert preserved, history
        assert preserved[0]["kind"] == "manual"
        detail = await _detail(client, scene["id"], preserved[0]["id"])
        assert detail["text"] == ALPHA
        assert response.json()["body"] == BRAVO


async def test_a_conflicted_recovery_apply_writes_nothing() -> None:
    """A moved stamp refuses the recovery apply whole: no text, no version
    row — the CAS writes nothing, the preservation writes nothing."""
    async with _client() as client:
        scene = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene['id']}/recovery-apply",
            json={"body": BRAVO, "expected_version": "moved-stamp"},
        )
        assert response.status_code == 409
        assert (await _history(client, scene["id"])) == []
        body = (await client.get(f"/api/writing/scenes/{scene['id']}")).json()["body"]
        assert body == ALPHA


async def test_the_recovery_apply_without_stamp_overwrites_and_preserves() -> None:
    """Absent expected_version is the explicit overwrite the conflict face
    offers: the apply lands and still preserves the replaced prose."""
    async with _client() as client:
        scene = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene['id']}/recovery-apply", json={"body": BRAVO}
        )
        assert response.status_code == 200, response.text
        history = await _history(client, scene["id"])
        assert [row["kind"] for row in history] == ["manual"]
        assert (await _detail(client, scene["id"], history[0]["id"]))["text"] == ALPHA
        assert response.json()["body"] == BRAVO


async def test_an_ordinary_body_write_writes_no_version_row() -> None:
    """An ordinary body write stays the autosave's write: no version row —
    the preservation belongs to the recovery apply alone, never to a side
    effect of every body write."""
    async with _client() as client:
        scene = await _create_scene(client)
        response = await client.put(f"/api/writing/scenes/{scene['id']}", json={"body": BRAVO})
        assert response.status_code == 200, response.text
        assert (await _history(client, scene["id"])) == []
        assert response.json()["body"] == BRAVO


async def test_an_ordinary_put_carrying_preserve_replaced_is_refused() -> None:
    """The old opt-in on the ordinary PUT is refused before any prose or
    history changes — an old server's silence must never be mistaken for a
    preserving apply."""
    async with _client() as client:
        scene = await _create_scene(client)
        response = await client.put(
            f"/api/writing/scenes/{scene['id']}",
            json={"body": BRAVO, "preserve_replaced": True},
        )
        assert 400 <= response.status_code < 500, response.text
        assert (await _history(client, scene["id"])) == []
        body = (await client.get(f"/api/writing/scenes/{scene['id']}")).json()["body"]
        assert body == ALPHA


async def test_an_ordinary_put_ignores_other_unknown_fields() -> None:
    """An unknown extension field on the ordinary PUT is ignored, the
    merge-base contract: only the retired recovery marker is refused by
    name, never every extension field."""
    async with _client() as client:
        scene = await _create_scene(client)
        response = await client.put(
            f"/api/writing/scenes/{scene['id']}",
            json={"body": BRAVO, "recovery_apply": True},
        )
        assert response.status_code == 200, response.text
        assert response.json()["body"] == BRAVO
        body = (await client.get(f"/api/writing/scenes/{scene['id']}")).json()["body"]
        assert body == BRAVO


async def test_the_recovery_apply_writes_no_version_for_an_unchanged_body() -> None:
    """A recovery apply that stores the identical text replaces nothing and
    writes no version row of the body onto itself."""
    async with _client() as client:
        scene = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene['id']}/recovery-apply", json={"body": ALPHA}
        )
        assert response.status_code == 200, response.text
        assert (await _history(client, scene["id"])) == []
        assert response.json()["body"] == ALPHA


async def test_the_recovery_apply_deduplicates_the_already_latest_replaced_text() -> None:
    """The replaced text keeps one version: when the outgoing body is
    already the latest snapshot — the restore pattern's fresh row — the
    apply writes no second row of the same text."""
    async with _client() as client:
        scene = await _create_scene(client)
        gamma = "Gamma lands over bravo."
        first = await client.post(
            f"/api/writing/scenes/{scene['id']}/recovery-apply", json={"body": BRAVO}
        )
        assert first.status_code == 200, first.text
        # The snapshot makes BRAVO the latest manual row while BRAVO is
        # also the stored body the next apply replaces.
        await _snapshot(client, scene["id"])
        second = await client.post(
            f"/api/writing/scenes/{scene['id']}/recovery-apply", json={"body": gamma}
        )
        assert second.status_code == 200, second.text
        history = await _history(client, scene["id"])
        assert [row["kind"] for row in history] == ["manual", "manual"]
        assert (await _detail(client, scene["id"], history[0]["id"]))["text"] == BRAVO
        assert (await _detail(client, scene["id"], history[1]["id"]))["text"] == ALPHA
        assert second.json()["body"] == gamma


async def test_the_recovery_apply_names_its_cleanup_and_activity_like_an_edit() -> None:
    """The apply is one edit: the daily word delta and the word count follow
    the stored body, and an absent scene is the 404 an ordinary edit
    answers."""
    async with _client() as client:
        scene = await _create_scene(client)
        response = await client.post(
            f"/api/writing/scenes/{scene['id']}/recovery-apply",
            json={"body": "Ein längerer geretteter Text mit mehr Wörtern."},
        )
        assert response.status_code == 200, response.text
        assert response.json()["word_count"] == 7
        missing = await client.post(
            f"/api/writing/scenes/{uuid4()}/recovery-apply", json={"body": BRAVO}
        )
        assert missing.status_code == 404


@pytest.mark.parametrize(
    ("operation", "stored", "target", "counts"),
    [
        pytest.param("save", ALPHA, BRAVO, [3, 5], id="save"),
        pytest.param("recovery-apply", ALPHA, BRAVO, [3, 5], id="recovery-apply"),
        pytest.param("restore", BRAVO, ALPHA, [5, 3], id="restore"),
    ],
)
async def test_every_body_write_compares_through_the_seam(
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    stored: str,
    target: str,
    counts: list[int],
) -> None:
    """A save, a recovery apply and a version restore each ask the compare seam
    (``scene_compare``) for the stamp verdict and then the word delta: the
    symbols the ``scenes`` module binds are patched there, and each write is
    seen asking once, in that order, with the carried stamp and the stored prose."""
    real_stamp_moved, real_word_delta = scenes.stamp_moved, scenes.word_delta
    seen: list[tuple[object, ...]] = []

    def stamp_moved(expected: str | None, old_body: str, *, body_written: bool = True) -> bool:
        seen.append(("stamp_moved", expected, old_body, body_written))
        return real_stamp_moved(expected, old_body, body_written=body_written)

    def word_delta(counts: list[int] | None) -> int:
        seen.append(("word_delta", counts))
        return real_word_delta(counts)

    async with _client() as client:
        scene = await _create_scene(client)
        version: dict[str, Any] = {}
        if operation == "restore":
            version = await _snapshot(client, scene["id"])
            scene = await _edit(client, scene["id"], stored)
        stamp = scene["body_version"]
        monkeypatch.setattr(scenes, "stamp_moved", stamp_moved)
        monkeypatch.setattr(scenes, "word_delta", word_delta)
        route = f"/api/writing/scenes/{scene['id']}"
        if operation == "save":
            response = await client.put(route, json={"body": target, "expected_version": stamp})
        elif operation == "recovery-apply":
            response = await client.post(
                f"{route}/recovery-apply", json={"body": target, "expected_version": stamp}
            )
        else:
            response = await client.post(
                f"{route}/versions/{version['id']}/restore", json={"expected_version": stamp}
            )
        assert response.status_code == 200, response.text
        assert response.json()["body"] == target
        assert seen == [("stamp_moved", stamp, stored, True), ("word_delta", counts)]


DISPLACED_KEYS = {
    "id",
    "import_id",
    "source_scene_id",
    "title",
    "chapter_id",
    "chapter_title",
    "position",
    "char_count",
    "content_hash",
    "created_at",
}


def _future_updated() -> datetime:
    return datetime.now(UTC) + timedelta(days=1)


def _replace_archive(
    chapter_id: str,
    sections: list[tuple[str, str]],
    *,
    chapter_title: str = "One",
) -> bytes:
    body = "\n\n".join(f"## {title}\n\n{text}" for title, text in sections)
    archive = NovelArchive(
        title="Versions",
        chapters=[
            ChapterFile(
                title=chapter_title,
                position=0,
                body=body,
                id=UUID(chapter_id),
                updated=_future_updated(),
            )
        ],
        entities=[],
    )
    return zip_bytes(serialize_archive(archive))


async def _create_displaced_book(
    client: AsyncClient, *, title: str = "Displaced"
) -> tuple[str, str]:
    novel = await client.post("/api/writing/novels", json={"title": title})
    assert novel.status_code == 201, novel.text
    novel_id = novel.json()["id"]
    chapter = await client.post(
        f"/api/writing/novels/{novel_id}/chapters", json={"title": "Quelle"}
    )
    assert chapter.status_code == 201, chapter.text
    return novel_id, chapter.json()["id"]


async def _create_displaced_scene(
    client: AsyncClient, chapter_id: str, title: str, body: str
) -> dict[str, Any]:
    response = await client.post(
        f"/api/writing/chapters/{chapter_id}/scenes",
        json={"title": title, "body": body},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _import_replacement(
    client: AsyncClient,
    novel_id: str,
    chapter_id: str,
    sections: list[tuple[str, str]],
    *,
    chapter_title: str = "Quelle",
) -> None:
    response = await client.post(
        "/api/writing/novels/import",
        data={"novel_id": novel_id},
        files={
            "archive": (
                "replacement.zip",
                _replace_archive(chapter_id, sections, chapter_title=chapter_title),
            )
        },
    )
    assert response.status_code == 201, response.text


async def _displaced_list(client: AsyncClient, novel_id: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/writing/novels/{novel_id}/displaced-scenes")
    assert response.status_code == 200, response.text
    return response.json()


async def _backend_waits_on_lock(pid: int, task: asyncio.Task[Any]) -> bool:
    async with Session() as probe:
        for _ in range(500):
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


async def test_replacing_import_rescues_live_scenes_and_restores_exact_text() -> None:
    first_body = "Autosave B über die Brücke.\n\nZweiter Absatz: äöü."
    second_body = "Szene C bleibt.\n\nNoch ein Absatz."
    async with _client() as client:
        novel_id, source_chapter_id = await _create_displaced_book(client)
        target_chapter = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ziel"}
        )
        assert target_chapter.status_code == 201, target_chapter.text
        target_chapter_id = target_chapter.json()["id"]
        existing_target = await _create_displaced_scene(
            client, target_chapter_id, "Bestand", "Bestehend."
        )
        first = await _create_displaced_scene(
            client, source_chapter_id, "Erste Szene", "Manual A.\n\nBleibt nicht."
        )
        snapshot = await _snapshot(client, first["id"], "manual")
        autosaved = await _edit(client, first["id"], first_body)
        assert autosaved["body"] == first_body
        first_history = await _history(client, first["id"])
        assert [row["id"] for row in first_history] == [snapshot["id"]]
        assert first_history[0]["is_live"] is False
        second = await _create_displaced_scene(
            client, source_chapter_id, "Zweite Szene", second_body
        )
        assert await _history(client, second["id"]) == []

        await _import_replacement(
            client,
            novel_id,
            source_chapter_id,
            [
                ("Neu eins", "Importierter Text eins.\n\nAbsatz."),
                ("Neu zwei", "Importierter Text zwei."),
            ],
            chapter_title="Quelle neu",
        )
        new_scenes = (await client.get(f"/api/writing/chapters/{source_chapter_id}/scenes")).json()
        assert len(new_scenes) == 2
        assert {scene["id"] for scene in new_scenes}.isdisjoint({first["id"], second["id"]})
        assert (await client.get(f"/api/writing/scenes/{first['id']}")).status_code == 404
        assert (await client.get(f"/api/writing/scenes/{second['id']}")).status_code == 404
        listed = await _displaced_list(client, novel_id)
        assert len(listed) == 2
        assert [row["position"] for row in listed] == [1, 2]
        for row in listed:
            assert set(row) == DISPLACED_KEYS
        by_source = {row["source_scene_id"]: row for row in listed}
        first_row = by_source[first["id"]]
        second_row = by_source[second["id"]]
        assert first_row["import_id"] == second_row["import_id"]
        assert first_row["import_id"] is not None
        assert first_row["title"] == "Erste Szene"
        assert second_row["title"] == "Zweite Szene"
        assert first_row["chapter_id"] == source_chapter_id
        assert first_row["chapter_title"] == "Quelle"
        assert first_row["char_count"] == len(first_body)
        assert first_row["content_hash"] == hashlib.sha256(first_body.encode()).hexdigest()
        assert second_row["char_count"] == len(second_body)
        assert second_row["content_hash"] == hashlib.sha256(second_body.encode()).hexdigest()

        detail_b = await client.get(
            f"/api/writing/novels/{novel_id}/displaced-scenes/{first_row['id']}"
        )
        assert detail_b.status_code == 200, detail_b.text
        assert set(detail_b.json()) == DISPLACED_KEYS | {"text"}
        assert detail_b.json()["text"] == first_body
        detail_c = await client.get(
            f"/api/writing/novels/{novel_id}/displaced-scenes/{second_row['id']}"
        )
        assert detail_c.status_code == 200, detail_c.text
        assert detail_c.json()["text"] == second_body

        async with Session() as session:
            await session.execute(
                text("UPDATE novels SET updated_at = '2000-01-01T00:00:00+00:00' WHERE id = :id"),
                {"id": UUID(novel_id)},
            )
            before_words = await session.scalar(
                text("SELECT COALESCE(SUM(words), 0) FROM daily_words WHERE novel_id = :id"),
                {"id": UUID(novel_id)},
            )
            await session.commit()

        restored_b = await client.post(
            f"/api/writing/novels/{novel_id}/displaced-scenes/{first_row['id']}/restore",
            json={"chapter_id": target_chapter_id},
        )
        assert restored_b.status_code == 201, restored_b.text
        rb = restored_b.json()
        assert rb["title"] == "Erste Szene"
        assert rb["body"] == first_body
        assert rb["chapter_id"] == target_chapter_id
        assert rb["position"] == 2
        assert rb["word_count"] == len(first_body.split())
        assert rb["body_version"] == hashlib.sha256(first_body.encode()).hexdigest()

        restored_c = await client.post(
            f"/api/writing/novels/{novel_id}/displaced-scenes/{second_row['id']}/restore",
            json={"chapter_id": target_chapter_id},
        )
        assert restored_c.status_code == 201, restored_c.text
        rc = restored_c.json()
        assert rc["title"] == "Zweite Szene"
        assert rc["body"] == second_body
        assert rc["position"] == 3

        target_scenes = (
            await client.get(f"/api/writing/chapters/{target_chapter_id}/scenes")
        ).json()
        assert [scene["id"] for scene in target_scenes] == [
            existing_target["id"],
            rb["id"],
            rc["id"],
        ]
        assert [scene["body"] for scene in target_scenes] == [
            "Bestehend.",
            first_body,
            second_body,
        ]
        after_new = (await client.get(f"/api/writing/chapters/{source_chapter_id}/scenes")).json()
        assert after_new == new_scenes
        assert await _displaced_list(client, novel_id) == listed

        async with Session() as session:
            after_words = await session.scalar(
                text("SELECT COALESCE(SUM(words), 0) FROM daily_words WHERE novel_id = :id"),
                {"id": UUID(novel_id)},
            )
            updated_at = await session.scalar(
                text("SELECT updated_at FROM novels WHERE id = :id"),
                {"id": UUID(novel_id)},
            )
        assert after_words - before_words == len(first_body.split()) + len(second_body.split())
        assert updated_at.year > 2000


async def test_import_reuses_unassigned_snapshot_and_writes_one_row_per_scene() -> None:
    first_body = "Wieder da.\n\nAbsatz zwei."
    second_body = "Neu zu retten."
    async with _client() as client:
        novel_id, chapter_id = await _create_displaced_book(client)
        first = await _create_displaced_scene(client, chapter_id, "Erste Szene", first_body)
        second = await _create_displaced_scene(client, chapter_id, "Zweite Szene", second_body)
        async with Session() as session:
            existing = SceneVersion(
                user_id=LOCAL_USER_ID,
                novel_id=UUID(novel_id),
                scene_id=UUID(first["id"]),
                content_hash=hashlib.sha256(first_body.encode()).hexdigest(),
                text=first_body,
                char_count=len(first_body),
                kind="import-replace",
                label=None,
                restored_from_version_id=None,
                import_id=None,
            )
            session.add(existing)
            await session.commit()
            existing_id = existing.id

        await _import_replacement(client, novel_id, chapter_id, [("Neu", "Ersetzt.")])
        listed = await _displaced_list(client, novel_id)
        assert len(listed) == 2
        entries = {row["source_scene_id"]: row for row in listed}
        assert entries[first["id"]]["id"] == str(existing_id)
        assert entries[first["id"]]["import_id"] is not None
        assert entries[second["id"]]["id"] != str(existing_id)
        assert entries[first["id"]]["import_id"] == entries[second["id"]]["import_id"]
        async with Session() as session:
            rows = (
                await session.execute(
                    text(
                        "SELECT scene_id, count(*) FROM scene_versions "
                        "WHERE novel_id = :novel_id AND kind = 'import-replace' "
                        "AND import_id IS NOT NULL GROUP BY scene_id"
                    ),
                    {"novel_id": UUID(novel_id)},
                )
            ).all()
            existing_row = (
                await session.execute(
                    text(
                        "SELECT import_id, source_title, source_chapter_id, "
                        "source_chapter_title, source_position FROM scene_versions "
                        "WHERE id = :id"
                    ),
                    {"id": existing_id},
                )
            ).one()
        assert {row[0]: row[1] for row in rows} == {
            UUID(first["id"]): 1,
            UUID(second["id"]): 1,
        }
        assert str(existing_row[0]) == entries[first["id"]]["import_id"]
        assert existing_row[1:] == ("Erste Szene", UUID(chapter_id), "Quelle", 1)


async def test_assigned_import_snapshot_is_never_stolen_and_unique_constraint_holds() -> None:
    body = "Bleibt der Schnappschuss."
    async with _client() as client:
        novel_id, chapter_id = await _create_displaced_book(client)
        scene = await _create_displaced_scene(client, chapter_id, "Alt", body)
        old_import_id = uuid4()
        async with Session() as session:
            existing = SceneVersion(
                user_id=LOCAL_USER_ID,
                novel_id=UUID(novel_id),
                scene_id=UUID(scene["id"]),
                content_hash=hashlib.sha256(body.encode()).hexdigest(),
                text=body,
                char_count=len(body),
                kind="import-replace",
                label=None,
                restored_from_version_id=None,
                import_id=old_import_id,
                source_title="Alt",
                source_chapter_id=UUID(chapter_id),
                source_chapter_title="Altkapitel",
                source_position=9,
            )
            session.add(existing)
            await session.commit()
            existing_id = existing.id

        await _import_replacement(client, novel_id, chapter_id, [("Neu", "Neu.")])
        listed = await _displaced_list(client, novel_id)
        assert len(listed) == 2
        new_entries = [row for row in listed if row["import_id"] != str(old_import_id)]
        assert len(new_entries) == 1
        new_entry = new_entries[0]
        assert new_entry["id"] != str(existing_id)
        assert new_entry["import_id"] != str(old_import_id)
        assert listed[0]["id"] == new_entry["id"]
        async with Session() as session:
            old_row = (
                await session.execute(
                    text(
                        "SELECT import_id, source_title, source_position "
                        "FROM scene_versions WHERE id = :id"
                    ),
                    {"id": existing_id},
                )
            ).one()
            assert str(old_row[0]) == str(old_import_id)
            assert old_row[1:] == ("Alt", 9)
            session.add(
                SceneVersion(
                    user_id=LOCAL_USER_ID,
                    novel_id=UUID(novel_id),
                    scene_id=UUID(scene["id"]),
                    content_hash=hashlib.sha256(body.encode()).hexdigest(),
                    text=body,
                    char_count=len(body),
                    kind="import-replace",
                    label=None,
                    restored_from_version_id=None,
                    import_id=UUID(new_entry["import_id"]),
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()


async def test_displaced_scene_endpoints_404_matrix() -> None:
    await seed_user(OTHER_USER)
    async with _client() as client:
        novel_a, chapter_a = await _create_displaced_book(client, title="Buch A")
        await _create_displaced_scene(client, chapter_a, "Alt", "Alter Text.")
        await _import_replacement(client, novel_a, chapter_a, [("Neu", "Neu.")])
        entry = (await _displaced_list(client, novel_a))[0]

        novel_b = await client.post("/api/writing/novels", json={"title": "Buch B"})
        assert novel_b.status_code == 201
        novel_b_id = novel_b.json()["id"]
        chapter_b = await client.post(
            f"/api/writing/novels/{novel_b_id}/chapters", json={"title": "Kapitel B"}
        )
        assert chapter_b.status_code == 201
        chapter_b_id = chapter_b.json()["id"]
        scene_b = await _create_displaced_scene(client, chapter_b_id, "B", "B Text.")
        manual = await _snapshot(client, scene_b["id"])
        assert await _displaced_list(client, novel_b_id) == []

        async with Session() as session:
            foreign_novel = Novel(user_id=OTHER_USER, title="Fremd")
            session.add(foreign_novel)
            await session.flush()
            foreign_chapter = Chapter(
                user_id=OTHER_USER,
                novel_id=foreign_novel.id,
                title="Fremdkapitel",
                position=0,
            )
            session.add(foreign_chapter)
            await session.flush()
            foreign_scene = Scene(
                user_id=OTHER_USER,
                chapter_id=foreign_chapter.id,
                title="Fremdszene",
                body="Fremd.",
                position=1,
            )
            session.add(foreign_scene)
            await session.flush()
            foreign_version = SceneVersion(
                user_id=OTHER_USER,
                novel_id=foreign_novel.id,
                scene_id=foreign_scene.id,
                content_hash=hashlib.sha256(b"Fremd.").hexdigest(),
                text="Fremd.",
                char_count=6,
                kind="import-replace",
                label=None,
                restored_from_version_id=None,
                import_id=uuid4(),
                source_title="Fremdszene",
                source_chapter_id=foreign_chapter.id,
                source_chapter_title="Fremdkapitel",
                source_position=1,
            )
            session.add(foreign_version)
            await session.commit()
            foreign_ids = (foreign_novel.id, foreign_chapter.id, foreign_version.id)

        foreign_novel_id, foreign_chapter_id, foreign_version_id = foreign_ids
        assert (
            await client.get(f"/api/writing/novels/{novel_b_id}/displaced-scenes/{entry['id']}")
        ).status_code == 404
        assert (
            await client.post(
                f"/api/writing/novels/{novel_b_id}/displaced-scenes/{entry['id']}/restore",
                json={"chapter_id": chapter_b_id},
            )
        ).status_code == 404
        assert (
            await client.post(
                f"/api/writing/novels/{novel_a}/displaced-scenes/{entry['id']}/restore",
                json={"chapter_id": chapter_b_id},
            )
        ).status_code == 404
        assert (
            await client.post(
                f"/api/writing/novels/{novel_a}/displaced-scenes/{entry['id']}/restore",
                json={"chapter_id": str(uuid4())},
            )
        ).status_code == 404
        assert (
            await client.get(f"/api/writing/novels/{novel_a}/displaced-scenes/{manual['id']}")
        ).status_code == 404
        assert (
            await client.post(
                f"/api/writing/novels/{novel_a}/displaced-scenes/{manual['id']}/restore",
                json={"chapter_id": chapter_a},
            )
        ).status_code == 404
        assert (
            await client.get(f"/api/writing/novels/{foreign_novel_id}/displaced-scenes")
        ).status_code == 404
        assert (
            await client.get(
                f"/api/writing/novels/{foreign_novel_id}/displaced-scenes/{foreign_version_id}"
            )
        ).status_code == 404
        assert (
            await client.post(
                f"/api/writing/novels/{foreign_novel_id}/displaced-scenes/{foreign_version_id}/restore",
                json={"chapter_id": str(foreign_chapter_id)},
            )
        ).status_code == 404
        assert (
            await client.get(f"/api/writing/novels/{uuid4()}/displaced-scenes")
        ).status_code == 404
        assert (
            await client.get(f"/api/writing/novels/{novel_a}/displaced-scenes/{uuid4()}")
        ).status_code == 404
        scenes_b = (await client.get(f"/api/writing/chapters/{chapter_b_id}/scenes")).json()
        assert len(scenes_b) == 1


async def test_import_error_after_first_rescue_rolls_back_originals_and_snapshots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_body = "Original eins.\n\nZwei."
    second_body = "Original zwei."
    async with _client() as client:
        novel_id, chapter_id = await _create_displaced_book(client)
        first = await _create_displaced_scene(client, chapter_id, "Eins", first_body)
        second = await _create_displaced_scene(client, chapter_id, "Zwei", second_body)
        before = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()

    calls = 0
    original = SceneVersionRepository.create_import_rescue

    async def fail_second(repository: Any, *args: Any, **kwargs: Any) -> SceneVersion:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("rescue failed")
        return await original(repository, *args, **kwargs)

    monkeypatch.setattr(SceneVersionRepository, "create_import_rescue", fail_second)
    data = _replace_archive(chapter_id, [("Neu", "Neu.")])
    async with Session() as session:
        with pytest.raises(RuntimeError, match="rescue failed"):
            await WritingService(session, LOCAL_USER_ID).import_novel(
                archive=data, path=None, novel_id=UUID(novel_id)
            )
        await session.rollback()

    assert calls == 2
    async with _client() as client:
        after = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()
    assert [row["id"] for row in after] == [first["id"], second["id"]]
    assert [row["body"] for row in after] == [first_body, second_body]
    assert after == before
    async with Session() as session:
        rescue_rows = await session.scalar(
            text(
                "SELECT count(*) FROM scene_versions "
                "WHERE novel_id = :novel_id AND kind = 'import-replace'"
            ),
            {"novel_id": UUID(novel_id)},
        )
    assert rescue_rows == 0


async def test_import_error_after_chapter_replacement_rolls_back_everything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_body = "Original eins."
    second_body = "Original zwei."
    async with _client() as client:
        novel_id, chapter_id = await _create_displaced_book(client)
        first = await _create_displaced_scene(client, chapter_id, "Eins", first_body)
        second = await _create_displaced_scene(client, chapter_id, "Zwei", second_body)
        before = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()

    original_hooks = WritingService._import_lifecycle_hooks  # pyright: ignore[reportPrivateUsage]

    def failing_hooks(self: WritingService) -> tuple[Any, Any]:
        before_hook, _after_hook = original_hooks(self)

        async def boom(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("after replace failed")

        return before_hook, boom

    monkeypatch.setattr(WritingService, "_import_lifecycle_hooks", failing_hooks)
    data = _replace_archive(chapter_id, [("Neu", "Neu.\n\nZweiter.")])
    async with Session() as session:
        with pytest.raises(RuntimeError, match="after replace failed"):
            await WritingService(session, LOCAL_USER_ID).import_novel(
                archive=data, path=None, novel_id=UUID(novel_id)
            )
        await session.rollback()

    async with _client() as client:
        after = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()
        assert [row["id"] for row in after] == [first["id"], second["id"]]
        assert [row["body"] for row in after] == [first_body, second_body]
        assert after == before
    async with Session() as session:
        rescue_rows = await session.scalar(
            text(
                "SELECT count(*) FROM scene_versions "
                "WHERE novel_id = :novel_id AND kind = 'import-replace'"
            ),
            {"novel_id": UUID(novel_id)},
        )
    assert rescue_rows == 0


async def test_autosave_committed_before_import_lock_is_the_rescue_snapshot() -> None:
    from app.capabilities.writing.schemas import SceneUpdate
    from app.kernel.contracts.positions import lock_novel

    async with _client() as client:
        novel_id, chapter_id = await _create_displaced_book(client)
        scene = await _create_displaced_scene(client, chapter_id, "Erste", "Manual A.")
    body_b = "Autosave B.\n\nZweiter Absatz."
    data = _replace_archive(chapter_id, [("Neu", "Neu.")])

    async with Session() as save_session, Session() as import_session:
        await lock_novel(save_session, user_id=LOCAL_USER_ID, novel_id=UUID(novel_id))
        import_pid = await import_session.scalar(text("SELECT pg_backend_pid()"))
        import_task = asyncio.create_task(
            WritingService(import_session, LOCAL_USER_ID).import_novel(
                archive=data, path=None, novel_id=UUID(novel_id)
            )
        )
        try:
            assert await _backend_waits_on_lock(import_pid, import_task), (
                "import did not wait for the autosave's book lock"
            )
            saved = await WritingService(save_session, LOCAL_USER_ID).update_scene(
                UUID(scene["id"]), SceneUpdate(body=body_b)
            )
            assert saved.body == body_b
            report = await asyncio.wait_for(import_task, timeout=10)
            assert report.chapters_revised == 1
        finally:
            if not import_task.done():
                import_task.cancel()
                with suppress(asyncio.CancelledError):
                    await import_task
            await save_session.rollback()
            await import_session.rollback()

    async with _client() as client:
        listed = await _displaced_list(client, novel_id)
    assert len(listed) == 1
    assert listed[0]["source_scene_id"] == scene["id"]
    async with Session() as session:
        row_text = await session.scalar(
            text("SELECT text FROM scene_versions WHERE id = :id"),
            {"id": UUID(listed[0]["id"])},
        )
    assert row_text == body_b


async def test_save_arriving_after_import_commits_is_404_and_not_acknowledged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.capabilities.writing.schemas import SceneUpdate

    async with _client() as client:
        novel_id, chapter_id = await _create_displaced_book(client)
        original_body = "Original vor Import."
        scene = await _create_displaced_scene(client, chapter_id, "Erste", original_body)
    data = _replace_archive(chapter_id, [("Neu", "Neu.")])

    reached = asyncio.Event()
    release = asyncio.Event()
    original_hooks = WritingService._import_lifecycle_hooks  # pyright: ignore[reportPrivateUsage]

    def gated_hooks(self: WritingService) -> tuple[Any, Any]:
        before_hook, after_hook = original_hooks(self)

        async def gated_before(session: Any, user_id: UUID, chapter: Any) -> None:
            reached.set()
            await release.wait()
            await before_hook(session, user_id, chapter)

        return gated_before, after_hook

    monkeypatch.setattr(WritingService, "_import_lifecycle_hooks", gated_hooks)
    async with Session() as import_session, Session() as save_session:
        import_task = asyncio.create_task(
            WritingService(import_session, LOCAL_USER_ID).import_novel(
                archive=data, path=None, novel_id=UUID(novel_id)
            )
        )
        save_task: asyncio.Task[Any] | None = None
        try:
            await asyncio.wait_for(reached.wait(), timeout=5)
            save_pid = await save_session.scalar(text("SELECT pg_backend_pid()"))
            save_task = asyncio.create_task(
                WritingService(save_session, LOCAL_USER_ID).update_scene(
                    UUID(scene["id"]), SceneUpdate(body="Autosave nach Import.")
                )
            )
            assert await _backend_waits_on_lock(save_pid, save_task), (
                "the save did not wait for the import's book lock"
            )
            release.set()
            report = await asyncio.wait_for(import_task, timeout=10)
            assert report.chapters_revised == 1
            with pytest.raises(NotFoundError):
                await asyncio.wait_for(save_task, timeout=10)
        finally:
            release.set()
            for task in (import_task, save_task):
                if task is not None and not task.done():
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
            await import_session.rollback()
            await save_session.rollback()

    async with _client() as client:
        assert (await client.get(f"/api/writing/scenes/{scene['id']}")).status_code == 404
        put = await client.put(f"/api/writing/scenes/{scene['id']}", json={"body": "Entwurf."})
        assert put.status_code == 404
        listed = await _displaced_list(client, novel_id)
    assert len(listed) == 1
    async with Session() as session:
        text_value = await session.scalar(
            text("SELECT text FROM scene_versions WHERE id = :id"),
            {"id": UUID(listed[0]["id"])},
        )
    assert text_value == original_body
    assert text_value != "Autosave nach Import."


def _multi_chapter_archive(
    chapters: list[tuple[str, str, list[tuple[str, str]]]],
) -> bytes:
    files = [
        ChapterFile(
            title=chapter_title,
            position=index,
            body="\n\n".join(f"## {title}\n\n{text}" for title, text in sections),
            id=UUID(chapter_id),
            updated=_future_updated(),
        )
        for index, (chapter_id, chapter_title, sections) in enumerate(chapters)
    ]
    return zip_bytes(serialize_archive(NovelArchive(title="Versions", chapters=files, entities=[])))


async def test_sibling_same_content_rescues_stay_distinct_and_restore_independently() -> None:
    body = "Gleicher Text in beiden Szenen.\n\nZweiter Absatz."
    digest = hashlib.sha256(body.encode()).hexdigest()
    async with _client() as client:
        novel_id, chapter_id = await _create_displaced_book(client)
        target = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ziel"}
        )
        assert target.status_code == 201, target.text
        target_chapter_id = target.json()["id"]
        sibling_a = await _create_displaced_scene(client, chapter_id, "Sibling A", body)
        sibling_b = await _create_displaced_scene(client, chapter_id, "Sibling B", body)
        async with Session() as session:
            existing = SceneVersion(
                user_id=LOCAL_USER_ID,
                novel_id=UUID(novel_id),
                scene_id=UUID(sibling_a["id"]),
                content_hash=digest,
                text=body,
                char_count=len(body),
                kind="import-replace",
                label=None,
                restored_from_version_id=None,
                import_id=None,
            )
            session.add(existing)
            await session.commit()
            existing_id = existing.id

        await _import_replacement(client, novel_id, chapter_id, [("Neu", "Ersetzender Text.")])
        listed = await _displaced_list(client, novel_id)
        assert len(listed) == 2
        assert [row["source_scene_id"] for row in listed] == [sibling_a["id"], sibling_b["id"]]
        by_source = {row["source_scene_id"]: row for row in listed}
        row_a = by_source[sibling_a["id"]]
        row_b = by_source[sibling_b["id"]]
        assert row_a["id"] == str(existing_id)
        assert row_b["id"] != str(existing_id)
        assert row_a["id"] != row_b["id"]
        assert row_a["import_id"] == row_b["import_id"]
        assert row_a["import_id"] is not None
        for row, title, position in (
            (row_a, "Sibling A", 1),
            (row_b, "Sibling B", 2),
        ):
            assert row["title"] == title
            assert row["chapter_id"] == chapter_id
            assert row["chapter_title"] == "Quelle"
            assert row["position"] == position
            assert row["char_count"] == len(body)
            assert row["content_hash"] == digest
        for row in (row_a, row_b):
            detail = await client.get(
                f"/api/writing/novels/{novel_id}/displaced-scenes/{row['id']}"
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["text"] == body

        restored_a = await client.post(
            f"/api/writing/novels/{novel_id}/displaced-scenes/{row_a['id']}/restore",
            json={"chapter_id": target_chapter_id},
        )
        assert restored_a.status_code == 201, restored_a.text
        restored_b = await client.post(
            f"/api/writing/novels/{novel_id}/displaced-scenes/{row_b['id']}/restore",
            json={"chapter_id": target_chapter_id},
        )
        assert restored_b.status_code == 201, restored_b.text
        scene_a = restored_a.json()
        scene_b = restored_b.json()
        assert scene_a["id"] != scene_b["id"]
        assert scene_a["title"] == "Sibling A"
        assert scene_b["title"] == "Sibling B"
        assert scene_a["body"] == body
        assert scene_b["body"] == body
        assert scene_a["position"] == 1
        assert scene_b["position"] == 2
        target_scenes = (
            await client.get(f"/api/writing/chapters/{target_chapter_id}/scenes")
        ).json()
        assert [scene["id"] for scene in target_scenes] == [scene_a["id"], scene_b["id"]]
        assert [scene["body"] for scene in target_scenes] == [body, body]
        assert await _displaced_list(client, novel_id) == listed


async def test_multi_chapter_import_shares_import_id_and_orders_rescues() -> None:
    async with _client() as client:
        novel_id, chapter_one_id = await _create_displaced_book(client)
        chapter_two = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "Kapitel Zwei"}
        )
        assert chapter_two.status_code == 201, chapter_two.text
        chapter_two_id = chapter_two.json()["id"]
        a_one = await _create_displaced_scene(client, chapter_one_id, "A eins", "Text A eins.")
        a_two = await _create_displaced_scene(client, chapter_one_id, "A zwei", "Text A zwei.")
        b_one = await _create_displaced_scene(client, chapter_two_id, "B eins", "Text B eins.")
        b_two = await _create_displaced_scene(client, chapter_two_id, "B zwei", "Text B zwei.")

        first_archive = _multi_chapter_archive(
            [
                (
                    chapter_one_id,
                    "Quelle",
                    [
                        ("Neu A eins", "Neu A eins Text."),
                        ("Neu A zwei", "Neu A zwei Text."),
                    ],
                ),
                (
                    chapter_two_id,
                    "Kapitel Zwei",
                    [
                        ("Neu B eins", "Neu B eins Text."),
                        ("Neu B zwei", "Neu B zwei Text."),
                    ],
                ),
            ]
        )
        first = await client.post(
            "/api/writing/novels/import",
            data={"novel_id": novel_id},
            files={"archive": ("multi-first.zip", first_archive)},
        )
        assert first.status_code == 201, first.text
        assert first.json()["chapters_revised"] == 2

        listed_first = await _displaced_list(client, novel_id)
        assert len(listed_first) == 4
        import_ids = {row["import_id"] for row in listed_first}
        assert len(import_ids) == 1
        import_one_id = next(iter(import_ids))
        assert [row["position"] for row in listed_first] == sorted(
            row["position"] for row in listed_first
        )
        by_source = {row["source_scene_id"]: row for row in listed_first}
        expected_first = {
            a_one["id"]: ("A eins", chapter_one_id, "Quelle", 1, "Text A eins."),
            a_two["id"]: ("A zwei", chapter_one_id, "Quelle", 2, "Text A zwei."),
            b_one["id"]: ("B eins", chapter_two_id, "Kapitel Zwei", 1, "Text B eins."),
            b_two["id"]: ("B zwei", chapter_two_id, "Kapitel Zwei", 2, "Text B zwei."),
        }
        assert set(by_source) == set(expected_first)
        for source_id, (
            title,
            chapter_id,
            chapter_title,
            position,
            scene_text,
        ) in expected_first.items():
            row = by_source[source_id]
            assert row["import_id"] == import_one_id
            assert row["title"] == title
            assert row["chapter_id"] == chapter_id
            assert row["chapter_title"] == chapter_title
            assert row["position"] == position
            assert row["char_count"] == len(scene_text)
            assert row["content_hash"] == hashlib.sha256(scene_text.encode()).hexdigest()
            detail = await client.get(
                f"/api/writing/novels/{novel_id}/displaced-scenes/{row['id']}"
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["text"] == scene_text

        chapter_one_new = (
            await client.get(f"/api/writing/chapters/{chapter_one_id}/scenes")
        ).json()
        chapter_two_new = (
            await client.get(f"/api/writing/chapters/{chapter_two_id}/scenes")
        ).json()
        assert [scene["title"] for scene in chapter_one_new] == ["Neu A eins", "Neu A zwei"]
        assert [scene["title"] for scene in chapter_two_new] == ["Neu B eins", "Neu B zwei"]

        second_archive = _multi_chapter_archive(
            [
                (
                    chapter_one_id,
                    "Quelle",
                    [
                        ("Neu A eins", "Zweite Fassung A eins."),
                        ("Neu A zwei", "Zweite Fassung A zwei."),
                    ],
                ),
                (
                    chapter_two_id,
                    "Kapitel Zwei",
                    [
                        ("Neu B eins", "Zweite Fassung B eins."),
                        ("Neu B zwei", "Zweite Fassung B zwei."),
                    ],
                ),
            ]
        )
        second = await client.post(
            "/api/writing/novels/import",
            data={"novel_id": novel_id},
            files={"archive": ("multi-second.zip", second_archive)},
        )
        assert second.status_code == 201, second.text
        assert second.json()["chapters_revised"] == 2

        listed_second = await _displaced_list(client, novel_id)
        assert len(listed_second) == 8
        import_two_id = listed_second[0]["import_id"]
        assert import_two_id != import_one_id
        assert [row["import_id"] for row in listed_second[:4]] == [import_two_id] * 4
        assert [row["import_id"] for row in listed_second[4:]] == [import_one_id] * 4
        assert [row["position"] for row in listed_second[:4]] == sorted(
            row["position"] for row in listed_second[:4]
        )
        assert [row["position"] for row in listed_second[4:]] == sorted(
            row["position"] for row in listed_second[4:]
        )
        assert listed_second[4:] == listed_first

        new_by_source = {row["source_scene_id"]: row for row in listed_second[:4]}
        expected_second = {
            chapter_one_new[0]["id"]: (
                "Neu A eins",
                chapter_one_id,
                "Quelle",
                1,
                "Neu A eins Text.",
            ),
            chapter_one_new[1]["id"]: (
                "Neu A zwei",
                chapter_one_id,
                "Quelle",
                2,
                "Neu A zwei Text.",
            ),
            chapter_two_new[0]["id"]: (
                "Neu B eins",
                chapter_two_id,
                "Kapitel Zwei",
                1,
                "Neu B eins Text.",
            ),
            chapter_two_new[1]["id"]: (
                "Neu B zwei",
                chapter_two_id,
                "Kapitel Zwei",
                2,
                "Neu B zwei Text.",
            ),
        }
        assert set(new_by_source) == set(expected_second)
        for source_id, (
            title,
            chapter_id,
            chapter_title,
            position,
            scene_text,
        ) in expected_second.items():
            row = new_by_source[source_id]
            assert row["import_id"] == import_two_id
            assert row["title"] == title
            assert row["chapter_id"] == chapter_id
            assert row["chapter_title"] == chapter_title
            assert row["position"] == position
            assert row["char_count"] == len(scene_text)
            assert row["content_hash"] == hashlib.sha256(scene_text.encode()).hexdigest()


async def test_displaced_list_defers_text_while_detail_and_restore_keep_it() -> None:
    body = "Erster Absatz.\n\nZweiter Absatz mit Umlaut äöü."
    async with _client() as client:
        novel_id, chapter_id = await _create_displaced_book(client)
        await _create_displaced_scene(client, chapter_id, "Alt", body)
        await _import_replacement(client, novel_id, chapter_id, [("Neu", "Neu.")])
        listed = await _displaced_list(client, novel_id)
        assert len(listed) == 1
        entry = listed[0]

        async with Session() as session:
            repository = SceneVersionRepository(session, LOCAL_USER_ID)
            rows = await repository.list_displaced_for_novel(UUID(novel_id))
            assert len(rows) == 1
            assert "text" in inspect(rows[0]).unloaded
            assert rows[0].id == UUID(entry["id"])

        async with Session() as detail_session:
            detail_repository = SceneVersionRepository(detail_session, LOCAL_USER_ID)
            loaded = await detail_repository.get_displaced(UUID(novel_id), UUID(entry["id"]))
            assert loaded is not None
            assert "text" not in inspect(loaded).unloaded
            assert loaded.text == body

        detail = await client.get(f"/api/writing/novels/{novel_id}/displaced-scenes/{entry['id']}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["text"] == body

        target = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ziel"}
        )
        assert target.status_code == 201, target.text
        restored = await client.post(
            f"/api/writing/novels/{novel_id}/displaced-scenes/{entry['id']}/restore",
            json={"chapter_id": target.json()["id"]},
        )
        assert restored.status_code == 201, restored.text
        assert restored.json()["body"] == body
