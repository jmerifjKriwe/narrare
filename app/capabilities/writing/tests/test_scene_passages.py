"""Scene passages: library passages attached to a scene, in attach order.

The link is writing-owned: attach validates the scene and the chunk both
belong to the user, a duplicate answers the named 409, and the list carries
the budget verdict (``included``) computed by the one packing helper the
continuation will use. Lifecycle: a scene delete cascades the links, a
split keeps them on the pre-split scene only, a novel duplicate copies
them onto the copied scenes, a document delete cascades through its
chunks, and a novel import starts with none — chunk ids belong to the
caller's library, not to the interchange format.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text
from sqlalchemy import text as sa_text

from app.api.main import app
from app.capabilities.writing.models import ScenePassage
from app.capabilities.writing.repository import ScenePassageRepository
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Chunk, Scene
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.interchange import ArchiveTree
from app.kernel.interchange.engine import export_novel, import_archive

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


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


async def _scene(client: AsyncClient) -> dict[str, Any]:
    """One novel, chapter and scene through the API; the scene read back."""
    chapter_id = await _create_chapter(client, await _create_novel(client))
    return await _create_scene(client, chapter_id, title="Szene", body="Prosa.")


async def _ingest(
    text: str, title: str = "Notizen", user_id: UUID = LOCAL_USER_ID
) -> tuple[UUID, list[UUID]]:
    """Ingest through the knowledge capability's HTTP door (multipart upload
    plus its public chunk list); (document id, chunk ids in order). Writing
    tests never import knowledge's service — the door is the contract.

    The HTTP door serves the local user, so a foreign-owner fixture flips
    the ingested rows' owner in SQL afterwards — the same ownership the
    service-level ingest stamped, re-stamped on the contract tables."""
    async with _client() as client:
        uploaded = await client.post(
            "/api/knowledge/documents",
            files={"file": (f"{title}.txt", text.encode("utf-8"), "text/plain")},
            data={"title": title},
        )
        assert uploaded.status_code == 201, uploaded.text
        document_id = UUID(uploaded.json()["id"])
        chunks = await client.get(f"/api/knowledge/documents/{document_id}/chunks")
        assert chunks.status_code == 200, chunks.text
        chunk_ids = [UUID(row["id"]) for row in chunks.json()]
    if user_id != LOCAL_USER_ID:
        async with Session() as session:
            await session.execute(
                sa_text("UPDATE documents SET user_id = :user WHERE id = :doc"),
                {"user": user_id, "doc": document_id},
            )
            await session.execute(
                sa_text("UPDATE chunks SET user_id = :user WHERE document_id = :doc"),
                {"user": user_id, "doc": document_id},
            )
            await session.commit()
    return document_id, chunk_ids


def _two_chunks(first: str, second: str) -> str:
    """Two paragraphs long enough to stay separate chunks: the chunker
    groups paragraphs up to roughly 800 characters together, so short
    paragraphs would land in one chunk."""
    return first + " " + "Wort " * 90 + "\n\n" + second + " " + "Wort " * 90


async def _attach(client: AsyncClient, scene_id: str, chunk_id: UUID) -> Any:
    return await client.post(
        f"/api/writing/scenes/{scene_id}/passages", json={"chunk_id": str(chunk_id)}
    )


async def _list(client: AsyncClient, scene_id: str) -> Any:
    return await client.get(f"/api/writing/scenes/{scene_id}/passages")


async def _passages(client: AsyncClient, scene_id: str) -> list[dict[str, Any]]:
    listed = await _list(client, scene_id)
    assert listed.status_code == 200
    return listed.json()


async def _seed_foreign_scene() -> UUID:
    """A scene another user owns, hanging off a foreign chapter."""
    await seed_user(OTHER_USER)
    novel_id, chapter_id, scene_id = uuid4(), uuid4(), uuid4()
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


# --- attach, list, budget verdict ------------------------------------------


async def test_attach_returns_the_passage_with_its_document_title() -> None:
    text = _two_chunks("Leuchtturm am Horizont.", "Zweiter Absatz.")
    _, chunk_ids = await _ingest(text, "Recherche")
    assert len(chunk_ids) == 2
    async with _client() as client:
        scene = await _scene(client)
        attached = await _attach(client, scene["id"], chunk_ids[0])

    assert attached.status_code == 201
    body = attached.json()
    assert body["id"]
    assert body["scene_id"] == scene["id"]
    assert body["chunk_id"] == str(chunk_ids[0])
    assert body["document_title"] == "Recherche"
    assert body["document_id"]
    assert body["text"] == text.split("\n\n")[0].strip()
    assert body["chunk_position"] == 0
    assert body["position"] == 0
    assert body["included"] is True


async def test_list_returns_attach_order_not_chunk_order() -> None:
    _, chunk_ids = await _ingest(_two_chunks("Erster Absatz.", "Zweiter Absatz."), "Recherche")
    assert len(chunk_ids) == 2
    async with _client() as client:
        scene = await _scene(client)
        first = await _attach(client, scene["id"], chunk_ids[1])
        second = await _attach(client, scene["id"], chunk_ids[0])
        assert first.status_code == 201
        assert second.status_code == 201
        rows = await _passages(client, scene["id"])

    assert [row["chunk_id"] for row in rows] == [str(chunk_ids[1]), str(chunk_ids[0])]
    assert [row["position"] for row in rows] == [0, 1]
    assert [row["chunk_position"] for row in rows] == [1, 0]
    assert [row["included"] for row in rows] == [True, True]


async def test_the_same_chunk_may_attach_to_many_scenes() -> None:
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        first = await _create_scene(client, chapter_id, title="Eins")
        second = await _create_scene(client, chapter_id, title="Zwei")
        assert (await _attach(client, first["id"], chunk_ids[0])).status_code == 201
        assert (await _attach(client, second["id"], chunk_ids[0])).status_code == 201
        assert len(await _passages(client, first["id"])) == 1
        assert len(await _passages(client, second["id"])) == 1


async def test_a_second_attach_of_the_same_chunk_is_the_named_409() -> None:
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    async with _client() as client:
        scene = await _scene(client)
        assert (await _attach(client, scene["id"], chunk_ids[0])).status_code == 201
        duplicate = await _attach(client, scene["id"], chunk_ids[0])

    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "this passage is already attached to this scene"}


async def test_a_race_past_the_check_is_the_same_named_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1325: the check-then-insert window is closed by the unique key.

    The real pre-check runs and finds no link, then a competing attach
    commits the same link in a separate session before the tested insert
    flushes; the insert trips the unique index and the service maps that
    ``IntegrityError`` to the same named 409 the sequential duplicate
    answers — not a bare 500.
    """
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    async with _client() as client:
        scene = await _scene(client)
        original_find = ScenePassageRepository.find

        async def find_raced(
            repository: ScenePassageRepository, scene_id: UUID, chunk_id: UUID
        ) -> ScenePassage | None:
            result = await original_find(repository, scene_id, chunk_id)
            # The real read ran and found no link yet — the race is the seam.
            assert result is None
            async with Session() as other:
                other.add(
                    ScenePassage(
                        user_id=LOCAL_USER_ID,
                        scene_id=scene_id,
                        chunk_id=chunk_id,
                        position=0,
                    )
                )
                await other.commit()
            return result

        monkeypatch.setattr(ScenePassageRepository, "find", find_raced)
        duplicate = await _attach(client, scene["id"], chunk_ids[0])
        rows = await _passages(client, scene["id"])

    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "this passage is already attached to this scene"}
    assert [row["chunk_id"] for row in rows] == [str(chunk_ids[0])]


