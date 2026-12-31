"""The scene-plan aggregate: one read, one whole-aggregate write, server-side diff-sync.

PUT takes the chapter's whole scene list and diffs by stable scene id: a known
id updates, an id from another chapter is a 422 that writes nothing, a doubled
id is a 422 before any write, an absent id deletes, and positions renumber
1..N by payload order. A foreign novel reads as missing (404), never as an
oracle, and the timestamps are the server's own.
"""

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text

from app.api.main import app
from app.capabilities.planning.models import ScenePlan
from app.capabilities.planning.repository import ScenePlanRepository
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Chapter, Novel, Scene, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _novel_and_chapter(client: AsyncClient) -> tuple[str, str]:
    novel = await client.post("/api/writing/novels", json={"title": "Der Nebel"})
    assert novel.status_code == 201
    chapter = await client.post(
        f"/api/writing/novels/{novel.json()['id']}/chapters", json={"title": "Ankunft"}
    )
    assert chapter.status_code == 201
    return novel.json()["id"], chapter.json()["id"]


def _scene(scene_id: UUID, title: str, **overrides: object) -> dict[str, object]:
    scene: dict[str, object] = {
        "id": str(scene_id),
        "title": title,
        "purpose": f"wozu {title}",
        "conflict": f"was {title}",
        "resolution": f"wie {title}",
        "beats": [f"{title} eins", f"{title} zwei"],
        "status": "planned",
    }
    scene.update(overrides)
    return scene


def _path(novel_id: str, chapter_id: str) -> str:
    return f"/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes"


async def _write_scene(
    client: AsyncClient, chapter_id: str, title: str = "", body: str = ""
) -> dict[str, str]:
    response = await client.post(
        f"/api/writing/chapters/{chapter_id}/scenes",
        json={"title": title, "body": body},
    )
    assert response.status_code == 201
    return response.json()


def _linked(
    scene_id: UUID, title: str, written_scene_id: str | None, **overrides: object
) -> dict[str, object]:
    """A scene-plan payload row carrying its written-scene link."""
    scene = _scene(scene_id, title, **overrides)
    scene["scene_id"] = written_scene_id
    return scene


async def _backfill_plan(chapter_id: str, scene_id: str, plan_id: UUID) -> None:
    """Seed a plan the way the one-time backfill leaves it: linked, not yet
    confirmed."""
    async with Session() as session:
        session.add(
            ScenePlan(
                id=plan_id,
                user_id=LOCAL_USER_ID,
                chapter_id=UUID(chapter_id),
                position=1,
                title="Ankunft",
                scene_id=UUID(scene_id),
                link_source="backfill",
            )
        )
        await session.commit()


async def _wait_for_a_lock_waiter(budget: float = 10.0) -> None:
    """Wait until one backend of this test database waits on a row lock.

    The Postgres wait state is the proof a writer reached the lock; polling
    it keeps the test deterministic where a fixed sleep would only guess.
    The budget bounds the polling through ``asyncio.timeout``; running out of
    it is the failure, not a hung test. A timeout the database raises itself
    passes through unchanged: only an exhausted budget is that failure.
    """
    timer = asyncio.timeout(budget)
    try:
        async with timer:
            while True:
                async with Session() as session:
                    waiting = await session.scalar(
                        text(
                            "SELECT count(*) FROM pg_stat_activity"
                            " WHERE datname = current_database()"
                            " AND wait_event_type = 'Lock'"
                        )
                    )
                if waiting:
                    return
                await asyncio.sleep(0.02)
    except TimeoutError:
        if not timer.expired():
            raise
        raise AssertionError("no backend reached a row-lock wait") from None


async def test_get_returns_the_empty_aggregate_without_creating_rows() -> None:
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)

        response = await client.get(_path(novel_id, chapter_id))

        assert response.status_code == 200
        body = response.json()
        assert body["chapter_id"] == chapter_id
        assert body["scenes"] == []
        assert body["version_updated_at"]
        # No auto-create means no rows: the empty answer is an answer, not a write.
        async with Session() as session:
            stored = await session.scalar(select(func.count()).select_from(ScenePlan))
        assert stored == 0


async def test_put_reorders_edits_deletes_and_adds() -> None:
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        first, second, third, added = uuid4(), uuid4(), uuid4(), uuid4()

        seeded = await client.put(
            _path(novel_id, chapter_id),
            json={
                "scenes": [
                    _scene(first, "Anfang"),
                    _scene(second, "Mitte"),
                    _scene(third, "Ende"),
                ]
            },
        )
        assert seeded.status_code == 200
        assert [scene["position"] for scene in seeded.json()["scenes"]] == [1, 2, 3]

        saved = await client.put(
            _path(novel_id, chapter_id),
            json={
                "scenes": [
                    _scene(third, "Ende?", status="in_progress"),
                    _scene(first, "Anfang"),
                    _scene(added, "Neu"),
                ]
            },
        )
        assert saved.status_code == 200
        scenes = saved.json()["scenes"]
        assert [(scene["title"], scene["position"]) for scene in scenes] == [
            ("Ende?", 1),
            ("Anfang", 2),
            ("Neu", 3),
        ]
        assert [scene["id"] for scene in scenes] == [str(third), str(first), str(added)]
        assert scenes[0]["status"] == "in_progress"
        assert scenes[0]["beats"] == ["Ende? eins", "Ende? zwei"]

        reloaded = (await client.get(_path(novel_id, chapter_id))).json()["scenes"]
        assert [(scene["title"], scene["position"]) for scene in reloaded] == [
            ("Ende?", 1),
            ("Anfang", 2),
            ("Neu", 3),
        ]


