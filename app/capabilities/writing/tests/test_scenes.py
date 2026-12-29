"""Scenes: the prose unit under a chapter — CRUD, the whole-set order, and
the derived reads (W4 design §5, D1/D2/D16).

A chapter is a grouping shell; its scenes carry the prose. The contract is
the chapters' own, one level down: positions are unique per chapter and
deferrable (#521), allocated under the book's row lock; an order PUT is the
whole set or a 409 naming the stored ids; a delete closes the gap and moves
a number, never a "last written" (D8). An empty chapter is a real state
(D16) — the last scene may go, and the chapter reads honestly at zero.

The word figures derive from scenes through the shelf's one whitespace
rule: SceneRead.word_count per scene, ChapterRead.word_count + scene_count
per chapter, NovelRead.word_count the book's sum. The empty title is the
localized placeholder's state, stored as "" — a rendering, not a value.
"""

import asyncio
import json
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text

from app.api.main import app
from app.capabilities.writing import scenes
from app.capabilities.writing.repository import SceneRepository
from app.capabilities.writing.schemas import SceneSplitUndo, SceneUpdate
from app.capabilities.writing.service import (
    NotFoundError,
    OrderMismatchError,
    SceneConflictError,
    WritingService,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.content import project_text
from app.kernel.content.profiles import SCENE_PROFILE_ID
from app.kernel.contracts.models import Scene
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")

# Resolved at import, off the event loop: the test reading the corpus is async.
CORPUS_PATH = Path(__file__).resolve().parents[4] / "app/kernel/content/corpus/corpus.json"


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _create_novel(client: AsyncClient, title: str = "Der Nebel") -> str:
    response = await client.post("/api/writing/novels", json={"title": title})
    assert response.status_code == 201
    return response.json()["id"]


async def _create_chapter(client: AsyncClient, novel_id: str, title: str = "Ankunft") -> str:
    created = await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": title})
    assert created.status_code == 201
    return created.json()["id"]


async def _create_scene(client: AsyncClient, chapter_id: str, **fields: object) -> dict[str, Any]:
    created = await client.post(f"/api/writing/chapters/{chapter_id}/scenes", json=fields)
    assert created.status_code == 201
    return created.json()


async def _three_scenes(client: AsyncClient, chapter_id: str) -> list[dict[str, Any]]:
    return [
        await _create_scene(client, chapter_id, title=title)
        for title in ("Ankunft", "Nacht", "Abfahrt")
    ]


async def _seed_foreign_chapter() -> tuple[UUID, UUID]:
    """A chapter (and its novel) another user owns — the boundary's other side."""
    await seed_user(OTHER_USER)
    novel_id, chapter_id = uuid4(), uuid4()
    async with Session() as session:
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
            {"id": chapter_id, "user_id": OTHER_USER, "novel_id": novel_id, "title": "Fremd"},
        )
        await session.commit()
    return novel_id, chapter_id


async def _seed_foreign_scene() -> UUID:
    """A scene another user owns, hanging off a foreign chapter."""
    _, chapter_id = await _seed_foreign_chapter()
    scene_id = uuid4()
    async with Session() as session:
        await session.execute(
            text(
                "INSERT INTO scenes "
                "(id, user_id, chapter_id, position, title, body, created_at, updated_at) "
                "VALUES (:id, :user_id, :chapter_id, 1, '', '', now(), now())"
            ),
            {"id": scene_id, "user_id": OTHER_USER, "chapter_id": chapter_id},
        )
        await session.commit()
    return scene_id


# --- CRUD and the honest defaults -----------------------------------------


async def test_a_scene_is_born_empty_with_unset_labels() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id)

    assert scene["chapter_id"] == chapter_id
    assert scene["title"] == ""
    assert scene["body"] == ""
    assert scene["setting"] is None
    assert scene["story_time"] is None
    assert scene["word_count"] == 0
    assert scene["position"] == 1
    assert scene["id"]
    assert scene["created_at"]
    assert scene["updated_at"]


async def test_the_first_scene_starts_at_position_one() -> None:
    """Scenes are 1-based — the migration wraps each chapter's prose at
    position 1, and a new chapter's first scene joins it there, not at 0."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        first = await _create_scene(client, chapter_id)
        second = await _create_scene(client, chapter_id)
    assert first["position"] == 1
    assert second["position"] == 2


async def test_scenes_are_listed_in_position_order() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        await _three_scenes(client, chapter_id)
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")
    assert listed.status_code == 200
    assert [scene["title"] for scene in listed.json()] == ["Ankunft", "Nacht", "Abfahrt"]
    assert [scene["position"] for scene in listed.json()] == [1, 2, 3]


async def test_a_scene_carries_its_prose_and_labels() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(
            client,
            chapter_id,
            title="Am Hafen",
            body="Der Nebel kam von See.",
            setting="Hafen bei Nacht",
            story_time="Dritte Stunde nach Mitternacht",
        )
        reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert reloaded.status_code == 200
    body = reloaded.json()
    assert body["title"] == "Am Hafen"
    assert body["body"] == "Der Nebel kam von See."
    assert body["setting"] == "Hafen bei Nacht"
    assert body["story_time"] == "Dritte Stunde nach Mitternacht"
    assert body["word_count"] == 5


async def test_a_created_scene_title_is_trimmed() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, title="  Wald  ")
    assert scene["title"] == "Wald"


async def test_a_whitespace_scene_title_is_the_placeholder_state() -> None:
    """The empty title is stored as "" — the localized placeholder is a
    rendering of it, never a label the column tells."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, title="   ")
        reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert scene["title"] == ""
    assert reloaded.json()["title"] == ""


async def test_a_scene_can_return_to_untitled() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, title="Am Hafen")
        cleared = await client.put(f"/api/writing/scenes/{scene['id']}", json={"title": ""})
        reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert cleared.status_code == 200
    assert reloaded.json()["title"] == ""


async def test_an_over_long_scene_title_is_refused() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        refused = await client.post(
            f"/api/writing/chapters/{chapter_id}/scenes", json={"title": "x" * 201}
        )
    assert refused.status_code == 422


# --- Update: present-only, the nullable labels clearable ------------------


async def test_update_changes_only_the_carried_fields() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(
            client, chapter_id, title="Alt", body="Prosa.", setting="Ort", story_time="Zeit"
        )
        renamed = await client.put(f"/api/writing/scenes/{scene['id']}", json={"title": "Neu"})
        reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert renamed.status_code == 200
    body = reloaded.json()
    assert body["title"] == "Neu"
    assert body["body"] == "Prosa."
    assert body["setting"] == "Ort"
    assert body["story_time"] == "Zeit"