async def test_a_chunk_vanished_in_the_attach_race_answers_the_passage_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1337: a chunk the knowledge side deletes between the ownership read
    and the flush trips the chunk foreign key at flush — the same scoped
    absence the vanished-chunk pre-check answers, 404 ``passage not
    found``, not a 500.

    The real duplicate pre-check runs and finds no link, then the chunk is
    deleted in a separate session before the insert flushes: the flush's
    23503 names the chunk constraint, and the service raises the same
    ``PassageNotFoundError`` the pre-check would have raised.
    """
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    async with _client() as client:
        scene = await _scene(client)

        original_find = ScenePassageRepository.find

        async def find_vanishing(
            repository: ScenePassageRepository, scene_id: UUID, chunk_id: UUID
        ) -> ScenePassage | None:
            result = await original_find(repository, scene_id, chunk_id)
            # The real read ran and found no link yet — the race is the seam.
            assert result is None
            async with Session() as other:
                await other.execute(delete(Chunk).where(Chunk.id == chunk_id))
                await other.commit()
            return result

        monkeypatch.setattr(ScenePassageRepository, "find", find_vanishing)

        attached = await _attach(client, scene["id"], chunk_ids[0])

    assert attached.status_code == 404
    assert attached.json() == {"detail": "passage not found"}


async def test_a_scene_vanished_in_the_attach_race_answers_the_scene_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1337: a scene deleted between the reads and the flush trips the
    scene foreign key — the scoped absence answers 404 ``scene not found``,
    not a mislabelled missing passage and not a 500.

    The same second-session seam as the vanished chunk, one level up: the
    flush's 23503 names the scene constraint, and the service raises the
    ``NotFoundError`` the vanished-scene pre-check would have raised.
    """
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    async with _client() as client:
        scene = await _scene(client)

        original_find = ScenePassageRepository.find

        async def find_vanishing_scene(
            repository: ScenePassageRepository, scene_id: UUID, chunk_id: UUID
        ) -> ScenePassage | None:
            result = await original_find(repository, scene_id, chunk_id)
            # The real read ran and found no link yet — the race is the seam.
            assert result is None
            async with Session() as other:
                await other.execute(delete(Scene).where(Scene.id == scene_id))
                await other.commit()
            return result

        monkeypatch.setattr(ScenePassageRepository, "find", find_vanishing_scene)

        attached = await _attach(client, scene["id"], chunk_ids[0])

    assert attached.status_code == 404
    assert attached.json() == {"detail": "scene not found"}