async def test_put_unknown_scene_id_is_422_and_leaves_the_aggregate_untouched() -> None:
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        other_chapter = (
            await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": "Abreise"})
        ).json()["id"]
        kept = uuid4()
        await client.put(_path(novel_id, chapter_id), json={"scenes": [_scene(kept, "Anfang")]})
        foreign_scene = uuid4()
        await client.put(
            _path(novel_id, other_chapter), json={"scenes": [_scene(foreign_scene, "Fremd")]}
        )
        before = (await client.get(_path(novel_id, chapter_id))).json()

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={
                "scenes": [
                    _scene(
                        kept,
                        "Anfang!",
                    ),
                    _scene(foreign_scene, "Eingeschmuggelt"),
                ]
            },
        )

        assert refused.status_code == 422
        assert "unknown scene id" in refused.json()["detail"]
        assert (await client.get(_path(novel_id, chapter_id))).json() == before


async def test_put_duplicate_scene_id_is_422_before_any_write() -> None:
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        first, second = uuid4(), uuid4()
        await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_scene(first, "Anfang"), _scene(second, "Mitte")]},
        )
        before = (await client.get(_path(novel_id, chapter_id))).json()

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={
                "scenes": [
                    _scene(first, "Anfang!"),
                    _scene(second, "Mitte"),
                    _scene(first, "Anfang zweimal"),
                ]
            },
        )

        assert refused.status_code == 422
        assert "duplicate scene id" in refused.json()["detail"]
        assert (await client.get(_path(novel_id, chapter_id))).json() == before


async def test_put_unknown_status_is_422_and_leaves_the_aggregate_untouched() -> None:
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        kept = uuid4()
        await client.put(_path(novel_id, chapter_id), json={"scenes": [_scene(kept, "Anfang")]})
        before = (await client.get(_path(novel_id, chapter_id))).json()

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_scene(kept, "Anfang", status="archived")]},
        )

        assert refused.status_code == 422
        assert (await client.get(_path(novel_id, chapter_id))).json() == before


async def test_foreign_and_missing_chapters_read_as_missing() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        novel = Novel(user_id=OTHER_USER, title="Fremder Roman")
        session.add(novel)
        await session.flush()
        chapter = Chapter(user_id=OTHER_USER, novel_id=novel.id, title="Ankunft", position=0)
        session.add(chapter)
        await session.commit()
        foreign_novel, foreign_chapter = str(novel.id), str(chapter.id)
    async with _client() as client:
        own_novel, own_chapter = await _novel_and_chapter(client)

        assert (await client.get(_path(foreign_novel, foreign_chapter))).status_code == 404
        assert (
            await client.put(_path(foreign_novel, foreign_chapter), json={"scenes": []})
        ).status_code == 404

        assert (await client.get(_path(str(uuid4()), str(uuid4())))).status_code == 404
        assert (
            await client.put(_path(str(uuid4()), str(uuid4())), json={"scenes": []})
        ).status_code == 404

        assert (await client.get(_path(own_novel, foreign_chapter))).status_code == 404
        assert (await client.get(_path(foreign_novel, own_chapter))).status_code == 404


async def test_timestamps_are_server_owned() -> None:
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        scene_id = uuid4()

        before_create = datetime.now(UTC)
        created = (
            await client.put(
                _path(novel_id, chapter_id), json={"scenes": [_scene(scene_id, "Anfang")]}
            )
        ).json()["scenes"][0]
        after_create = datetime.now(UTC)
        first_version = (await client.get(_path(novel_id, chapter_id))).json()["version_updated_at"]
        # Compare instants, not substrings: a real server stamp whose
        # microseconds read .200082 must not look like the forged year 2000.
        assert before_create <= datetime.fromisoformat(created["created_at"]) <= after_create
        assert before_create <= datetime.fromisoformat(created["updated_at"]) <= after_create

        before_forge = datetime.now(UTC)
        forged = await client.put(
            _path(novel_id, chapter_id),
            json={
                "scenes": [
                    _scene(
                        scene_id,
                        "Anfang!",
                        created_at="2000-01-01T00:00:00+00:00",
                        updated_at="2000-01-01T00:00:00+00:00",
                    )
                ]
            },
        )
        after_forge = datetime.now(UTC)

        assert forged.status_code == 200
        row = forged.json()["scenes"][0]
        assert row["created_at"] == created["created_at"]
        forged_updated_at = datetime.fromisoformat(row["updated_at"])
        assert before_forge <= forged_updated_at <= after_forge
        assert forged_updated_at > datetime.fromisoformat(created["updated_at"])
        second_version = forged.json()["version_updated_at"]
        assert datetime.fromisoformat(second_version) > datetime.fromisoformat(first_version)


