"""The effective-chain render: novel row, then global row, then bundled.

``render`` is the resolution glue the five prompt call sites share: the
source is the user's effective override for the scope — the novel's row,
else the global one — and the bundled template when neither exists, and
every ``{% include %}`` inside a stored override walks the same chain in
the same scope. The tests pin the chain at the database: bundled renders
when no row exists, each tier outranking the one below it, one user's
rows invisible to another's render, an include resolving the *effective*
target (override, not bundled), an unknown key a ``KeyError`` for the
caller's 404 while an unknown *include* is the named ``include-missing``
refusal — also under ``ignore missing``, which is out of contract: a
missing key is refused by name, never silently skipped — and
``syntax``/``include-depth``/``include-cycle`` flowing through the stored
path unchanged. The bridge the chain walks is pinned at both ends: a
database-shaped lookup failure passes through untranslated (an outage,
not a refusal), and a cancelled render is waited out — its include reads
finish on the live session before the cancellation is raised.
"""

import asyncio
from contextlib import suppress
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.kernel.contracts.models import Novel
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.prompts import (
    PromptRegistry,
    PromptRenderError,
    no_includes,
    prompt_sources,
    referenced_names,
    render,
    render_source,
)
from app.kernel.prompts import registry as prompts_registry
from app.kernel.prompts.models import PromptTemplate, PromptTemplateRepository

OWNER = uuid4()
OTHER = uuid4()


