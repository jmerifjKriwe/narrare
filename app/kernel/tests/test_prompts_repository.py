"""PromptTemplate and its repository: two scopes, one override per scope.

The rows are the persistence under WP4's resolution (plan T3): a user's
override for a bundled prompt key lives either for one novel or globally,
and the database — not a service — is the last word on one global row per
key. The tests pin the semantics the repository sells: the novel row
outranks the global one, a save rewrites its scope's row instead of
stacking another, and a delete names one scope only.
"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.kernel.contracts.models import Novel, Series
from app.kernel.db.base import Base
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.prompts.models import (
    PromptRevision,
    PromptRevisionRepository,
    PromptTemplate,
    PromptTemplateRepository,
    content_hash,
)

OWNER = uuid4()
OTHER = uuid4()


@pytest.fixture
async def two_users(empty_tables: None, schema: None) -> None:
    """Two seeded users: one owns the rows, the other proves the narrowing.

    ``schema`` so a single-file run on a fresh test database rebuilds the
    tables before ``empty_tables`` truncates them.
    """
    await seed_user(OWNER)
    await seed_user(OTHER)


async def seed_novel(session: AsyncSession, user_id: UUID, title: str) -> Novel:
    """The novels row a novel-scoped override's foreign key reaches."""
    novel = Novel(user_id=user_id, title=title)
    session.add(novel)
    await session.flush()
    return novel


async def seed_series(session: AsyncSession, user_id: UUID, title: str) -> Series:
    """The series row a series-scoped override's foreign key reaches."""
    series = Series(user_id=user_id, title=title)
    session.add(series)
    await session.flush()
    return series


async def revision_texts(
    session: AsyncSession,
    user_id: UUID,
    prompt_key: str,
    novel_id: UUID | None = None,
    series_id: UUID | None = None,
) -> list[str]:
    """The scope's revision texts, newest first.

    The history list deliberately leaves the texts unloaded (a summary
    needs the hash only), so a test that wants to read them does so itself.
    """
    statement = (
        select(PromptRevision.content)
        .where(
            PromptRevision.user_id == user_id,
            PromptRevision.prompt_key == prompt_key,
            PromptRevision.novel_id.is_(None)
            if novel_id is None
            else PromptRevision.novel_id == novel_id,
            PromptRevision.series_id.is_(None)
            if series_id is None
            else PromptRevision.series_id == series_id,
        )
        .order_by(PromptRevision.created_at.desc(), PromptRevision.id.desc())
    )
    return list((await session.scalars(statement)).all())


@pytest.mark.usefixtures("two_users")
async def test_two_global_rows_for_one_key_collide() -> None:
    """Verify the partial index refuses a second global row for one key.

    ``novel_id`` NULL is distinct in ``uq_prompt_templates_novel_scope``,
    so the plain constraint would let both through — the database is the
    last word, the provider-profiles pattern.
    """
    async with Session() as session:
        session.add(
            PromptTemplate(user_id=OWNER, novel_id=None, prompt_key="chat.ask", content="a")
        )
        session.add(
            PromptTemplate(user_id=OWNER, novel_id=None, prompt_key="chat.ask", content="b")
        )
        with pytest.raises(IntegrityError):
            await session.commit()


@pytest.mark.usefixtures("two_users")
async def test_global_and_novel_rows_coexist_for_one_key() -> None:
    """Verify the two scopes are two rows: no constraint reads across them."""
    async with Session() as session:
        novel = await seed_novel(session, OWNER, "One")
        novel_id = novel.id
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("chat.ask", "global words", None)
        await repo.save("chat.ask", "novel words", novel_id)
        await session.commit()

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        novel_row = await repo.effective("chat.ask", novel_id)
        assert novel_row is not None
        assert novel_row.content == "novel words"
        global_row = await repo.effective("chat.ask", None)
        assert global_row is not None
        assert global_row.content == "global words"