async def test_two_writers_on_one_stamp_only_one_wins() -> None:
    """Both writers hold the same stamp and save at once: exactly one lands,
    the other is a 409 carrying the server's current aggregate, and the
    server keeps the winner's rows — the loser's whole list writes nothing.
    The compare runs under the chapter's row lock, so neither can slip
    through the other's read window."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        scene_id = uuid4()
        seeded = await client.put(
            _path(novel_id, chapter_id), json={"scenes": [_scene(scene_id, "Anfang")]}
        )
        assert seeded.status_code == 200
        stamp = seeded.json()["version_updated_at"]

        first, second = await asyncio.gather(
            client.put(
                _path(novel_id, chapter_id),
                json={
                    "scenes": [_scene(scene_id, "Der erste Schreiber")],
                    "expected_version": stamp,
                },
            ),
            client.put(
                _path(novel_id, chapter_id),
                json={
                    "scenes": [_scene(scene_id, "Der zweite Schreiber")],
                    "expected_version": stamp,
                },
            ),
        )

        assert sorted([first.status_code, second.status_code]) == [200, 409]
        winner, loser = (first, second) if first.status_code == 200 else (second, first)
        conflict = loser.json()
        assert conflict["aggregate"] == winner.json()
        assert (await client.get(_path(novel_id, chapter_id))).json() == winner.json()


async def test_the_compare_and_swap_holds_the_chapter_row(monkeypatch: pytest.MonkeyPatch) -> None:
    """The second writer cannot pass the compare while the first still holds
    the row: it waits at the lock, then meets the committed stamp. Without
    the row lock both writers would pass the compare between the first
    writer's read and its commit — the exact window #930 names."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        scene_id = uuid4()
        seeded = await client.put(
            _path(novel_id, chapter_id), json={"scenes": [_scene(scene_id, "Anfang")]}
        )
        stamp = seeded.json()["version_updated_at"]

        # Arm the pause only now: the seed's own save must run unpaused. The
        # first read after the compare pauses the winner inside the window;
        # a writer without the row lock would answer while it stands.
        reached = asyncio.Event()
        release = asyncio.Event()
        first = True
        original = ScenePlanRepository.list_for_chapter

        async def paused(repository: ScenePlanRepository, chapter: UUID) -> Sequence[ScenePlan]:
            nonlocal first
            if first:
                first = False
                reached.set()
                await release.wait()
            return await original(repository, chapter)

        monkeypatch.setattr(ScenePlanRepository, "list_for_chapter", paused)

        winner = asyncio.create_task(
            client.put(
                _path(novel_id, chapter_id),
                json={
                    "scenes": [_scene(scene_id, "Der erste Schreiber")],
                    "expected_version": stamp,
                },
            )
        )
        await asyncio.wait_for(reached.wait(), timeout=5.0)
        loser = asyncio.create_task(
            client.put(
                _path(novel_id, chapter_id),
                json={
                    "scenes": [_scene(scene_id, "Der zweite Schreiber")],
                    "expected_version": stamp,
                },
            )
        )
        # While the first holds the row lock the second provably waits on it.
        await _wait_for_a_lock_waiter()

        release.set()
        first_response = await winner
        second_response = await loser
        assert first_response.status_code == 200
        assert second_response.status_code == 409
        assert second_response.json()["aggregate"] == first_response.json()


async def test_an_overwrite_and_a_guarded_save_do_not_deadlock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The overwrite writer pauses after its scene flush; the guarded writer
    starts and meets the same chapter. Every aggregate save locks the chapter
    first, so the guarded save waits there, the overwrite commits, and the
    guarded save answers its documented 409 — no 5xx, no deadlock from
    opposite lock orders."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        scene_id = uuid4()
        seeded = await client.put(
            _path(novel_id, chapter_id), json={"scenes": [_scene(scene_id, "Anfang")]}
        )
        stamp = seeded.json()["version_updated_at"]

        # Arm the pause after the overwrite's scene flush: its scene row is
        # locked, and (with the one lock order) its chapter row already is.
        reached = asyncio.Event()
        release = asyncio.Event()
        first = True
        original = ScenePlanRepository.save

        async def paused(
            repository: ScenePlanRepository, scene: ScenePlan, changes: dict[str, object]
        ) -> ScenePlan:
            nonlocal first
            result = await original(repository, scene, changes)
            if first:
                first = False
                reached.set()
                await release.wait()
            return result

        monkeypatch.setattr(ScenePlanRepository, "save", paused)

        overwrite = asyncio.create_task(
            client.put(
                _path(novel_id, chapter_id),
                json={"scenes": [_scene(scene_id, "Der Overwrite")]},
            )
        )
        await asyncio.wait_for(reached.wait(), timeout=5.0)
        guarded = asyncio.create_task(
            client.put(
                _path(novel_id, chapter_id),
                json={
                    "scenes": [_scene(scene_id, "Der Guarded")],
                    "expected_version": stamp,
                },
            )
        )
        # A backend (the guarded save) waits on a row lock; the statuses
        # below carry the proof of which row it was and how it resolved.
        await _wait_for_a_lock_waiter()

        release.set()
        overwrite_response = await overwrite
        guarded_response = await guarded

        assert overwrite_response.status_code < 500
        assert guarded_response.status_code < 500
        assert sorted([overwrite_response.status_code, guarded_response.status_code]) == [200, 409]
        assert overwrite_response.json()["scenes"][0]["title"] == "Der Overwrite"
        assert guarded_response.json()["aggregate"] == overwrite_response.json()


async def _lock_the_chapter(session: AsyncSession, chapter_id: str) -> None:
    """Take the chapter row planning's save takes first, no scene touched."""
    await session.execute(
        select(Chapter.id).where(Chapter.id == UUID(chapter_id)).with_for_update()
    )


async def _link_a_plan_under_the_lock(
    session: AsyncSession, chapter_id: str, scene_id: str, plan_id: UUID
) -> None:
    """Planning's write under its chapter lock: the INSERT's FK check takes
    the written scene's KEY SHARE, the row a delete or undo removes."""
    session.add(
        ScenePlan(
            id=plan_id,
            user_id=LOCAL_USER_ID,
            chapter_id=UUID(chapter_id),
            position=1,
            title="Hafen",
            scene_id=UUID(scene_id),
        )
    )
    await session.flush()


