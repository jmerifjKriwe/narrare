"""The atelier's activity: daily net words, the streak and the window.

Every figure traces to a ``daily_words`` row the scene write path fed (W4
§5 — the prose lives on scenes now): the diff of the shelf's one whitespace
rule, the OLD body read before the update lands, same-day upserts
accumulating, deletes counting negative (a chapter delete the sum of its
scenes' words). The aggregate spans the user's novels and never another
user's rows.

The disclosed decisions these tests pin: a day is active when its net is
nonzero (writing and revising both count); the streak ends today, or
yesterday when today has not been written in yet; the average is the mean
net words per day over ALL days of the window, zero-days included.

The aggregate also carries the atelier's daily goal (W4 row 25): the
user's own ``daily_goal_words`` (Task 8's settings PATCH stores it), the
day's progress against it — ``goal_met`` and ``goal_remaining``, derived
here the way the streak and the average are — and the honest unset: no
goal stored is ``None``, never a book target standing in.
"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete as sql_delete
from sqlalchemy import func, select, update

from app.api.main import app
from app.capabilities.writing.models import DailyWords
from app.capabilities.writing.repository import (
    DailyWordsRepository,
    NovelRepository,
    SceneRepository,
)
from app.capabilities.writing.schemas import SceneCreate, SceneUpdate
from app.capabilities.writing.service import (
    FieldRefusedError,
    SceneConflictError,
    WritingService,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


def _today() -> date:
    return datetime.now(UTC).date()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _create_novel(client: AsyncClient, title: str) -> str:
    response = await client.post("/api/writing/novels", json={"title": title})
    assert response.status_code == 201
    return response.json()["id"]


async def _add_chapter(client: AsyncClient, novel_id: str, body: str) -> str:
    """A chapter holding one scene with the given prose — the writing unit
    the activity ledger follows now (W4 §5). Returns the chapter id."""
    created = await client.post(
        f"/api/writing/novels/{novel_id}/chapters", json={"title": "Kapitel"}
    )
    assert created.status_code == 201
    chapter_id = created.json()["id"]
    saved = await client.post(f"/api/writing/chapters/{chapter_id}/scenes", json={"body": body})
    assert saved.status_code == 201
    return chapter_id


async def _scene_id(client: AsyncClient, chapter_id: str) -> str:
    """The chapter's single scene — the door the body writes go through."""
    scenes = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()
    return scenes[0]["id"]


async def _activity(client: AsyncClient, days: int | None = None) -> dict[str, Any]:
    params = {} if days is None else {"days": days}
    response = await client.get("/api/writing/activity", params=params)
    assert response.status_code == 200
    return response.json()


async def _seed_words(novel_id: str, day: date, words: int, user_id: UUID = LOCAL_USER_ID) -> None:
    """One day's net words, seeded through the repository the write path uses."""
    async with Session() as session:
        await DailyWordsRepository(session, user_id).add_words(UUID(novel_id), day, words)
        await session.commit()


async def _move_rows_to(novel_id: str, day: date) -> None:
    """Move the novel's activity rows to another day — the test's clock seam:
    the write path always stamps today, so a past day is seeded, not waited for."""
    async with Session() as session:
        await session.execute(
            update(DailyWords).where(DailyWords.novel_id == UUID(novel_id)).values(date=day)
        )
        await session.commit()


def _point_dates(body: dict[str, Any]) -> list[date]:
    return [date.fromisoformat(point["date"]) for point in body["points"]]


def _assert_window(body: dict[str, Any], days: int) -> None:
    """The points are exactly the requested window, oldest first, ending today."""
    today = _today()
    assert _point_dates(body) == [today - timedelta(days=days - 1 - i) for i in range(days)]


