"""The per-run test database: one name per worktree and per run token.

Real Postgres, no mocks. The name is formed, the databases are created,
marked and swept, and the ``pg_database`` truth — including the owner marker —
is queried on the server the suites run against — #611's whole substance is
two pytest runs touching one database, so the proof has to be a live server,
not a stub. Most tests are sync — the helpers own their own loop and a test
simply drives them — except the loop-safety cases (#1294), which run async
on pytest-asyncio's session loop precisely because that loop is what
teardown collides with.
"""

import asyncio
import re
import socket
import subprocess
import sys
from asyncio import run
from contextlib import suppress
from hashlib import blake2s
from importlib import reload
from os import environ, getpid
from pathlib import Path
from secrets import token_hex

import pytest

from app.kernel.db import refusals, testsupport
from app.kernel.db.refusals import DestructiveTestDatabaseRefused
from app.kernel.db.testsupport import SERVER

LEGACY = "narrare_v2_test"

# The tests restate the helper from this file's own position: this file sits
# four levels under the repository root. ``_tree()`` hashes it, and the worktree
# test pins ``testsupport.REPO_ROOT`` to it — a wrong ``parents[...]`` fails
# there instead of quietly hashing a different root.
ROOT = Path(__file__).resolve().parents[4]

# The sweep's drop precondition, stated here independently of the helper: the
# marker an owner writes onto its database.
_OWNER = re.compile(r"narrare-run host=(\S*) boot=(\S*) pid=(\d+)")


def _tree() -> str:
    """The worktree token, restated here independently of the helper."""
    return blake2s(str(ROOT).encode(), digest_size=4).hexdigest()


def _boot_id() -> str:
    """This boot's id, read where the helper reads it."""
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