async def test_a_planning_write_racing_a_split_undo_does_not_deadlock() -> None:
    """Planning takes the chapter row before the written scene its link names;
    the undo stamps the chapter, so it must take that same row before deleting
    the split's successor. The old order (scene first, chapter at commit) let
    each writer hold the row the other needed and earn a PostgreSQL 40P01;
    now the undo waits at the chapter, the save commits, and the undo proceeds
    to delete the successor, whose FK unlinks the plan."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        original = "Der Nebel kam von See.\n\nDer Hafen lag still."
        written = await _write_scene(client, chapter_id, title="Ankunft", body=original)
        split = await client.post(
            f"/api/writing/scenes/{written['id']}/split",
            json={
                "title": "Hafen",
                "before": "Der Nebel kam von See.",
                "after": "Der Hafen lag still.",
            },
        )
        assert split.status_code == 201
        successor = split.json()["created"]

        async with Session() as blocker:
            await _lock_the_chapter(blocker, chapter_id)
            undo = asyncio.create_task(
                client.post(
                    f"/api/writing/scenes/{written['id']}/split/undo",
                    json={"body": original, "next_scene_id": successor["id"]},
                )
            )
            # The undo cannot pass the chapter row the save holds.
            await _wait_for_a_lock_waiter()
            blocked: BaseException | None = None
            try:
                await _link_a_plan_under_the_lock(blocker, chapter_id, successor["id"], uuid4())
                await blocker.commit()
            except BaseException as error:  # the 40P01 the old order earned
                blocked = error
                await blocker.rollback()
            undone = await undo

        assert blocked is None, blocked
        assert undone.status_code == 200
        body = (await client.get(_path(novel_id, chapter_id))).json()
        assert body["scenes"][0]["scene_id"] is None
        assert body["counts"]["planned_only"] == 1


async def test_a_planning_write_racing_a_scene_delete_does_not_deadlock() -> None:
    """The delete stamps the chapter too, so it takes the chapter lock before
    the scene row: the save inverts no order against it and the delete lands
    after the save commits, the FK leaving the plan planned-only."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft")

        async with Session() as blocker:
            await _lock_the_chapter(blocker, chapter_id)
            deleted = asyncio.create_task(client.delete(f"/api/writing/scenes/{written['id']}"))
            await _wait_for_a_lock_waiter()
            blocked: BaseException | None = None
            try:
                await _link_a_plan_under_the_lock(blocker, chapter_id, written["id"], uuid4())
                await blocker.commit()
            except BaseException as error:  # the 40P01 the old order earned
                blocked = error
                await blocker.rollback()
            response = await deleted

        assert blocked is None, blocked
        assert response.status_code == 204
        body = (await client.get(_path(novel_id, chapter_id))).json()
        assert body["scenes"][0]["scene_id"] is None
        assert body["counts"]["planned_only"] == 1


async def test_a_scene_delete_between_the_aggregate_reads_leaves_no_orphan_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The aggregate reads written scenes and plans in two SELECTs under READ
    COMMITTED. A delete committing between them must not leave a plan naming a
    scene the manuscript read missed: the read pauses inside
    list_written_scenes, the written scene is deleted through the real route
    while paused, and the answer keeps every plan link inside the manuscript
    with counts that agree."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft")
        plan_id = uuid4()
        linked = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", written["id"])]},
        )
        assert linked.status_code == 200

        reached = asyncio.Event()
        release = asyncio.Event()
        first = True
        original = ScenePlanRepository.list_written_scenes

        async def paused(
            repository: ScenePlanRepository, chapter: UUID
        ) -> Sequence[tuple[Scene, int]]:
            nonlocal first
            if first:
                first = False
                reached.set()
                await release.wait()
            return await original(repository, chapter)

        monkeypatch.setattr(ScenePlanRepository, "list_written_scenes", paused)

        read = asyncio.create_task(client.get(_path(novel_id, chapter_id)))
        await asyncio.wait_for(reached.wait(), timeout=5.0)
        deleted = await client.delete(f"/api/writing/scenes/{written['id']}")
        assert deleted.status_code == 204
        release.set()
        response = await read

        assert response.status_code == 200
        body = response.json()
        manuscript_ids = {scene["id"] for scene in body["manuscript_scenes"]}
        assert all(
            scene["scene_id"] is None or scene["scene_id"] in manuscript_ids
            for scene in body["scenes"]
        )
        counts = body["counts"]
        planned = {scene["scene_id"] for scene in body["scenes"] if scene["scene_id"] is not None}
        assert counts["written"] == len(body["manuscript_scenes"])
        assert counts["planned"] == len(planned)
        assert counts["planned_only"] == sum(
            1 for scene in body["scenes"] if scene["scene_id"] is None
        )
        assert counts["unplanned"] == counts["written"] - counts["planned"]
        assert counts["planned"] <= counts["written"]


async def test_a_scene_create_and_link_during_the_get_reads_leaves_no_orphan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The GET reads written scenes then plans. A scene created and linked
    between those reads must not show its plan without the scene: the read
    pauses after list_written_scenes returns, creates a written scene through
    the real route and links the existing plan to it through the real aggregate
    PUT, then resumes; the snapshot answer keeps every link inside its
    manuscript and counts agree."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        plan_id = uuid4()
        seeded = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_scene(plan_id, "Ankunft")]},
        )
        assert seeded.status_code == 200

        reached = asyncio.Event()
        release = asyncio.Event()
        first = True
        original = ScenePlanRepository.list_written_scenes

        async def paused(
            repository: ScenePlanRepository, chapter: UUID
        ) -> Sequence[tuple[Scene, int]]:
            nonlocal first
            written = await original(repository, chapter)
            if first:
                first = False
                reached.set()
                await release.wait()
            return written

        monkeypatch.setattr(ScenePlanRepository, "list_written_scenes", paused)

        read = asyncio.create_task(client.get(_path(novel_id, chapter_id)))
        await asyncio.wait_for(reached.wait(), timeout=5.0)
        created = await _write_scene(client, chapter_id, title="Neu")
        linked = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", created["id"])]},
        )
        assert linked.status_code == 200
        release.set()
        response = await read

        assert response.status_code == 200
        body = response.json()
        manuscript_ids = {scene["id"] for scene in body["manuscript_scenes"]}
        assert all(
            scene["scene_id"] is None or scene["scene_id"] in manuscript_ids
            for scene in body["scenes"]
        )
        counts = body["counts"]
        planned = {scene["scene_id"] for scene in body["scenes"] if scene["scene_id"] is not None}
        assert counts["written"] == len(body["manuscript_scenes"])
        assert counts["planned"] == len(planned)
        assert counts["planned_only"] == sum(
            1 for scene in body["scenes"] if scene["scene_id"] is None
        )
        assert counts["unplanned"] == counts["written"] - counts["planned"]
        assert counts["planned"] <= counts["written"]