async def test_passages_beyond_the_budget_are_attached_but_not_included() -> None:
    # Two whole paragraphs => two chunks; together they pass the fixed
    # ceiling, so the second stays attached as overflow (included=false).
    _, chunk_ids = await _ingest("a" * 2000 + "\n\n" + "b" * 1000, "Lang")
    assert len(chunk_ids) == 2
    async with _client() as client:
        scene = await _scene(client)
        assert (await _attach(client, scene["id"], chunk_ids[0])).status_code == 201
        second = await _attach(client, scene["id"], chunk_ids[1])
        rows = await _passages(client, scene["id"])

    assert second.status_code == 201
    assert second.json()["included"] is False
    assert [row["included"] for row in rows] == [True, False]


async def test_a_first_passage_larger_than_the_budget_is_not_included() -> None:
    _, chunk_ids = await _ingest("x" * 3000, "Riesig")
    async with _client() as client:
        scene = await _scene(client)
        attached = await _attach(client, scene["id"], chunk_ids[0])

    assert attached.status_code == 201
    assert attached.json()["included"] is False


def test_the_packing_helper_packs_a_whole_prefix_only() -> None:
    from app.capabilities.writing.passages import (
        PASSAGES_HEADING,
        PASSAGES_INTRO,
        included_prefix,
        passage_block,
    )

    assert included_prefix([]) == 0
    assert passage_block([]) == ""
    texts = ["a" * 2000, "b" * 1000]
    assert included_prefix(texts) == 1
    block = passage_block(texts)
    assert block.startswith(PASSAGES_HEADING + "\n\n" + PASSAGES_INTRO + "\n\n")
    assert "a" * 2000 in block
    assert "bbb" not in block
    assert included_prefix(["x" * 3000]) == 0
    assert passage_block(["x" * 3000]) == ""