async def test_a_carried_null_clears_a_label() -> None:
    """setting/story_time are present-and-nullable: a carried null is the
    honest unset, an absent field is no change (the NovelUpdate rule)."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, setting="Ort", story_time="Zeit")
        cleared = await client.put(
            f"/api/writing/scenes/{scene['id']}", json={"setting": None, "story_time": None}
        )
        reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert cleared.status_code == 200
    assert reloaded.json()["setting"] is None
    assert reloaded.json()["story_time"] is None


async def test_an_absent_label_is_unchanged() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, setting="Ort")
        await client.put(f"/api/writing/scenes/{scene['id']}", json={"body": "Neue Prosa."})
        reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert reloaded.json()["setting"] == "Ort"
    assert reloaded.json()["body"] == "Neue Prosa."


async def test_a_blank_label_folds_to_unset() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, setting="  ", story_time=" Ort ")
        reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert reloaded.json()["setting"] is None
    assert reloaded.json()["story_time"] == "Ort"


async def test_a_scene_body_update_persists_and_recounts() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="eins zwei")
        saved = await client.put(
            f"/api/writing/scenes/{scene['id']}", json={"body": "eins zwei drei"}
        )
    assert saved.status_code == 200
    assert saved.json()["body"] == "eins zwei drei"
    assert saved.json()["word_count"] == 3


async def test_a_stale_scene_body_write_is_refused_with_the_stored_scene() -> None:
    """Two writers read one body; the second's save must not win silently.

    The read carries the prose's own stamp (``body_version``), and a body
    write that carries the stamp it was written from is a compare-and-swap:
    the first writer's words stand, the stale write is refused as a 409
    naming the stored scene, and nothing of the refusal is written (no
    body, no activity).
    """
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="Der erste Satz.")
        version = scene["body_version"]
        first = await client.put(
            f"/api/writing/scenes/{scene['id']}",
            json={"body": "Der erste Satz. Der zweite.", "expected_version": version},
        )
        before_refusal = await _today_words(client)
        stale = await client.put(
            f"/api/writing/scenes/{scene['id']}",
            json={"body": "Der erste Satz. Der dritte.", "expected_version": version},
        )
        after_refusal = await _today_words(client)
        reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert first.status_code == 200
    assert first.json()["body_version"] != version
    assert stale.status_code == 409
    detail = stale.json()["detail"]
    assert detail["code"] == "scene_conflict"
    assert detail["scene"]["body"] == "Der erste Satz. Der zweite."
    assert detail["scene"]["body_version"] == first.json()["body_version"]
    # The first writer's words stand — the stale write changed nothing, and
    # the refused body feeds no activity row (the day's net did not move).
    assert reloaded.json()["body"] == "Der erste Satz. Der zweite."
    assert after_refusal == before_refusal


async def test_a_title_edit_does_not_move_the_body_version() -> None:
    """The stamp is the prose's, not the row's: a title or label edit in
    another tab leaves the body version alone, so the writer's next prose
    save still lands instead of being refused for an unrelated edit."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="Prosa.")
        renamed = await client.put(f"/api/writing/scenes/{scene['id']}", json={"title": "Neu"})
        saved = await client.put(
            f"/api/writing/scenes/{scene['id']}",
            json={"body": "Prosa. Mehr.", "expected_version": scene["body_version"]},
        )
    assert renamed.status_code == 200
    assert renamed.json()["body_version"] == scene["body_version"]
    assert saved.status_code == 200
    assert saved.json()["body"] == "Prosa. Mehr."


def test_the_body_stamp_is_the_kernel_content_hash() -> None:
    """One hash over stored text in the tree: writing's stamp *is* the kernel's
    `content_hash`, so a version the check materialises cites the same stamp
    the editor's read carries."""
    from app.capabilities.writing.service import body_version
    from app.kernel.evidence import content_hash

    for body in ("", "Mira ist 34.", "a\n b", "*Mira* ist 34."):
        assert body_version(body) == content_hash(body)


async def test_a_metadata_write_ignores_the_prose_stamp() -> None:
    """The stamp guards the prose, and only a body write (#896 ruling): a
    metadata PUT may carry it and still lands, even after another tab's
    prose moved — a rename is not a prose race, so the writer may rename
    without first overwriting the other tab's words."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="Prosa.", setting="Ort")
        stale = scene["body_version"]
        # Another tab saves the prose first: the stamp this write carries is
        # now stale.
        moved = await client.put(
            f"/api/writing/scenes/{scene['id']}", json={"body": "Prosa. Mehr."}
        )
        renamed = await client.put(
            f"/api/writing/scenes/{scene['id']}",
            json={"title": "Neu", "expected_version": stale},
        )
        reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert moved.status_code == 200
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Neu"
    assert renamed.json()["body"] == "Prosa. Mehr."
    assert reloaded.json()["body"] == "Prosa. Mehr."
    assert reloaded.json()["setting"] == "Ort"


async def test_a_scene_deleted_while_the_save_waits_for_the_lock_is_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pre-lock read can outlive the row: a delete commits while the save
    waits for the book's lock. The committed read finds nothing and the save
    answers the absent scene's 404 — never a silent zero-row write.

    The gate stands at the committed read, after the lock: the delete below
    really runs while the save is mid-write, so a missing row check is what
    turns this test red."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="eins zwei")

    reached = asyncio.Event()
    release = asyncio.Event()
    original = SceneRepository.get_fresh

    async def get_fresh_gated(repository: SceneRepository, scene_id: UUID) -> Scene | None:
        reached.set()
        await release.wait()
        return await original(repository, scene_id)

    monkeypatch.setattr(SceneRepository, "get_fresh", get_fresh_gated)

    async with Session() as session:
        save = asyncio.create_task(
            WritingService(session, LOCAL_USER_ID).update_scene(
                UUID(scene["id"]), SceneUpdate(body="eins zwei drei")
            )
        )
        await asyncio.wait_for(reached.wait(), timeout=5)
        # The row goes while the save waits under the book's lock.
        async with Session() as other:
            await other.execute(delete(Scene).where(Scene.id == UUID(scene["id"])))
            await other.commit()
        release.set()
        with pytest.raises(NotFoundError):
            await save

    async with _client() as client:
        read = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert read.status_code == 404


@pytest.mark.parametrize("mode", ["overwrite", "current", "stale"])
async def test_overwrite_refreshes_scene_after_lock(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """A save back to A must overwrite an intervening B, unless its stamp is stale."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="A")
    scene_id = UUID(scene["id"])
    version_b = sha256(b"B").hexdigest()
    changes = SceneUpdate(body="A")
    if mode == "current":
        changes = SceneUpdate(body="A", expected_version=version_b)
    elif mode == "stale":
        changes = SceneUpdate(body="A", expected_version=scene["body_version"])

    lock = scenes.lock_novel
    committed = False

    async def commit_b_before_lock(session: AsyncSession, *, user_id: UUID, novel_id: UUID) -> None:
        nonlocal committed
        if session is first:
            # Observe the actual pre-lock load without fetching or seeding it.
            (loaded,) = [row for row in first.identity_map.values() if isinstance(row, Scene)]
            assert loaded.id == scene_id and loaded.body == "A"
            async with Session() as second:
                saved = await WritingService(second, LOCAL_USER_ID).update_scene(
                    scene_id, SceneUpdate(body="B", expected_version=scene["body_version"])
                )
                assert saved.body_version == version_b
            committed = True
        await lock(session, user_id=user_id, novel_id=novel_id)

    monkeypatch.setattr(scenes, "lock_novel", commit_b_before_lock)
    async with Session() as first:
        service = WritingService(first, LOCAL_USER_ID)
        if mode == "stale":
            with pytest.raises(SceneConflictError) as conflict:
                await service.update_scene(scene_id, changes)
            assert conflict.value.current.body == "B"
            assert conflict.value.current.body_version == version_b
        else:
            result = await service.update_scene(scene_id, changes)
            assert result.body == "A"
            assert result.body_version == scene["body_version"]

    assert committed
    async with Session() as third:
        stored = await SceneRepository(third, LOCAL_USER_ID).get(scene_id)
        assert stored is not None
        assert stored.body == ("B" if mode == "stale" else "A")