async def test_a_scene_delete_after_the_save_commit_does_not_leak_a_stale_plan_link(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The save holds plan rows in its identity map across the commit
    (expire_on_commit=False). A delete committing after the chapter lock is
    released but before the response's written read must not let the post-save
    plan read return the pre-delete object: the PUT answer carries no orphan
    link and its counts agree."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft")
        plan_id = uuid4()
        linked = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", written["id"])]},
        )
        assert linked.status_code == 200

        reached = asyncio.Event()
        release = asyncio.Event()
        first = True
        original = ScenePlanRepository.list_written_scenes

        async def paused(
            repository: ScenePlanRepository, chapter: UUID
        ) -> Sequence[tuple[Scene, int]]:
            nonlocal first
            if first:
                first = False
                reached.set()
                await release.wait()
            return await original(repository, chapter)

        monkeypatch.setattr(ScenePlanRepository, "list_written_scenes", paused)

        saved = asyncio.create_task(
            client.put(
                _path(novel_id, chapter_id),
                json={"scenes": [_linked(plan_id, "Ankunft, neu", written["id"])]},
            )
        )
        await asyncio.wait_for(reached.wait(), timeout=5.0)
        deleted = await client.delete(f"/api/writing/scenes/{written['id']}")
        assert deleted.status_code == 204
        # The delete advanced the chapter stamp; a fresh read now names the
        # server's current version while the paused PUT still holds its
        # pre-commit chapter object.
        expected_stamp = (await client.get(_path(novel_id, chapter_id))).json()[
            "version_updated_at"
        ]
        release.set()
        response = await saved

        assert response.status_code == 200
        body = response.json()
        manuscript_ids = {scene["id"] for scene in body["manuscript_scenes"]}
        assert all(
            scene["scene_id"] is None or scene["scene_id"] in manuscript_ids
            for scene in body["scenes"]
        )
        counts = body["counts"]
        planned = {scene["scene_id"] for scene in body["scenes"] if scene["scene_id"] is not None}
        assert counts["written"] == len(body["manuscript_scenes"])
        assert counts["planned"] == len(planned)
        assert counts["planned_only"] == sum(
            1 for scene in body["scenes"] if scene["scene_id"] is None
        )
        assert counts["unplanned"] == counts["written"] - counts["planned"]
        assert counts["planned"] <= counts["written"]
        assert body["version_updated_at"] == expected_stamp


async def test_a_scene_create_and_link_during_the_save_response_leaves_no_orphan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The post-save response reads written scenes then plans in one snapshot
    after the commit. A scene created and linked between those reads must not
    leave the PUT answer showing a plan linked to a scene its manuscript read
    missed: the read pauses after list_written_scenes returns, creates and
    links the scene through the real routes, then resumes."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        plan_id = uuid4()
        seeded = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_scene(plan_id, "Ankunft")]},
        )
        assert seeded.status_code == 200

        reached = asyncio.Event()
        release = asyncio.Event()
        first = True
        original = ScenePlanRepository.list_written_scenes

        async def paused(
            repository: ScenePlanRepository, chapter: UUID
        ) -> Sequence[tuple[Scene, int]]:
            nonlocal first
            written = await original(repository, chapter)
            if first:
                first = False
                reached.set()
                await release.wait()
            return written

        monkeypatch.setattr(ScenePlanRepository, "list_written_scenes", paused)

        saved = asyncio.create_task(
            client.put(
                _path(novel_id, chapter_id),
                json={"scenes": [_scene(plan_id, "Ankunft, neu")]},
            )
        )
        await asyncio.wait_for(reached.wait(), timeout=5.0)
        created = await _write_scene(client, chapter_id, title="Neu")
        linked = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft, neu", created["id"])]},
        )
        assert linked.status_code == 200
        release.set()
        response = await saved

        assert response.status_code == 200
        body = response.json()
        manuscript_ids = {scene["id"] for scene in body["manuscript_scenes"]}
        assert all(
            scene["scene_id"] is None or scene["scene_id"] in manuscript_ids
            for scene in body["scenes"]
        )
        counts = body["counts"]
        planned = {scene["scene_id"] for scene in body["scenes"] if scene["scene_id"] is not None}
        assert counts["written"] == len(body["manuscript_scenes"])
        assert counts["planned"] == len(planned)
        assert counts["planned_only"] == sum(
            1 for scene in body["scenes"] if scene["scene_id"] is None
        )
        assert counts["unplanned"] == counts["written"] - counts["planned"]
        assert counts["planned"] <= counts["written"]