async def _exists(name: str) -> bool:
    """Whether the server currently knows the database by that name."""
    engine = testsupport.create_async_engine(f"{SERVER}/postgres", isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            found = await connection.execute(
                testsupport.text("SELECT datname FROM pg_database WHERE datname = :name"),
                {"name": name},
            )
            return found.fetchone() is not None
    finally:
        await engine.dispose()


def _gone(name: str) -> bool:
    return run(_exists(name)) is False


async def _marker(name: str) -> str | None:
    """The database's owner comment, read the way the sweep reads it."""
    engine = testsupport.create_async_engine(f"{SERVER}/postgres", isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            row = await connection.execute(
                testsupport.text(
                    "SELECT shobj_description(oid, 'pg_database')"
                    " FROM pg_database WHERE datname = :name"
                ),
                {"name": name},
            )
            return row.scalar()
    finally:
        await engine.dispose()


async def _create_database(name: str) -> int:
    """Create a database directly, returning the OID observed at creation."""
    async with testsupport.admin_name_lock(name) as connection:
        await connection.execute(testsupport.text(f'CREATE DATABASE "{name}"'))
        oid = await connection.scalar(
            testsupport.text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": name}
        )
        assert oid is not None
        return int(oid)


async def _drop_raw_database(name: str, expected_oid: int) -> bool:
    """Drop a raw fixture database only if it is still the observed object."""
    async with testsupport.admin_name_lock(name) as connection:
        oid = await connection.scalar(
            testsupport.text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": name}
        )
        if oid is None or int(oid) != expected_oid:
            return False
        await connection.execute(testsupport.text(f'DROP DATABASE IF EXISTS "{name}"'))
        return True


def _isolated_prefix(stem: str = LEGACY) -> str:
    return f"{stem}_{token_hex(4)}"


async def _mark(name: str, *, host: str, boot: str, pid: int) -> None:
    """Write the owner marker a run writes onto its own database."""
    engine = testsupport.create_async_engine(f"{SERVER}/postgres", isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.execute(
                testsupport.text(
                    f'COMMENT ON DATABASE "{name}" IS'
                    f" 'narrare-run host={host} boot={boot} pid={pid}'"
                )
            )
    finally:
        await engine.dispose()


def test_one_name_per_worktree_and_run() -> None:
    """The name carries the worktree token and a 16-hex run token, and repeats."""
    name = testsupport.test_database()

    assert testsupport.REPO_ROOT == ROOT
    assert name != LEGACY
    suffix = name[len(LEGACY) + 1 :]
    assert re.fullmatch(r"[0-9a-f]{16}", suffix) is not None  # the shape the sweep matches
    assert suffix[:8] == _tree()  # the worktree token first
    assert testsupport.test_database() == name


def test_two_prefixes_name_two_databases() -> None:
    """A second prefix is a second database, not this run's again."""
    first = testsupport.test_database(prefix="narrare_v2_alpha")
    second = testsupport.test_database(prefix="narrare_v2_beta")

    assert first != second
    assert first.startswith("narrare_v2_alpha_")
    assert second.startswith("narrare_v2_beta_")


def test_ensure_database_marks_this_run_exactly_and_a_sweep_keeps_it() -> None:
    """A run's own database carries the marker exactly — host, boot, pid.

    No test reading the marker would leave the ``COMMENT ON DATABASE`` block
    free to rot: deleting it passes every other test while no dead run is
    ever reclaimed, so the comment is read from the server and compared to
    what this process would have written. The sweep keeps the same database:
    it is this run's and its owner is alive.
    """
    prefix = _isolated_prefix("narrare_v2_alpha")
    name = testsupport.test_database(prefix=prefix)
    testsupport.ensure_database(name)
    try:
        assert (
            run(_marker(name))
            == f"narrare-run host={socket.gethostname()} boot={_boot_id()} pid={getpid()}"
        )

        testsupport.sweep(prefix)

        assert run(_exists(name)) is True
    finally:
        testsupport.drop_database(name)


def test_the_sweep_keeps_a_live_owner_on_this_host_and_boot() -> None:
    """A concurrent run's database — this host, this boot, a live pid — survives.

    Without this case ``_alive`` could return False unconditionally and still
    pass every other test while dropping another run's database mid-suite:
    the dead-owner case cannot tell a live pid from a dead one.
    """
    child = subprocess.Popen(["/bin/sleep", "60"])
    prefix = _isolated_prefix()
    live = f"{prefix}_{token_hex(8)}"
    oid = run(_create_database(live))
    try:
        run(_mark(live, host=socket.gethostname(), boot=_boot_id(), pid=child.pid))
        assert run(_exists(live)) is True

        testsupport.sweep(prefix)

        assert run(_exists(live)) is True
    finally:
        child.kill()
        child.wait()
        run(_drop_raw_database(live, oid))


def test_a_second_process_names_a_database_of_its_own() -> None:
    """The run token is minted per process: another process, another name.

    The name never carries a pid, so a fresh process is the only way to show
    two runs — two names — from one worktree.
    """
    mine = testsupport.test_database()
    theirs = subprocess.run(  # fixed argv, this interpreter, no shell
        [
            sys.executable,
            "-c",
            "from app.kernel.db.testsupport import test_database; print(test_database())",
        ],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )

    printed = theirs.stdout.strip().splitlines()[-1]
    assert printed != mine
    assert re.fullmatch(r"[0-9a-f]{16}", printed[len(LEGACY) + 1 :]) is not None


def test_a_name_past_the_63_byte_limit_is_refused() -> None:
    """PostgreSQL limits identifiers to 63 bytes; a longer name can never exist."""
    with pytest.raises(ValueError):
        testsupport.test_database("x" * 50)


def test_the_sweep_drops_a_dead_owners_database_and_keeps_another_hosts() -> None:
    """A marked database whose owner died on this boot is litter; another host's stays.

    Both databases are marked the way a run marks its own. The dead owner is a
    real child process — spawned, killed and reaped, so the pid is genuinely
    gone before the marker is written. The other host's marker could belong to
    a same-boot twin pid on a different server: this run must never drop it.
    """
    dead = subprocess.Popen(["/bin/sleep", "60"])
    dead.kill()
    dead.wait()
    this_host = socket.gethostname()
    boot = _boot_id()
    prefix = _isolated_prefix()
    litter = f"{prefix}_{token_hex(8)}"
    theirs = f"{prefix}_{token_hex(8)}"
    litter_oid = run(_create_database(litter))
    theirs_oid = run(_create_database(theirs))
    try:
        run(_mark(litter, host=this_host, boot=boot, pid=dead.pid))
        run(_mark(theirs, host="other-host.example", boot=boot, pid=dead.pid))
        assert run(_exists(litter)) is True
        assert run(_exists(theirs)) is True

        testsupport.sweep(prefix)

        assert _gone(litter) is True
        assert run(_exists(theirs)) is True
    finally:
        run(_drop_raw_database(litter, litter_oid))
        run(_drop_raw_database(theirs, theirs_oid))


def test_the_sweep_leaves_a_shape_matching_database_without_a_marker_alone() -> None:
    """A hand-made database in the namespace is not this run's to drop."""
    prefix = _isolated_prefix()
    handmade = f"{prefix}_{token_hex(8)}"
    oid = run(_create_database(handmade))
    try:
        testsupport.sweep(prefix)

        assert run(_exists(handmade)) is True
    finally:
        run(_drop_raw_database(handmade, oid))


def test_the_sweep_leaves_the_legacy_name_and_an_unshaped_probe_alone() -> None:
    """The shape check — not a marker's absence — is what spares unshaped names.

    The shared legacy name is only read, never created or dropped here:
    creating it raced another run of this very test (A creates, B sees it
    present, A drops, B asserts). A private probe is marked with a dead
    owner yet does not carry the 16-hex shape, so the sweep that just dropped
    shaped litter must still leave it: if the shape check were gone, the
    marker alone would hand it over.
    """
    dead = subprocess.Popen(["/bin/sleep", "60"])
    dead.kill()
    dead.wait()
    prefix = _isolated_prefix()
    probe = f"{prefix}_probe_{token_hex(4)}"
    oid = run(_create_database(probe))
    try:
        run(_mark(probe, host=socket.gethostname(), boot=_boot_id(), pid=dead.pid))
        assert run(_exists(probe)) is True

        testsupport.sweep(prefix)

        assert run(_exists(probe)) is True
    finally:
        run(_drop_raw_database(probe, oid))


async def test_the_sync_helpers_run_inside_a_running_loop() -> None:
    """The sync database helpers work from code an event loop already drives.

    Session teardown is the case that matters (#1294): pytest-asyncio's
    session loop can still be running when the sync session fixtures drop
    the run's databases, and ``asyncio.run`` refuses a second loop in the
    same thread. This test calls the helpers synchronously — never via a
    thread of its own — so reverting them to a plain ``asyncio.run``
    fails here with that ``RuntimeError``. The first ``test_database``
    call for the prefix also drives ``sweep`` from inside the loop.
    """
    name: str | None = None
    prefix = _isolated_prefix("narrare_v2_loopcheck")
    try:
        name = testsupport.test_database(prefix)
        testsupport.ensure_database(name)
        assert await _exists(name) is True

        testsupport.sweep(prefix)

        assert await _exists(name) is True

        testsupport.drop_database(name)
        assert await _exists(name) is False
    finally:
        if name is not None:
            with suppress(Exception):
                await asyncio.to_thread(testsupport.drop_database, name)


async def test_drop_run_databases_inside_a_running_loop_drops_without_raising() -> None:
    """Teardown's own shape (#1294): drop the recorded names under a live loop.

    The recorded list is narrowed to this test's name and restored after:
    dropping every name the process recorded mid-suite would take the
    suite's own database with it.
    """
    name = testsupport.test_database(_isolated_prefix("narrare_v2_loopdrop"))
    testsupport.ensure_database(name)
    recorded = list(testsupport._RUN_DATABASES)  # pyright: ignore[reportPrivateUsage]
    try:
        assert await _exists(name) is True
        testsupport._RUN_DATABASES[:] = [name]  # pyright: ignore[reportPrivateUsage]
        testsupport.drop_run_databases()
        assert await _exists(name) is False
    finally:
        testsupport._RUN_DATABASES[:] = recorded  # pyright: ignore[reportPrivateUsage]
        with suppress(Exception):
            await asyncio.to_thread(testsupport.drop_database, name)


def test_drop_run_databases_reports_a_loop_error_to_stderr_and_continues(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A drop failing with the event-loop error is reported, never raised (#1294).

    ``drop_run_databases`` exists so a teardown failure cannot bury the
    suite's real result; the loop error is exactly the failure it must
    survive, and the remaining names must still be attempted.
    """
    attempted: list[str] = []

    def fail(name: str) -> None:
        attempted.append(name)
        raise RuntimeError("asyncio.run() cannot be called from a running event loop")

    monkeypatch.setattr(testsupport, "drop_database", fail)
    recorded = list(testsupport._RUN_DATABASES)  # pyright: ignore[reportPrivateUsage]
    testsupport._RUN_DATABASES[:] = ["narrare_first", "narrare_second"]  # pyright: ignore[reportPrivateUsage]
    try:
        testsupport.drop_run_databases()
    finally:
        testsupport._RUN_DATABASES[:] = recorded  # pyright: ignore[reportPrivateUsage]

    assert attempted == ["narrare_first", "narrare_second"]
    err = capsys.readouterr().err
    assert "narrare_first" in err
    assert "narrare_second" in err


# The server's address is the environment's choice (this worktree's own
# container answers on 5434 while another checkout's holds 5433): the
# override and its default are the door the naming above runs behind. The
# reloads rebind the module for every later importer in this process — the
# restore puts the real address back before the suite moves on, and the run
# token and the caches carry across a reload, so nothing here can re-mint or
# forget a name the rest of the run is using (the pin below holds that).
OVERRIDE = "postgresql+asyncpg://narrare:narrare@localhost:5434"
DEFAULT = "postgresql+asyncpg://narrare:narrare@localhost:5433"


def _restore(carried: str | None) -> None:
    """Put the environment back and rebind the module to it."""
    if carried is None:
        environ.pop("NARRE_TEST_DATABASE_URL", None)
    else:
        environ["NARRE_TEST_DATABASE_URL"] = carried
    reload(testsupport)


def test_the_server_honours_the_environment_override() -> None:
    carried = environ.get("NARRE_TEST_DATABASE_URL")
    environ["NARRE_TEST_DATABASE_URL"] = OVERRIDE
    try:
        module = reload(testsupport)
        assert module.SERVER == OVERRIDE
        # The suites reach their database through the same door.
        assert module.url_for("narrare_v2_test").startswith(OVERRIDE)
    finally:
        _restore(carried)


def test_the_server_defaults_to_the_compose_address() -> None:
    carried_url = environ.get("NARRE_TEST_DATABASE_URL")
    carried_port = environ.get("NARRE_TEST_DB_PORT")
    environ.pop("NARRE_TEST_DATABASE_URL", None)
    environ.pop("NARRE_TEST_DB_PORT", None)
    try:
        assert reload(testsupport).SERVER == DEFAULT
    finally:
        _restore(carried_url)
        if carried_port is None:
            environ.pop("NARRE_TEST_DB_PORT", None)
        else:
            environ["NARRE_TEST_DB_PORT"] = carried_port
        reload(testsupport)


def test_the_server_honours_the_port_override() -> None:
    carried_url = environ.get("NARRE_TEST_DATABASE_URL")
    carried_port = environ.get("NARRE_TEST_DB_PORT")
    environ.pop("NARRE_TEST_DATABASE_URL", None)
    environ["NARRE_TEST_DB_PORT"] = "5434"
    try:
        module = reload(testsupport)
        assert module.SERVER == OVERRIDE
        assert module.url_for("narrare_v2_test").startswith(OVERRIDE)
    finally:
        _restore(carried_url)
        if carried_port is None:
            environ.pop("NARRE_TEST_DB_PORT", None)
        else:
            environ["NARRE_TEST_DB_PORT"] = carried_port
        reload(testsupport)


def test_the_full_url_wins_over_the_port_override() -> None:
    carried_url = environ.get("NARRE_TEST_DATABASE_URL")
    carried_port = environ.get("NARRE_TEST_DB_PORT")
    environ["NARRE_TEST_DATABASE_URL"] = OVERRIDE
    environ["NARRE_TEST_DB_PORT"] = "5499"
    try:
        module = reload(testsupport)
        assert module.SERVER == OVERRIDE
    finally:
        _restore(carried_url)
        if carried_port is None:
            environ.pop("NARRE_TEST_DB_PORT", None)
        else:
            environ["NARRE_TEST_DB_PORT"] = carried_port
        reload(testsupport)


def test_a_reload_keeps_this_runs_names() -> None:
    """A mid-run reload cannot hand the run a name nobody made.

    ``importlib.reload`` re-executes the module in its own dict: with the
    caches rebound to fresh empties, every by-value importer of
    ``test_database`` — ``app/conftest.py``, the kernel conftest,
    ``test_jobs``'s ``this_run`` — answers a new name no ``ensure_database``
    created (``InvalidCatalogNameError`` at the next connect), or sweeps
    from inside a running loop. Both shapes failed the WP6 gate run on
    2026-11-07: pytest-randomly had moved these reloads ahead of
    ``test_jobs``, and the leaked ``_sweep`` coroutine failed an unrelated
    knowledge test at garbage collection.
    """
    before = testsupport.test_database()
    carried = environ.get("NARRE_TEST_DATABASE_URL")
    try:
        environ["NARRE_TEST_DATABASE_URL"] = OVERRIDE
        reload(testsupport)
    finally:
        _restore(carried)

    assert testsupport.test_database() == before
    # The sessionfinish drop reads this list: a reset here strands the run's
    # database on the server for the next run's sweep to reclaim.
    assert before in testsupport._RUN_DATABASES  # pyright: ignore[reportPrivateUsage]  the drop list is the unit under test


def test_a_reload_keeps_the_refusal_class_identity() -> None:
    """Cached refusal imports still match after a configuration reload."""
    refusal = testsupport.DestructiveTestDatabaseRefused
    direct = DestructiveTestDatabaseRefused
    carried = environ.get("NARRE_TEST_DATABASE_URL")
    try:
        environ["NARRE_TEST_DATABASE_URL"] = OVERRIDE
        module = reload(testsupport)
    finally:
        _restore(carried)

    assert module.DestructiveTestDatabaseRefused is refusal
    assert testsupport.DestructiveTestDatabaseRefused is refusal
    assert refusal is refusals.DestructiveTestDatabaseRefused
    # The real scenario: a function freshly loaded by the reload raises the
    # one class, and both cached import shapes catch it — the module
    # attribute held before the reload and the direct from-import.
    with pytest.raises(refusal):
        module.require_owned_name("narrare_v2_unowned_reload_probe", "reload probe")
    with pytest.raises(direct):
        testsupport.require_owned_name("narrare_v2_unowned_reload_probe", "reload probe")
