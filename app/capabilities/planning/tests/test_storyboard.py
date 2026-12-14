"""The storyboard substrate: structure-aware chapter grouping with sync.

GET assembles stages from the structure registry, chapter positions and the
writer's assignments — suggested stages are computed, never persisted. PUT
moves one chapter to a stage of the current structure. POST remap previews
the mapping onto another structure without writing, or applies exactly that
mapping plus the novel setting in one transaction. A foreign novel reads as
missing (404); an unknown chapter, stage or structure is a 422 that writes
nothing; writes without the setup-created user are 409.
"""

from typing import Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.api.main import app
from app.capabilities.planning.models import ChapterStage, PlanningNovelSettings
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Chapter, Novel, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _novel(client: AsyncClient, title: str = "Der Nebel") -> str:
    novel = await client.post("/api/writing/novels", json={"title": title})
    assert novel.status_code == 201
    return novel.json()["id"]


async def _chapter(client: AsyncClient, novel_id: str, title: str, body: str = "") -> str:
    created = await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": title})
    assert created.status_code == 201
    chapter_id = created.json()["id"]
    if body:
        # The prose lives on a scene now (W4 §5): the chapter is the shell.
        saved = await client.post(f"/api/writing/chapters/{chapter_id}/scenes", json={"body": body})
        assert saved.status_code == 201
    return chapter_id


async def _scenes(
    client: AsyncClient,
    novel_id: str,
    chapter_id: str,
    *statuses: str,
    scene_ids: tuple[str | None, ...] = (),
) -> None:
    scenes: list[dict[str, object]] = [
        {
            "id": str(uuid4()),
            "title": f"Szene {index}",
            "purpose": "",
            "conflict": "",
            "resolution": "",
            "beats": [],
            "status": status,
            "scene_id": scene_ids[index] if index < len(scene_ids) else None,
        }
        for index, status in enumerate(statuses)
    ]
    saved = await client.put(
        f"/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes", json={"scenes": scenes}
    )
    assert saved.status_code == 200


def _storyboard(novel_id: str) -> str:
    return f"/api/planning/novels/{novel_id}/storyboard"


def _stage(novel_id: str, chapter_id: str) -> str:
    return f"/api/planning/novels/{novel_id}/chapters/{chapter_id}/stage"


def _remap(novel_id: str) -> str:
    return f"/api/planning/novels/{novel_id}/remap"