async def test_an_absent_expected_version_is_the_named_overwrite() -> None:
    """No `expected_version` is the writer naming last-writer-wins: the save
    lands even though the stamp moved since the seed. The explicit overwrite
    the conflict face offers rides this door."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        scene_id = uuid4()
        await client.put(_path(novel_id, chapter_id), json={"scenes": [_scene(scene_id, "Anfang")]})

        overwritten = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_scene(scene_id, "Überschrieben")]},
        )

        assert overwritten.status_code == 200
        assert overwritten.json()["scenes"][0]["title"] == "Überschrieben"


async def test_a_naive_expected_version_is_refused_at_the_boundary() -> None:
    """The stamp the server serves is tz-aware; a naive datetime could never
    equal it and would answer a permanent 409. The boundary refuses it as a
    422 before any write, leaving the aggregate as it stood."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        scene_id = uuid4()
        await client.put(_path(novel_id, chapter_id), json={"scenes": [_scene(scene_id, "Anfang")]})
        before = (await client.get(_path(novel_id, chapter_id))).json()

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={
                "scenes": [_scene(scene_id, "Naiv")],
                "expected_version": "2026-11-19T10:00:00",
            },
        )

        assert refused.status_code == 422
        assert (await client.get(_path(novel_id, chapter_id))).json() == before


async def test_put_before_setup_is_409_and_writes_nothing() -> None:
    """A PUT writes rows owned by a user; on an instance setup has not
    created, it answers 409 and writes nothing — never a bare 500."""
    async with Session() as session:
        await session.execute(delete(User).where(User.id == LOCAL_USER_ID))
        await session.commit()

    async with _client() as client:
        response = await client.put(
            _path(str(uuid4()), str(uuid4())),
            json={"scenes": [_scene(uuid4(), "Anfang")]},
        )
        assert response.status_code == 409
        assert response.json() == {"detail": "setup required"}

    async with Session() as session:
        stored = await session.scalar(select(func.count()).select_from(ScenePlan))
    assert stored == 0


async def test_get_before_setup_is_404() -> None:
    """Reads need no owner: on an unset-up instance a GET is missing, not a
    refusal — only the write maps the missing user to 409."""
    async with Session() as session:
        await session.execute(delete(User).where(User.id == LOCAL_USER_ID))
        await session.commit()

    async with _client() as client:
        response = await client.get(_path(str(uuid4()), str(uuid4())))

        assert response.status_code == 404


async def test_put_empty_clears_the_chapter() -> None:
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        await client.put(_path(novel_id, chapter_id), json={"scenes": [_scene(uuid4(), "Anfang")]})

        cleared = await client.put(_path(novel_id, chapter_id), json={"scenes": []})

        assert cleared.status_code == 200
        assert cleared.json()["scenes"] == []
        assert (await client.get(_path(novel_id, chapter_id))).json()["scenes"] == []


async def test_the_aggregate_lists_written_scenes_without_plans() -> None:
    """Written scenes reach the aggregate on their own: the manuscript is
    not empty just because nobody planned it."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        await _write_scene(client, chapter_id, title="Die Sonde erwacht")

        body = (await client.get(_path(novel_id, chapter_id))).json()

        assert [scene["title"] for scene in body["manuscript_scenes"]] == [
            "Ankunft im Nebel",
            "Die Sonde erwacht",
        ]
        assert [scene["position"] for scene in body["manuscript_scenes"]] == [1, 2]
        assert body["scenes"] == []
        assert body["counts"] == {
            "written": 2,
            "planned": 0,
            "unplanned": 2,
            "planned_only": 0,
            "backfill": 0,
        }


async def test_the_aggregate_appends_planned_only_plans() -> None:
    """A plan without a link is the other source: the written scene leads,
    the plan follows in `scenes`, and the counts name both."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        plan_id = uuid4()
        saved = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_scene(plan_id, "Nur geplant")]},
        )
        assert saved.status_code == 200

        body = (await client.get(_path(novel_id, chapter_id))).json()

        assert [scene["id"] for scene in body["manuscript_scenes"]] == [written["id"]]
        assert [scene["id"] for scene in body["scenes"]] == [str(plan_id)]
        assert body["counts"]["planned_only"] == 1
        assert body["counts"]["unplanned"] == 1
        assert body["counts"]["written"] == 1


async def test_put_links_a_plan_to_a_written_scene() -> None:
    """The payload's scene_id is the link: it echoes back, the source is the
    writer's own choice, and the scene stops counting as unplanned."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(
            client, chapter_id, title="Ankunft im Nebel", body="zwei Wörter"
        )
        plan_id = uuid4()

        saved = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", written["id"])]},
        )
        assert saved.status_code == 200

        body = (await client.get(_path(novel_id, chapter_id))).json()
        assert body["scenes"][0]["scene_id"] == written["id"]
        assert body["scenes"][0]["link_source"] == "user"
        assert body["counts"]["planned"] == 1
        assert body["counts"]["unplanned"] == 0
        assert body["manuscript_scenes"][0]["word_count"] == 2


async def test_put_refuses_a_scene_from_another_chapter() -> None:
    """A scene another chapter owns is not this chapter's to plan: 422, and
    the aggregate stays exactly as the refetch found it."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        other_chapter = (
            await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": "Abreise"})
        ).json()["id"]
        foreign_scene = await _write_scene(client, other_chapter, title="Fremde Szene")
        before = (await client.get(_path(novel_id, chapter_id))).json()

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(uuid4(), "Eingeschmuggelt", foreign_scene["id"])]},
        )

        assert refused.status_code == 422
        assert "unknown written scene id" in refused.json()["detail"]
        assert (await client.get(_path(novel_id, chapter_id))).json() == before


