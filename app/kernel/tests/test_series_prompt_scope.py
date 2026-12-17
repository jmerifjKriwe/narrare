"""The series prompt tier: novel -> series -> global -> bundled.

Contract 2.6 Task 5 adds the series scope to ``PromptTemplate``: one
override per key may live per novel, per series, or globally, and the
effective chain resolves novel first, then the series tier when the
caller carries a series context, then global, with the bundled template
behind all three. ``writing.continuation`` carries the series context
only when the novel inherits the series voice
(``Novel.inherit_series_voice``); versioned analyses carry it whenever
the novel belongs to a series, so a series override is covered by the
recorded ``prompt_fingerprint`` (Rule 7). These tests pin the chain at
the database and the seam the callers ride.
"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.kernel.canon import EffectiveCanonRepository
from app.kernel.contracts.models import Novel, Series
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.prompts import PromptRegistry, prompt_fingerprint, prompt_sources, render
from app.kernel.prompts import registry as prompts_registry
from app.kernel.prompts.models import PromptTemplateRepository

OWNER = uuid4()
OTHER = uuid4()


@pytest.fixture
def toy_registry(monkeypatch: pytest.MonkeyPatch) -> PromptRegistry:
    """A private registry, published in place of the process's one."""
    registry = PromptRegistry()
    registry.register(
        "toy.ask", template="bundled ask {{ q }}", sample_variables=lambda: {"q": "s"}
    )
    registry.register("toy.frame", template="bundled frame", sample_variables=lambda: {})
    monkeypatch.setattr(prompts_registry, "_registry", registry)
    return registry


@pytest.fixture
async def two_users(empty_tables: None, schema: None) -> None:
    """Two seeded users: one owns the rows, the other proves the narrowing."""
    await seed_user(OWNER)
    await seed_user(OTHER)


async def seed_series(session: AsyncSession, user_id: UUID, title: str) -> Series:
    """The series row a series-scoped override's foreign key reaches."""
    series = Series(user_id=user_id, title=title)
    session.add(series)
    await session.flush()
    return series