@pytest.mark.usefixtures("two_users")
async def test_effective_prefers_the_novel_row_then_global_then_none() -> None:
    """Verify the resolution order the later override chain relies on.

    A novel without its own row falls back to the global tier; a key
    nobody overrode finds nothing at either scope.
    """
    async with Session() as session:
        overridden = await seed_novel(session, OWNER, "Overridden")
        quiet = await seed_novel(session, OWNER, "Quiet")
        repo = PromptTemplateRepository(session, OWNER)
        global_row = await repo.save("chat.ask", "global words", None)
        novel_row = await repo.save("chat.ask", "novel words", overridden.id)
        await session.commit()
        global_id, novel_id = global_row.id, novel_row.id

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        found = await repo.effective("chat.ask", overridden.id)
        assert found is not None
        assert found.id == novel_id  # the novel's own row wins
        found = await repo.effective("chat.ask", quiet.id)
        assert found is not None
        assert found.id == global_id  # the global tier stands in
        found = await repo.effective("chat.ask", None)
        assert found is not None
        assert found.id == global_id
        assert await repo.effective("knowledge.extract-entities", overridden.id) is None
        assert await repo.effective("knowledge.extract-entities", None) is None


@pytest.mark.usefixtures("two_users")
async def test_save_upserts_one_row_per_scope_in_place() -> None:
    """Verify a second save rewrites its scope's row instead of stacking one.

    ``updated_at`` moves with the rewrite — the column is the freshness
    signal, and a save that minted a new row would orphan the old one.
    """
    async with Session() as session:
        novel = await seed_novel(session, OWNER, "One")
        novel_id = novel.id
        first = await PromptTemplateRepository(session, OWNER).save("chat.ask", "first", None)
        await session.commit()

    async with Session() as session:
        second = await PromptTemplateRepository(session, OWNER).save("chat.ask", "second", None)
        await session.commit()
        assert second.id == first.id
        assert second.content == "second"
        assert second.updated_at > first.updated_at

    async with Session() as session:
        await PromptTemplateRepository(session, OWNER).save("chat.ask", "novel one", novel_id)
        await session.commit()

    async with Session() as session:
        await PromptTemplateRepository(session, OWNER).save("chat.ask", "novel two", novel_id)
        await session.commit()

    async with Session() as session:
        rows = (await session.scalars(select(PromptTemplate))).all()
        assert {(row.novel_id is None, row.content) for row in rows} == {
            (True, "second"),  # the global row: rewritten, not stacked
            (False, "novel two"),  # the novel row: rewritten, not stacked
        }


@pytest.mark.usefixtures("two_users")
async def test_delete_removes_only_its_scope_and_reports_an_absent_one() -> None:
    """Verify delete names one scope: the other tier keeps its row, and an
    absent one reports False instead of raising."""
    async with Session() as session:
        novel = await seed_novel(session, OWNER, "One")
        novel_id = novel.id
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("chat.ask", "global words", None)
        await repo.save("chat.ask", "novel words", novel_id)
        await session.commit()

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        assert await repo.delete("chat.ask", novel_id) is True
        await session.commit()

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        found = await repo.effective("chat.ask", novel_id)
        assert found is not None
        assert found.content == "global words"  # the global tier survived
        assert await repo.delete("chat.ask", novel_id) is False  # already gone
        assert await repo.delete("knowledge.extract-entities", None) is False  # never written


@pytest.mark.usefixtures("two_users")
async def test_repositories_stay_narrowed_to_their_user() -> None:
    """Verify one user's overrides are invisible to another user's repository.

    Two global rows for the same key must coexist across users — the
    partial index is per user — and one user's delete never reaches the
    other's row.
    """
    async with Session() as session:
        await PromptTemplateRepository(session, OWNER).save("chat.ask", "mine", None)
        await PromptTemplateRepository(session, OTHER).save("chat.ask", "theirs", None)
        await session.commit()

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        found = await repo.effective("chat.ask", None)
        assert found is not None
        assert found.content == "mine"
        assert await repo.delete("chat.ask", None) is True
        await session.commit()

    async with Session() as session:
        found = await PromptTemplateRepository(session, OTHER).effective("chat.ask", None)
        assert found is not None
        assert found.content == "theirs"