async def test_put_refuses_a_duplicate_scene_link_in_the_payload() -> None:
    """One scene, one plan: a payload that links the same scene twice is
    refused before any write."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        before = (await client.get(_path(novel_id, chapter_id))).json()

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={
                "scenes": [
                    _linked(uuid4(), "Eins", written["id"]),
                    _linked(uuid4(), "Zwei", written["id"]),
                ]
            },
        )

        assert refused.status_code == 422
        assert "duplicate scene link" in refused.json()["detail"]
        assert (await client.get(_path(novel_id, chapter_id))).json() == before


async def test_put_refuses_a_scene_linked_by_a_plan_in_another_chapter() -> None:
    """The partial unique index spans chapters: a scene already planned
    elsewhere is a 422, never a second live link."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        other_chapter = (
            await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": "Abreise"})
        ).json()["id"]
        async with Session() as session:
            session.add(
                ScenePlan(
                    user_id=LOCAL_USER_ID,
                    chapter_id=UUID(other_chapter),
                    position=1,
                    title="Anderswo geplant",
                    scene_id=UUID(written["id"]),
                    link_source="user",
                )
            )
            await session.commit()
        before = (await client.get(_path(novel_id, chapter_id))).json()

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(uuid4(), "Ankunft", written["id"])]},
        )

        assert refused.status_code == 422
        assert "scene already planned" in refused.json()["detail"]
        assert (await client.get(_path(novel_id, chapter_id))).json() == before


async def test_put_unlinks_and_returns_the_plan_to_planned_only() -> None:
    """A carried null clears the link: the plan survives as planned-only."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        plan_id = uuid4()
        linked = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", written["id"])]},
        )
        assert linked.status_code == 200

        unlinked = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", None)]},
        )
        assert unlinked.status_code == 200

        body = (await client.get(_path(novel_id, chapter_id))).json()
        assert body["scenes"][0]["scene_id"] is None
        assert body["counts"]["planned_only"] == 1
        assert body["counts"]["planned"] == 0


async def test_put_confirming_a_backfill_link_marks_it_user() -> None:
    """Confirming an automatic link is the writer reviewing it: the source
    becomes the writer's own and leaves the backfill count."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft")
        plan_id = uuid4()
        await _backfill_plan(chapter_id, written["id"], plan_id)

        confirmed = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", written["id"], confirm_link=True)]},
        )
        assert confirmed.status_code == 200

        body = (await client.get(_path(novel_id, chapter_id))).json()
        assert body["scenes"][0]["link_source"] == "user"
        assert body["counts"]["backfill"] == 0


async def test_put_without_confirm_keeps_a_backfill_link() -> None:
    """An ordinary save of an untouched automatic link leaves it as the
    backfill left it — only a confirm claims the writer's word."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft")
        plan_id = uuid4()
        await _backfill_plan(chapter_id, written["id"], plan_id)

        saved = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", written["id"])]},
        )
        assert saved.status_code == 200

        body = (await client.get(_path(novel_id, chapter_id))).json()
        assert body["scenes"][0]["link_source"] == "backfill"
        assert body["counts"]["backfill"] == 1


async def test_deleting_a_written_scene_leaves_a_planned_only_plan() -> None:
    """SET NULL unlinks the plan; it survives as planned-only and is never
    reported as a live automatic link."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        plan_id = uuid4()
        linked = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", written["id"])]},
        )
        assert linked.status_code == 200

        deleted = await client.delete(f"/api/writing/scenes/{written['id']}")
        assert deleted.status_code == 204

        body = (await client.get(_path(novel_id, chapter_id))).json()
        assert body["scenes"][0]["scene_id"] is None
        assert body["counts"]["planned_only"] == 1
        assert body["counts"]["backfill"] == 0


async def test_deleting_a_written_scene_advances_the_stamp_so_a_stale_save_conflicts() -> None:
    """The delete nulls the plan's link through the FK and must also advance
    the chapter stamp the aggregate save compares: an open draft carrying the
    deleted scene meets a 409 with the server's fresh (unlinked) aggregate,
    not a repeating 422 for an id the plan no longer owns."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        plan_id = uuid4()
        linked = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", written["id"])]},
        )
        assert linked.status_code == 200
        stale_stamp = linked.json()["version_updated_at"]

        deleted = await client.delete(f"/api/writing/scenes/{written['id']}")
        assert deleted.status_code == 204

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={
                "scenes": [_linked(plan_id, "Ankunft", written["id"])],
                "expected_version": stale_stamp,
            },
        )

        assert refused.status_code == 409
        fresh = refused.json()["aggregate"]
        assert fresh["scenes"][0]["scene_id"] is None
        assert fresh["counts"]["planned_only"] == 1
        assert (await client.get(_path(novel_id, chapter_id))).json() == fresh


async def test_undoing_a_scene_split_advances_the_stamp_so_a_stale_save_conflicts() -> None:
    """Undoing a split deletes the successor, which nulls the plan's link
    through the FK. The chapter stamp must move too: an open draft still
    carrying the successor meets a 409 with the server's fresh (unlinked)
    aggregate, not a repeating 422 for an id the plan no longer owns."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        original = "Der Nebel kam von See.\n\nDer Hafen lag still."
        written = await _write_scene(client, chapter_id, title="Ankunft", body=original)
        split = await client.post(
            f"/api/writing/scenes/{written['id']}/split",
            json={
                "title": "Hafen",
                "before": "Der Nebel kam von See.",
                "after": "Der Hafen lag still.",
            },
        )
        assert split.status_code == 201
        successor = split.json()["created"]
        plan_id = uuid4()
        linked = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Hafen", successor["id"])]},
        )
        assert linked.status_code == 200
        # The dock's pre-read: the stamp an open draft would carry into its save.
        fresh = await client.get(_path(novel_id, chapter_id))
        assert fresh.status_code == 200
        stale_stamp = fresh.json()["version_updated_at"]

        undone = await client.post(
            f"/api/writing/scenes/{written['id']}/split/undo",
            json={"body": original, "next_scene_id": successor["id"]},
        )
        assert undone.status_code == 200

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={
                "scenes": [_linked(plan_id, "Hafen", successor["id"])],
                "expected_version": stale_stamp,
            },
        )

        assert refused.status_code == 409
        aggregate = refused.json()["aggregate"]
        assert aggregate["scenes"][0]["scene_id"] is None
        assert aggregate["counts"]["planned_only"] == 1
        assert (await client.get(_path(novel_id, chapter_id))).json() == aggregate