async def seed_volume(
    session: AsyncSession, user_id: UUID, title: str, series_id: UUID | None = None
) -> Novel:
    """A novel row, linked to its series when the chain needs one."""
    novel = Novel(user_id=user_id, title=title, series_id=series_id)
    session.add(novel)
    await session.flush()
    return novel


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_effective_precedence_novel_over_series_over_global_over_bundled() -> None:
    """Verify the four-tier chain, includes resolving in the same scope.

    All three override tiers exist for one key: the novel row wins for
    its book, the series row wins for a sibling volume and for a bare
    series context, the global row stands behind both, and the bundled
    template is the render's fallback when no tier carries the key. An
    include inside the entry override resolves through the same scope,
    so a series-scoped frame reaches a volume whose own entry override
    falls to the series tier.
    """
    async with Session() as session:
        series = await seed_series(session, OWNER, "Echo")
        vol_one = await seed_volume(session, OWNER, "One", series.id)
        vol_two = await seed_volume(session, OWNER, "Two", series.id)
        standalone = await seed_volume(session, OWNER, "Alone")
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "global ask {{ q }}", None)
        await repo.save("toy.ask", "series ask {{ q }}", None, series_id=series.id)
        await repo.save("toy.ask", "novel ask {{ q }}", vol_one.id)
        await repo.save("toy.frame", "series frame", None, series_id=series.id)
        await session.commit()
        series_id, vol_one_id, vol_two_id, standalone_id = (
            series.id,
            vol_one.id,
            vol_two.id,
            standalone.id,
        )

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        novel_row = await repo.effective("toy.ask", vol_one_id, series_id=series_id)
        assert novel_row is not None and novel_row.content == "novel ask {{ q }}"
        sibling_row = await repo.effective("toy.ask", vol_two_id, series_id=series_id)
        assert sibling_row is not None and sibling_row.series_id == series_id
        bare_series = await repo.effective("toy.ask", None, series_id=series_id)
        assert bare_series is not None and bare_series.content == "series ask {{ q }}"
        global_row = await repo.effective("toy.ask", standalone_id)
        assert global_row is not None and global_row.content == "global ask {{ q }}"
        assert await repo.effective("toy.missing", vol_one_id, series_id=series_id) is None

        variables = {"q": "?"}
        rendered = await render(
            session, OWNER, "toy.ask", variables, novel_id=vol_one_id, series_id=series_id
        )
        assert rendered == "novel ask ?"
        rendered = await render(
            session, OWNER, "toy.ask", variables, novel_id=vol_two_id, series_id=series_id
        )
        assert rendered == "series ask ?"
        rendered = await render(session, OWNER, "toy.ask", variables, novel_id=standalone_id)
        assert rendered == "global ask ?"
        assert await render(session, OWNER, "toy.ask", variables) == "global ask ?"

    async with Session() as session:
        await PromptTemplateRepository(session, OWNER).save(
            "toy.ask", "ask {% include 'toy.frame' %}", None, series_id=series_id
        )
        await session.commit()
    async with Session() as session:
        rendered = await render(
            session, OWNER, "toy.ask", {"q": "?"}, novel_id=vol_two_id, series_id=series_id
        )
        assert rendered == "ask series frame"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_novel_with_inherit_series_voice_false_skips_series_tier() -> None:
    """Verify the opt-out seam: no series context, no series tier.

    ``writing.continuation`` passes ``series_id`` only when the novel's
    ``inherit_series_voice`` stands; a volume that opted out resolves
    novel -> global -> bundled exactly as if no series row existed,
    while its sibling that still inherits reads the series tier. The
    flag defaults to inheriting on a fresh novel.
    """
    async with Session() as session:
        series = await seed_series(session, OWNER, "Echo")
        inheriting = await seed_volume(session, OWNER, "Heir", series.id)
        opted_out = await seed_volume(session, OWNER, "Opt-out", series.id)
        opted_out.inherit_series_voice = False
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "global ask {{ q }}", None)
        await repo.save("toy.ask", "series ask {{ q }}", None, series_id=series.id)
        await session.commit()
        _series_id, heir_id, opted_id = series.id, inheriting.id, opted_out.id
        assert inheriting.inherit_series_voice is True

    async with Session() as session:
        variables = {"q": "?"}
        for novel_id, expected in ((heir_id, "series ask ?"), (opted_id, "global ask ?")):
            novel = await session.get(Novel, novel_id)
            assert novel is not None
            context = novel.series_id if novel.inherit_series_voice else None
            rendered = await render(
                session, OWNER, "toy.ask", variables, novel_id=novel_id, series_id=context
            )
            assert rendered == expected


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_series_prompt_scope_isolates_cross_tenant_access() -> None:
    """Verify another user's series reads absent at every seam.

    The kernel's ``get_series`` is the ownership read the prompts API
    404s ride on: the owner's series resolves, a stranger's id does
    not. The repository narrows the same way: the other user's reads
    fall past the series tier to their own global row, never the
    owner's series text.
    """
    async with Session() as session:
        series = await seed_series(session, OWNER, "Echo")
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "owner series {{ q }}", None, series_id=series.id)
        await PromptTemplateRepository(session, OTHER).save("toy.ask", "other global {{ q }}", None)
        await session.commit()
        series_id = series.id

    async with Session() as session:
        canon = EffectiveCanonRepository(session, OTHER)
        assert await canon.get_series(series_id) is None
        assert await EffectiveCanonRepository(session, OWNER).get_series(series_id) is not None
        foreign = PromptTemplateRepository(session, OTHER)
        row = await foreign.effective("toy.ask", None, series_id=series_id)
        assert row is not None and row.content == "other global {{ q }}"
        rendered = await render(session, OTHER, "toy.ask", {"q": "?"}, series_id=series_id)
        assert rendered == "other global ?"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_series_override_is_covered_by_prompt_fingerprint() -> None:
    """Verify Rule 7: a series override moves the versioned fingerprint.

    ``prompt_sources`` with a series context snapshots the series tier,
    and its fingerprint differs from the series-less walk: a run
    recorded under a novel of the series names the prompt it asked
    under. A global save after a series row exists still upserts the
    global scope, never the series row.
    """
    async with Session() as session:
        series = await seed_series(session, OWNER, "Echo")
        volume = await seed_volume(session, OWNER, "One", series.id)
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "global ask {{ q }}", None)
        series_row = await repo.save("toy.ask", "series ask {{ q }}", None, series_id=series.id)
        await session.commit()
        series_id, novel_id, series_row_id = series.id, volume.id, series_row.id

    async with Session() as session:
        with_series = await prompt_sources(session, OWNER, "toy.ask", novel_id, series_id=series_id)
        without_series = await prompt_sources(session, OWNER, "toy.ask", novel_id)
        assert with_series["toy.ask"] == "series ask {{ q }}"
        assert without_series["toy.ask"] == "global ask {{ q }}"
        fp_series = await prompt_fingerprint(
            session, OWNER, "toy.ask", novel_id, series_id=series_id, sources=with_series
        )
        fp_plain = await prompt_fingerprint(
            session, OWNER, "toy.ask", novel_id, sources=without_series
        )
        assert fp_series != fp_plain

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "newer global {{ q }}", None)
        await session.commit()
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        series_after = await repo.effective("toy.ask", None, series_id=series_id)
        assert series_after is not None and series_after.id == series_row_id
        assert series_after.content == "series ask {{ q }}"
        global_after = await repo.effective("toy.ask", None)
        assert global_after is not None and global_after.content == "newer global {{ q }}"
        assert await repo.delete("toy.ask", None, series_id=series_id) is True
        await session.commit()
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        fallback = await repo.effective("toy.ask", novel_id, series_id=series_id)
        assert fallback is not None and fallback.content == "newer global {{ q }}"
