"""The ``PromptTemplate`` rows: a user's overrides for the bundled prompts.

The registry (:mod:`app.kernel.prompts.registry`) owns the bundled
templates; these rows are the per-user delta on top of them (plan WP4 T2).
One override lives per ``prompt_key`` for a single novel, for a single
series (Contract 2.6), or for the user at large — three scopes, three
rows at most, never a sentinel. The scope constraint keeps one row per
scope, and the database is the last word on the global and series
tiers: ``novel_id``/``series_id`` NULL is distinct in the plain
constraint, so partial unique indexes (the provider-profiles pattern)
stop two global or two series rows for one key — two concurrent saves
cannot both commit. The repository is what the resolution step (T3)
reads: the novel's row first, the series row behind it (when the caller
carries a series context), the global one behind that.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    ColumnElement,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, mapped_column

from app.kernel.db.base import ScopedRepository, UserOwned


class PromptTemplate(UserOwned):
    """One user's override for one bundled prompt key, in one scope.

    ``novel_id`` set is the per-novel tier, ``series_id`` set the
    per-series tier (Contract 2.6), both NULL the global tier: the
    override stands for every novel the user has. A deleted novel or
    series cascades its rows at the database, and what remains is the
    override chain's story (T3), not the table's.
    """

    __tablename__ = "prompt_templates"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "novel_id", "prompt_key", name="uq_prompt_templates_novel_scope"
        ),
        # At most one scope per row (Contract 2.6): a novel override is
        # never also a series override — the naming convention expands
        # the suffix to ``ck_prompt_templates_at_most_one_scope``.
        CheckConstraint(
            "novel_id IS NULL OR series_id IS NULL",
            name="at_most_one_scope",
        ),
        # One global override per key, decided by the database: the
        # constraint above cannot see two NULLs as equal, so this partial
        # index is the last word — two concurrent creates cannot both
        # commit (F-11's shape at app/kernel/llm/models.py). Global
        # means no scope at all: a series row is never the global tier.
        Index(
            "uq_prompt_templates_one_global_per_key",
            "user_id",
            "prompt_key",
            unique=True,
            postgresql_where=text("novel_id IS NULL AND series_id IS NULL"),
        ),
        # One series override per key per series, the same database
        # word for the middle tier.
        Index(
            "uq_prompt_templates_series_scope",
            "user_id",
            "series_id",
            "prompt_key",
            unique=True,
            postgresql_where=text("series_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    novel_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("novels.id", ondelete="CASCADE"), index=True
    )
    # The series tier (Contract 2.6): an override shared by every volume
    # of the series. CASCADE: a series going away takes its overrides
    # with it; the volumes and their own rows stand.
    series_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("series.id", ondelete="CASCADE"), index=True
    )
    # A registry key ("chat.ask" and friends); free text to the database —
    # validating a key is the caller's gate, not the schema's.
    prompt_key: Mapped[str] = mapped_column(String(80))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )


class PromptTemplateRepository(ScopedRepository[PromptTemplate]):
    """A user's prompt overrides, through the narrowed base.

    Every method names its scope explicitly — ``novel_id`` for one book,
    ``series_id`` for one series, both ``None`` for the global tier —
    and the commit always stays with the caller. Resolution
    (:meth:`effective`) is the one multi-scope read: it carries every
    scope the caller resolved with (a novel and its series at once)
    and answers by precedence.
    """

    model = PromptTemplate

    async def _row(
        self,
        prompt_key: str,
        novel_id: UUID | None = None,
        *,
        series_id: UUID | None = None,
        fresh: bool = False,
    ) -> PromptTemplate | None:
        """The user's row for exactly this scope: novel, series, or global.

        ``fresh`` overwrites an instance the session already holds, so a
        caller that loaded the row earlier in its transaction cannot answer
        from its pre-write state.
        """
        statement = self.query().where(PromptTemplate.prompt_key == prompt_key)
        if novel_id is not None:
            statement = statement.where(PromptTemplate.novel_id == novel_id)
        elif series_id is not None:
            statement = statement.where(PromptTemplate.series_id == series_id)
        else:
            statement = statement.where(
                PromptTemplate.novel_id.is_(None), PromptTemplate.series_id.is_(None)
            )
        if fresh:
            statement = statement.execution_options(populate_existing=True)
        return await self.session.scalar(statement)

    async def effective(
        self,
        prompt_key: str,
        novel_id: UUID | None = None,
        *,
        series_id: UUID | None = None,
    ) -> PromptTemplate | None:
        """The override in force for the scopes carried: novel, else series,
        else global.

        Every tier is read in a single statement so a concurrent save
        cannot make the tier reads disagree on the snapshot. The
        bundled template is not this method's tier: ``None`` here is
        :func:`app.kernel.prompts.rendering.render`'s bundled fallback.
        A caller with no series context passes ``series_id=None`` and
        the series tier is skipped outright — ``writing.continuation``'s
        opt-out seam (``Novel.inherit_series_voice``).
        """
        from sqlalchemy import or_

        conditions: list[ColumnElement[bool]] = [
            PromptTemplate.novel_id.is_(None) & PromptTemplate.series_id.is_(None)
        ]
        if series_id is not None:
            conditions.append(PromptTemplate.series_id == series_id)
        if novel_id is not None:
            conditions.append(PromptTemplate.novel_id == novel_id)
        statement = self.query().where(PromptTemplate.prompt_key == prompt_key, or_(*conditions))
        rows = (await self.session.scalars(statement)).all()
        novel_row = next(
            (row for row in rows if novel_id is not None and row.novel_id == novel_id), None
        )
        if novel_row is not None:
            return novel_row
        series_row = next(
            (row for row in rows if series_id is not None and row.series_id == series_id), None
        )
        if series_row is not None:
            return series_row
        return next((row for row in rows if row.novel_id is None and row.series_id is None), None)

    async def save(
        self,
        prompt_key: str,
        content: str,
        novel_id: UUID | None = None,
        *,
        series_id: UUID | None = None,
    ) -> PromptTemplate:
        """Write the override for the scope, replacing its row in place.

        One statement: ``insert ... on_conflict_do_update`` against the
        scope's constraint — the three-column constraint for a novel,
        the series partial index for a series, the global partial index
        for the global tier, where NULL is distinct. Two concurrent
        saves on an empty scope then serialize at the database: the
        later one takes the update path instead of drawing an
        ``IntegrityError`` from its flush, so a double submit or a true
        race is one saved row, never a 500. A row lives in at most one
        scope (the table's check is the last word; this guard names the
        programming error first). The commit stays with the caller, as
        everywhere.
        """
        if novel_id is not None and series_id is not None:
            raise ValueError("a prompt override lives in at most one scope: novel or series")
        values: dict[str, object] = {
            "user_id": self.user_id,
            "prompt_key": prompt_key,
            "novel_id": novel_id,
            "series_id": series_id,
            "content": content,
        }
        # The ORM's onupdate does not fire on the DO UPDATE arm, so the
        # timestamp rides the set_ explicitly.
        update = {"content": content, "updated_at": datetime.now(UTC)}
        if novel_id is not None:
            statement = (
                insert(PromptTemplate)
                .values(values)
                .on_conflict_do_update(
                    index_elements=["user_id", "novel_id", "prompt_key"],
                    set_=update,
                )
            )
        elif series_id is not None:
            statement = (
                insert(PromptTemplate)
                .values(values)
                .on_conflict_do_update(
                    index_elements=["user_id", "series_id", "prompt_key"],
                    index_where=text("series_id IS NOT NULL"),
                    set_=update,
                )
            )
        else:
            statement = (
                insert(PromptTemplate)
                .values(values)
                .on_conflict_do_update(
                    index_elements=["user_id", "prompt_key"],
                    index_where=text("novel_id IS NULL AND series_id IS NULL"),
                    set_=update,
                )
            )
        await self.session.execute(statement)
        row = await self._row(prompt_key, novel_id, series_id=series_id, fresh=True)
        if row is None:  # the upsert wrote the scope; the read cannot miss
            raise RuntimeError("the prompt override upsert wrote no readable row")
        return row

    async def delete(
        self,
        prompt_key: str,
        novel_id: UUID | None = None,
        *,
        series_id: UUID | None = None,
    ) -> bool:
        """Remove the override for the scope; True when a row went."""
        row = await self._row(prompt_key, novel_id, series_id=series_id)
        if row is None:
            return False
        await self.session.delete(row)
        await self.session.flush()
        return True