@pytest.fixture
def toy_registry(monkeypatch: pytest.MonkeyPatch) -> PromptRegistry:
    """A private registry, published in place of the process's one.

    The real registry carries the bundled keys as they dock
    (``writing.continuation`` already does; three keys follow) and these
    tests must not leak registrations into it: ``monkeypatch`` swaps the
    singleton and restores it after each test.
    """
    registry = PromptRegistry()
    registry.register(
        "toy.ask", template="bundled ask {{ q }}", sample_variables=lambda: {"q": "s"}
    )
    registry.register("toy.frame", template="bundled frame", sample_variables=lambda: {})
    registry.register("toy.a", template="bundled a", sample_variables=lambda: {})
    registry.register("toy.b", template="bundled b", sample_variables=lambda: {})
    registry.register("toy.k6", template="END", sample_variables=lambda: {})
    for depth in range(6):
        registry.register(
            f"toy.k{depth}",
            template=f"{{% include 'toy.k{depth + 1}' %}}",
            sample_variables=lambda: {},
        )
    monkeypatch.setattr(prompts_registry, "_registry", registry)
    return registry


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


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_bundled_renders_when_no_row_exists() -> None:
    """With no override at either tier, the bundled template renders."""
    async with Session() as session:
        text = await render(session, OWNER, "toy.ask", {"q": "hi"})
    assert text == "bundled ask hi"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_global_row_overrides_bundled() -> None:
    """A global row's content is the source, the bundled template standing down."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "global ask {{ q }}", None)
        await session.commit()
        text = await render(session, OWNER, "toy.ask", {"q": "hi"})
    assert text == "global ask hi"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_novel_row_overrides_global() -> None:
    """The novel's own row wins; other novels and the bare scope fall to the global tier."""
    async with Session() as session:
        novel = await seed_novel(session, OWNER, "Overridden")
        quiet = await seed_novel(session, OWNER, "Quiet")
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.frame", "global frame", None)
        await repo.save("toy.frame", "novel frame", novel.id)
        await session.commit()

        assert await render(session, OWNER, "toy.frame", {}, novel_id=novel.id) == "novel frame"
        assert await render(session, OWNER, "toy.frame", {}, novel_id=quiet.id) == "global frame"
        assert await render(session, OWNER, "toy.frame", {}) == "global frame"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_other_users_rows_are_invisible() -> None:
    """One user's override never reaches another user's render: the chain is scoped."""
    async with Session() as session:
        await PromptTemplateRepository(session, OTHER).save("toy.ask", "theirs {{ q }}", None)
        await session.commit()
        text = await render(session, OWNER, "toy.ask", {"q": "hi"})
    assert text == "bundled ask hi"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_include_resolves_the_effective_key() -> None:
    """A stored override's include follows the chain: the target's override, not bundled."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "Ask: {{ q }}; {% include 'toy.frame' %}", None)
        await repo.save("toy.frame", "FRAME-OVERRIDE", None)
        await session.commit()
        text = await render(session, OWNER, "toy.ask", {"q": "hi"})
    assert text == "Ask: hi; FRAME-OVERRIDE"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_novel_scope_reaches_into_includes() -> None:
    """An include walks the chain at the rendering's novel scope, not bundled-only."""
    async with Session() as session:
        novel = await seed_novel(session, OWNER, "One")
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "A[{% include 'toy.frame' %}]", None)
        await repo.save("toy.frame", "global frame", None)
        await repo.save("toy.frame", "novel frame", novel.id)
        await session.commit()
        text = await render(session, OWNER, "toy.ask", {}, novel_id=novel.id)
    assert text == "A[novel frame]"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_unknown_key_is_a_key_error() -> None:
    """A key outside the closed set is the caller's ``KeyError``, before any read."""
    async with Session() as session:
        with pytest.raises(KeyError, match=r"toy\.nope"):
            await render(session, OWNER, "toy.nope", {})


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_a_snapshot_serves_the_saved_chain_and_refuses_the_unknown() -> None:
    """With ``sources`` the map serves the constant closure it holds, and a
    name outside it is refused ``include-missing`` instead of falling back
    to the live chain (live resolution happens only without ``sources``) —
    the draft's unknown include proves the snapshot's refusal."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "A[{% include 'toy.frame' %}]", None)
        await repo.save("toy.frame", "SNAPSHOT-FRAME", None)
        await session.commit()
        snapshot = await prompt_sources(session, OWNER, "toy.ask", None)
        text = await render(
            session, OWNER, "toy.ask", {}, source=snapshot["toy.ask"], sources=snapshot
        )
    assert text == "A[SNAPSHOT-FRAME]"

    async with Session() as session:
        with pytest.raises(PromptRenderError) as refused:
            await render(
                session,
                OWNER,
                "toy.ask",
                {},
                source="draft [{% include 'toy.nope' %}]",
                sources=snapshot,
            )
    assert refused.value.reason == "include-missing"
    assert refused.value.name == "toy.nope"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_a_dependency_saved_after_the_snapshot_does_not_change_the_render() -> None:
    """The whole point of the snapshot: an override saved after it was built
    moves a fresh render, never a snapshot render — the recorded chain stands."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "A[{% include 'toy.frame' %}]", None)
        await repo.save("toy.frame", "OLD", None)
        await session.commit()
        snapshot = await prompt_sources(session, OWNER, "toy.ask", None)
        frozen = await render(
            session, OWNER, "toy.ask", {}, source=snapshot["toy.ask"], sources=snapshot
        )
        # The dependency's override moves after the snapshot was built.
        await repo.save("toy.frame", "NEW", None)
        await session.commit()
        fresh = await render(session, OWNER, "toy.ask", {})
        still = await render(
            session, OWNER, "toy.ask", {}, source=snapshot["toy.ask"], sources=snapshot
        )
    assert frozen == "A[OLD]"
    assert fresh == "A[NEW]"  # without the snapshot, the override lands
    assert still == "A[OLD]"  # with it, the render stays the recorded chain


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_a_computed_include_is_refused_under_a_snapshot_but_live_without_one() -> None:
    """A frozen snapshot refuses a computed target instead of falling back live.

    An already-stored dynamic override (the save gate refuses new ones) has
    its computed target missing from the closure map, so ``sources=`` refuses
    it include-missing — the recorded prompt_version cannot drift from the
    text sent. Without ``sources`` the live chain renders it unchanged."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save(
            "toy.ask",
            "A[{% set target = 'toy.frame' %}{% include target %}]",
            None,
        )
        await repo.save("toy.frame", "FRAME-OVERRIDE", None)
        await session.commit()
        snapshot = await prompt_sources(session, OWNER, "toy.ask", None)
        with pytest.raises(PromptRenderError) as refused:
            await render(
                session, OWNER, "toy.ask", {}, source=snapshot["toy.ask"], sources=snapshot
            )
        plain = await render(session, OWNER, "toy.ask", {})
    assert snapshot.keys() == {"toy.ask"}  # the computed name is not in the closure
    assert refused.value.reason == "include-missing"
    assert refused.value.name == "toy.frame"
    assert plain == "A[FRAME-OVERRIDE]"  # without sources the live chain still serves it


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_render_without_sources_is_yesterdays_chain_byte_for_byte() -> None:
    """No ``sources`` given: the include still resolves the effective chain —
    every other caller's behavior is untouched."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "A[{% include 'toy.frame' %}]", None)
        await repo.save("toy.frame", "FRAME-OVERRIDE", None)
        await session.commit()
        text = await render(session, OWNER, "toy.ask", {})
    assert text == "A[FRAME-OVERRIDE]"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_an_explicit_source_renders_instead_of_the_chain_s_pick() -> None:
    """The live test's seam: the given source serves, the chain keeps the includes.

    A stored global row would win the pick without ``source``; with it, the
    given text is what renders. The includes stay the chain's: another key's
    override resolves, and the key's own include resolves the chain's source
    for that key — the root source carries no key, so no guard cycle fires.
    (A draft that includes its own key never reaches this seam — the save
    gate refuses the cycle before the live test is prepared.)
    """
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "global ask {{ q }}", None)
        await repo.save("toy.frame", "FRAME-OVERRIDE", None)
        await session.commit()

        drafted = await render(session, OWNER, "toy.ask", {"q": "hi"}, source="draft ask {{ q }}")
        assert drafted == "draft ask hi"

        included = await render(
            session,
            OWNER,
            "toy.ask",
            {},
            source="draft [{% include 'toy.frame' %}]",
        )
        assert included == "draft [FRAME-OVERRIDE]"

        own = await render(
            session, OWNER, "toy.ask", {"q": "hi"}, source="[{% include 'toy.ask' %}] {{ q }}"
        )
    assert own == "[global ask hi] hi"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_referenced_names_reads_the_ast_s_loads_only() -> None:
    """The preview's provenance: loads count, assignment targets and params do not."""
    reads = referenced_names(
        "{{ tail }} {% set x = 1 %}{{ x }} {% for i in items %}{{ i }}{% endfor %}"
    )
    assert reads == {"tail", "x", "i", "items"}
    assert referenced_names("no variables at all") == frozenset()


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_unknown_include_refused_by_name() -> None:
    """An include of an unregistered key is ``include-missing``, not a 404-shaped error."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "{% include 'toy.nope' %}", None)
        await session.commit()
        with pytest.raises(PromptRenderError) as error:
            await render(session, OWNER, "toy.ask", {})
    assert error.value.reason == "include-missing"
    assert error.value.name == "toy.nope"
    assert "toy.nope" in error.value.detail


def test_undefined_variable_carries_the_name_it_read() -> None:
    """The refusal's fact is the variable's name, not a parse of Jinja's sentence."""
    with pytest.raises(PromptRenderError) as error:
        render_source("Hello {{ nope }}", {}, include=no_includes)
    assert error.value.reason == "undefined-variable"
    assert error.value.name == "nope"
    assert error.value.line is None