async def test_a_fresh_atelier_reports_an_honest_zero_window() -> None:
    async with _client() as client:
        body = await _activity(client)
        _assert_window(body, 30)
        assert all(point["words"] == 0 for point in body["points"])
        assert body["streak_days"] == 0
        assert body["weekly_average"] == 0.0
        assert body["today_words"] == 0
        # No goal stored is the honest unset — nothing met, nothing owed.
        assert body["daily_goal_words"] is None
        assert body["goal_met"] is False
        assert body["goal_remaining"] == 0


async def test_create_update_delete_nets_zero_same_day() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        created = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "Kapitel"}
        )
        assert created.status_code == 201
        chapter_id = created.json()["id"]
        # A chapter is born an empty shell: the create itself writes no words.
        assert (await _activity(client))["today_words"] == 0

        scene = await client.post(
            f"/api/writing/chapters/{chapter_id}/scenes", json={"body": "eins zwei drei"}
        )
        assert scene.status_code == 201
        scene_id = scene.json()["id"]
        body = await _activity(client)
        assert body["today_words"] == 3
        assert body["streak_days"] == 1

        # The diff, not the new total: five words after three is +2, not +5.
        await client.put(
            f"/api/writing/scenes/{scene_id}", json={"body": "eins zwei drei vier fünf"}
        )
        assert (await _activity(client))["today_words"] == 5
        await client.put(f"/api/writing/scenes/{scene_id}", json={"body": "eins"})
        assert (await _activity(client))["today_words"] == 1

        # The chapter delete takes its scene; the day loses the words it held.
        deleted = await client.delete(f"/api/writing/chapters/{chapter_id}")
        assert deleted.status_code == 204
        body = await _activity(client)
        assert body["today_words"] == 0
        assert body["streak_days"] == 0
        assert all(point["words"] == 0 for point in body["points"])


async def test_the_same_text_added_then_removed_same_day_nets_zero() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        chapter_id = await _add_chapter(client, novel_id, "alpha beta gamma")
        scene_id = await _scene_id(client, chapter_id)
        assert (await _activity(client))["today_words"] == 3

        await client.put(f"/api/writing/scenes/{scene_id}", json={"body": ""})
        body = await _activity(client)
        assert body["today_words"] == 0
        assert body["streak_days"] == 0

        # The day's row accumulated back to zero, and accumulates on again.
        await client.put(f"/api/writing/scenes/{scene_id}", json={"body": "alpha beta gamma"})
        assert (await _activity(client))["today_words"] == 3


