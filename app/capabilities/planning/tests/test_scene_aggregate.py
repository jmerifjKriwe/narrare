"""The scene-plan aggregate: one read, one whole-aggregate write, server-side diff-sync.

PUT takes the chapter's whole scene list and diffs by stable scene id: a known
id updates, an id from another chapter is a 422 that writes nothing, a doubled
id is a 422 before any write, an absent id deletes, and positions renumber
1..N by payload order. A foreign novel reads as missing (404), never as an
oracle, and the timestamps are the server's own.
"""

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select, text

from app.api.main import app
from app.capabilities.planning.models import ScenePlan
from app.capabilities.planning.repository import ScenePlanRepository
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Chapter, Novel, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

if TYPE_CHECKING:
    from collections.abc import Sequence

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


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


async def _wait_for_a_lock_waiter(timeout: float = 10.0) -> None:
    """Wait until one backend of this test database waits on a row lock.

    The Postgres wait state is the proof a writer reached the lock; polling
    it keeps the test deterministic where a fixed sleep would only guess.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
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
    raise AssertionError("no backend reached a row-lock wait")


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

        created = (
            await client.put(
                _path(novel_id, chapter_id), json={"scenes": [_scene(scene_id, "Anfang")]}
            )
        ).json()["scenes"][0]
        first_version = (await client.get(_path(novel_id, chapter_id))).json()["version_updated_at"]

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

        assert forged.status_code == 200
        row = forged.json()["scenes"][0]
        assert row["created_at"] == created["created_at"]
        assert "2000" not in row["updated_at"]
        assert datetime.fromisoformat(row["updated_at"]) > datetime.fromisoformat(
            created["updated_at"]
        )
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
