"""Shared domain vocabulary: the user."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import Base
from app.kernel.language_tag import LANGUAGE_TAG_MAX_LENGTH
from app.kernel.updates.constants import UPDATE_CHECK_INTERVAL_DEFAULT


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    # NULL means "follow the browser": a user who never chose has no opinion,
    # and the client decides from navigator.languages. A tag the catalog does
    # not carry is refused at the API, not stored.
    locale: Mapped[str | None] = mapped_column(String(LANGUAGE_TAG_MAX_LENGTH))
    # NULL means "follow the system": the browser's `prefers-color-scheme`
    # decides. A stored value is the reader's own answer and wins over it.
    theme: Mapped[str | None] = mapped_column(String(8))
    # The profile's author name (W4 D9/D22) — the user block's label, distinct
    # from the per-book ``Novel.author`` running head. Nullable: a user who
    # never answered falls back to the email label, not to a lie.
    author_name: Mapped[str | None] = mapped_column(String(200))
    # The atelier-level daily word goal (W4 D8) — user scope, not per book;
    # the shelf banner reads it. Nullable: no goal set is an honest neutral.
    daily_goal_words: Mapped[int | None] = mapped_column()
    # The atelier's four wizard defaults (#905) — user scope, the explicit
    # source a new book inherits from. The shapes mirror the novel's own
    # columns; all nullable, because an unanswered atelier does not lie.
    author_typology: Mapped[str | None] = mapped_column(String(40))
    dramatic_form: Mapped[str | None] = mapped_column(String(80))
    ai_role: Mapped[str | None] = mapped_column(String(40))
    canon_strictness: Mapped[int | None] = mapped_column()
    # The user's own answer to "should AI write here?" (PR 3, spec §5.2 as
    # amended 2026-12-07): when it stands, resolution answers the frozen
    # ``AiDisabled`` sentinel before any tier is consulted — no stored model
    # and no environment tier can shadow the choice. Server default false:
    # an installation that predates the column has AI on, exactly as it
    # behaved before the column existed.
    ai_disabled: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    # The update check's state (design 2026-11-24): how often the app asks, when
    # it last did, and what it last heard. The interval is the user's answer;
    # seven days is the product default. The last-known fields keep the answer
    # readable when the release source is offline, and the dismissed version is
    # the one banner the reader asked to stop seeing.
    update_check_interval_days: Mapped[int] = mapped_column(
        default=UPDATE_CHECK_INTERVAL_DEFAULT,
        server_default=str(UPDATE_CHECK_INTERVAL_DEFAULT),
    )
    last_update_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_update_version: Mapped[str | None] = mapped_column(String(64))
    last_known_latest_version: Mapped[str | None] = mapped_column(String(64))
    last_known_release_notes: Mapped[str | None] = mapped_column(Text)
    last_known_release_url: Mapped[str | None] = mapped_column(String(2048))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