async def test_split_then_undo_returns_todays_words_to_where_they_began() -> None:
    """The split's honest delta, both halves non-empty: the new total body
    words (2 + 3) exceed the old four by one, so the day gains a word; the
    undo subtracts both halves (4 - 2 - 3) and today's row returns to its
    start. The novel's total follows the same two steps."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        chapter_id = await _add_chapter(client, novel_id, "eins zwei drei vier")
        scene_id = await _scene_id(client, chapter_id)
        start = (await _activity(client))["today_words"]
        assert start == 4

        split = await client.post(
            f"/api/writing/scenes/{scene_id}/split",
            json={"title": "Hafen", "before": "eins zwei", "after": "drei vier fünf"},
        )
        assert split.status_code == 201
        halves = split.json()
        assert (await _activity(client))["today_words"] == 5
        assert (await client.get(f"/api/writing/novels/{novel_id}")).json()["word_count"] == 5

        undone = await client.post(
            f"/api/writing/scenes/{scene_id}/split/undo",
            json={
                "body": "eins zwei drei vier",
                "next_scene_id": halves["created"]["id"],
                "expected_version": halves["scene"]["body_version"],
                "next_expected_version": halves["created"]["body_version"],
            },
        )
        assert undone.status_code == 200
        body = await _activity(client)
        assert body["today_words"] == start
        assert undone.json()["word_count"] == 4
        assert (await client.get(f"/api/writing/novels/{novel_id}")).json()["word_count"] == 4


async def test_same_day_writes_accumulate_across_chapters_and_novels() -> None:
    async with _client() as client:
        first_id = await _create_novel(client, "Erstes")
        second_id = await _create_novel(client, "Zweites")
        await _add_chapter(client, first_id, "eins zwei")
        await _add_chapter(client, second_id, "drei vier fünf")

        body = await _activity(client)
        assert body["today_words"] == 5
        assert body["streak_days"] == 1
        assert [point["words"] for point in body["points"] if point["words"]] == [5]

        # One row per novel and day — the upsert accumulates, never doubles.
        async with Session() as session:
            rows = await session.scalar(select(func.count()).select_from(DailyWords))
        assert rows == 2


async def test_a_title_only_edit_records_no_activity() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        chapter_id = await _add_chapter(client, novel_id, "")
        scene_id = await _scene_id(client, chapter_id)
        await client.put(f"/api/writing/chapters/{chapter_id}", json={"title": "Neuer Name"})
        # A carried body that counts the same is no write either.
        await client.put(f"/api/writing/scenes/{scene_id}", json={"body": ""})

        body = await _activity(client)
        assert body["today_words"] == 0
        assert body["streak_days"] == 0


async def test_the_word_rule_is_the_shelves_own() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Abstand")
        # The one whitespace class: NBSP, figure space and narrow no-break
        # space split; the ends trim; the wide space is whitespace too.
        near = chr(0x00A0) + "zwei" + chr(0x2007) + "drei" + chr(0x202F) + "vier"
        await _add_chapter(client, novel_id, "  eins" + near + "  ")
        await _add_chapter(client, novel_id, chr(0x3000) + " \t")

        body = await _activity(client)
        assert body["today_words"] == 4
        # The shelf's derived count and the activity agree — one rule.
        fetched = await client.get(f"/api/writing/novels/{novel_id}")
        assert fetched.json()["word_count"] == 4


async def test_deleting_a_chapter_counts_negative_on_a_later_day() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        chapter_id = await _add_chapter(client, novel_id, "eins zwei drei vier fünf")
        # The five words were written yesterday; today only removes them.
        await _move_rows_to(novel_id, _today() - timedelta(days=1))

        deleted = await client.delete(f"/api/writing/chapters/{chapter_id}")
        assert deleted.status_code == 204
        body = await _activity(client)
        assert body["today_words"] == -5
        assert body["points"][-2]["words"] == 5
        # Nonzero days are active days — revising counts, the net is honest:
        # yesterday wrote five, today removed five, two consecutive days.
        assert body["streak_days"] == 2
        # The window's net is zero: five written, five removed.
        assert body["weekly_average"] == 0.0


async def test_points_cover_the_window_including_zero_days() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _seed_words(novel_id, _today() - timedelta(days=1), 100)

        body = await _activity(client, days=7)
        _assert_window(body, 7)
        assert body["points"][-2]["words"] == 100
        assert [point["words"] for point in body["points"]] == [0, 0, 0, 0, 0, 100, 0]
        assert body["today_words"] == 0


@pytest.mark.parametrize("days", [1, 365])
async def test_the_window_bounds_are_inclusive(days: int) -> None:
    async with _client() as client:
        body = await _activity(client, days=days)
        _assert_window(body, days)


@pytest.mark.parametrize("days", [0, -1, 366, 10**9])
async def test_a_window_outside_the_bounds_is_refused(days: int) -> None:
    async with _client() as client:
        response = await client.get("/api/writing/activity", params={"days": days})
        assert response.status_code == 422


@pytest.mark.parametrize("days", [0, -1, 366])
async def test_the_service_refuses_a_window_outside_the_bounds(days: int) -> None:
    """The service is the authority behind the route's query validation: a
    window outside 1..365 is refused before the points loop, so a caller
    that bypasses the route cannot ask for unbounded work (CWE-606)."""
    async with Session() as session:
        service = WritingService(session, LOCAL_USER_ID)
        with pytest.raises(FieldRefusedError) as refused:
            await service.activity(days)
        assert refused.value.fields == ("days",)


async def test_the_streak_counts_consecutive_days_ending_today() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        for offset in range(3):
            await _seed_words(novel_id, _today() - timedelta(days=offset), 100)
        assert (await _activity(client))["streak_days"] == 3


async def test_yesterday_only_keeps_the_streak_alive() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _seed_words(novel_id, _today() - timedelta(days=1), 100)
        await _seed_words(novel_id, _today() - timedelta(days=2), 100)
        body = await _activity(client)
        assert body["streak_days"] == 2
        assert body["today_words"] == 0


async def test_the_day_before_yesterday_alone_breaks_the_streak() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _seed_words(novel_id, _today() - timedelta(days=2), 100)
        assert (await _activity(client))["streak_days"] == 0


async def test_a_gap_breaks_the_streak() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _seed_words(novel_id, _today(), 100)
        await _seed_words(novel_id, _today() - timedelta(days=1), 100)
        await _seed_words(novel_id, _today() - timedelta(days=3), 100)
        assert (await _activity(client))["streak_days"] == 2


async def test_the_streak_reaches_past_the_window() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        for offset in range(40):
            await _seed_words(novel_id, _today() - timedelta(days=offset), 10)
        body = await _activity(client, days=7)
        _assert_window(body, 7)
        assert body["streak_days"] == 40


async def test_a_day_nets_across_novels_before_it_counts() -> None:
    async with _client() as client:
        first_id = await _create_novel(client, "Erstes")
        second_id = await _create_novel(client, "Zweites")
        # Yesterday the atelier wrote and removed the same amount: net zero,
        # no active day. Today it wrote: the streak starts here, not yesterday.
        await _seed_words(first_id, _today() - timedelta(days=1), 50)
        await _seed_words(second_id, _today() - timedelta(days=1), -50)
        await _seed_words(first_id, _today(), 10)
        body = await _activity(client)
        assert body["streak_days"] == 1
        assert body["today_words"] == 10


async def test_the_aggregate_never_counts_another_users_rows() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign = await NovelRepository(session, OTHER_USER).create("Fremdes Buch")
        await session.commit()
        foreign_id = str(foreign.id)
    for offset in range(10):
        await _seed_words(foreign_id, _today() - timedelta(days=offset), 1000, OTHER_USER)

    async with _client() as client:
        novel_id = await _create_novel(client, "Mein")
        await _add_chapter(client, novel_id, "eins zwei")
        body = await _activity(client)
        assert body["today_words"] == 2
        assert body["streak_days"] == 1
        assert body["weekly_average"] == round(2 / 30, 1)
        assert sum(point["words"] for point in body["points"]) == 2


async def test_weekly_average_is_the_mean_over_all_window_days() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _seed_words(novel_id, _today(), 300)
        # Zero-days count in the basis: 300 words over 30 days is 10 a day,
        # over 7 days 42.9 — not 300, the active-day answer.
        assert (await _activity(client))["weekly_average"] == 10.0
        assert (await _activity(client, days=7))["weekly_average"] == round(300 / 7, 1)

        await _seed_words(novel_id, _today(), -200)
        # The net is the numerator: 100 over 30 days, one decimal.
        assert (await _activity(client))["weekly_average"] == round(100 / 30, 1)


async def test_deleting_a_novel_takes_its_activity_with_it() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _add_chapter(client, novel_id, "eins zwei drei vier")
        assert (await _activity(client))["today_words"] == 4

        deleted = await client.delete(f"/api/writing/novels/{novel_id}")
        assert deleted.status_code == 204
        body = await _activity(client)
        assert body["today_words"] == 0
        assert body["streak_days"] == 0


async def test_a_new_day_starts_a_fresh_row() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        chapter_id = await _add_chapter(client, novel_id, "eins zwei drei")
        scene_id = await _scene_id(client, chapter_id)
        await _move_rows_to(novel_id, _today() - timedelta(days=1))

        # Two more words today: the diff lands on today's own row.
        await client.put(
            f"/api/writing/scenes/{scene_id}", json={"body": "eins zwei drei vier fünf"}
        )
        body = await _activity(client)
        assert body["points"][-2]["words"] == 3
        assert body["today_words"] == 2
        assert body["streak_days"] == 2


async def test_a_double_fired_save_counts_the_diff_once() -> None:
    """The race the novel lock closes, at service level: two saves of the
    same scene body, the second holding its pre-lock read while the first
    commits. The day's row must gain the words ONCE — the diff counts
    from the body re-read under the lock, not the stale snapshot.

    The pre-read is held in a local on purpose: the session's identity
    map is weak-valued, so a discarded read would be collected and the
    save's own get would reload fresh — the race would hide. Production
    holds the read the same way, in update_scene's own local."""
    async with Session() as first, Session() as second:
        writer = WritingService(first, LOCAL_USER_ID)
        novel = await writer.create_novel("Der Nebel")
        chapter = await writer.create_chapter(novel.id, "Kapitel")
        scene = await writer.create_scene(chapter.id, SceneCreate(body="eins zwei drei"))

        # The second-fired save reads the scene BEFORE the first-fired
        # save lands: its session's identity map holds the three-word body.
        reader = WritingService(second, LOCAL_USER_ID)
        stale_read = await reader.get_scene(scene.id)
        assert stale_read.body == "eins zwei drei"

        # The first-fired save wins the lock and commits five words.
        await writer.update_scene(scene.id, SceneUpdate(body="eins zwei drei vier fünf"))

        # The second-fired save lands the same body: its pre-lock read is
        # stale, but under the lock the committed body is already five
        # words — the diff is zero, the day keeps five, not seven.
        await reader.update_scene(scene.id, SceneUpdate(body="eins zwei drei vier fünf"))

    async with _client() as client:
        body = await _activity(client)
        assert body["today_words"] == 5