def test_the_budget_boundary_is_exact_at_the_ceiling() -> None:
    """#1325: exactly the ceiling is included, one character more is not.

    The block is the heading, the intro and the one text; the lengths come
    from the imported constants, so the boundary stays honest if the budget
    or either fixed line moves. ``PASSAGE_CHAR_BUDGET`` is inclusive.
    """
    from app.capabilities.writing.passages import (
        PASSAGE_CHAR_BUDGET,
        PASSAGES_HEADING,
        PASSAGES_INTRO,
        included_prefix,
        passage_block,
    )

    overhead = len(PASSAGES_HEADING) + 2 + len(PASSAGES_INTRO) + 2
    at_ceiling = "a" * (PASSAGE_CHAR_BUDGET - overhead)
    assert included_prefix([at_ceiling]) == 1
    assert len(passage_block([at_ceiling])) == PASSAGE_CHAR_BUDGET
    assert passage_block([at_ceiling]).endswith(at_ceiling)

    over = at_ceiling + "b"
    assert included_prefix([over]) == 0
    assert passage_block([over]) == ""


# --- ownership refusals -----------------------------------------------------


async def test_attach_answers_scene_not_found_for_a_foreign_scene() -> None:
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    foreign_scene = await _seed_foreign_scene()
    async with _client() as client:
        refused = await _attach(client, str(foreign_scene), chunk_ids[0])
        unknown = await _attach(client, str(uuid4()), chunk_ids[0])

    assert refused.status_code == 404
    assert refused.json() == {"detail": "scene not found"}
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "scene not found"}


async def test_attach_answers_passage_not_found_for_a_foreign_chunk() -> None:
    await seed_user(OTHER_USER)
    _, foreign_chunks = await _ingest("Geheimer Absatz.", "Fremd", user_id=OTHER_USER)
    async with _client() as client:
        scene = await _scene(client)
        refused = await _attach(client, scene["id"], foreign_chunks[0])
        unknown = await _attach(client, scene["id"], uuid4())
        rows = await _passages(client, scene["id"])

    assert refused.status_code == 404
    assert refused.json() == {"detail": "passage not found"}
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "passage not found"}
    assert rows == []


async def test_list_answers_scene_not_found_for_a_foreign_scene() -> None:
    foreign_scene = await _seed_foreign_scene()
    async with _client() as client:
        refused = await _list(client, str(foreign_scene))

    assert refused.status_code == 404
    assert refused.json() == {"detail": "scene not found"}


async def test_detach_answers_passage_not_found_outside_its_scene() -> None:
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.\n\nZweiter Absatz.", "Recherche")
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        first = await _create_scene(client, chapter_id, title="Eins")
        second = await _create_scene(client, chapter_id, title="Zwei")
        attached = await _attach(client, first["id"], chunk_ids[0])
        assert attached.status_code == 201
        # The link lives on the first scene; detaching it from the second
        # answers the scoped absence, and an unknown id answers the same.
        wrong_scene = await client.delete(
            f"/api/writing/scenes/{second['id']}/passages/{attached.json()['id']}"
        )
        unknown = await client.delete(f"/api/writing/scenes/{first['id']}/passages/{uuid4()}")

    assert wrong_scene.status_code == 404
    assert wrong_scene.json() == {"detail": "passage not found"}
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "passage not found"}


async def test_detach_answers_scene_not_found_for_a_foreign_scene() -> None:
    foreign_scene = await _seed_foreign_scene()
    async with _client() as client:
        refused = await client.delete(f"/api/writing/scenes/{foreign_scene}/passages/{uuid4()}")

    assert refused.status_code == 404
    assert refused.json() == {"detail": "scene not found"}


# --- detach -----------------------------------------------------------------