async def test_renaming_the_written_scene_keeps_the_link() -> None:
    """Identity is the id, never the title: a rename keeps the link and the
    new title is what the manuscript list shows."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        plan_id = uuid4()
        linked = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(plan_id, "Ankunft", written["id"])]},
        )
        assert linked.status_code == 200

        renamed = await client.put(
            f"/api/writing/scenes/{written['id']}", json={"title": "Ankunft, neu"}
        )
        assert renamed.status_code == 200

        body = (await client.get(_path(novel_id, chapter_id))).json()
        assert body["scenes"][0]["scene_id"] == written["id"]
        assert [scene["title"] for scene in body["manuscript_scenes"]] == ["Ankunft, neu"]


async def test_put_hands_a_scene_link_over_regardless_of_list_order() -> None:
    """The whole-list PUT is a set diff, not a script: moving a link from one
    plan to another must land the same way whatever the payload order. The
    additions follow the removals, so the single-plan-per-scene index is free
    before the new link is written."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        first, second = uuid4(), uuid4()
        seeded = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(first, "Alt", written["id"]), _scene(second, "Neu")]},
        )
        assert seeded.status_code == 200

        # The new link is listed before the old one's removal: without the
        # removals-first phase the index refuses this order.
        moved = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(second, "Neu", written["id"]), _scene(first, "Alt")]},
        )

        assert moved.status_code == 200
        body = (await client.get(_path(novel_id, chapter_id))).json()
        scenes = {scene["id"]: scene for scene in body["scenes"]}
        assert scenes[str(second)]["scene_id"] == written["id"]
        assert scenes[str(second)]["link_source"] == "user"
        # The explicit unlink is the writer's own edit, as before.
        assert scenes[str(first)]["scene_id"] is None
        assert scenes[str(first)]["link_source"] == "user"
        assert body["counts"]["planned"] == 1
        assert body["counts"]["planned_only"] == 1
        assert body["counts"]["unplanned"] == 0


async def test_put_hands_a_scene_link_over_when_the_old_plan_is_dropped() -> None:
    """Dropping the formerly linked plan from the payload is the same edit:
    the scene is freed before the new link is written, and the dropped plan
    is gone from the stored list."""
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        first, second = uuid4(), uuid4()
        seeded = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(first, "Alt", written["id"]), _scene(second, "Neu")]},
        )
        assert seeded.status_code == 200

        moved = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(second, "Neu", written["id"])]},
        )

        assert moved.status_code == 200
        body = (await client.get(_path(novel_id, chapter_id))).json()
        assert [scene["id"] for scene in body["scenes"]] == [str(second)]
        assert body["scenes"][0]["scene_id"] == written["id"]
        assert body["counts"]["planned"] == 1
        assert body["counts"]["planned_only"] == 0
        assert body["counts"]["unplanned"] == 0


async def test_put_refuses_a_written_scene_owned_by_another_user() -> None:
    """The scene link is scoped like every planning write: another user's
    scene under this chapter id is not ours to plan, so it is a 422 and the
    aggregate stays exactly as the refetch found it. The row is seeded
    directly — the writing API would refuse to file a foreign-owned scene
    under this chapter."""
    await seed_user(OTHER_USER)
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        foreign_scene = uuid4()
        async with Session() as session:
            session.add(
                Scene(
                    id=foreign_scene,
                    user_id=OTHER_USER,
                    chapter_id=UUID(chapter_id),
                    position=1,
                    title="Fremde Szene",
                )
            )
            await session.commit()
        before = (await client.get(_path(novel_id, chapter_id))).json()

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(uuid4(), "Fremd", str(foreign_scene))]},
        )

        assert refused.status_code == 422
        assert "unknown written scene id" in refused.json()["detail"]
        assert (await client.get(_path(novel_id, chapter_id))).json() == before


async def test_put_refuses_a_scene_linked_by_another_users_plan() -> None:
    """The elsewhere read is user-scoped: another user's plan is not ours to
    see, so the pre-check passes and the partial unique index refuses the
    link. The save maps that database refusal to the same 422 the typed
    pre-check answers with, and the aggregate stays exactly as it stood."""
    await seed_user(OTHER_USER)
    async with _client() as client:
        novel_id, chapter_id = await _novel_and_chapter(client)
        written = await _write_scene(client, chapter_id, title="Ankunft im Nebel")
        other_chapter = (
            await client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": "Abreise"})
        ).json()["id"]
        async with Session() as session:
            session.add(
                ScenePlan(
                    user_id=OTHER_USER,
                    chapter_id=UUID(other_chapter),
                    position=1,
                    title="Fremder Plan",
                    scene_id=UUID(written["id"]),
                    link_source="user",
                )
            )
            await session.commit()
        before = (await client.get(_path(novel_id, chapter_id))).json()

        refused = await client.put(
            _path(novel_id, chapter_id),
            json={"scenes": [_linked(uuid4(), "Kollision", written["id"])]},
        )

        assert refused.status_code == 422
        assert "scene already planned" in refused.json()["detail"]
        assert (await client.get(_path(novel_id, chapter_id))).json() == before