@pytest.mark.usefixtures("two_users")
async def test_novel_delete_cascades_its_override_and_keeps_global() -> None:
    """Verify the FK's ondelete=CASCADE removes a novel's override rows while
    the global tier survives — the contract #379 pins (novel-delete route
    pending)."""
    async with Session() as session:
        novel = await seed_novel(session, OWNER, "CascadeMe")
        novel_id = novel.id
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("chat.ask", "novel words", novel_id)
        await repo.save("chat.ask", "global words", None)
        await session.commit()

    async with Session() as session:
        novel = await session.get(Novel, novel_id)
        assert novel is not None
        await session.delete(novel)
        await session.commit()

    async with Session() as session:
        rows = (await session.scalars(select(PromptTemplate))).all()
        assert not any(row.novel_id == novel_id for row in rows)
        repo = PromptTemplateRepository(session, OWNER)
        found = await repo.effective("chat.ask", None)
        assert found is not None
        assert found.content == "global words"


PROMPT_TEMPLATE_COLUMNS = {
    "id",
    "user_id",
    "novel_id",
    "series_id",
    "prompt_key",
    "content",
    "created_at",
    "updated_at",
}


@pytest.mark.usefixtures("schema")
def test_the_prompt_templates_table_is_registered_with_exactly_these_columns() -> None:
    """Verify model registration exposes exactly the override contract's columns."""
    table = Base.metadata.tables[PromptTemplate.__tablename__]
    assert set(table.columns.keys()) == PROMPT_TEMPLATE_COLUMNS


@pytest.mark.usefixtures("two_users")
async def test_save_snapshots_a_revision_and_a_second_change_snapshots_another() -> None:
    """Verify every content-changing save appends one immutable revision."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        revisions = PromptRevisionRepository(session, OWNER)
        await repo.save("chat.ask", "A", None)
        first = await revisions.list_for("chat.ask", None)
        assert await revision_texts(session, OWNER, "chat.ask", None) == ["A"]
        assert first[0].source == "save"
        assert first[0].content_hash == content_hash("A")
        assert first[0].restored_from is None
        await repo.save("chat.ask", "B", None)
        both = await revisions.list_for("chat.ask", None)
        assert await revision_texts(session, OWNER, "chat.ask", None) == ["B", "A"]
        assert await revisions.get(both[1].id) is not None
        await session.commit()


@pytest.mark.usefixtures("two_users")
async def test_identical_save_creates_no_revision() -> None:
    """Verify history records changes: rewriting the same text adds nothing."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("chat.ask", "A", None)
        await repo.save("chat.ask", "A", None)
        revisions = await PromptRevisionRepository(session, OWNER).list_for("chat.ask", None)
        assert len(revisions) == 1
        await session.commit()


@pytest.mark.usefixtures("two_users")
async def test_revision_rows_are_scoped_to_their_user_and_scope() -> None:
    """Verify revisions stay narrowed per user and independent per scope."""
    async with Session() as session:
        novel = await seed_novel(session, OWNER, "Scoped")
        novel_id = novel.id
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("chat.ask", "global words", None)
        await repo.save("chat.ask", "novel words", novel_id)
        await session.commit()

    async with Session() as session:
        assert await PromptRevisionRepository(session, OTHER).list_for("chat.ask", None) == []
        assert await revision_texts(session, OWNER, "chat.ask", None) == ["global words"]
        novel_rows = await PromptRevisionRepository(session, OWNER).list_for("chat.ask", novel_id)
        assert await revision_texts(session, OWNER, "chat.ask", novel_id) == ["novel words"]
        novel_row = novel_rows[0]
        assert await PromptRevisionRepository(session, OTHER).get(novel_row.id) is None


@pytest.mark.usefixtures("two_users")
async def test_save_with_restore_source_records_provenance() -> None:
    """Verify a restore-shaped save stamps source and restored_from on its revision."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("chat.ask", "A", None)
        origin = (await PromptRevisionRepository(session, OWNER).list_for("chat.ask", None))[0]
        await repo.save("chat.ask", "B", None)
        await repo.save("chat.ask", "A", None, source="restore", restored_from=origin.id)
        rows = await PromptRevisionRepository(session, OWNER).list_for("chat.ask", None)
        assert rows[0].source == "restore"
        assert rows[0].restored_from == origin.id
        await session.commit()


@pytest.mark.usefixtures("two_users")
async def test_list_for_defers_the_revision_text() -> None:
    """Verify the history list reads no revision body: a summary needs the
    hash, not the text, and the list would otherwise read every saved text
    of the scope."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("chat.ask", "A", None)
        await repo.save("chat.ask", "B", None)
        rows = await PromptRevisionRepository(session, OWNER).list_for("chat.ask", None)
        assert [row.content_hash for row in rows] == [content_hash("B"), content_hash("A")]
        assert all("content" in inspect(row).unloaded for row in rows)