@pytest.mark.parametrize("mode", ["overwrite", "stale"])
async def test_undo_split_refreshes_scene_after_lock(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """An undo back to "A B" must overwrite an intervening "A", unless its stamp is stale."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="A B")
        successor = await _create_scene(client, chapter_id, body="B")
    scene_id = UUID(scene["id"])
    successor_id = UUID(successor["id"])
    version_a = sha256(b"A").hexdigest()
    undo = SceneSplitUndo(body="A B", next_scene_id=successor_id)
    if mode == "stale":
        undo = SceneSplitUndo(
            body="A B", next_scene_id=successor_id, expected_version=scene["body_version"]
        )

    lock = scenes.lock_novel
    committed = False

    async def commit_a_before_lock(session: AsyncSession, *, user_id: UUID, novel_id: UUID) -> None:
        nonlocal committed
        if session is first:
            # Observe the actual pre-lock load without fetching or seeding it.
            (loaded,) = [row for row in first.identity_map.values() if isinstance(row, Scene)]
            assert loaded.id == scene_id and loaded.body == "A B"
            async with Session() as second:
                saved = await WritingService(second, LOCAL_USER_ID).update_scene(
                    scene_id, SceneUpdate(body="A", expected_version=scene["body_version"])
                )
                assert saved.body_version == version_a
            committed = True
        await lock(session, user_id=user_id, novel_id=novel_id)

    monkeypatch.setattr(scenes, "lock_novel", commit_a_before_lock)
    async with Session() as first:
        service = WritingService(first, LOCAL_USER_ID)
        if mode == "stale":
            with pytest.raises(SceneConflictError) as conflict:
                await service.undo_scene_split(scene_id, undo)
            assert conflict.value.current.body == "A"
            assert conflict.value.current.body_version == version_a
        else:
            result = await service.undo_scene_split(scene_id, undo)
            assert result.body == "A B"
            assert result.body_version == scene["body_version"]

    assert committed
    async with Session() as third:
        stored_scenes = SceneRepository(third, LOCAL_USER_ID)
        stored = await stored_scenes.get(scene_id)
        assert stored is not None
        assert stored.body == ("A" if mode == "stale" else "A B")
        successor_row = await stored_scenes.get(successor_id)
        assert (successor_row is None) == (mode == "overwrite")


async def test_an_absent_expected_version_is_the_named_overwrite() -> None:
    """Absent stays the explicit last-writer-wins — the writer naming the
    overwrite after the conflict face — so the metadata PUTs are unchanged."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="Alt.")
        first = await client.put(f"/api/writing/scenes/{scene['id']}", json={"body": "Erst."})
        second = await client.put(f"/api/writing/scenes/{scene['id']}", json={"body": "Dann."})
        reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
    assert first.status_code == 200
    assert second.status_code == 200
    assert reloaded.json()["body"] == "Dann."


async def test_an_over_long_setting_is_refused() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id)
        refused = await client.put(
            f"/api/writing/scenes/{scene['id']}", json={"setting": "x" * 201}
        )
    assert refused.status_code == 422


# --- Delete: always allowed, the gap closes (D16, D8) ---------------------


async def test_delete_removes_the_scene_and_renumbers_survivors() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scenes = await _three_scenes(client, chapter_id)
        deleted = await client.delete(f"/api/writing/scenes/{scenes[1]['id']}")
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")
    assert deleted.status_code == 204
    assert [scene["title"] for scene in listed.json()] == ["Ankunft", "Abfahrt"]
    assert [scene["position"] for scene in listed.json()] == [1, 2]


async def test_delete_keeps_the_survivors_updated_at() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scenes = await _three_scenes(client, chapter_id)
        await client.delete(f"/api/writing/scenes/{scenes[1]['id']}")
        for scene in (scenes[0], scenes[2]):
            reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
            # the number moved; the "last written" did not (D8)
            assert reloaded.json()["updated_at"] == scene["updated_at"]


async def test_delete_advances_the_novel_timestamp() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        scenes = await _three_scenes(client, chapter_id)
        before = datetime.fromisoformat(
            (await client.get(f"/api/writing/novels/{novel_id}")).json()["updated_at"]
        )
        await client.delete(f"/api/writing/scenes/{scenes[1]['id']}")
        after = datetime.fromisoformat(
            (await client.get(f"/api/writing/novels/{novel_id}")).json()["updated_at"]
        )
    assert after > before


async def test_delete_advances_the_chapter_timestamp() -> None:
    """The chapter stamp is also planning's compare-and-swap: deleting a scene
    nulls any plan's scene_id through the FK, so the stamp the dock holds must
    move and the next save meets a conflict, not a 422 for the lost id."""
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        scenes = await _three_scenes(client, chapter_id)
        before = datetime.fromisoformat(
            (await client.get(f"/api/writing/chapters/{chapter_id}")).json()["updated_at"]
        )
        await client.delete(f"/api/writing/scenes/{scenes[1]['id']}")
        after = datetime.fromisoformat(
            (await client.get(f"/api/writing/chapters/{chapter_id}")).json()["updated_at"]
        )
    assert after > before


async def test_the_last_scene_can_be_deleted_an_empty_chapter_is_real() -> None:
    """D16: an empty chapter is a real state — the last scene may go, and
    the chapter reads honestly at zero, never a refused delete."""
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        scene = await _create_scene(client, chapter_id, body="eins zwei drei")
        deleted = await client.delete(f"/api/writing/scenes/{scene['id']}")
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")
        chapter = await client.get(f"/api/writing/chapters/{chapter_id}")
    assert deleted.status_code == 204
    assert listed.json() == []
    assert chapter.json()["scene_count"] == 0
    assert chapter.json()["word_count"] == 0


