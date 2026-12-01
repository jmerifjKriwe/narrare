"""Series persistence: the shelf's grouping, user-owned like every row."""

from typing import TYPE_CHECKING
from uuid import UUID

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.capabilities.writing.repository import NovelRepository, SeriesRepository
from app.capabilities.writing.service import DuplicateSeriesError, WritingService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import User
from app.kernel.db.session import Session
from app.kernel.db.sqlstate import FOREIGN_KEY_VIOLATION
from app.kernel.db.testsupport import seed_user

if TYPE_CHECKING:
    from app.kernel.contracts.models import Series

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


async def test_series_round_trips_through_the_database() -> None:
    async with Session() as session:
        series = await SeriesRepository(session, LOCAL_USER_ID).create("Die Nebel-Chroniken")
        await session.commit()

    # A second session: the read hits the database, not the identity map.
    async with Session() as session:
        reread = await SeriesRepository(session, LOCAL_USER_ID).get(series.id)
        assert reread is not None
        assert reread.title == "Die Nebel-Chroniken"
        assert reread.user_id == LOCAL_USER_ID
        assert reread.created_at.tzinfo is not None


async def test_another_users_series_is_not_found() -> None:
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign = await SeriesRepository(session, OTHER_USER).create("Fremde Reihe")
        await session.commit()

    async with Session() as session:
        assert await SeriesRepository(session, LOCAL_USER_ID).get(foreign.id) is None


async def test_a_create_that_raced_the_check_is_refused_by_the_constraint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#902: the check-then-insert window is closed by the table.

    The pre-check is held to a stale "none" while a sibling has already
    landed the same name; the insert then trips the unique index, and the
    service maps that ``IntegrityError`` to ``DuplicateSeriesError`` — the
    router's 409 — after rolling its own row back. A bare IntegrityError or
    a 500 here is the defect the issue names.
    """
    async with Session() as session:
        await SeriesRepository(session, LOCAL_USER_ID).create("Tiefsee-Chroniken")
        await session.commit()

    async def stale_none(self: SeriesRepository, title: str) -> Series | None:
        return None

    monkeypatch.setattr(SeriesRepository, "find_by_title", stale_none)

    async with Session() as session:
        service = WritingService(session, LOCAL_USER_ID)
        with pytest.raises(DuplicateSeriesError):
            await service.create_series("Tiefsee-Chroniken")
        # The rollback left the session usable, and no second row landed.
        assert [row.title for row in await service.list_series()] == ["Tiefsee-Chroniken"]


async def test_a_vanished_user_is_not_read_as_a_duplicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#902 review: the insert's backstop maps only the unique violation.

    The user row disappearing between ``_require_user`` and the flush is a
    foreign-key failure (23503), not a duplicate name; it must surface as
    itself instead of the 409 a broad catch would report.
    """

    async def user_vanishes(self: SeriesRepository, title: str) -> Series | None:
        async with Session() as other:
            await other.execute(delete(User).where(User.id == LOCAL_USER_ID))
            await other.commit()
        return None

    monkeypatch.setattr(SeriesRepository, "find_by_title", user_vanishes)

    async with Session() as session:
        service = WritingService(session, LOCAL_USER_ID)
        with pytest.raises(IntegrityError) as raised:
            await service.create_series("Tiefsee-Chroniken")
        # The FK verdict itself, not merely "some integrity error": 23503 is
        # the case the narrow catch must let through, 23505 the one it maps.
        assert getattr(raised.value.orig, "sqlstate", None) == FOREIGN_KEY_VIOLATION


async def test_a_new_novel_carries_no_shelf_answers() -> None:
    async with Session() as session:
        novel = await NovelRepository(session, LOCAL_USER_ID).create("Blank")
        await session.commit()

    async with Session() as session:
        reread = await NovelRepository(session, LOCAL_USER_ID).get(novel.id)
        assert reread is not None
        assert reread.status is None
        assert reread.series_id is None
        assert reread.series_volume is None
        assert reread.archived_at is None


async def test_deleting_a_series_unlinks_its_books() -> None:
    """The foreign key is SET NULL: a series going away ungroups its
    books, it does not take them with it."""
    async with Session() as session:
        series = await SeriesRepository(session, LOCAL_USER_ID).create("Die Nebel-Chroniken")
        novel = await NovelRepository(session, LOCAL_USER_ID).create("Band Eins")
        novel.series_id = series.id
        await session.commit()

    async with Session() as session:
        stored = await SeriesRepository(session, LOCAL_USER_ID).get(series.id)
        assert stored is not None
        await session.delete(stored)
        await session.commit()

    async with Session() as session:
        reread = await NovelRepository(session, LOCAL_USER_ID).get(novel.id)
        assert reread is not None
        assert reread.series_id is None