async def test_detach_removes_exactly_the_one_link() -> None:
    _, chunk_ids = await _ingest(_two_chunks("Erster Absatz.", "Zweiter Absatz."), "Recherche")
    assert len(chunk_ids) == 2
    async with _client() as client:
        scene = await _scene(client)
        first = (await _attach(client, scene["id"], chunk_ids[0])).json()
        second = (await _attach(client, scene["id"], chunk_ids[1])).json()

        detached = await client.delete(f"/api/writing/scenes/{scene['id']}/passages/{first['id']}")
        rows = await _passages(client, scene["id"])

    assert detached.status_code == 204
    assert detached.content == b""
    assert [row["id"] for row in rows] == [second["id"]]


async def test_detach_leaves_an_empty_list_when_the_last_link_goes() -> None:
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    async with _client() as client:
        scene = await _scene(client)
        attached = (await _attach(client, scene["id"], chunk_ids[0])).json()
        detached = await client.delete(
            f"/api/writing/scenes/{scene['id']}/passages/{attached['id']}"
        )
        rows = await _passages(client, scene["id"])

    assert detached.status_code == 204
    assert rows == []


# --- lifecycle: document, scene, split -------------------------------------


async def test_deleting_the_document_empties_the_scene_list() -> None:
    document_id, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    async with _client() as client:
        scene = await _scene(client)
        assert (await _attach(client, scene["id"], chunk_ids[0])).status_code == 201

    async with _client() as client:
        deleted = await client.delete(f"/api/knowledge/documents/{document_id}")
        assert deleted.status_code == 204

    async with _client() as client:
        rows = await _passages(client, scene["id"])
    assert rows == []


async def test_deleting_the_scene_deletes_its_links() -> None:
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    async with _client() as client:
        scene = await _scene(client)
        assert (await _attach(client, scene["id"], chunk_ids[0])).status_code == 201
        deleted = await client.delete(f"/api/writing/scenes/{scene['id']}")

    assert deleted.status_code == 204
    async with Session() as session:
        links = await session.scalar(
            text("SELECT count(*) FROM scene_passages WHERE scene_id = :scene_id"),
            {"scene_id": UUID(scene["id"])},
        )
    assert links == 0


async def test_a_split_keeps_passages_on_the_original_scene_only() -> None:
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(
            client, chapter_id, title="Szene", body="Erste Hälfte.\n\nZweite Hälfte."
        )
        assert (await _attach(client, scene["id"], chunk_ids[0])).status_code == 201
        split = await client.post(
            f"/api/writing/scenes/{scene['id']}/split",
            json={"title": "Neu", "before": "Erste Hälfte.", "after": "Zweite Hälfte."},
        )
        assert split.status_code == 201
        created = split.json()["created"]
        original_rows = await _passages(client, scene["id"])
        created_rows = await _passages(client, created["id"])

    assert [row["chunk_id"] for row in original_rows] == [str(chunk_ids[0])]
    assert created_rows == []


async def test_undoing_a_split_refuses_while_the_successor_carries_passages() -> None:
    """The successor's links are not the undo's to cascade: with a passage
    attached to the split's new scene, the undo answers the house scene
    conflict naming the successor and writes nothing — both scenes and the
    link stand. Detaching the passage is the writer's own act; after it,
    the same undo (same stamps: bodies never moved) succeeds."""
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    original = "Erste Hälfte.\n\nZweite Hälfte."
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, title="Szene", body=original)
        split = await client.post(
            f"/api/writing/scenes/{scene['id']}/split",
            json={"title": "Neu", "before": "Erste Hälfte.", "after": "Zweite Hälfte."},
        )
        assert split.status_code == 201
        halves = split.json()
        created = halves["created"]
        assert (await _attach(client, created["id"], chunk_ids[0])).status_code == 201
        link = (await _passages(client, created["id"]))[0]
        undo_payload = {
            "body": original,
            "next_scene_id": created["id"],
            "expected_version": halves["scene"]["body_version"],
            "next_expected_version": created["body_version"],
        }
        refused = await client.post(
            f"/api/writing/scenes/{scene['id']}/split/undo", json=undo_payload
        )
        detail = refused.json()["detail"]
        assert refused.status_code == 409
        assert detail["code"] == "scene_conflict"
        assert detail["scene"]["id"] == created["id"]
        # Nothing was written: both halves stand, the link intact.
        listed = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()
        successor_rows = await _passages(client, created["id"])
        detached = await client.delete(f"/api/writing/scenes/{created['id']}/passages/{link['id']}")
        undone = await client.post(
            f"/api/writing/scenes/{scene['id']}/split/undo", json=undo_payload
        )
        after = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()

    assert [row["id"] for row in listed] == [scene["id"], created["id"]]
    assert listed[0]["body"] == "Erste Hälfte."
    assert [row["id"] for row in successor_rows] == [link["id"]]
    assert detached.status_code == 204
    assert undone.status_code == 200
    assert undone.json()["body"] == original
    assert [row["id"] for row in after] == [scene["id"]]


