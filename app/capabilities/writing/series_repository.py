"""Series persistence, split out of repository.py.

The facade in repository.py re-exports it, so existing import
paths stand.
"""

from __future__ import annotations

from collections.abc import Sequence  # noqa: TC003
from uuid import UUID  # noqa: TC003

from sqlalchemy import func

from app.kernel.contracts.models import Series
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