async def test_a_stale_stamp_waits_for_the_lock_and_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The prose race, interleaved: the second writer holds the read it wrote
    from while the first commits under the book's lock. When the second's
    save finally gets the lock, the committed body has moved — the stale
    stamp is refused, and the day keeps only the first writer's words.

    The gate stands at the first writer's touch (the lock is already taken):
    the second save is provably blocked on that lock before the first
    commits, so this is the interleaving itself, never two saves run one
    after the other.
    """
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        chapter_id = await _add_chapter(client, novel_id, "eins zwei drei")
        scene_read = (
            await client.get(f"/api/writing/scenes/{await _scene_id(client, chapter_id)}")
        ).json()
    scene_id, stamp = UUID(scene_read["id"]), scene_read["body_version"]

    reached = asyncio.Event()
    release = asyncio.Event()
    original_touch = SceneRepository.touch_novel

    async def touch_novel_gated(repository: SceneRepository, novel_id: UUID) -> None:
        await original_touch(repository, novel_id)
        # The first writer holds the book's lock here — the second's save
        # waits behind it, its own pre-lock read already taken.
        reached.set()
        await release.wait()

    monkeypatch.setattr(SceneRepository, "touch_novel", touch_novel_gated)

    async with Session() as first:
        winner = asyncio.create_task(
            WritingService(first, LOCAL_USER_ID).update_scene(
                scene_id, SceneUpdate(body="eins zwei drei vier fünf")
            )
        )
        await asyncio.wait_for(reached.wait(), timeout=5)

        try:
            async with Session() as second:
                stale = asyncio.create_task(
                    WritingService(second, LOCAL_USER_ID).update_scene(
                        scene_id,
                        SceneUpdate(body="eins zwei drei sechs", expected_version=stamp),
                    )
                )
                # The refused save is blocked on the book's lock, not run
                # after it: the interleaving the guard has to survive.
                _, pending = await asyncio.wait({stale}, timeout=0.5)
                assert stale in pending
                release.set()
                await asyncio.wait_for(winner, timeout=10)
                with pytest.raises(SceneConflictError):
                    await stale
        finally:
            release.set()

    async with _client() as client:
        kept = (await client.get(f"/api/writing/scenes/{scene_id}")).json()
        body = await _activity(client)
    assert kept["body"] == "eins zwei drei vier fünf"
    # The refused save wrote nothing — not the body, not the day's words.
    assert body["today_words"] == 5


async def test_a_delete_counts_the_words_the_book_actually_holds() -> None:
    """The delete's pre-lock read can be stale the same way: a concurrent
    save grew the chapter's scene after the read. The day's row must lose
    the words the book holds at the delete, not the ones the session
    remembers. The pre-read is held for the identity map's weak values,
    as in the double-fired save's pin."""
    async with Session() as first, Session() as second:
        writer = WritingService(first, LOCAL_USER_ID)
        novel = await writer.create_novel("Der Nebel")
        chapter = await writer.create_chapter(novel.id, "Kapitel")
        scene = await writer.create_scene(chapter.id, SceneCreate(body="eins zwei drei"))

        # The delete's pre-lock read: three words in this session's map.
        reader = WritingService(second, LOCAL_USER_ID)
        stale_read = await reader.get_scene(scene.id)
        assert stale_read.body == "eins zwei drei"

        # A concurrent save grows the scene to five words and commits.
        await writer.update_scene(scene.id, SceneUpdate(body="eins zwei drei vier fünf"))

        # The chapter delete lands: its scene's five words go, the day nets
        # zero — not the two a stale three-word subtraction would leave.
        await reader.delete_chapter(chapter.id)

    async with _client() as client:
        body = await _activity(client)
        assert body["today_words"] == 0


