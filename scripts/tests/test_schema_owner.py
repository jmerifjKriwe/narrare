"""The session schema owner's proof: creation on demand, deletion at session end.

T2 makes the shared test database's lifetime independent of which conftest a
run happened to import. The plan's oracle runs the two-file ``-k`` selection as
its own child pytest process — ``app`` is collected but every API test is
deselected — and the child creates its database through the repo-root
``schema_owner`` fixture alone. A receipt plugin in the child records the names
it created; the parent queries ``pg_database`` on the same server after the
process ended and before any sweep and asserts those names are gone, while the
parent's own live-owner database in the swept prefix keeps its OID. The other
tests pin the fail-closed reset (``SchemaOwnerNotLoaded`` before any
connection), the primary-error semantics for owner-setup and reset errors, the
read-only ``ensured_prefixes`` signal the session finish reads, and that a
collection-only session opens no connection at all.

The children are real pytest processes against the run's own test server
(``NARRE_TEST_DATABASE_URL``); the parent and each child mint their own
per-process names, so neither adopts the other's database.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from secrets import token_hex
from typing import TYPE_CHECKING, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db import testsupport
from app.kernel.testing.ownership import (
    INTERCEPT_PREAMBLE,
    ROOT,
    drop_observed_database,
    run_child,
    synthetic_child_env,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

ORACLE_SELECTION = [
    "scripts/tests/test_normalize_content.py",
    "app/api/test_operation_execution.py",
    "-k",
    "test_the_write_lands_every_planned_change_and_commits_once",
]

_RECEIPT_PLUGIN = '''"""Receipt plugin: names every database the run created through the guard."""
import json
import os
from pathlib import Path

import app.kernel.db.testsupport as testsupport

_RECEIPT = Path(os.environ["NARRE_T2_RECEIPT"] + "." + str(os.getpid()) + ".jsonl")


def pytest_configure(config):
    original = testsupport.ensure_database

    def spy(database):
        original(database)
        with _RECEIPT.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"name": database}) + "\\n")

    testsupport.ensure_database = spy
'''

_RESET_FAIL_PLUGIN = '''"""Injects a reset failure after the owner created the run's database."""
import app.kernel.db.init as db_init


def pytest_configure(config):
    async def broken(database_url):
        raise RuntimeError("injected reset failure")

    db_init.reset_schema = broken
