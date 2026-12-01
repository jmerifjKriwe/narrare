"""Shared domain vocabulary: series, the shelf's grouping of novels."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import UserOwned


class Series(UserOwned):
    __tablename__ = "series"

    # Overrides ``UserOwned.user_id`` to drop the inherited ``index=True``:
    # the unique expression index below leads with user_id, so the
    # single-column index answers no read it does not and only costs its
    # write (issue #749's shape).
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"))

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # The name the shelf groups its volumes by. The same width as a
    # novel's title: a series is named like a book, not like a tag.
    title: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    __table_args__ = (
        # One series per name per user, decided by the database: two
        # concurrent creates that both passed the service's check collide
        # here, and the case-insensitive form keeps the settings select from
        # showing two rows it resolves by one title (#902).
        Index(
            "uq_series_user_id_lower_title",
            "user_id",
            func.lower(title),
            unique=True,
        ),
    )