# --- The daily goal: the atelier's answer rides the aggregate (W4 row 25) ---


async def _set_daily_goal(client: AsyncClient, words: int | None) -> None:
    """The settings PATCH that stores the goal — the real surface Task 8
    landed; the locale rides null as the settings tests' own pattern."""
    response = await client.patch("/api/settings", json={"locale": None, "daily_goal_words": words})
    assert response.status_code == 200


async def test_the_goal_fields_read_the_users_own_answer() -> None:
    """The draft's own figures: a 750-word goal, 412 written today — 338
    remain. The goal is the stored answer, the progress the day's net."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _seed_words(novel_id, _today(), 412)
        await _set_daily_goal(client, 750)
        body = await _activity(client)
        assert body["daily_goal_words"] == 750
        assert body["goal_met"] is False
        assert body["goal_remaining"] == 338


@pytest.mark.parametrize("written", [400, 412, 900])
async def test_the_goal_is_met_when_today_reaches_it(written: int) -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _seed_words(novel_id, _today(), written)
        await _set_daily_goal(client, 400)
        body = await _activity(client)
        assert body["daily_goal_words"] == 400
        assert body["goal_met"] is True
        assert body["goal_remaining"] == 0


async def test_a_negative_day_owes_the_goal_plus_the_removal() -> None:
    """The net is honest: a day that removed 120 words owes the 750-word
    goal plus the 120 it lost — 870, never floored at the goal alone."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _seed_words(novel_id, _today(), -120)
        await _set_daily_goal(client, 750)
        body = await _activity(client)
        assert body["today_words"] == -120
        assert body["goal_met"] is False
        assert body["goal_remaining"] == 870


