"""The ``PromptTemplate`` rows: a user's overrides for the bundled prompts.

The registry (:mod:`app.kernel.prompts.registry`) owns the bundled
templates; these rows are the per-user delta on top of them (plan WP4 T2).
One override lives per ``prompt_key`` either for a single novel or for the
user at large — two scopes, two rows, never a sentinel. The scope
constraint keeps one row per novel, and the database is the last word on
the global tier: ``novel_id`` NULL is distinct in the constraint, so a
partial unique index (the provider-profiles pattern) is what stops two
global rows for one key — two concurrent saves cannot both commit. The
repository is what the resolution step (T3) reads: the novel's row first,
the global one behind it.
"""

import hashlib
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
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
from sqlalchemy.orm import Mapped, defer, mapped_column

from app.kernel.db.base import ScopedRepository, UserOwned


def content_hash(content: str) -> str:
    """The SHA-256 of one prompt text's UTF-8 bytes — that text alone.

    Deliberately not the closure fingerprint (fingerprint.py): a
    revision names its own text, a run names everything it ran under.
    """
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class PromptTemplate(UserOwned):
    """One user's override for one bundled prompt key, global or per novel.

    ``novel_id`` NULL is the global tier: the override stands for every
    novel the user has. A deleted novel cascades its rows at the database,
    and what remains is the global tier — the override chain's story (T3),
    not the table's.
    """

    __tablename__ = "prompt_templates"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "novel_id", "prompt_key", name="uq_prompt_templates_novel_scope"
        ),
        # One global override per key, decided by the database: the
        # constraint above cannot see two NULLs as equal, so this partial
        # index is the last word — two concurrent creates cannot both
        # commit (F-11's shape at app/kernel/llm/models.py).
        Index(
            "uq_prompt_templates_one_global_per_key",
            "user_id",
            "prompt_key",
            unique=True,
            postgresql_where=text("novel_id IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    novel_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("novels.id", ondelete="CASCADE"), index=True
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


class PromptRevision(UserOwned):
    """One immutable save of an override: the text history of a scope.

    Keyed by scope values (user, prompt key, novel tier), never by a
    foreign key to the override row — deleting the override (a reset)
    must leave the history readable and restorable. Rows are only ever
    inserted; restore writes a new row, never rewrites one.
    """

    __tablename__ = "prompt_revisions"
    __table_args__ = (
        Index(
            "ix_prompt_revisions_user_id_prompt_key_novel_id_created_at",
            "user_id",
            "prompt_key",
            "novel_id",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    novel_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("novels.id", ondelete="CASCADE"))
    prompt_key: Mapped[str] = mapped_column(String(80))
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(16))
    restored_from: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("prompt_revisions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class PromptTemplateRepository(ScopedRepository[PromptTemplate]):
    """A user's prompt overrides, through the narrowed base.

    Every method takes the scope explicitly — ``novel_id=None`` is the
    global tier — and the commit always stays with the caller.
    """

    model = PromptTemplate

    async def _row(
        self, prompt_key: str, novel_id: UUID | None, *, fresh: bool = False
    ) -> PromptTemplate | None:
        """The user's row for exactly this scope: one novel, or the global tier.

        ``fresh`` overwrites an instance the session already holds, so a
        caller that loaded the row earlier in its transaction cannot answer
        from its pre-write state.
        """
        statement = self.query().where(
            PromptTemplate.prompt_key == prompt_key,
            PromptTemplate.novel_id.is_(None)
            if novel_id is None
            else PromptTemplate.novel_id == novel_id,
        )
        if fresh:
            statement = statement.execution_options(populate_existing=True)
        return await self.session.scalar(statement)

    async def row(self, prompt_key: str, novel_id: UUID | None) -> PromptTemplate | None:
        """The override row for exactly this scope, or None (public exact-scope read)."""
        return await self._row(prompt_key, novel_id, fresh=True)

    async def effective(self, prompt_key: str, novel_id: UUID | None) -> PromptTemplate | None:
        """The override in force for the scope: the novel's row, else the global one.

        Both tiers are read in a single statement so a concurrent save cannot
        make the novel-tier and global-tier reads disagree on the snapshot.
        """
        if novel_id is None:
            return await self._row(prompt_key, None)
        # One statement for both tiers; pick the novel row when it exists.
        from sqlalchemy import or_

        statement = self.query().where(
            PromptTemplate.prompt_key == prompt_key,
            or_(
                PromptTemplate.novel_id == novel_id,
                PromptTemplate.novel_id.is_(None),
            ),
        )
        rows = (await self.session.scalars(statement)).all()
        novel_row = next((row for row in rows if row.novel_id == novel_id), None)
        if novel_row is not None:
            return novel_row
        return next((row for row in rows if row.novel_id is None), None)

    async def _lock_scope(self, prompt_key: str, novel_id: UUID | None) -> None:
        """Serialize the scope's saves for the rest of the caller's transaction.

        The lock is transaction-scoped: the caller's commit or rollback
        releases it. A save reads the override, upserts it and decides its
        revision under this lock, so two saves on one scope take turns — the
        later one decides against the text the earlier one committed, never
        against a snapshot read before the other's write. A different scope
        is never delayed, so the lock is per subject, not a global mutex.
        """
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lane, 0))"),
            {
                "lane": (
                    f"prompt-override:{self.user_id}:"
                    f"{novel_id if novel_id is not None else 'global'}:{prompt_key}"
                )
            },
        )

    async def save(
        self,
        prompt_key: str,
        content: str,
        novel_id: UUID | None,
        *,
        source: str = "save",
        restored_from: UUID | None = None,
    ) -> PromptTemplate:
        """Write the override for the scope, replacing its row in place.

        One statement: ``insert ... on_conflict_do_update`` against the
        scope's constraint — the three-column constraint for a novel, the
        partial index for the global tier, where NULL is distinct, so a
        double submit or a true race is one saved row, never a 500. The
        scope's read, the upsert and the revision decision run under the
        scope's advisory lock (``_lock_scope``): two saves take turns, and
        the later one records its revision against the text the earlier one
        committed. The commit stays with the caller, as everywhere — and it
        is what releases the lock.
        """
        await self._lock_scope(prompt_key, novel_id)
        previous = await self._row(prompt_key, novel_id, fresh=True)
        previous_content = previous.content if previous is not None else None
        values: dict[str, object] = {
            "user_id": self.user_id,
            "prompt_key": prompt_key,
            "novel_id": novel_id,
            "content": content,
        }
        # The ORM's onupdate does not fire on the DO UPDATE arm, so the
        # timestamp rides the set_ explicitly.
        update = {"content": content, "updated_at": datetime.now(UTC)}
        if novel_id is None:
            statement = (
                insert(PromptTemplate)
                .values(values)
                .on_conflict_do_update(
                    index_elements=["user_id", "prompt_key"],
                    index_where=text("novel_id IS NULL"),
                    set_=update,
                )
            )
        else:
            statement = (
                insert(PromptTemplate)
                .values(values)
                .on_conflict_do_update(
                    index_elements=["user_id", "novel_id", "prompt_key"],
                    set_=update,
                )
            )
        await self.session.execute(statement)
        row = await self._row(prompt_key, novel_id, fresh=True)
        if row is None:  # the upsert wrote the scope; the read cannot miss
            raise RuntimeError("the prompt override upsert wrote no readable row")
        if previous_content != content:
            await PromptRevisionRepository(self.session, self.user_id).record(
                prompt_key,
                content,
                novel_id,
                source,
                restored_from=restored_from,
            )
        return row

    async def delete(self, prompt_key: str, novel_id: UUID | None) -> bool:
        """Remove the override for the scope; True when a row went."""
        row = await self._row(prompt_key, novel_id)
        if row is None:
            return False
        await self.session.delete(row)
        await self.session.flush()
        return True