# --- lifecycle: duplicate and import ---------------------------------------


async def test_duplicate_novel_copies_the_links_with_chunk_and_position() -> None:
    _, chunk_ids = await _ingest(_two_chunks("Erster Absatz.", "Zweiter Absatz."), "Recherche")
    assert len(chunk_ids) == 2
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        scene = await _create_scene(client, chapter_id, title="Szene", body="Prosa.")
        # Attach out of chunk order, so the copied order proves position rides.
        assert (await _attach(client, scene["id"], chunk_ids[1])).status_code == 201
        assert (await _attach(client, scene["id"], chunk_ids[0])).status_code == 201
        original_rows = await _passages(client, scene["id"])

        duplicated = await client.post(f"/api/writing/novels/{novel_id}/duplicate")
        assert duplicated.status_code == 201
        copied_chapters = (
            await client.get(f"/api/writing/novels/{duplicated.json()['id']}/chapters")
        ).json()
        assert len(copied_chapters) == 1
        copied_scenes = (
            await client.get(f"/api/writing/chapters/{copied_chapters[0]['id']}/scenes")
        ).json()
        assert len(copied_scenes) == 1
        copied_rows = await _passages(client, copied_scenes[0]["id"])

    assert [row["chunk_id"] for row in copied_rows] == [row["chunk_id"] for row in original_rows]
    assert [row["position"] for row in copied_rows] == [row["position"] for row in original_rows]
    assert [row["document_title"] for row in copied_rows] == ["Recherche", "Recherche"]
    assert {row["id"] for row in copied_rows}.isdisjoint({row["id"] for row in original_rows})
    assert copied_rows[0]["scene_id"] == copied_scenes[0]["id"]


async def test_import_of_an_exported_novel_starts_with_no_passages() -> None:
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    async with _client() as client:
        novel_id = await _create_novel(client)
        chapter_id = await _create_chapter(client, novel_id)
        scene = await _create_scene(client, chapter_id, title="Szene", body="Prosa.")
        assert (await _attach(client, scene["id"], chunk_ids[0])).status_code == 201

    # The interchange round trip the engine tests use: export the novel,
    # import it as a new one. The engine never writes the link table, so
    # the imported scene's list is the honest empty.
    async with Session() as session:
        _slug, files = await export_novel(session, LOCAL_USER_ID, UUID(novel_id))
    async with Session() as session:
        report = await import_archive(session, LOCAL_USER_ID, ArchiveTree(files), None)

    async with _client() as client:
        # The original keeps its passage: the export left it untouched.
        assert len(await _passages(client, scene["id"])) == 1
        imported_chapters = (
            await client.get(f"/api/writing/novels/{report.novel_id}/chapters")
        ).json()
        assert len(imported_chapters) == 1
        imported_scenes = (
            await client.get(f"/api/writing/chapters/{imported_chapters[0]['id']}/scenes")
        ).json()
        assert len(imported_scenes) == 1
        assert await _passages(client, imported_scenes[0]["id"]) == []