async def test_delete_answers_404_for_a_foreign_scene() -> None:
    scene_id = await _seed_foreign_scene()
    async with _client() as client:
        deleted = await client.delete(f"/api/writing/scenes/{scene_id}")
    assert deleted.status_code == 404
    assert deleted.json()["detail"] == "scene not found"
    async with Session() as session:
        kept = await session.scalar(
            text("SELECT count(*) FROM scenes WHERE id = :id"), {"id": scene_id}
        )
    assert kept == 1


async def test_delete_answers_404_for_a_never_known_scene() -> None:
    async with _client() as client:
        deleted = await client.delete(f"/api/writing/scenes/{uuid4()}")
    assert deleted.status_code == 404


# --- Scoping: the user boundary, one answer for absent and foreign --------


async def test_a_scene_cannot_be_added_to_another_users_chapter() -> None:
    _, chapter_id = await _seed_foreign_chapter()
    async with _client() as client:
        created = await client.post(
            f"/api/writing/chapters/{chapter_id}/scenes", json={"title": "Eindringen"}
        )
    assert created.status_code == 404
    assert created.json()["detail"] == "chapter not found"


async def test_latest_scene_never_traverses_another_users_chapter() -> None:
    """The novel-scoped join carries its own owner predicate.

    A scene of ours pointing at another user's chapter is inconsistent data
    the API cannot mint; the scoped read must still not walk through that
    chapter to answer a foreign novel's scope.
    """
    novel_id, chapter_id = await _seed_foreign_chapter()
    async with Session() as session:
        await session.execute(
            text(
                "INSERT INTO scenes "
                "(id, user_id, chapter_id, position, title, body, created_at, updated_at) "
                "VALUES (:id, :user_id, :chapter_id, 1, '', 'Unsere Szene.', now(), now())"
            ),
            {"id": uuid4(), "user_id": LOCAL_USER_ID, "chapter_id": chapter_id},
        )
        await session.commit()
        assert await WritingService(session, LOCAL_USER_ID).latest_scene(novel_id) is None


async def test_list_scenes_answers_404_for_a_foreign_chapter() -> None:
    _, chapter_id = await _seed_foreign_chapter()
    async with _client() as client:
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")
    assert listed.status_code == 404


async def test_another_users_scene_cannot_be_read() -> None:
    scene_id = await _seed_foreign_scene()
    async with _client() as client:
        read = await client.get(f"/api/writing/scenes/{scene_id}")
    assert read.status_code == 404


async def test_another_users_scene_cannot_be_saved() -> None:
    scene_id = await _seed_foreign_scene()
    async with _client() as client:
        saved = await client.put(f"/api/writing/scenes/{scene_id}", json={"body": "Überschrieben"})
    assert saved.status_code == 404
    async with Session() as session:
        body = await session.scalar(
            text("SELECT body FROM scenes WHERE id = :id"), {"id": scene_id}
        )
    assert body == ""


async def test_get_scene_answers_404_for_a_never_known_id() -> None:
    async with _client() as client:
        read = await client.get(f"/api/writing/scenes/{uuid4()}")
    assert read.status_code == 404


async def test_without_the_setup_user_scene_create_is_409() -> None:
    from sqlalchemy import delete

    from app.kernel.contracts.models import User

    async with Session() as session:
        await session.execute(delete(User).where(User.id == LOCAL_USER_ID))
        await session.commit()
    async with _client() as client:
        refused = await client.post(f"/api/writing/chapters/{uuid4()}/scenes", json={})
    assert refused.status_code == 409
    assert refused.json() == {"detail": "setup required"}


# --- Order: the whole set or a 409 naming the stored ids ------------------


async def test_reorder_rewrites_contiguously() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scenes = await _three_scenes(client, chapter_id)
        reordered = await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order",
            json={"ids": [scenes[2]["id"], scenes[0]["id"], scenes[1]["id"]]},
        )
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")
    assert reordered.status_code == 204
    assert [scene["title"] for scene in listed.json()] == ["Abfahrt", "Ankunft", "Nacht"]
    assert [scene["position"] for scene in listed.json()] == [1, 2, 3]


async def test_reorder_keeps_each_rows_updated_at() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scenes = await _three_scenes(client, chapter_id)
        await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order",
            json={"ids": [scene["id"] for scene in reversed(scenes)]},
        )
        for scene in scenes:
            reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
            # an arrangement is not a write (D8)
            assert reloaded.json()["updated_at"] == scene["updated_at"]


async def test_reorder_advances_the_novel_timestamp() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        scenes = await _three_scenes(client, chapter_id)
        before = datetime.fromisoformat(
            (await client.get(f"/api/writing/novels/{novel_id}")).json()["updated_at"]
        )
        await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order",
            json={"ids": [scene["id"] for scene in reversed(scenes)]},
        )
        after = datetime.fromisoformat(
            (await client.get(f"/api/writing/novels/{novel_id}")).json()["updated_at"]
        )
    assert after > before


async def test_reorder_refuses_a_missing_id_naming_the_stored_order() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scenes = await _three_scenes(client, chapter_id)
        # reorder once so the stored order differs from creation order
        stored = [scenes[2]["id"], scenes[0]["id"], scenes[1]["id"]]
        moved = await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order", json={"ids": stored}
        )
        assert moved.status_code == 204
        refused = await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order",
            json={"ids": [scenes[0]["id"], scenes[2]["id"]]},
        )
    assert refused.status_code == 409
    assert refused.json() == {"detail": {"code": "order_mismatch", "scene_ids": stored}}


async def test_reorder_refuses_an_extra_id() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scenes = await _three_scenes(client, chapter_id)
        refused = await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order",
            json={"ids": [scenes[0]["id"], scenes[1]["id"], scenes[2]["id"], str(uuid4())]},
        )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "order_mismatch"


async def test_reorder_refuses_a_foreign_id() -> None:
    foreign_scene = await _seed_foreign_scene()
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scenes = await _three_scenes(client, chapter_id)
        refused = await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order",
            json={"ids": [scenes[0]["id"], scenes[1]["id"], str(foreign_scene)]},
        )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "order_mismatch"
    # the refusal reached nothing beyond this chapter: the foreign row kept its place
    async with Session() as session:
        position = await session.scalar(
            text("SELECT position FROM scenes WHERE id = :id"), {"id": foreign_scene}
        )
    assert position == 1


async def test_reorder_refuses_a_duplicate_id() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scenes = await _three_scenes(client, chapter_id)
        refused = await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order",
            json={"ids": [scenes[0]["id"], scenes[1]["id"], scenes[2]["id"], scenes[1]["id"]]},
        )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "order_mismatch"


