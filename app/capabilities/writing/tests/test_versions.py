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
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select, text

from app.api.main import app
from app.capabilities.writing.models import SceneVersion
from app.capabilities.writing.scene_repository import SceneVersionRepository
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

if TYPE_CHECKING:
    from app.kernel.contracts.novel import Scene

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
        assert "text" in sa_inspect(row).unloaded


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
                    select(SceneVersion)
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