class PromptRevisionRepository(ScopedRepository[PromptRevision]):
    """A user's prompt revisions, through the narrowed base.

    Append-only by construction: the only write is record(). Reads are
    user-scoped by the base query, and the commit stays with the caller.
    """

    model = PromptRevision

    async def record(
        self,
        prompt_key: str,
        content: str,
        novel_id: UUID | None,
        source: str,
        restored_from: UUID | None = None,
        created_at: datetime | None = None,
    ) -> PromptRevision:
        """Append one revision of the scope, hashed over its text alone."""
        revision = PromptRevision(
            user_id=self.user_id,
            prompt_key=prompt_key,
            novel_id=novel_id,
            content=content,
            content_hash=content_hash(content),
            source=source,
            restored_from=restored_from,
            created_at=created_at if created_at is not None else datetime.now(UTC),
        )
        self.session.add(revision)
        await self.session.flush()
        return revision

    def _scope(self, prompt_key: str, novel_id: UUID | None) -> list[ColumnElement[bool]]:
        """The WHERE parts naming one exact scope: a novel, or the global tier."""
        return [
            PromptRevision.prompt_key == prompt_key,
            PromptRevision.novel_id.is_(None)
            if novel_id is None
            else PromptRevision.novel_id == novel_id,
        ]

    def _newest_first(self, prompt_key: str, novel_id: UUID | None):
        """The scope's revisions, newest first (id breaks timestamp ties), the
        texts unloaded: a summary needs the hash, not the body."""
        return (
            self.query()
            .options(defer(PromptRevision.content))
            .where(*self._scope(prompt_key, novel_id))
            .order_by(PromptRevision.created_at.desc(), PromptRevision.id.desc())
        )

    async def list_for(self, prompt_key: str, novel_id: UUID | None) -> list[PromptRevision]:
        """The scope's revisions, newest first; the texts stay unloaded."""
        statement = self._newest_first(prompt_key, novel_id)
        return list((await self.session.scalars(statement)).all())

    async def newest(self, prompt_key: str, novel_id: UUID | None) -> PromptRevision | None:
        """The scope's latest revision — the one the active marker names.

        One row, never the whole history: the compare read needs the newest
        revision's id and hash beside the two texts it was asked for.
        """
        statement = self._newest_first(prompt_key, novel_id).limit(1)
        return await self.session.scalar(statement)

    async def get(self, revision_id: UUID) -> PromptRevision | None:
        """One revision by id, narrowed to the repository's user."""
        statement = self.query().where(PromptRevision.id == revision_id)
        return await self.session.scalar(statement)