async def test_reorder_leaves_the_order_untouched_on_refusal() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        scenes = await _three_scenes(client, chapter_id)
        novel_before = (await client.get(f"/api/writing/novels/{novel_id}")).json()
        refused = await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order",
            json={"ids": [scene["id"] for scene in reversed(scenes)] + [str(uuid4())]},
        )
        assert refused.status_code == 409
        for scene in scenes:
            reloaded = await client.get(f"/api/writing/scenes/{scene['id']}")
            assert reloaded.json()["position"] == scene["position"]
            assert reloaded.json()["updated_at"] == scene["updated_at"]
        novel_after = (await client.get(f"/api/writing/novels/{novel_id}")).json()
    assert novel_after["updated_at"] == novel_before["updated_at"]


async def test_reorder_an_empty_chapter_accepts_the_empty_whole() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        reordered = await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order", json={"ids": []}
        )
    assert reordered.status_code == 204


async def test_reorder_answers_404_for_a_never_known_chapter() -> None:
    async with _client() as client:
        refused = await client.put(f"/api/writing/chapters/{uuid4()}/scene-order", json={"ids": []})
    assert refused.status_code == 404
    assert refused.json()["detail"] == "chapter not found"


async def test_reorder_answers_404_for_a_foreign_chapter() -> None:
    _, chapter_id = await _seed_foreign_chapter()
    async with _client() as client:
        refused = await client.put(
            f"/api/writing/chapters/{chapter_id}/scene-order", json={"ids": []}
        )
    assert refused.status_code == 404


async def test_reorder_conflicts_carry_their_order_key() -> None:
    """The service refusal names the ids it carries by key: a chapter whole
    answers ``chapter_ids``, a scene whole ``scene_ids`` — the one field the
    409 body names beside its code, so the client reverts to the stored
    order by the same key at both levels."""
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        scenes = await _three_scenes(client, chapter_id)
    async with Session() as session:
        service = WritingService(session, LOCAL_USER_ID)
        with pytest.raises(OrderMismatchError) as chapters_refused:
            await service.reorder_chapters(UUID(novel_id), [UUID(chapter_id), uuid4()])
        with pytest.raises(OrderMismatchError) as scenes_refused:
            await service.reorder_scenes(UUID(chapter_id), [UUID(scenes[0]["id"])])
    assert chapters_refused.value.key == "chapter_ids"
    assert scenes_refused.value.key == "scene_ids"


# --- Split: one atomic seat, one atomic undo ------------------------------


async def _split(client: AsyncClient, scene_id: str, **fields: object) -> Any:
    return await client.post(f"/api/writing/scenes/{scene_id}/split", json=fields)


async def _undo_split(client: AsyncClient, scene_id: str, **fields: object) -> Any:
    return await client.post(f"/api/writing/scenes/{scene_id}/split/undo", json=fields)


async def test_split_updates_the_old_scene_and_inserts_the_new_one_after_it() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        first = await _create_scene(client, chapter_id, title="Ankunft", body="Erster Teil.")
        middle = await _create_scene(
            client,
            chapter_id,
            title="Nacht",
            body="Der Nebel kam von See.\n\nDer Hafen lag still.",
        )
        last = await _create_scene(client, chapter_id, title="Abfahrt", body="Letzter Teil.")
        split = await _split(
            client,
            middle["id"],
            title="Hafen",
            before="Der Nebel kam von See.",
            after="Der Hafen lag still.",
        )
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")

    assert split.status_code == 201
    body = split.json()
    # The old scene keeps its title and labels; only its prose moved.
    assert body["scene"]["id"] == middle["id"]
    assert body["scene"]["title"] == "Nacht"
    assert body["scene"]["body"] == "Der Nebel kam von See."
    assert body["scene"]["position"] == 2
    assert body["scene"]["word_count"] == 5
    # The new scene carries the requested title and empty labels.
    assert body["created"]["title"] == "Hafen"
    assert body["created"]["body"] == "Der Hafen lag still."
    assert body["created"]["position"] == 3
    assert body["created"]["word_count"] == 4
    assert body["created"]["setting"] is None
    assert body["created"]["story_time"] is None

    assert [scene["id"] for scene in listed.json()] == [
        first["id"],
        middle["id"],
        body["created"]["id"],
        last["id"],
    ]
    assert [scene["position"] for scene in listed.json()] == [1, 2, 3, 4]
    # The following scene moved down a number; its "last written" did not (D8).
    assert listed.json()[3]["updated_at"] == last["updated_at"]


async def test_split_keeps_list_structure() -> None:
    canonical_before = "- eins\n\n    - zwei"
    canonical_after = "- vier\n\n    - fünf"
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="- eins\n  - zwei\n\n- vier\n  - fünf")
        split = await _split(
            client,
            scene["id"],
            before="- eins\n  - zwei",
            after="- vier\n  - fünf",
        )
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")

    assert split.status_code == 201
    body = split.json()
    # The service canonicalizes each slice through the one scene profile, so
    # both stored bodies are the normalizer's canonical nested-list text.
    assert body["scene"]["body"] == canonical_before
    assert body["created"]["body"] == canonical_after
    assert body["scene"]["word_count"] == 2
    assert body["created"]["word_count"] == 2
    assert [scene["body"] for scene in listed.json()] == [canonical_before, canonical_after]


async def test_split_refuses_a_stale_expected_version() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="Der erste Satz.")
        stamp = scene["body_version"]
        saved = await client.put(
            f"/api/writing/scenes/{scene['id']}", json={"body": "Der zweite Satz."}
        )
        assert saved.status_code == 200
        refused = await _split(
            client,
            scene["id"],
            title="Neu",
            before="Der zweite",
            after="Satz.",
            expected_version=stamp,
        )
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")

    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["code"] == "scene_conflict"
    assert detail["scene"]["body"] == "Der zweite Satz."
    assert detail["scene"]["body_version"] == saved.json()["body_version"]
    # Nothing moved: no second row, no body change.
    assert len(listed.json()) == 1
    assert listed.json()[0]["body"] == "Der zweite Satz."


async def test_split_at_the_end_creates_the_last_scene() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="Der Anfang.\n\nDas Ende.")
        split = await _split(client, scene["id"], before="Der Anfang.\n\nDas Ende.", after="")

    assert split.status_code == 201
    body = split.json()
    assert body["created"]["body"] == ""
    assert body["created"]["word_count"] == 0
    assert body["created"]["position"] == 2
    assert body["scene"]["position"] == 1


async def test_split_requires_an_owned_scene() -> None:
    scene_id = await _seed_foreign_scene()
    async with _client() as client:
        refused = await _split(client, str(scene_id), title="Eindringen", before="", after="")
    assert refused.status_code == 404
    assert refused.json()["detail"] == "scene not found"
    async with Session() as session:
        kept = await session.scalar(
            text("SELECT count(*) FROM scenes WHERE id = :id"), {"id": scene_id}
        )
    assert kept == 1