def test_syntax_error_carries_the_engine_s_line() -> None:
    """An ``{% if %}`` left open on the third line carries the engine's own line."""
    draft = "first line\nsecond line\n{% if entities %}"
    with pytest.raises(PromptRenderError) as error:
        render_source(draft, {}, include=no_includes)
    assert error.value.reason == "syntax"
    assert error.value.line == 3
    assert error.value.name is None


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_ignore_missing_is_out_of_contract() -> None:
    """Ruled: ``ignore missing`` never fires — a missing key is refused by name.

    The loader refuses the missing key before Jinja's ignore-missing logic
    sees anything, so a stored override cannot quietly drop a section.
    """
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "{% include 'toy.nope' ignore missing %}", None)
        await session.commit()
        with pytest.raises(PromptRenderError) as error:
            await render(session, OWNER, "toy.ask", {})
    assert error.value.reason == "include-missing"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_broken_override_is_syntax() -> None:
    """A stored template with a broken tag refuses ``syntax`` like a bundled one."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "Hello {% if %}!", None)
        await session.commit()
        with pytest.raises(PromptRenderError) as error:
            await render(session, OWNER, "toy.ask", {})
    assert error.value.reason == "syntax"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_stored_chain_deeper_than_five_is_include_depth() -> None:
    """Six stored include links refuse depth: the guard sees sources from the rows too."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        for depth in range(6):
            await repo.save(f"toy.k{depth}", f"{{% include 'toy.k{depth + 1}' %}}", None)
        await session.commit()
        with pytest.raises(PromptRenderError) as error:
            await render(session, OWNER, "toy.k0", {})
    assert error.value.reason == "include-depth"
    assert error.value.name == "toy.k6"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_stored_cycle_is_include_cycle() -> None:
    """``a`` → ``b`` → ``a`` through saved rows: the guard sees chains from the database."""
    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.a", "{% include 'toy.b' %}", None)
        await repo.save("toy.b", "{% include 'toy.a' %}", None)
        await session.commit()
        with pytest.raises(PromptRenderError) as error:
            await render(session, OWNER, "toy.a", {})
    assert error.value.reason == "include-cycle"
    assert error.value.name == "toy.b"


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_include_lookup_failure_passes_through_untranslated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A database-shaped failure of the include lookup is an outage, not a refusal.

    The exception crosses ``Future.result()`` → worker thread → the loader's
    sentinel → ``render_source``: exactly the seam a refactor breaks, and
    breaking it would frame an outage as a refusal the API maps to an error
    frame. The lookup fails only for the included key, so the top-level read
    proves the path itself works.
    """
    real_effective = PromptTemplateRepository.effective

    async def broken_effective(
        self: PromptTemplateRepository,
        prompt_key: str,
        novel_id: UUID | None,
        *,
        series_id: UUID | None = None,
    ) -> PromptTemplate | None:
        if prompt_key == "toy.frame":
            raise OSError("db down")
        return await real_effective(self, prompt_key, novel_id, series_id=series_id)

    monkeypatch.setattr(PromptTemplateRepository, "effective", broken_effective)

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "A[{% include 'toy.frame' %}]", None)
        await session.commit()
        with pytest.raises(OSError, match="db down"):
            await render(session, OWNER, "toy.ask", {})


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_cancellation_waits_for_the_render_to_finish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cancelled request cannot strand an include read on a torn-down session.

    The render's wait does not abandon its worker: the cancellation surfaces
    only after the render — its include reads included — has finished, so no
    read is scheduled against a session the request already closed. The gate
    holds the include read until the cancellation is in flight; without the
    wait, the task unwinds before the read completes and ``completed`` stops
    at the top-level key.
    """
    real_effective = PromptTemplateRepository.effective
    started = asyncio.Event()
    release = asyncio.Event()
    completed: list[str] = []

    async def gated_effective(
        self: PromptTemplateRepository,
        prompt_key: str,
        novel_id: UUID | None,
        *,
        series_id: UUID | None = None,
    ) -> PromptTemplate | None:
        if prompt_key == "toy.frame" and not started.is_set():
            started.set()
            await release.wait()
        row = await real_effective(self, prompt_key, novel_id, series_id=series_id)
        completed.append(prompt_key)
        return row

    monkeypatch.setattr(PromptTemplateRepository, "effective", gated_effective)

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "A[{% include 'toy.frame' %}]", None)
        await repo.save("toy.frame", "FRAME", None)
        await session.commit()

        task = asyncio.create_task(render(session, OWNER, "toy.ask", {}))
        await started.wait()
        task.cancel()
        await asyncio.sleep(0)  # let the cancellation reach the render's wait
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.cancelled()
        # the include read completed on the live session before the unwind
        assert completed == ["toy.ask", "toy.frame"]


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_cancellation_redelivered_during_cleanup_waits_out_the_render(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A scope that keeps re-cancelling cannot cut the render's cleanup short.

    The first cancellation starts the wait for the render. A cancelling
    scope re-delivers cancellation while that wait runs; the delivery lands
    on the handler's yield, which used to be an ordinary cancellable
    ``asyncio.sleep(0)`` — the exception escaped there, abandoning the
    render (and its include read) before it finished. The loop below
    re-cancels on every turn, so the delivery necessarily reaches the yield.
    The render must still finish, and only then does the caller's
    ``CancelledError`` surface.
    """
    real_effective = PromptTemplateRepository.effective
    started = asyncio.Event()
    release = asyncio.Event()
    completed: list[str] = []

    async def gated_effective(
        self: PromptTemplateRepository,
        prompt_key: str,
        novel_id: UUID | None,
        *,
        series_id: UUID | None = None,
    ) -> PromptTemplate | None:
        if prompt_key == "toy.frame" and not started.is_set():
            started.set()
            await release.wait()
        row = await real_effective(self, prompt_key, novel_id, series_id=series_id)
        completed.append(prompt_key)
        return row

    monkeypatch.setattr(PromptTemplateRepository, "effective", gated_effective)

    # The render's worker future is recorded so the test can wait it out even
    # after a cancellation abandons it (the failing state leaves it unawaited).
    real_ensure_future = asyncio.ensure_future
    renders: list[Any] = []

    def _recording_ensure_future(coro: Any, **kwargs: Any) -> Any:
        future = real_ensure_future(coro, **kwargs)
        renders.append(future)
        return future

    monkeypatch.setattr(asyncio, "ensure_future", _recording_ensure_future)

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "A[{% include 'toy.frame' %}]", None)
        await repo.save("toy.frame", "FRAME", None)
        await session.commit()

        task = asyncio.create_task(render(session, OWNER, "toy.ask", {}))
        await started.wait()

        async def cancel_until_done() -> None:
            while not task.done():
                task.cancel()
                await asyncio.sleep(0)

        canceller = asyncio.create_task(cancel_until_done())
        try:
            for _ in range(10):
                await asyncio.sleep(0)
            # The gate is still closed, so a running cleanup means the render
            # was not abandoned; without the fix the task is already done.
            assert not task.done()
        finally:
            release.set()
            with suppress(asyncio.CancelledError):
                await task
            await canceller
            with suppress(Exception):
                await renders[0]

    assert task.cancelled()
    assert completed == ["toy.ask", "toy.frame"]


@pytest.mark.usefixtures("two_users", "toy_registry")
async def test_cancellation_wins_over_a_render_failure_during_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A render that dies while cancellation waits still surfaces the cancellation.

    The wait's render-failure branch ends the wait and re-raises the caller's
    cancellation; the render's own exception never replaces it.
    """
    real_effective = PromptTemplateRepository.effective
    started = asyncio.Event()
    release = asyncio.Event()

    async def failing_effective(
        self: PromptTemplateRepository,
        prompt_key: str,
        novel_id: UUID | None,
        *,
        series_id: UUID | None = None,
    ) -> PromptTemplate | None:
        if prompt_key == "toy.frame" and not started.is_set():
            started.set()
            await release.wait()
            raise OSError("db down")
        return await real_effective(self, prompt_key, novel_id, series_id=series_id)

    monkeypatch.setattr(PromptTemplateRepository, "effective", failing_effective)

    async with Session() as session:
        repo = PromptTemplateRepository(session, OWNER)
        await repo.save("toy.ask", "A[{% include 'toy.frame' %}]", None)
        await repo.save("toy.frame", "FRAME", None)
        await session.commit()

        task = asyncio.create_task(render(session, OWNER, "toy.ask", {}))
        await started.wait()
        task.cancel()
        await asyncio.sleep(0)  # let the cancellation reach the render's wait
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert task.cancelled()