# --- concurrent attach: one allocator under the book's lock (#1324) -------


async def test_concurrent_attaches_get_distinct_positions() -> None:
    """Eight attaches on one scene run one at a time under the book's row
    lock, so the ``max + 1`` allocator gives each its own number — the same
    invariant the chapter and scene appends carry (#521)."""
    paragraphs = [f"Absatz {index}. " + "Wort " * 90 for index in range(8)]
    _, chunk_ids = await _ingest("\n\n".join(paragraphs), "Acht")
    assert len(chunk_ids) == 8
    async with _client() as client:
        scene = await _scene(client)

    async def attach_one(chunk_id: UUID) -> int:
        # One request of its own, the way eight clicks arrive: separate
        # connections, separate transactions.
        async with _client() as client:
            response = await _attach(client, scene["id"], chunk_id)
            return response.status_code

    codes = await asyncio.gather(*(attach_one(chunk_id) for chunk_id in chunk_ids))
    assert codes == [201] * 8

    async with _client() as client:
        rows = await _passages(client, scene["id"])

    assert {row["chunk_id"] for row in rows} == {str(chunk_id) for chunk_id in chunk_ids}
    assert sorted(row["position"] for row in rows) == list(range(8))
    # The list read is the position order, so the rail cannot show the same
    # number twice or leave the ties to the planner.
    assert [row["position"] for row in rows] == list(range(8))


async def test_listed_order_breaks_position_ties_by_created_at_then_id() -> None:
    """``position`` alone no longer decides the order: a forced tie falls
    back to the attach stamps, then the id, so the read is deterministic
    even for two rows sharing one number."""
    _, chunk_ids = await _ingest(_two_chunks("Erster Absatz.", "Zweiter Absatz."), "Recherche")
    assert len(chunk_ids) == 2
    async with _client() as client:
        scene = await _scene(client)
        assert (await _attach(client, scene["id"], chunk_ids[0])).status_code == 201
        assert (await _attach(client, scene["id"], chunk_ids[1])).status_code == 201
        before = await _passages(client, scene["id"])
    assert [row["chunk_id"] for row in before] == [str(chunk_ids[0]), str(chunk_ids[1])]

    first_at = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    second_at = first_at + timedelta(seconds=1)
    # Rebuild the two links with fixed ids, the way leg 2 does: the early
    # chunk (ascending chunk order) takes the SMALLER id and the late chunk
    # the larger, so heap order and chunk order are both [smaller, larger].
    # Positions tie at 0, and the larger id's stamp is EARLIER. The expected
    # order [larger, smaller] is the reverse of what either keyless read can
    # produce: (position, id) gives smaller-first, position alone the seat
    # order. Only (position, created_at, id) answers [larger, smaller].
    smaller_id = UUID("00000000-0000-0000-0000-000000000001")
    larger_id = UUID("ffffffff-0000-0000-0000-000000000002")
    early_chunk, late_chunk = sorted(chunk_ids)
    scene_id = UUID(scene["id"])
    async with Session() as session:
        await session.execute(
            text("DELETE FROM scene_passages WHERE scene_id = :scene"), {"scene": scene_id}
        )
        for link_id, chunk_id, stamp in (
            (smaller_id, early_chunk, second_at),
            (larger_id, late_chunk, first_at),
        ):
            session.add(
                ScenePassage(
                    id=link_id,
                    user_id=LOCAL_USER_ID,
                    scene_id=scene_id,
                    chunk_id=chunk_id,
                    position=0,
                    created_at=stamp,
                )
            )
            # Flush per row so the physical order really is the chunk order.
            await session.flush()
        await session.commit()

    async with _client() as client:
        after = await _passages(client, scene["id"])
    assert [row["position"] for row in after] == [0, 0]
    assert [row["id"] for row in after] == [str(larger_id), str(smaller_id)]

    # With position and created_at tied, only the id can decide. Delete both
    # links and re-insert them with fixed ids, ties everywhere else. The
    # order without the id key follows the joined chunk ids (or the heap,
    # which is this same insertion order), so insert in ascending chunk order
    # and give the earlier chunk the LARGER link id: the id key's
    # smaller-first answer is then the reverse of the keyless order, and a
    # missing key cannot pass by seat order.
    larger = UUID("ffffffff-0000-0000-0000-000000000002")
    smaller = UUID("00000000-0000-0000-0000-000000000001")
    early_chunk, late_chunk = sorted(chunk_ids)
    scene_id = UUID(scene["id"])
    async with Session() as session:
        await session.execute(
            text("DELETE FROM scene_passages WHERE scene_id = :scene"), {"scene": scene_id}
        )
        for link_id, chunk_id in ((larger, early_chunk), (smaller, late_chunk)):
            session.add(
                ScenePassage(
                    id=link_id,
                    user_id=LOCAL_USER_ID,
                    scene_id=scene_id,
                    chunk_id=chunk_id,
                    position=0,
                    created_at=first_at,
                )
            )
            # Flush per row so the physical order really is the chunk order.
            await session.flush()
        await session.commit()

    async with _client() as client:
        tied = await _passages(client, scene["id"])
    assert [row["id"] for row in tied] == [str(smaller), str(larger)]