async def _split_for_undo(
    client: AsyncClient, chapter_id: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """One scene split into two non-empty halves, returned for the undo's stamps."""
    scene = await _create_scene(
        client,
        chapter_id,
        title="Ankunft",
        body="Der Nebel kam von See.\n\nDer Hafen lag still.",
    )
    split = await _split(
        client,
        scene["id"],
        title="Hafen",
        before="Der Nebel kam von See.",
        after="Der Hafen lag still.",
    )
    assert split.status_code == 201
    return split.json()["scene"], split.json()["created"]


async def test_undo_restores_the_original_body_and_removes_the_new_scene() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        original = "Der Nebel kam von See.\n\nDer Hafen lag still."
        scene = await _create_scene(client, chapter_id, body=original)
        split = await _split(
            client,
            scene["id"],
            title="Hafen",
            before="Der Nebel kam von See.\n\nDer Hafen lag still.",
            after="",
        )
        assert split.status_code == 201
        halves = split.json()
        undone = await _undo_split(
            client,
            scene["id"],
            body=original,
            next_scene_id=halves["created"]["id"],
            expected_version=halves["scene"]["body_version"],
            next_expected_version=halves["created"]["body_version"],
        )
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")
        gone = await client.get(f"/api/writing/scenes/{halves['created']['id']}")
        novel = await client.get(f"/api/writing/novels/{novel_id}")

    assert undone.status_code == 200
    assert undone.json()["body"] == original
    assert undone.json()["word_count"] == 9
    assert gone.status_code == 404
    assert [row["id"] for row in listed.json()] == [scene["id"]]
    assert [row["position"] for row in listed.json()] == [1]
    assert novel.json()["word_count"] == 9


async def test_undo_advances_the_chapter_timestamp() -> None:
    """The chapter stamp is also planning's compare-and-swap: the undo deletes
    the split's successor, nulling any plan's scene_id through the FK, so the
    stamp the dock holds must move and the next save meets a conflict, not a
    422 for the lost id."""
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        old_scene, created = await _split_for_undo(client, chapter_id)
        before = datetime.fromisoformat(
            (await client.get(f"/api/writing/chapters/{chapter_id}")).json()["updated_at"]
        )
        undone = await _undo_split(
            client,
            old_scene["id"],
            body="Der Nebel kam von See.\n\nDer Hafen lag still.",
            next_scene_id=created["id"],
            expected_version=old_scene["body_version"],
            next_expected_version=created["body_version"],
        )
        after = datetime.fromisoformat(
            (await client.get(f"/api/writing/chapters/{chapter_id}")).json()["updated_at"]
        )
    assert undone.status_code == 200
    assert after > before


async def test_undo_refuses_when_the_next_scene_moved() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        old_scene, created = await _split_for_undo(client, chapter_id)
        # Another tab edits the new scene: the stamp the undo carries is stale.
        moved = await client.put(
            f"/api/writing/scenes/{created['id']}", json={"body": "Ganz anders."}
        )
        assert moved.status_code == 200
        refused = await _undo_split(
            client,
            old_scene["id"],
            body="Der Nebel kam von See.\n\nDer Hafen lag still.",
            next_scene_id=created["id"],
            expected_version=old_scene["body_version"],
            next_expected_version=created["body_version"],
        )
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")

    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["code"] == "scene_conflict"
    assert detail["scene"]["id"] == created["id"]
    assert detail["scene"]["body"] == "Ganz anders."
    # Nothing was written: both rows stand, the old body untouched.
    assert [row["id"] for row in listed.json()] == [old_scene["id"], created["id"]]
    assert listed.json()[0]["body"] == old_scene["body"]


async def test_undo_refuses_a_non_adjacent_next_scene() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        first = await _create_scene(client, chapter_id, title="Ankunft")
        middle = await _create_scene(client, chapter_id, title="Nacht")
        last = await _create_scene(client, chapter_id, title="Abfahrt")
        split = await _split(
            client,
            middle["id"],
            title="Hafen",
            before="Der Nebel kam.",
            after="Der Hafen lag.",
        )
        assert split.status_code == 201
        # The created scene is the immediate successor; the last scene is not.
        refused = await _undo_split(
            client,
            middle["id"],
            body="Der Nebel kam.\n\nDer Hafen lag.",
            next_scene_id=last["id"],
        )
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")

    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "scene_conflict"
    assert refused.json()["detail"]["scene"]["id"] == last["id"]
    # Nothing was deleted: the split's four rows still stand, contiguous.
    assert [row["id"] for row in listed.json()] == [
        first["id"],
        middle["id"],
        split.json()["created"]["id"],
        last["id"],
    ]
    assert [row["position"] for row in listed.json()] == [1, 2, 3, 4]


async def test_split_can_empty_the_old_scene() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="Der Nebel kam von See.")
        split = await _split(client, scene["id"], before="", after="Der Nebel kam von See.")

    assert split.status_code == 201
    body = split.json()
    assert body["scene"]["body"] == ""
    assert body["scene"]["word_count"] == 0
    assert body["created"]["body"] == "Der Nebel kam von See."
    assert body["created"]["word_count"] == 5


async def test_a_split_title_is_trimmed() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="Der Nebel kam von See.")
        split = await _split(
            client, scene["id"], title="  Hafen  ", before="Der Nebel kam von See."
        )

    assert split.status_code == 201
    assert split.json()["created"]["title"] == "Hafen"


async def test_split_accepts_a_matching_expected_version() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(
            client, chapter_id, body="Der Nebel kam von See.\n\nDer Hafen lag still."
        )
        split = await _split(
            client,
            scene["id"],
            before="Der Nebel kam von See.",
            after="Der Hafen lag still.",
            expected_version=scene["body_version"],
        )

    assert split.status_code == 201
    assert split.json()["scene"]["body"] == "Der Nebel kam von See."
    assert split.json()["created"]["body"] == "Der Hafen lag still."


async def test_undo_refuses_a_stale_old_stamp() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        old_scene, created = await _split_for_undo(client, chapter_id)
        moved = await client.put(
            f"/api/writing/scenes/{old_scene['id']}", json={"body": "Anders hier."}
        )
        assert moved.status_code == 200
        refused = await _undo_split(
            client,
            old_scene["id"],
            body="Der Nebel kam von See.\n\nDer Hafen lag still.",
            next_scene_id=created["id"],
            expected_version=old_scene["body_version"],
        )
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")

    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["code"] == "scene_conflict"
    assert detail["scene"]["id"] == old_scene["id"]
    assert detail["scene"]["body"] == "Anders hier."
    # Nothing was written: both rows stand, the new scene included.
    assert [row["id"] for row in listed.json()] == [old_scene["id"], created["id"]]