async def test_a_quiet_day_owes_the_whole_goal() -> None:
    async with _client() as client:
        await _set_daily_goal(client, 750)
        body = await _activity(client)
        assert body["today_words"] == 0
        assert body["goal_met"] is False
        assert body["goal_remaining"] == 750


async def test_the_goal_is_the_users_not_the_books() -> None:
    """A book target is the book's truth — it never stands in for the
    atelier's daily goal. No goal stored stays None beside an 80.000-word
    novel target."""
    async with _client() as client:
        response = await client.post(
            "/api/writing/novels", json={"title": "Der Nebel", "target_words": 80000}
        )
        assert response.status_code == 201
        body = await _activity(client)
        assert body["daily_goal_words"] is None
        assert body["goal_met"] is False
        assert body["goal_remaining"] == 0


async def test_clearing_the_goal_returns_the_neutral() -> None:
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _seed_words(novel_id, _today(), 412)
        await _set_daily_goal(client, 750)
        assert (await _activity(client))["daily_goal_words"] == 750
        await _set_daily_goal(client, None)
        body = await _activity(client)
        assert body["daily_goal_words"] is None
        assert body["goal_met"] is False
        assert body["goal_remaining"] == 0


async def test_the_goal_fields_ride_every_window() -> None:
    """The goal measures TODAY, not the window: a narrower ask carries the
    same goal and the same remainder."""
    async with _client() as client:
        novel_id = await _create_novel(client, "Der Nebel")
        await _seed_words(novel_id, _today(), 412)
        await _set_daily_goal(client, 750)
        for days in (1, 7, 365):
            body = await _activity(client, days=days)
            assert body["daily_goal_words"] == 750
            assert body["goal_met"] is False
            assert body["goal_remaining"] == 338