async def test_attach_and_split_undo_serialize_on_the_book_lock() -> None:
    """The attach and the split undo both take the book's row lock first,
    so one runs whole before the other: either the undo removes the
    successor and the attach answers the scoped 404, or the link lands
    first and the undo refuses with the house conflict. Never both
    reported successful — that pair would leave a link on a deleted scene
    or make the undo cascade away a live one."""
    _, chunk_ids = await _ingest("Leuchtturm am Horizont.", "Recherche")
    original = "Erste Hälfte.\n\nZweite Hälfte."
    async with _client() as client:
        chapter_id = await _create_chapter(client, await _create_novel(client))
        scene = await _create_scene(client, chapter_id, title="Szene", body=original)
        split = await client.post(
            f"/api/writing/scenes/{scene['id']}/split",
            json={"title": "Neu", "before": "Erste Hälfte.", "after": "Zweite Hälfte."},
        )
        assert split.status_code == 201
        halves = split.json()
        successor = halves["created"]
        undo_payload = {
            "body": original,
            "next_scene_id": successor["id"],
            "expected_version": halves["scene"]["body_version"],
            "next_expected_version": successor["body_version"],
        }

    async def attach_one() -> Any:
        async with _client() as client:
            return await _attach(client, successor["id"], chunk_ids[0])

    async def undo_one() -> Any:
        async with _client() as client:
            return await client.post(
                f"/api/writing/scenes/{scene['id']}/split/undo", json=undo_payload
            )

    attached, undone = await asyncio.gather(attach_one(), undo_one())

    async with _client() as client:
        scenes = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()
        listed = [row["id"] for row in scenes]
    async with Session() as session:
        link_count = await session.scalar(
            text("SELECT count(*) FROM scene_passages WHERE chunk_id = :chunk"),
            {"chunk": chunk_ids[0]},
        )

    if undone.status_code == 200:
        # The undo held the lock first: the successor and any link to it are
        # gone, and the attach that waited answered the scoped absence.
        assert attached.status_code == 404
        assert attached.json() == {"detail": "scene not found"}
        assert listed == [scene["id"]]
        assert link_count == 0
    else:
        assert undone.status_code == 409
        assert undone.json()["detail"]["code"] == "scene_conflict"
        assert undone.json()["detail"]["scene"]["id"] == successor["id"]
        assert attached.status_code == 201
        assert listed == [scene["id"], successor["id"]]
        assert link_count == 1
        async with _client() as client:
            rows = await _passages(client, successor["id"])
        assert [row["chunk_id"] for row in rows] == [str(chunk_ids[0])]
