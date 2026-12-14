"""Daily word-count persistence, split out of repository.py.

The facade in repository.py re-exports it, so existing import
paths stand.
"""

from __future__ import annotations

from datetime import date  # noqa: TC003
from uuid import UUID  # noqa: TC003

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.capabilities.writing.models import DailyWords
from app.kernel.contracts.models import Novel
from app.kernel.db.base import ScopedRepository


class DailyWordsRepository(ScopedRepository[DailyWords]):
    model = DailyWords

    async def add_words(self, novel_id: UUID, day: date, delta: int) -> None:
        """Accumulate one day's net words for a novel; the commit is the caller's.

        One upsert against the (novel_id, date) primary key: the day's
        first write inserts, every later one adds to the row in the
        database — two writers on one day serialize at the constraint
        instead of racing a read-modify-write. The delta may be negative
        (text removed); the row keeps the honest net, no floor of zero.
        A zero delta is the caller's skip: nothing was written.
        """
        statement = insert(DailyWords).values(
            user_id=self.user_id, novel_id=novel_id, date=day, words=delta
        )
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=["novel_id", "date"],
                set_={"words": DailyWords.words + statement.excluded.words},
            )
        )

    async def daily_by_novel(self, through: date) -> dict[UUID, tuple[str, dict[date, int]]]:
        """Net words per day per book, with titles, through ``through``.

        One grouped join over the scoped rows: the atelier totals and the
        per-book series reading derive from this single read, so they can
        never disagree across a concurrent write, and a book deleted
        mid-read is simply absent — its title never comes from a second
        lookup. The user predicate rides the activity row and the novel
        join alike; archived books are present, as in the atelier totals.
        The streak walks past the display window, so the read is bounded
        by today, not by the window; days without a row are the caller's
        zeros.
        """
        rows = await self.session.execute(
            select(DailyWords.novel_id, Novel.title, DailyWords.date, func.sum(DailyWords.words))
            .join(Novel, Novel.id == DailyWords.novel_id)
            .where(self.owned(), Novel.user_id == self.user_id, DailyWords.date <= through)
            .group_by(DailyWords.novel_id, Novel.title, DailyWords.date)
        )
        by_novel: dict[UUID, tuple[str, dict[date, int]]] = {}
        for novel_id, title, day, words in rows:
            entry = by_novel.setdefault(novel_id, (title, {}))
            entry[1][day] = int(words)
        return by_novel