def _chapters_by_title(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {chapter["title"]: chapter for stage in body["stages"] for chapter in stage["chapters"]}


async def _stored_stage_rows() -> int:
    async with Session() as session:
        stored = await session.scalar(select(func.count()).select_from(ChapterStage))
    return stored or 0


async def _stored_settings_rows() -> int:
    async with Session() as session:
        stored = await session.scalar(select(func.count()).select_from(PlanningNovelSettings))
    return stored or 0


async def test_empty_novel_suggests_without_assigning_and_writes_nothing() -> None:
    async with _client() as client:
        novel_id = await _novel(client)
        await _chapter(client, novel_id, "Ankunft")
        await _chapter(client, novel_id, "Abreise")
        await _chapter(client, novel_id, "Rückkehr")

        response = await client.get(_storyboard(novel_id))

        assert response.status_code == 200
        body = response.json()
        assert body["novel_id"] == novel_id
        assert body["structure_id"] == "three-act"
        assert [stage["key"] for stage in body["stages"]] == [
            "setup",
            "confrontation",
            "resolution",
        ]
        setup, confrontation, resolution = body["stages"]
        assert setup["from"] == 0.0 and setup["to"] == 0.25
        assert confrontation["from"] == 0.25 and confrontation["to"] == 0.75
        assert resolution["from"] == 0.75 and resolution["to"] == 1.0
        chapters = _chapters_by_title(body)
        assert chapters["Ankunft"]["stage_key"] == "setup"
        assert chapters["Ankunft"]["assignment_source"] == "suggested"
        assert chapters["Abreise"]["stage_key"] == "confrontation"
        assert chapters["Rückkehr"]["stage_key"] == "resolution"
        assert chapters["Abreise"]["assignment_source"] == "suggested"
        # The read is pure: suggested stages are computed, never persisted.
        assert await _stored_stage_rows() == 0
        assert await _stored_settings_rows() == 0


async def test_single_chapter_novel_suggests_the_first_stage() -> None:
    async with _client() as client:
        novel_id = await _novel(client)
        await _chapter(client, novel_id, "Anfang")

        body = (await client.get(_storyboard(novel_id))).json()

        assert _chapters_by_title(body)["Anfang"]["stage_key"] == "setup"


async def test_sync_statuses_follow_the_rule_priority() -> None:
    async with _client() as client:
        novel_id = await _novel(client)
        await _chapter(client, novel_id, "Leer")
        planned = await _chapter(client, novel_id, "Geplant")
        finished = await _chapter(client, novel_id, "Fertig")
        drifting = await _chapter(client, novel_id, "Abgewichen")
        in_flow = await _chapter(client, novel_id, "Im Fluss", body="eins zwei drei")

        await _scenes(client, novel_id, planned, "planned")
        await _chapter(client, novel_id, "x")  # placeholder to shift positions
        # Prose rides a scene now (W4 §5): the chapter shell carries no body.
        # A plan claims the written scene only through its link; the finished
        # chapter links one of its two complete plans, the other stays
        # planned-only.
        finished_body = await client.post(
            f"/api/writing/chapters/{finished}/scenes", json={"body": "Wort für Wort"}
        )
        assert finished_body.status_code == 201
        await _scenes(
            client,
            novel_id,
            finished,
            "complete",
            "complete",
            scene_ids=(finished_body.json()["id"], None),
        )
        drifted_body = await client.post(
            f"/api/writing/chapters/{drifting}/scenes", json={"body": "noch mehr Worte hier"}
        )
        assert drifted_body.status_code == 201
        await _scenes(
            client, novel_id, drifting, "complete", scene_ids=(drifted_body.json()["id"],)
        )
        flow_scene = (await client.get(f"/api/writing/chapters/{in_flow}/scenes")).json()[0]
        await _scenes(client, novel_id, in_flow, "in_progress", scene_ids=(flow_scene["id"],))
        moved = await client.put(_stage(novel_id, drifting), json={"stage_key": "resolution"})
        assert moved.status_code == 200
        assert moved.json()["assignment_source"] == "assigned"

        body = (await client.get(_storyboard(novel_id))).json()
        chapters = _chapters_by_title(body)
        assert chapters["Leer"]["sync_status"] == "empty"
        assert chapters["Leer"]["word_count"] == 0
        assert chapters["Geplant"]["sync_status"] == "planned"
        assert chapters["Fertig"]["sync_status"] == "completed"
        assert chapters["Im Fluss"]["sync_status"] == "on_track"
        assert chapters["Im Fluss"]["word_count"] == 3
        assert chapters["Abgewichen"]["sync_status"] == "deviated"
        assert chapters["Abgewichen"]["stage_key"] == "resolution"
        assert chapters["Abgewichen"]["assignment_source"] == "assigned"


async def test_put_stage_persists_and_returns_the_assignment() -> None:
    async with _client() as client:
        novel_id = await _novel(client)
        chapter_id = await _chapter(client, novel_id, "Ankunft")

        response = await client.put(_stage(novel_id, chapter_id), json={"stage_key": "resolution"})

        assert response.status_code == 200
        assert response.json()["chapter_id"] == chapter_id
        assert response.json()["stage_key"] == "resolution"
        assert response.json()["assignment_source"] == "assigned"
        body = (await client.get(_storyboard(novel_id))).json()
        assert _chapters_by_title(body)["Ankunft"]["stage_key"] == "resolution"
        assert _chapters_by_title(body)["Ankunft"]["assignment_source"] == "assigned"
        assert await _stored_stage_rows() == 1


async def test_unknown_chapter_or_stage_is_422_and_writes_nothing() -> None:
    async with _client() as client:
        novel_id = await _novel(client)
        chapter_id = await _chapter(client, novel_id, "Ankunft")
        other_novel = await _novel(client, "Anderer Roman")
        other_chapter = await _chapter(client, other_novel, "Abreise")
        before = (await client.get(_storyboard(novel_id))).json()

        foreign_chapter = await client.put(
            _stage(novel_id, other_chapter), json={"stage_key": "setup"}
        )
        assert foreign_chapter.status_code == 422
        absent_chapter = await client.put(
            _stage(novel_id, str(uuid4())), json={"stage_key": "setup"}
        )
        assert absent_chapter.status_code == 422
        unknown_stage = await client.put(_stage(novel_id, chapter_id), json={"stage_key": "epilog"})
        assert unknown_stage.status_code == 422
        assert "stage" in unknown_stage.json()["detail"]

        # A refused PUT writes nothing: the refetched aggregate is unchanged.
        assert (await client.get(_storyboard(novel_id))).json() == before
        assert await _stored_stage_rows() == 0
        assert await _stored_settings_rows() == 0


async def test_foreign_novel_reads_as_missing() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        novel = Novel(user_id=OTHER_USER, title="Fremder Roman")
        session.add(novel)
        await session.flush()
        session.add(Chapter(user_id=OTHER_USER, novel_id=novel.id, title="Ankunft", position=0))
        await session.commit()
        foreign_novel = str(novel.id)
    async with _client() as client:
        own_novel = await _novel(client)
        own_chapter = await _chapter(client, own_novel, "Ankunft")

        assert (await client.get(_storyboard(foreign_novel))).status_code == 404
        assert (
            await client.put(_stage(foreign_novel, own_chapter), json={"stage_key": "setup"})
        ).status_code == 404
        assert (
            await client.post(_remap(foreign_novel), json={"structure_id": "heros-journey"})
        ).status_code == 404

        assert (await client.get(_storyboard(str(uuid4())))).status_code == 404


async def test_remap_preview_is_pure_and_confirm_writes_exactly_the_preview() -> None:
    async with _client() as client:
        novel_id = await _novel(client)
        await _chapter(client, novel_id, "Eins")
        await _chapter(client, novel_id, "Zwei")
        await _chapter(client, novel_id, "Drei")
        await _chapter(client, novel_id, "Vier")

        preview = await client.post(
            _remap(novel_id), json={"structure_id": "heros-journey", "confirm": False}
        )

        assert preview.status_code == 200
        assert preview.json()["confirmed"] is False
        assert preview.json()["structure_id"] == "heros-journey"
        assert [entry["to_stage"] for entry in preview.json()["mapping"]] == [
            "ordinary-world",
            "mentor",
            "ordeal",
            "return",
        ]
        assert all(entry["from_stage"] for entry in preview.json()["mapping"])
        # The preview writes nothing: no settings, no assignments.
        assert await _stored_stage_rows() == 0
        assert await _stored_settings_rows() == 0

        confirmed = await client.post(
            _remap(novel_id), json={"structure_id": "heros-journey", "confirm": True}
        )

        assert confirmed.status_code == 200
        assert confirmed.json()["confirmed"] is True
        assert confirmed.json()["mapping"] == preview.json()["mapping"]
        body = (await client.get(_storyboard(novel_id))).json()
        assert body["structure_id"] == "heros-journey"
        assert len(body["stages"]) == 12
        chapters = _chapters_by_title(body)
        for entry in confirmed.json()["mapping"]:
            match = next(
                chapter
                for chapter in chapters.values()
                if chapter["chapter_id"] == entry["chapter_id"]
            )
            assert match["stage_key"] == entry["to_stage"]
            assert match["assignment_source"] == "assigned"


async def test_unknown_structure_is_422_and_writes_nothing() -> None:
    async with _client() as client:
        novel_id = await _novel(client)
        await _chapter(client, novel_id, "Ankunft")
        before = (await client.get(_storyboard(novel_id))).json()

        refused = await client.post(
            _remap(novel_id), json={"structure_id": "three-moods", "confirm": True}
        )

        assert refused.status_code == 422
        assert "structure" in refused.json()["detail"]
        assert (await client.get(_storyboard(novel_id))).json() == before
        assert await _stored_stage_rows() == 0
        assert await _stored_settings_rows() == 0


async def test_stale_assignment_degrades_to_suggestion() -> None:
    """A stored stage outside the current structure degrades to the suggestion.

    PUT validates against structure A, then the novel setting moves to B
    underneath the stored row — the read must render the chapter under its
    suggested stage with source suggested, HTTP 200, never a 500.
    """
    from uuid import UUID as _UUID

    async with _client() as client:
        novel_id = await _novel(client)
        chapter_id = await _chapter(client, novel_id, "Ankunft")

        moved = await client.put(_stage(novel_id, chapter_id), json={"stage_key": "resolution"})
        assert moved.status_code == 200

        async with Session() as session:
            session.add(
                PlanningNovelSettings(
                    user_id=LOCAL_USER_ID,
                    novel_id=_UUID(novel_id),
                    story_structure="heros-journey",
                )
            )
            await session.commit()

        response = await client.get(_storyboard(novel_id))

        assert response.status_code == 200
        body = response.json()
        assert body["structure_id"] == "heros-journey"
        chapters = _chapters_by_title(body)
        assert chapters["Ankunft"]["stage_key"] == "ordinary-world"
        assert chapters["Ankunft"]["assignment_source"] == "suggested"


async def test_suggestions_use_chapter_count_not_max_position() -> None:
    """Gappy positions after deletes must not skew the suggestion ratio.

    Three chapters at positions 0, 1, 5: the count-based ratio for the
    middle chapter is 1 / max(1, 3 - 1) = 0.5 (confrontation), while the
    max-position denominator would give 1 / 5 = 0.2 (setup).
    """
    from uuid import UUID as _UUID

    async with _client() as client:
        novel_id = await _novel(client)
        eins = await _chapter(client, novel_id, "Eins")
        zwei = await _chapter(client, novel_id, "Zwei")
        drei = await _chapter(client, novel_id, "Drei")

        async with Session() as session:
            for chapter_id, position in ((eins, 0), (zwei, 1), (drei, 5)):
                chapter = await session.get(Chapter, _UUID(chapter_id))
                assert chapter is not None
                chapter.position = position
            await session.commit()

        body = (await client.get(_storyboard(novel_id))).json()

        assert body["stages"] and body["structure_id"] == "three-act"
        chapters = _chapters_by_title(body)
        assert chapters["Eins"]["stage_key"] == "setup"
        assert chapters["Zwei"]["stage_key"] == "confrontation"
        assert chapters["Drei"]["stage_key"] == "resolution"

        preview = await client.post(
            _remap(novel_id), json={"structure_id": "heros-journey", "confirm": False}
        )

        assert preview.status_code == 200
        to_stage = {entry["chapter_id"]: entry["to_stage"] for entry in preview.json()["mapping"]}
        assert to_stage[zwei] == "tests-allies-enemies"


async def test_remap_preview_from_stage_uses_effective_current_stage() -> None:
    """A stale stored assignment must not leak into the remap preview.

    PUT validates against structure A, then the novel setting moves to B
    underneath the stored row — the preview's from_stage must name the
    stage the canvas actually shows (the suggestion), never the stale key.
    """
    from uuid import UUID as _UUID

    async with _client() as client:
        novel_id = await _novel(client)
        chapter_id = await _chapter(client, novel_id, "Ankunft")

        moved = await client.put(_stage(novel_id, chapter_id), json={"stage_key": "resolution"})
        assert moved.status_code == 200

        async with Session() as session:
            session.add(
                PlanningNovelSettings(
                    user_id=LOCAL_USER_ID,
                    novel_id=_UUID(novel_id),
                    story_structure="heros-journey",
                )
            )
            await session.commit()

        preview = await client.post(
            _remap(novel_id), json={"structure_id": "three-act", "confirm": False}
        )

        assert preview.status_code == 200
        assert preview.json()["mapping"][0]["from_stage"] == "ordinary-world"


STRUCTURE_BEAT_COUNTS = {"save-the-cat": 15, "five-act": 5, "seven-point": 7}


@pytest.mark.parametrize("structure_id,expected", sorted(STRUCTURE_BEAT_COUNTS.items()))
async def test_confirmed_structures_hold_their_exact_stage_counts(
    structure_id: str, expected: int
) -> None:
    """Each confirmed structure lays out exactly its beats. The catalog half —
    every title key the stage list sends resolving in the en/de/fr planning
    catalogs — left with the demolished planning web folder and returns with
    the rebuilt storyboard screens (W2)."""
    async with _client() as client:
        novel_id = await _novel(client)
        await _chapter(client, novel_id, "Eins")

        confirmed = await client.post(
            _remap(novel_id), json={"structure_id": structure_id, "confirm": True}
        )
        assert confirmed.status_code == 200

        body = (await client.get(_storyboard(novel_id))).json()
        assert body["structure_id"] == structure_id
        assert len(body["stages"]) == expected


async def test_writes_before_setup_are_409_and_reads_are_404() -> None:
    from sqlalchemy import delete

    async with Session() as session:
        await session.execute(delete(User).where(User.id == LOCAL_USER_ID))
        await session.commit()

    async with _client() as client:
        novel_id = str(uuid4())
        chapter_id = str(uuid4())

        assert (await client.get(_storyboard(novel_id))).status_code == 404
        assert (
            await client.put(_stage(novel_id, chapter_id), json={"stage_key": "setup"})
        ).status_code == 409
        assert (
            await client.post(
                _remap(novel_id), json={"structure_id": "heros-journey", "confirm": True}
            )
        ).status_code == 409

    async with Session() as session:
        assert await session.scalar(select(func.count()).select_from(ChapterStage)) == 0
        assert await session.scalar(select(func.count()).select_from(PlanningNovelSettings)) == 0


async def test_the_storyboard_counts_the_scene_projection() -> None:
    """The planning count is the writing count: emphasis, a thematic break and
    list markers are not words, so the storyboard cannot disagree with the
    editor."""
    async with _client() as client:
        novel_id = await _novel(client, "Profil")
        await _chapter(client, novel_id, "Prosa", "**eins** *zwei*\n\ndrei\n\n---")
        await _chapter(client, novel_id, "Liste", "- eins\n- zwei\n\n1. drei")
        body = (await client.get(_storyboard(novel_id))).json()
        chapters = _chapters_by_title(body)
        assert chapters["Prosa"]["word_count"] == 3
        assert chapters["Liste"]["word_count"] == 3


async def test_storyboard_reports_unplanned_for_written_scenes_without_plans() -> None:
    """A written scene with no plan is unplanned — the manuscript exists,
    the plan does not."""
    async with _client() as client:
        novel_id = await _novel(client)
        await _chapter(client, novel_id, "Frisch", body="zwei Wörter")

        body = (await client.get(_storyboard(novel_id))).json()

        chapter = _chapters_by_title(body)["Frisch"]
        assert chapter["sync_status"] == "unplanned"
        assert chapter["word_count"] == 2


async def test_storyboard_does_not_read_empty_for_a_written_scene_with_an_empty_body() -> None:
    """A written scene exists even with no words: the chapter is unplanned,
    never empty. _chapter(body="") writes no scene, so the scene is written
    directly."""
    async with _client() as client:
        novel_id = await _novel(client)
        chapter_id = await _chapter(client, novel_id, "Ohne Worte")
        written = await client.post(f"/api/writing/chapters/{chapter_id}/scenes", json={"body": ""})
        assert written.status_code == 201

        body = (await client.get(_storyboard(novel_id))).json()

        chapter = _chapters_by_title(body)["Ohne Worte"]
        assert chapter["sync_status"] == "unplanned"
        assert chapter["word_count"] == 0


async def test_storyboard_reports_on_track_for_a_linked_plan() -> None:
    """A written scene whose plan is linked and still planned is on track —
    the words are there and the plan is attached."""
    async with _client() as client:
        novel_id = await _novel(client)
        chapter_id = await _chapter(client, novel_id, "Verlinkt", body="zwei Wörter")
        written: dict[str, str] = (
            await client.get(f"/api/writing/chapters/{chapter_id}/scenes")
        ).json()[0]
        plan: dict[str, object] = {
            "id": str(uuid4()),
            "title": "Verlinkt",
            "purpose": "",
            "conflict": "",
            "resolution": "",
            "beats": [],
            "status": "planned",
            "scene_id": written["id"],
        }
        linked = await client.put(
            f"/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes",
            json={"scenes": [plan]},
        )
        assert linked.status_code == 200

        body = (await client.get(_storyboard(novel_id))).json()

        assert _chapters_by_title(body)["Verlinkt"]["sync_status"] == "on_track"


async def test_put_stage_reports_unplanned_for_a_written_scene_without_a_plan() -> None:
    """The stage PUT answers the same row the board reads: a written scene
    with no linked plan is unplanned there too, never on_track."""
    async with _client() as client:
        novel_id = await _novel(client)
        chapter_id = await _chapter(client, novel_id, "Frisch", body="zwei Wörter")

        moved = await client.put(_stage(novel_id, chapter_id), json={"stage_key": "setup"})

        assert moved.status_code == 200
        assert moved.json()["sync_status"] == "unplanned"