async def test_undo_reports_the_old_scene_when_both_stamps_moved() -> None:
    """The URL's subject answers first: a stale old stamp names the old
    scene even when the split's row also moved."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        old_scene, created = await _split_for_undo(client, chapter_id)
        await client.put(f"/api/writing/scenes/{old_scene['id']}", json={"body": "Anders hier."})
        await client.put(f"/api/writing/scenes/{created['id']}", json={"body": "Anders dort."})
        refused = await _undo_split(
            client,
            old_scene["id"],
            body="Der Nebel kam von See.\n\nDer Hafen lag still.",
            next_scene_id=created["id"],
            expected_version=old_scene["body_version"],
            next_expected_version=created["body_version"],
        )

    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["code"] == "scene_conflict"
    assert detail["scene"]["id"] == old_scene["id"]
    assert detail["scene"]["body"] == "Anders hier."


async def test_undo_refuses_a_repeat_and_deletes_nothing() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        original = "Der Nebel kam von See.\n\nDer Hafen lag still."
        scene = await _create_scene(client, chapter_id, body=original)
        split = await _split(
            client,
            scene["id"],
            title="Hafen",
            before="Der Nebel kam von See.",
            after="Der Hafen lag still.",
        )
        halves = split.json()
        first = await _undo_split(
            client,
            scene["id"],
            body=original,
            next_scene_id=halves["created"]["id"],
            expected_version=halves["scene"]["body_version"],
            next_expected_version=halves["created"]["body_version"],
        )
        assert first.status_code == 200
        again = await _undo_split(
            client,
            scene["id"],
            body=original,
            next_scene_id=halves["created"]["id"],
        )
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")

    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "scene_conflict"
    # The split's row is gone; the repeat removed nothing else.
    assert [row["id"] for row in listed.json()] == [scene["id"]]
    assert listed.json()[0]["body"] == original


async def test_undo_refuses_an_absent_or_unowned_next_scene() -> None:
    foreign = await _seed_foreign_scene()
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="Der Nebel kam.")
        for next_id in (str(uuid4()), str(foreign)):
            refused = await _undo_split(
                client,
                scene["id"],
                body="Der Nebel kam.",
                next_scene_id=next_id,
            )
            assert refused.status_code == 409
            assert refused.json()["detail"]["code"] == "scene_conflict"
            assert refused.json()["detail"]["scene"]["id"] == scene["id"]
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")

    assert [row["id"] for row in listed.json()] == [scene["id"]]
    assert listed.json()[0]["body"] == "Der Nebel kam."
    # The foreign row was never touched: still one scene in its chapter.
    async with Session() as session:
        kept = await session.scalar(
            text("SELECT count(*) FROM scenes WHERE id = :id"), {"id": foreign}
        )
    assert kept == 1


@pytest.mark.parametrize("operation", ["split", "undo-split"])
async def test_split_and_undo_compare_through_the_seam(
    monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    """A split and its undo each ask the compare seam (``scene_compare``) for every
    stamp verdict before the word delta: the symbols the ``scenes`` module binds
    are patched there, and each write is seen asking exactly in that order -- the
    split once, the undo twice (the URL's subject first, then the successor) --
    with the carried stamps and the committed prose, and answering 201 or 200."""
    real_stamp_moved, real_bodies_delta = scenes.stamp_moved, scenes.bodies_delta
    seen: list[tuple[object, ...]] = []

    def stamp_moved(expected: str | None, old_body: str, *, body_written: bool = True) -> bool:
        seen.append(("stamp_moved", expected, old_body, body_written))
        return real_stamp_moved(expected, old_body, body_written=body_written)

    def bodies_delta(before: list[int], after: list[int]) -> int:
        seen.append(("bodies_delta", before, after))
        return real_bodies_delta(before, after)

    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        if operation == "split":
            scene = await _create_scene(client, chapter_id, body="eins zwei drei")
            monkeypatch.setattr(scenes, "stamp_moved", stamp_moved)
            monkeypatch.setattr(scenes, "bodies_delta", bodies_delta)
            response = await _split(
                client,
                scene["id"],
                title="Teil",
                before="eins zwei",
                after="drei vier fünf",
                expected_version=scene["body_version"],
            )
            asks = [
                ("stamp_moved", scene["body_version"], "eins zwei drei", True),
                ("bodies_delta", [3], [2, 3]),
            ]
            assert response.json()["scene"]["body"] == "eins zwei"
            assert response.json()["created"]["body"] == "drei vier fünf"
        else:
            # The split that makes the successor runs unspied: only the undo's asks count.
            old_scene, created = await _split_for_undo(client, chapter_id)
            monkeypatch.setattr(scenes, "stamp_moved", stamp_moved)
            monkeypatch.setattr(scenes, "bodies_delta", bodies_delta)
            restored = "Der Nebel kam von See.\n\nDer Hafen lag noch immer still."
            response = await _undo_split(
                client,
                old_scene["id"],
                body=restored,
                next_scene_id=created["id"],
                expected_version=old_scene["body_version"],
                next_expected_version=created["body_version"],
            )
            asks = [
                ("stamp_moved", old_scene["body_version"], "Der Nebel kam von See.", True),
                ("stamp_moved", created["body_version"], "Der Hafen lag still.", True),
                ("bodies_delta", [5, 4], [11]),
            ]
            assert response.json()["body"] == restored

    assert response.status_code == (201 if operation == "split" else 200), response.text
    assert seen == asks


# --- Positions: the allocator under the book's lock (#521) ----------------


async def test_scenes_created_at_once_get_distinct_positions() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))

    async def create_one() -> int:
        async with _client() as client:
            response = await client.post(f"/api/writing/chapters/{chapter_id}/scenes", json={})
            return response.status_code

    codes = await asyncio.gather(*(create_one() for _ in range(8)))
    assert codes == [201] * 8
    async with _client() as client:
        listed = await client.get(f"/api/writing/chapters/{chapter_id}/scenes")
    assert [scene["position"] for scene in listed.json()] == list(range(1, 9))


# --- Derived reads: the one whitespace rule, scenes the source ------------


async def test_scene_word_count_follows_the_shelves_whitespace_rule() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        near = chr(0x00A0) + "zwei" + chr(0x2007) + "drei" + chr(0x202F) + "vier"
        scene = await _create_scene(client, chapter_id, body="  eins" + near + "  ")
        empty = await _create_scene(client, chapter_id, body=chr(0x3000) + " \t")
    assert scene["word_count"] == 4
    assert empty["word_count"] == 0


async def test_scene_word_count_ignores_the_profile_syntax() -> None:
    """Emphasis and a thematic break are not words; the SQL projection strips
    them exactly as the editor's countWords does."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="**eins** *zwei*\n\ndrei\n\n---")
    assert scene["word_count"] == 3


async def test_scene_word_count_ignores_list_markers() -> None:
    """A list marker is structure, not a word: the SQL strip mirrors the
    parser's plain projection for bullets and ordered lists."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="- eins\n- zwei\n\n1. drei")
    assert scene["word_count"] == 3


async def test_scene_word_count_keeps_escaped_literal_markers() -> None:
    """A serialized literal marker is prose, not structure: the SQL strip
    leaves it for the projection, which keeps the marker token. A 10-digit
    number line is not an ordered marker under CommonMark, so it stays prose
    too."""
    bodies = (
        "\\- keine Liste",
        "\\+ keine Liste",
        "1\\. keine Liste",
        "\\---",
        "\\## keine Ueberschrift",
        "1234567890. keine Liste",
    )
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        for body in bodies:
            scene = await _create_scene(client, chapter_id, body=body)
            expected = len(project_text(body, SCENE_PROFILE_ID).split())
            assert scene["word_count"] == expected, body


async def test_scene_word_count_matches_the_shared_content_projection() -> None:
    corpus = json.loads(await asyncio.to_thread(CORPUS_PATH.read_text, encoding="utf-8"))
    entries = [entry for entry in corpus["entries"] if entry["profile"].startswith("scene-prose/")]
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        for entry in entries:
            scene = await _create_scene(client, chapter_id, body=entry["canonical"])
            expected = len(project_text(entry["canonical"], SCENE_PROFILE_ID).split())
            assert scene["word_count"] == expected, entry["name"]


async def test_a_scene_write_stores_canonical_profile_text() -> None:
    """The service is the one normalization boundary: an older client or a
    direct API call stores canonical text, never raw markers. Headings still
    degrade to paragraphs; lists are the profile's own now."""
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        created = await _create_scene(client, chapter_id, body="## Heading\n\n**fett**")
        assert created["body"] == "Heading\n\n**fett**"
        listed = await _create_scene(client, chapter_id, body="- item")
        assert listed["body"] == "- item"
        updated = await client.put(
            f"/api/writing/scenes/{created['id']}",
            json={"body": "- item\n\n*soft*"},
        )
        assert updated.status_code == 200
        assert updated.json()["body"] == "- item\n\n*soft*"
        ordered = await client.put(
            f"/api/writing/scenes/{created['id']}",
            json={"body": "1. eins\n2. zwei"},
        )
        assert ordered.status_code == 200
        assert ordered.json()["body"] == "1. eins\n2. zwei"


async def test_chapter_read_carries_scene_count_and_word_count() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        await _create_scene(client, chapter_id, body="eins zwei drei")
        await _create_scene(client, chapter_id, body="vier")
        chapter = await client.get(f"/api/writing/chapters/{chapter_id}")
        listed = await client.get(f"/api/writing/novels/{novel_id}/chapters")
    assert chapter.json()["scene_count"] == 2
    assert chapter.json()["word_count"] == 4
    assert listed.json()[0]["scene_count"] == 2
    assert listed.json()[0]["word_count"] == 4


async def test_an_empty_chapter_reads_honestly() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        chapter = await client.get(f"/api/writing/chapters/{chapter_id}")
        listed = await client.get(f"/api/writing/novels/{novel_id}/chapters")
    assert chapter.json()["scene_count"] == 0
    assert chapter.json()["word_count"] == 0
    assert listed.json()[0]["scene_count"] == 0
    assert listed.json()[0]["word_count"] == 0


async def test_chapter_word_count_tracks_a_scene_write() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        scene = await _create_scene(client, chapter_id, body="eins zwei")
        await client.put(f"/api/writing/scenes/{scene['id']}", json={"body": "eins zwei drei"})
        chapter = await client.get(f"/api/writing/chapters/{chapter_id}")
    assert chapter.json()["word_count"] == 3


async def test_novel_word_count_sums_the_scenes_across_chapters() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client)
        first = await _create_chapter(client, novel_id, "Ankunft")
        second = await _create_chapter(client, novel_id, "Die Stadt")
        await _create_scene(client, first, body="eins zwei drei")
        await _create_scene(client, second, body="vier fünf")
        await _create_scene(client, second, body="sechs")
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        listed = await client.get("/api/writing/novels")
    assert fetched.json()["word_count"] == 6
    assert fetched.json()["chapter_count"] == 2
    row = next(novel for novel in listed.json() if novel["id"] == novel_id)
    assert row["word_count"] == 6