async def test_the_aggregate_never_reads_another_users_goal() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        await session.execute(
            update(User).where(User.id == OTHER_USER).values(daily_goal_words=999)
        )
        await session.commit()
    async with _client() as client:
        # Unset locally: the foreign goal never leaks into the neutral.
        body = await _activity(client)
        assert body["daily_goal_words"] is None
        # Set locally: the answer is the local row's, not the foreign one.
        await _set_daily_goal(client, 300)
        body = await _activity(client)
        assert body["daily_goal_words"] == 300
        assert body["goal_remaining"] == 300


async def test_the_breakdown_sums_to_the_atelier_point_on_every_day() -> None:
    yesterday = _today() - timedelta(days=1)
    async with _client() as client:
        first = await _create_novel(client, "Erster Band")
        second = await _create_novel(client, "Zweiter Band")
        third = await _create_novel(client, "Dritter Band")
        await _seed_words(first, _today(), 300)
        await _seed_words(second, _today(), -100)
        await _seed_words(second, yesterday, 450)
        await _seed_words(third, yesterday, 50)
        await _seed_words(third, _today() - timedelta(days=40), 999)
        body = await _activity(client, days=30)
    by_novel = {entry["novel_id"]: entry for entry in body["novels"]}
    assert set(by_novel) == {first, second, third}
    for offset in range(30):
        assert (
            sum(entry["points"][offset]["words"] for entry in by_novel.values())
            == body["points"][offset]["words"]
        )
    assert [point["words"] for point in by_novel[second]["points"][-2:]] == [450, -100]
    assert [point["words"] for point in body["points"][-2:]] == [500, 200]


async def test_the_breakdown_is_dense_over_the_window_for_each_novel() -> None:
    async with _client() as client:
        novel = await _create_novel(client, "Ein Band")
        await _seed_words(novel, _today() - timedelta(days=3), 120)
        body = await _activity(client, days=7)
    assert _point_dates(body["novels"][0]) == _point_dates(body)
    assert [point["words"] for point in body["novels"][0]["points"]] == [0, 0, 0, 120, 0, 0, 0]


async def test_a_novel_without_words_in_the_window_is_absent_from_the_breakdown() -> None:
    async with _client() as client:
        quiet = await _create_novel(client, "Stiller Band")
        writing = await _create_novel(client, "Fleissiger Band")
        await _seed_words(quiet, _today() - timedelta(days=60), 400)
        await _seed_words(writing, _today(), 10)
        body = await _activity(client, days=30)
    assert [entry["novel_id"] for entry in body["novels"]] == [writing]
    assert body["points"][-1]["words"] == 10


