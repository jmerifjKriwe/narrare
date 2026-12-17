"""Series persistence, split out of repository.py.

The facade in repository.py re-exports it, so existing import
paths stand.
"""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003

from sqlalchemy import func, select, update

from app.kernel.contracts.models import Novel, Series
from app.kernel.db.base import ScopedRepository


class SeriesRepository(ScopedRepository[Series]):
    model = Series

    async def get(self, series_id: UUID) -> Series | None:
        return await self.session.scalar(self.query().where(Series.id == series_id))

    async def create(self, title: str) -> Series:
        """Flush a new series for this user, leaving the commit to the caller."""
        series = Series(user_id=self.user_id, title=title)
        self.session.add(series)
        await self.session.flush()
        return series

    async def list(self) -> Sequence[Series]:
        """The user's series, alphabetical — the book-settings select's
        order. The scoped query carries the user predicate (rule 4)."""
        result = await self.session.scalars(self.query().order_by(Series.title))
        return result.all()

    async def find_by_title(self, title: str) -> Series | None:
        """The user's series carrying this trimmed name, case-insensitively
        — the create's per-user uniqueness check, reading the same
        ``lower(title)`` rule the table's unique index enforces. The select
        resolves a book's link by title, so one atelier holds one series per
        name however it is capitalized."""
        return await self.session.scalar(
            self.query().where(func.lower(Series.title) == func.lower(title))
        )

    async def get_with_volumes(self, series_id: UUID) -> tuple[Series, Sequence[Novel]] | None:
        """One owned series with its volumes in number order.

        Numbered volumes climb (1, 2, 3 …), unnumbered spin-offs stand
        last in creation order — the canvas's deterministic order (the
        partial unique index keeps two books from ever sharing a
        number, so no tie-break by title is needed). Another user's
        series reads as absent (None), never as an empty shell.
        """
        series = await self.get(series_id)
        if series is None:
            return None
        volumes = await self.session.scalars(
            select(Novel)
            .where(Novel.user_id == self.user_id, Novel.series_id == series_id)
            .order_by(
                Novel.series_volume.asc().nulls_last(),
                Novel.created_at.asc(),
                Novel.id.asc(),
            )
        )
        return series, volumes.all()

    async def update(self, series: Series, *, title: str, description: str | None) -> Series:
        """Write the series' effective title and description; flush, commit
        is the caller's. The service computes the effective pair (the
        carried fields over the stored ones) so an absent field never
        reads as a clear here."""
        series.title = title
        series.description = description
        await self.session.flush()
        return series

    async def unlink_all_volumes(self, series_id: UUID) -> None:
        """Ungroup every volume of the series in one bulk UPDATE: link and
        number both clear, inside the caller's transaction (Contract 2.6
        Task 2 rewiring — the per-volume save-and-flush Task 1 carried
        was the stub's round-trip, and a number without a series must
        never survive). The user predicate rides the scoped save: only
        this user's books move. The caller deletes the series row next
        in the same transaction."""
        await self.session.execute(
            update(Novel)
            .where(Novel.user_id == self.user_id, Novel.series_id == series_id)
            .values(series_id=None, series_volume=None)
            .execution_options(synchronize_session=False)
        )
        await self.session.flush()

    async def delete(self, series: Series) -> None:
        """Mark the supplied series for deletion; the caller commits.

        The novels' SET NULL foreign key ungroups its books at the
        database, but the service clears each volume's number first in
        the same transaction — a number without a series must never
        survive (Contract 2.6 Task 1)."""
        await self.session.delete(series)

    async def volume_count(self, series_id: UUID) -> int:
        """How many of this user's books the series groups — one count."""
        count = await self.session.scalar(
            select(func.count())
            .select_from(Novel)
            .where(Novel.user_id == self.user_id, Novel.series_id == series_id)
        )
        return int(count or 0)