async def test_a_chapter_with_no_scenes_contributes_no_words() -> None:
    """The chapter is a grouping shell (W4 §5): its words are its scenes' own,
    so a chapter with no scenes reads zero — an empty chapter is a real state
    (D16), and the prose column the shell once carried is gone."""
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        chapter = await client.get(f"/api/writing/chapters/{chapter_id}")
        assert fetched.json()["word_count"] == 0
        assert chapter.json()["word_count"] == 0
        assert chapter.json()["scene_count"] == 0
        # The words arrive only when a scene carries prose.
        await _create_scene(client, chapter_id, body="alte Prosa hier")
        recounted = await client.get(f"/api/writing/chapters/{chapter_id}")
    assert recounted.json()["word_count"] == 3
    assert recounted.json()["scene_count"] == 1


# --- Activity: the ledger follows the prose onto scenes -------------------


async def _today_words(client: AsyncClient) -> int:
    response = await client.get("/api/writing/activity")
    assert response.status_code == 200
    return response.json()["today_words"]


async def test_scene_create_with_prose_feeds_the_activity() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        assert await _today_words(client) == 0
        await _create_scene(client, chapter_id, body="eins zwei drei")
        assert await _today_words(client) == 3


async def test_an_empty_scene_create_records_no_activity() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        await _create_scene(client, chapter_id)
        assert await _today_words(client) == 0


async def test_scene_update_counts_the_diff_not_the_total() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="eins zwei drei")
        await client.put(
            f"/api/writing/scenes/{scene['id']}", json={"body": "eins zwei drei vier fünf"}
        )
        assert await _today_words(client) == 5
        await client.put(f"/api/writing/scenes/{scene['id']}", json={"body": "eins"})
        assert await _today_words(client) == 1


async def test_a_title_only_scene_edit_records_no_activity() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="eins zwei")
        await client.put(f"/api/writing/scenes/{scene['id']}", json={"title": "Neu"})
        assert await _today_words(client) == 2


async def test_scene_delete_counts_negative() -> None:
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, body="eins zwei drei")
        await client.delete(f"/api/writing/scenes/{scene['id']}")
        assert await _today_words(client) == 0


async def test_chapter_delete_accounts_its_scenes_words() -> None:
    """The cascade takes the scenes; the day loses the words they held —
    the sum across the chapter's scenes, not the interim chapter body."""
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        await _create_scene(client, chapter_id, body="eins zwei")
        await _create_scene(client, chapter_id, body="drei vier fünf")
        assert await _today_words(client) == 5
        deleted = await client.delete(f"/api/writing/chapters/{chapter_id}")
        assert deleted.status_code == 204
        assert await _today_words(client) == 0