async def test_an_archived_novel_stays_in_the_breakdown_and_the_atelier_point() -> None:
    stamp = datetime.now(UTC)
    async with _client() as client:
        novel = await _create_novel(client, "Archivierter Band")
        await _seed_words(novel, _today(), 250)
        patched = await client.patch(
            f"/api/writing/novels/{novel}", json={"archived_at": stamp.isoformat()}
        )
        assert patched.status_code == 200
        body = await _activity(client, days=7)
    assert body["points"][-1]["words"] == 250
    assert [(entry["novel_id"], entry["title"]) for entry in body["novels"]] == [
        (novel, "Archivierter Band")
    ]


async def test_a_deleted_book_leaves_the_breakdown_with_its_rows() -> None:
    async with _client() as client:
        novel = await _create_novel(client, "Geloeschter Band")
        await _seed_words(novel, _today(), 250)
        deleted = await client.delete(f"/api/writing/novels/{novel}")
        assert deleted.status_code == 204
        body = await _activity(client, days=7)
    assert body["novels"] == []
    assert body["points"][-1]["words"] == 0


async def test_the_breakdown_keeps_negative_nets_per_novel() -> None:
    async with _client() as client:
        novel = await _create_novel(client, "Kuerzungen")
        await _seed_words(novel, _today(), -120)
        body = await _activity(client, days=1)
    assert body["novels"][0]["points"] == [{"date": body["points"][0]["date"], "words": -120}]
    assert body["points"][0]["words"] == -120


async def test_the_breakdown_never_counts_another_users_rows() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign = await NovelRepository(session, OTHER_USER).create("Fremdes Buch")
        await session.commit()
        foreign_id = str(foreign.id)
    await _seed_words(foreign_id, _today(), 1000, OTHER_USER)
    async with _client() as client:
        novel = await _create_novel(client, "Mein")
        await _seed_words(novel, _today(), 80)
        body = await _activity(client, days=7)
    assert [(entry["novel_id"], entry["points"][-1]["words"]) for entry in body["novels"]] == [
        (novel, 80)
    ]


async def test_the_breakdown_names_each_novel_by_its_current_title() -> None:
    async with _client() as client:
        novel = await _create_novel(client, "Alter Titel")
        await _seed_words(novel, _today(), 20)
        renamed = await client.patch(f"/api/writing/novels/{novel}", json={"title": "Neuer Titel"})
        assert renamed.status_code == 200
        body = await _activity(client, days=7)
    assert [(entry["novel_id"], entry["title"]) for entry in body["novels"]] == [
        (novel, "Neuer Titel")
    ]


@pytest.mark.parametrize("days", [1, 7, 365])
async def test_the_breakdown_covers_the_requested_window(days: int) -> None:
    async with _client() as client:
        novel = await _create_novel(client, "Ein Band")
        await _seed_words(novel, _today() - timedelta(days=days - 1), 5)
        body = await _activity(client, days=days)
    assert _point_dates(body["novels"][0]) == _point_dates(body)
    assert sum(point["words"] for point in body["novels"][0]["points"]) == 5


async def test_the_breakdown_survives_a_book_deleted_mid_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A book deleted between the breakdown read and the title read must not
    fail the reading: the titles come from the same snapshot as the rows."""

    async def gone(self: NovelRepository, *, include_archived: bool = False) -> list[Novel]:
        async with Session() as session:
            await session.execute(sql_delete(Novel).where(Novel.id == UUID(novel_id)))
            await session.commit()
        return []

    async with _client() as client:
        novel_id = await _create_novel(client, "Fluechtiger Band")
        await _seed_words(novel_id, _today(), 250)
        monkeypatch.setattr(NovelRepository, "list", gone)
        body = await _activity(client, days=7)
    assert [(entry["novel_id"], entry["points"][-1]["words"]) for entry in body["novels"]] == [
        (novel_id, 250)
    ]