@pytest.mark.usefixtures("two_users")
async def test_newest_reads_only_the_latest_revision_of_its_scope() -> None:
    """Verify the active marker's lookup is one row: the scope's newest, and
    no other scope's and no other user's."""
    async with Session() as session:
        novel = await seed_novel(session, OWNER, "Newest")
        novel_id = novel.id
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("chat.ask", "global A", None)
        await repo.save("chat.ask", "global B", None)
        await repo.save("chat.ask", "novel A", novel_id)
        await session.commit()

    async with Session() as session:
        revisions = PromptRevisionRepository(session, OWNER)
        newest = await revisions.newest("chat.ask", None)
        assert newest is not None
        assert newest.content_hash == content_hash("global B")
        novel_newest = await revisions.newest("chat.ask", novel_id)
        assert novel_newest is not None
        assert novel_newest.content_hash == content_hash("novel A")
        assert await revisions.newest("knowledge.extract-entities", None) is None
        assert await PromptRevisionRepository(session, OTHER).newest("chat.ask", None) is None


@pytest.mark.usefixtures("two_users")
async def test_a_series_save_keeps_its_revisions_in_the_series_scope() -> None:
    """Verify the series tier's history is its own: never the global scope's.

    A series save that filed its revision under ``novel_id`` NULL would
    read as a global revision — and restoring it would write a global
    override over every book of the user.
    """
    async with Session() as session:
        series_id = (await seed_series(session, OWNER, "Echo")).id
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("chat.ask", "global words", None)
        await repo.save("chat.ask", "series words", None, series_id=series_id)
        await repo.save("chat.ask", "series words two", None, series_id=series_id)
        await session.commit()

    async with Session() as session:
        revisions = PromptRevisionRepository(session, OWNER)
        assert await revision_texts(session, OWNER, "chat.ask") == ["global words"]
        series_rows = await revisions.list_for("chat.ask", series_id=series_id)
        assert [row.content_hash for row in series_rows] == [
            content_hash("series words two"),
            content_hash("series words"),
        ]
        newest = await revisions.newest("chat.ask", series_id=series_id)
        assert newest is not None
        assert newest.content_hash == content_hash("series words two")


@pytest.mark.usefixtures("two_users")
async def test_a_save_naming_both_scopes_refuses_the_named_value_error() -> None:
    """The repository names the both-scopes programming error itself.

    The API layer translates the named refusal into its 422 (the
    prompts-API pin); the guard it translates lives here, and it fires
    before any statement, so no row ever lands.
    """
    async with Session() as session:
        novel_id = (await seed_novel(session, OWNER, "Der Nebel")).id
        series_id = (await seed_series(session, OWNER, "Echo")).id
        repo = PromptTemplateRepository(session, OWNER)
        with pytest.raises(
            ValueError, match="a prompt override lives in at most one scope: novel or series"
        ):
            await repo.save("chat.ask", "both scopes", novel_id, series_id=series_id)
        await session.rollback()

    async with Session() as session:
        assert (await session.scalars(select(PromptTemplate))).all() == []


PROMPT_REVISION_COLUMNS = {
    "id",
    "user_id",
    "novel_id",
    "series_id",
    "prompt_key",
    "content",
    "content_hash",
    "source",
    "restored_from",
    "created_at",
}


@pytest.mark.usefixtures("schema")
def test_the_prompt_revisions_table_is_registered_with_exactly_these_columns() -> None:
    """Verify model registration exposes exactly the revision contract's columns."""
    table = Base.metadata.tables[PromptRevision.__tablename__]
    assert set(table.columns.keys()) == PROMPT_REVISION_COLUMNS