'''

_NOIO_PLUGIN = (
    '"""Records every database driver attempt the whole session makes."""\n'
    + INTERCEPT_PREAMBLE
    + """
import json
import os
from pathlib import Path


def pytest_sessionfinish(session, exitstatus):
    Path(os.environ["NARRE_T2_NOIO"]).write_text(json.dumps(attempts), encoding="utf-8")
"""
)


def run_pytest(
    tmp_path: Path,
    args: list[str],
    *,
    extra_plugins: Sequence[tuple[str, str]] = (),
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a child pytest process of this repository with the receipt plugin armed."""
    plugins: list[tuple[str, str]] = [("t2_receipt", _RECEIPT_PLUGIN), *extra_plugins]
    for name, source in plugins:
        (tmp_path / (name + ".py")).write_text(source, encoding="utf-8")
    plugin_args = [arg for name, _ in plugins for arg in ("-p", name)]
    env = synthetic_child_env(dict(os.environ))
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), env.get("PYTHONPATH", "")])
    env["NARRE_T2_RECEIPT"] = str(tmp_path / "receipt")
    if env_extra:
        env.update(env_extra)
    return subprocess.run(  # noqa: S603  fixed argv, this interpreter, no shell
        [sys.executable, "-m", "pytest", *plugin_args, *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def created_names(tmp_path: Path) -> set[str]:
    """Every database name the child recorded on its receipts."""
    names: set[str] = set()
    for receipt in sorted(tmp_path.glob("receipt.*.jsonl")):
        for line in receipt.read_text(encoding="utf-8").splitlines():
            if line.strip():
                names.add(cast("str", json.loads(line)["name"]))
    return names


async def _create_live_owner_database(name: str) -> int:
    """Create ``name`` with this process's marker, under the admin name lock.

    The keeper mimics a live foreign process's database in the swept prefix
    without minting through ``test_database()``: its prefix-cached name is
    this process's own shared database, which the oracle must never touch.
    """
    async with testsupport.admin_name_lock(name) as connection:
        # nosemgrep
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
        marker = testsupport._process_marker()  # pyright: ignore[reportPrivateUsage]
        await connection.execute(text(f"COMMENT ON DATABASE \"{name}\" IS '{marker}'"))
        oid = await connection.scalar(
            text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": name}
        )
        if oid is None:
            raise AssertionError(f"missing OID after CREATE DATABASE {name!r}")
        return int(oid)


def _child_payload(completed: subprocess.CompletedProcess[str], marker: str) -> object:
    for line in completed.stdout.splitlines():
        if line.startswith(marker):
            return json.loads(line.removeprefix(marker).strip())
    raise AssertionError(f"no {marker} line in child output: {completed.stdout + completed.stderr}")


async def _database_oids() -> dict[str, int]:
    engine = create_async_engine(testsupport.admin_url("postgres"))
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(text("SELECT datname, oid FROM pg_database"))
            return {str(name): int(oid) for name, oid in rows.fetchall()}
    finally:
        await engine.dispose()


async def _database_oid(name: str) -> int | None:
    engine = create_async_engine(testsupport.admin_url("postgres"))
    try:
        async with engine.connect() as connection:
            scalar = await connection.scalar(
                text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": name}
            )
    finally:
        await engine.dispose()
    return int(scalar) if scalar is not None else None


def test_session_owner_cleans_when_app_conftest_is_not_loaded(tmp_path: Path) -> None:
    """The plan's oracle: the ``-k`` run creates through the root owner alone.

    ``app/conftest.py`` is only collected — its autouse session fixture does
    not apply outside ``app/`` — and the script fixture owns no drop any more:
    the root session finish does. The child's created names are disjoint from
    ``pg_database`` after the process ended and before any sweep; a live-owner
    database in the swept prefix keeps its OID. The keeper is created raw with
    this process's marker under a name of its own: ``test_database()``'s
    prefix-cached name is this process's own shared database, which the oracle
    must never touch — dropping it mid-session unregisters the name and
    removes the database under the session's feet (the regression test pins
    that).
    """
    keeper = f"narrare_v2_test_{token_hex(8)}"
    keeper_oid = asyncio.run(_create_live_owner_database(keeper))
    keeper_removed = False
    try:
        result = run_pytest(tmp_path, ORACLE_SELECTION)
        created = created_names(tmp_path)
        admin = asyncio.run(_database_oids())
    finally:
        # Held in the finally, asserted after the block: a primary error from
        # the oracle stays primary, and a changed-OID leftover keeper becomes
        # this test's own failure instead of waiting for a later sweep.
        keeper_removed = asyncio.run(drop_observed_database(keeper, keeper_oid))
    assert keeper_removed, "keeper cleanup failed: drop_observed_database saw a different OID"
    assert result.returncode == 0, result.stdout + result.stderr
    assert created, "the child recorded no created database name"
    assert set(created) & set(admin) == set()
    assert admin.get(keeper) == keeper_oid


def test_session_owner_cleans_when_app_conftest_is_not_loaded_with_two_workers(
    tmp_path: Path,
) -> None:
    """The same ``-k`` run with ``-n 2``: the active worker's database is the
    root finish's drop and no worker's recorded database survives the run. A
    mint-only worker creates nothing; that it reaches no server at session end
    is pinned by the collection-only test below and holds by code — its
    ``ensured_prefixes`` set is empty, so the finish returns before any drop."""
    result = run_pytest(tmp_path, ["-n", "2", *ORACLE_SELECTION])
    created = created_names(tmp_path)
    admin = asyncio.run(_database_oids())
    assert result.returncode == 0, result.stdout + result.stderr
    assert created, "no worker recorded a created database name"
    assert set(created) & set(admin) == set()


def test_a_reset_without_the_owner_fails_closed_before_any_connection() -> None:
    """With every connection path intercepted, a reset without the owner
    raises ``SchemaOwnerNotLoaded`` and records no attempt."""
    script = (
        INTERCEPT_PREAMBLE
        + """
import asyncio
import json
import os

import app.kernel.db.testsupport as testsupport
from app.kernel.testing import db_fixtures

name = testsupport.test_database()
os.environ["NARRE_DATABASE_URL"] = testsupport.url_for(name)

results = {}
for label, call in (
    ("rebuild_schema", lambda: asyncio.run(db_fixtures.rebuild_schema(name))),
    ("reset_tables", lambda: asyncio.run(db_fixtures.reset_tables())),
):
    try:
        call()
    except Exception as error:
        results[label] = {
            "type": type(error).__name__,
            "owner": type(error).__name__ == "SchemaOwnerNotLoaded",
        }
    else:
        results[label] = {"type": "NO_ERROR", "owner": False}

print("T2_RESULT " + json.dumps(results))
print("T2_IO " + json.dumps(attempts))
"""
    )
    env = {
        **os.environ,
        "NARRE_TEST_DATABASE_URL": "postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9",
        "NARRE_DATABASE_URL": (
            "postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9/"
            "sentinel_t2_owner_0123456789abcdef"
        ),
    }
    env.pop("NARRE_E2E_ATTACH", None)
    completed = run_child(script, env)
    results = cast("dict[str, dict[str, object]]", _child_payload(completed, "T2_RESULT"))
    assert results, "the child reported no reset results"
    for label, result in results.items():
        assert result["owner"], f"{label}: {result}"
    assert _child_payload(completed, "T2_IO") == []


def test_an_owner_setup_error_stays_the_primary_error(tmp_path: Path) -> None:
    """A dead server turns the owner fixture's ensure into the run's error:
    the original connection failure stays visible as the primary error, the
    session finish adds no second failure, and nothing was created."""
    result = run_pytest(
        tmp_path,
        ["scripts/tests/test_normalize_content.py", *ORACLE_SELECTION[2:]],
        env_extra={
            "NARRE_TEST_DATABASE_URL": "postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9",
        },
    )
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "sentinel.invalid" in combined
    assert "INTERNALERROR" not in combined
    assert "SchemaOwnerNotLoaded" not in combined
    assert not created_names(tmp_path)


def test_a_reset_error_stays_primary_and_the_finish_still_drops(tmp_path: Path) -> None:
    """A reset error mid-session keeps the primary error visible; the root
    session finish still drops the created database afterwards. A failing drop
    would be reported beside it (``drop_run_databases``' per-name stderr), not
    replace the primary."""
    result = run_pytest(
        tmp_path,
        ["scripts/tests/test_normalize_content.py", *ORACLE_SELECTION[2:]],
        extra_plugins=[("t2_reset_fail", _RESET_FAIL_PLUGIN)],
    )
    created = created_names(tmp_path)
    admin = asyncio.run(_database_oids())
    combined = result.stdout + result.stderr
    assert result.returncode != 0
    assert "injected reset failure" in combined
    assert "INTERNALERROR" not in combined
    assert created, "the child created nothing, so the drop contract is unproven"
    assert set(created) & set(admin) == set()


def test_a_collection_only_session_touches_no_server(tmp_path: Path) -> None:
    """Collection-only: conftests import and names are minted, nothing is
    ensured — the session finish must not open a connection to drop names
    nobody created (the lifetime is creation, not import)."""
    result = run_pytest(
        tmp_path,
        ["--collect-only", "-q", "app/api/test_operation_execution.py"],
        extra_plugins=[("t2_noio", _NOIO_PLUGIN)],
        env_extra={
            "NARRE_T2_NOIO": str(tmp_path / "noio.json"),
            "NARRE_TEST_DATABASE_URL": "postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9",
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert not created_names(tmp_path)
    attempts = json.loads((tmp_path / "noio.json").read_text(encoding="utf-8"))
    assert attempts == []


def test_ensured_prefixes_reports_what_ensure_database_reached() -> None:
    """The session finish's read-only signal: empty until this process ran
    ``ensure_database``, then it carries the prefix — a drop does not unreach
    it, so a later session finish still drops what registration remains."""
    script = """
import json

from app.kernel.db import testsupport

before = sorted(testsupport.ensured_prefixes())
name = testsupport.test_database("narrare_v2_schema_owner_probe")
testsupport.ensure_database(name)
after = sorted(testsupport.ensured_prefixes())
testsupport.drop_database(name)
print(
    "T2_SWEPT "
    + json.dumps(
        {
            "before": before,
            "prefix": "narrare_v2_schema_owner_probe",
            "after": after,
            "name": name,
        }
    )
)
"""
    completed = run_child(script, {**os.environ, "NARRE_E2E_ATTACH": ""})
    payload = cast("dict[str, object]", _child_payload(completed, "T2_SWEPT"))
    assert payload["before"] == []
    assert payload["after"] == ["narrare_v2_schema_owner_probe"]
    # The child dropped its own database; the assertion is limited to that
    # exact name — another process's database under the same probe prefix is
    # none of this run's business (live owners keep their databases).
    child_name = cast("str", payload["name"])
    assert child_name.startswith("narrare_v2_schema_owner_probe_")
    assert child_name not in asyncio.run(_database_oids())


def test_the_owner_refuses_attach_before_any_connection() -> None:
    """Under ``NARRE_E2E_ATTACH`` the owner refuses with T1's refusal before
    any connection: the interception records no attempt and this process has
    ensured no prefix, so nothing is registered and nothing can drop later."""
    script = (
        INTERCEPT_PREAMBLE
        + """
import json

import app.kernel.db.testsupport as testsupport
import conftest

try:
    conftest.schema_owner.__wrapped__()
except Exception as error:
    result = {
        "type": type(error).__name__,
        "attach": type(error).__name__ == "DestructiveTestDatabaseRefused",
    }
else:
    result = {"type": "NO_ERROR", "attach": False}

print("T2_ATTACH " + json.dumps(result))
print("T2_NOIO " + json.dumps(attempts))
print("T2_ENSURED " + json.dumps(sorted(testsupport.ensured_prefixes())))
"""
    )
    env = {
        **os.environ,
        "NARRE_E2E_ATTACH": "http://sentinel.invalid:9",
        "NARRE_DATABASE_URL": (
            "postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9/"
            "sentinel_attached_0123456789abcdef"
        ),
        "NARRE_TEST_DATABASE_URL": "postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9",
    }
    completed = run_child(script, env)
    result = cast("dict[str, object]", _child_payload(completed, "T2_ATTACH"))
    assert result == {"type": "DestructiveTestDatabaseRefused", "attach": True}
    assert _child_payload(completed, "T2_NOIO") == []
    assert _child_payload(completed, "T2_ENSURED") == []


def test_the_cleanup_oracle_keeps_this_process_database(tmp_path: Path) -> None:
    """The cleanup oracle's keeper must be a name of its own, never the
    prefix-cached name this process's schema owner created and registered:
    the old keeper reused ``test_database()``'s cached name, so its finally
    dropped and unregistered the session's own shared database mid-run — and
    every later reset in that process refused or found no database (CI job
    164851389758, gw1: 150 errors after the oracle ran). Running the cleanup
    oracle in this process must leave this process's database intact."""
    # The prefix-cached shared database of this process: ``app/conftest.py`` minted
    # it when it loads; in a scripts-only worker this call mints it here.
    shared = testsupport.test_database()
    testsupport.ensure_database(shared)  # what the session schema owner did
    oid_before = asyncio.run(_database_oid(shared))
    assert oid_before is not None
    test_session_owner_cleans_when_app_conftest_is_not_loaded(tmp_path)
    # The oracle cleaned only its own child's database; this process's shared
    # database must still exist and stay registered for reset_tables. This
    # test drops nothing: in a mixed worker the shared database belongs to the
    # session (the root session finish removes it at the end), and a drop here
    # would recreate exactly the leak this test pins.
    assert testsupport.is_run_database(shared)
    assert asyncio.run(_database_oid(shared)) == oid_before
