"""Destructive test SQL is bounded to databases this test process owns.

The proof has two layers: a separate process intercepts every connection path
before any destructive entry can reach a database (no real DSN, no SQL mock),
and an isolated PostgreSQL server exercises the refusal, marker, lock and
sweep contracts on real databases.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import socket
import subprocess
import sys
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from secrets import token_hex
from typing import TYPE_CHECKING, TypedDict, cast

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from app.kernel.db import init as db_init
from app.kernel.db import testsupport
from app.kernel.db.testsupport import DestructiveTestDatabaseRefused
from app.kernel.testing import db_rows
from app.kernel.testing import fixtures as testing_fixtures
from app.kernel.testing import stack as stack_support
from app.kernel.testing.ownership import INTERCEPT_PREAMBLE as _INTERCEPT_PREAMBLE
from app.kernel.testing.ownership import create_observed_database as _create_observed_database
from app.kernel.testing.ownership import drop_observed_database as _drop_observed_database
from app.kernel.testing.ownership import quoted as _quoted
from app.kernel.testing.ownership import run_child as _run_child
from app.kernel.testing.ownership import sentinel_rows as _sentinel_rows
from app.kernel.testing.ownership import synthetic_child_env as _synthetic_child_env
from app.kernel.testing.ownership import unregistered_scratch_db as unregistered_scratch_db

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator, Callable

ROOT = Path(__file__).resolve().parents[4]


def _boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def _dead_pid() -> int:
    dead = subprocess.Popen(["/bin/sleep", "60"])
    dead.kill()
    dead.wait()
    return dead.pid


def _parse_child_result(completed: subprocess.CompletedProcess[str]) -> dict[str, object]:
    for line in reversed(completed.stdout.splitlines()):
        if line.startswith("T1_RESULT "):
            payload = json.loads(line[len("T1_RESULT ") :])
            assert isinstance(payload, dict)
            return cast("dict[str, object]", payload)
    raise AssertionError(f"no T1_RESULT line in:\n{completed.stdout}\n{completed.stderr}")


async def _admin_execute(statement: str) -> None:
    engine = create_async_engine(testsupport.admin_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.execute(text(statement))
    finally:
        await engine.dispose()


async def _observe_database(name: str) -> tuple[int, str | None] | None:
    engine = create_async_engine(testsupport.admin_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        "SELECT oid, shobj_description(oid, 'pg_database')"
                        " FROM pg_database WHERE datname = :name"
                    ),
                    {"name": name},
                )
            ).one_or_none()
            if row is None:
                return None
            return int(row[0]), row[1]
    finally:
        await engine.dispose()


def _forget_registration(name: str) -> None:
    testsupport._unregister(name)  # pyright: ignore[reportPrivateUsage]


async def _release_owned_databases(
    targets: list[tuple[str, tuple[int, str | None] | None]],
) -> None:
    """Drop this test's own databases and settle every registration.

    Each target carries the OID observed while the test ran. A target whose
    observation failed carries None, and the guarded primitive then decides:
    it refuses anything this process does not own, so it can only ever remove
    this run's own database. Only confirmed absence settles a registration.
    Cleanup errors are attached as notes to the in-flight error, or raised
    when none exists.
    """
    errors: list[Exception] = []
    for name, observed in targets:
        try:
            if observed is not None:
                if not await _drop_observed_database(name, observed[0]):
                    # Keep the registration, but the session drop knows only
                    # the marker and could delete a same-marker replacement.
                    pending = testsupport._RUN_DATABASES  # pyright: ignore[reportPrivateUsage]
                    pending[:] = [target for target in pending if target != name]
                    raise DestructiveTestDatabaseRefused(
                        f"cleanup refused {name!r}: OID changed from {observed[0]}"
                    )
            else:
                await asyncio.to_thread(testsupport.drop_database, name)
        except Exception as error:
            errors.append(error)
            continue
        _forget_registration(name)
    if not errors:
        return
    primary_error = sys.exc_info()[1]
    if primary_error is not None:
        for error in errors:
            primary_error.add_note(f"cleanup failed: {error!r}")
    elif len(errors) == 1:
        raise errors[0]
    else:
        raise ExceptionGroup("ownership test cleanup failed", errors)


async def _database_exists(name: str) -> bool:
    engine = create_async_engine(testsupport.admin_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            found = await connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
            )
            return found is not None
    finally:
        await engine.dispose()


async def _database_marker(name: str) -> str | None:
    engine = create_async_engine(testsupport.admin_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            return await connection.scalar(
                text(
                    "SELECT shobj_description(oid, 'pg_database')"
                    " FROM pg_database WHERE datname = :name"
                ),
                {"name": name},
            )
    finally:
        await engine.dispose()


async def _mark(name: str, *, host: str, boot: str, pid: int) -> None:
    async with testsupport.admin_name_lock(name) as connection:
        # nosemgrep
        await connection.execute(
            text(
                f"COMMENT ON DATABASE {_quoted(name)} IS"
                f" 'narrare-run host={host} boot={boot} pid={pid}'"
            )
        )


async def _probe_rows(name: str) -> list[tuple[int, ...]]:
    engine = create_async_engine(testsupport.url_for(name))
    try:
        async with engine.connect() as connection:
            result = await connection.execute(text("SELECT id FROM reset_probe ORDER BY id"))
            return [tuple(row) for row in result.fetchall()]
    finally:
        await engine.dispose()


async def _seed_probe(name: str) -> None:
    engine = create_async_engine(testsupport.url_for(name))
    try:
        async with engine.begin() as connection:
            await connection.execute(text("CREATE TABLE reset_probe (id integer)"))
            await connection.execute(text("INSERT INTO reset_probe (id) VALUES (42)"))
    finally:
        await engine.dispose()


class _Waiter(TypedDict):
    pid: int
    classid: int
    objid: int
    objsubid: int
    mode: str
    database: str
    application_name: str


def _lock_key_parts(name: str) -> tuple[int, int]:
    key = testsupport._name_lock_key(name)  # pyright: ignore[reportPrivateUsage]
    return (key >> 32) & 0xFFFFFFFF, key & 0xFFFFFFFF


async def _wait_for_named_waiter(
    child: subprocess.Popen[str], name: str, application_name: str
) -> _Waiter:
    classid, objid = _lock_key_parts(name)
    engine = create_async_engine(testsupport.admin_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            while True:
                if child.poll() is not None:
                    raise AssertionError(
                        "competing process exited before waiting on the exact name lock"
                    )
                row = (
                    await connection.execute(
                        text(
                            "SELECT l.pid, l.classid, l.objid, l.objsubid, l.mode,"
                            " d.datname, a.application_name"
                            " FROM pg_locks l"
                            " JOIN pg_database d ON d.oid = l.database"
                            " JOIN pg_stat_activity a ON a.pid = l.pid"
                            " WHERE l.locktype = 'advisory' AND NOT l.granted"
                            " AND l.classid = :classid AND l.objid = :objid"
                            " AND l.objsubid = 1 AND l.mode = 'ExclusiveLock'"
                            " AND d.datname = 'postgres'"
                            " AND a.application_name = :application_name"
                            " AND a.wait_event_type = 'Lock' AND a.wait_event = 'advisory'"
                        ),
                        {
                            "classid": classid,
                            "objid": objid,
                            "application_name": application_name,
                        },
                    )
                ).one_or_none()
                if row is not None:
                    return _Waiter(
                        pid=int(row[0]),
                        classid=int(row[1]),
                        objid=int(row[2]),
                        objsubid=int(row[3]),
                        mode=str(row[4]),
                        database=str(row[5]),
                        application_name=str(row[6]),
                    )
    finally:
        await engine.dispose()


async def _wait_for_advisory_waiter(child: subprocess.Popen[str], name: str) -> _Waiter:
    waiter = await _wait_for_named_waiter(child, name, f"t1-lock-{child.pid}")
    assert waiter["pid"] > 0
    assert (waiter["classid"], waiter["objid"]) == _lock_key_parts(name)
    assert waiter["database"] == "postgres"
    assert waiter["mode"] == "ExclusiveLock"
    assert waiter["application_name"] == f"t1-lock-{child.pid}"
    return waiter


def _spawn_child(script: str, env: dict[str, str]) -> subprocess.Popen[str]:
    return subprocess.Popen(  # noqa: S603  fixed argv, this interpreter, no shell
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=_synthetic_child_env(env),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _read_child_line(child: subprocess.Popen[str]) -> dict[str, object]:
    assert child.stdout is not None
    while True:
        line = child.stdout.readline()
        if not line:
            stderr = child.stderr.read() if child.stderr is not None else ""
            raise AssertionError(f"child exited before T1_RESULT line: {stderr}")
        if line.startswith("T1_RESULT "):
            payload = json.loads(line[len("T1_RESULT ") :])
            assert isinstance(payload, dict)
            return cast("dict[str, object]", payload)


def _send_child(child: subprocess.Popen[str], line: str) -> None:
    assert child.stdin is not None
    child.stdin.write(line + "\n")
    child.stdin.flush()


def _finish_child(child: subprocess.Popen[str]) -> str:
    _, stderr = child.communicate(timeout=30)
    assert child.returncode == 0, stderr
    return stderr


@pytest.fixture
async def owned_database() -> AsyncIterator[str]:
    name = testsupport.test_database(f"narrare_v2_owned_{token_hex(3)}")
    await asyncio.to_thread(testsupport.ensure_database, name)
    observed: tuple[int, str | None] | None = None
    try:
        observed = await _observe_database(name)
        assert observed is not None
        yield name
    finally:
        await _release_owned_databases([(name, observed)])


def test_attach_refusals_precede_any_database_io() -> None:
    script = (
        _INTERCEPT_PREAMBLE
        + """
import asyncio
import app.kernel.db.testsupport as testsupport
from app.kernel.db import init as db_init
from app.kernel.testing import db_fixtures, db_rows, fixtures, stack

name = testsupport.test_database()
url = testsupport.url_for(name)
# The attached database name is locally registered and shaped so only the
# attach refusal stands between each entry and its connection attempt.
testsupport._NAMES["sentinel_local"] = name
testsupport._MINTED[name] = "sentinel_local"
testsupport._RUN_DATABASES.append(name)

class ApiStub:
    def poll(self):
        return None

built = stack.Stack(
    environment={"NARRE_DATABASE_URL": url},
    api=ApiStub(),
    web=None,
    database=name,
    seed_user=False,
)

entries = [
    ("ensure_database", lambda: testsupport.ensure_database(name)),
    ("_ensure", lambda: asyncio.run(testsupport._ensure(name))),
    ("drop_database", lambda: testsupport.drop_database(name)),
    ("_drop", lambda: asyncio.run(testsupport._drop(name))),
    ("drop_run_databases", lambda: testsupport.drop_run_databases()),
    ("sweep", lambda: testsupport.sweep("narrare_v2_attach_probe")),
    ("_sweep", lambda: asyncio.run(testsupport._sweep("narrare_v2_attach_probe"))),
    ("drop_every_table", lambda: asyncio.run(testsupport.drop_every_table(url))),
    ("reset_schema", lambda: asyncio.run(db_init.reset_schema(url))),
    ("db_rows.reset", lambda: db_rows.reset(name)),
    ("db_fixtures.reset_tables", lambda: asyncio.run(db_fixtures.reset_tables())),
    ("Stack._prepare", lambda: stack._prepare(name, False)),
    ("Stack._reset", lambda: asyncio.run(stack._reset(name, False))),
    ("Stack._reset_cached_stack", lambda: stack._reset_cached_stack(name, False)),
    ("Stack._terminate_other_backends", lambda: asyncio.run(stack._terminate_other_backends(name))),
    ("Stack.reset_database", lambda: built.reset_database()),
    ("install_empty", lambda: fixtures.install_empty(built)),
]

results = {}
for label, entry in entries:
    try:
        entry()
    except Exception as error:
        results[label] = {
            "type": type(error).__name__,
            "is_target_refusal": type(error).__name__ == "DestructiveTestDatabaseRefused",
        }
    else:
        results[label] = {"type": "NO_ERROR", "is_target_refusal": False}

print("T1_RESULT " + json.dumps({"results": results, "io_attempts": attempts}))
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
    env.pop("NARRE_TEST_DB_PORT", None)
    completed = _run_child(script, env)
    payload = _parse_child_result(completed)
    assert payload["io_attempts"] == []
    results = cast("dict[str, dict[str, object]]", payload["results"])
    for label, result in results.items():
        assert result["is_target_refusal"], f"{label}: {result}"


@pytest.mark.parametrize(
    "name",
    ["unregistered_scratch_0123456789abcdef", "unregistered_scratch_12345678"],
    ids=["shaped-unregistered", "malformed"],
)
def test_unregistered_refusals_precede_any_database_io(name: str) -> None:
    script = (
        _INTERCEPT_PREAMBLE
        + """
import asyncio
import app.kernel.db.testsupport as testsupport
from app.kernel.db import init as db_init
from app.kernel.testing import db_fixtures, db_rows, fixtures, stack

name = __NAME__
url = testsupport.url_for(name)

class ApiStub:
    def poll(self):
        return None

built = stack.Stack(
    environment={"NARRE_DATABASE_URL": url},
    api=ApiStub(),
    web=None,
    database=name,
    seed_user=False,
)

entries = [
    ("ensure_database", lambda: testsupport.ensure_database(name)),
    ("_ensure", lambda: asyncio.run(testsupport._ensure(name))),
    ("drop_database", lambda: testsupport.drop_database(name)),
    ("_drop", lambda: asyncio.run(testsupport._drop(name))),
    ("drop_every_table", lambda: asyncio.run(testsupport.drop_every_table(url))),
    ("reset_schema", lambda: asyncio.run(db_init.reset_schema(url))),
    ("db_rows.reset", lambda: db_rows.reset(name)),
    ("db_fixtures.reset_tables", lambda: asyncio.run(db_fixtures.reset_tables())),
    ("Stack._prepare", lambda: stack._prepare(name, False)),
    ("Stack._reset", lambda: asyncio.run(stack._reset(name, False))),
    ("Stack._reset_cached_stack", lambda: stack._reset_cached_stack(name, False)),
    ("Stack._terminate_other_backends", lambda: asyncio.run(stack._terminate_other_backends(name))),
    ("Stack.reset_database", lambda: built.reset_database()),
    ("install_empty", lambda: fixtures.install_empty(built)),
]

results = {}
for label, entry in entries:
    try:
        entry()
    except Exception as error:
        results[label] = {
            "type": type(error).__name__,
            "is_target_refusal": type(error).__name__ == "DestructiveTestDatabaseRefused",
        }
    else:
        results[label] = {"type": "NO_ERROR", "is_target_refusal": False}

print("T1_RESULT " + json.dumps({"results": results, "io_attempts": attempts}))
""".replace("__NAME__", repr(name))
    )
    env = {
        **os.environ,
        "NARRE_TEST_DATABASE_URL": "postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9",
        "NARRE_DATABASE_URL": (f"postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9/{name}"),
    }
    env.pop("NARRE_E2E_ATTACH", None)
    env.pop("NARRE_TEST_DB_PORT", None)
    completed = _run_child(script, env)
    payload = _parse_child_result(completed)
    assert payload["io_attempts"] == []
    results = cast("dict[str, dict[str, object]]", payload["results"])
    for label, result in results.items():
        assert result["is_target_refusal"], f"{label}: {result}"


def test_malformed_registered_name_refuses_by_shape_before_any_io() -> None:
    script = (
        _INTERCEPT_PREAMBLE
        + """
import asyncio
import app.kernel.db.testsupport as testsupport
from app.kernel.db import init as db_init
from app.kernel.testing import db_rows, stack

name = "malformed_registered_12345678"
testsupport._NAMES["malformed_local"] = name
testsupport._MINTED[name] = "malformed_local"
testsupport._RUN_DATABASES.append(name)
url = testsupport.url_for(name)

class ApiStub:
    def poll(self):
        return None

built = stack.Stack(
    environment={"NARRE_DATABASE_URL": url},
    api=ApiStub(),
    web=None,
    database=name,
    seed_user=False,
)

entries = [
    ("ensure_database", lambda: testsupport.ensure_database(name)),
    ("_ensure", lambda: asyncio.run(testsupport._ensure(name))),
    ("drop_database", lambda: testsupport.drop_database(name)),
    ("_drop", lambda: asyncio.run(testsupport._drop(name))),
    ("drop_every_table", lambda: asyncio.run(testsupport.drop_every_table(url))),
    ("reset_schema", lambda: asyncio.run(db_init.reset_schema(url))),
    ("db_rows.reset", lambda: db_rows.reset(name)),
    ("Stack._prepare", lambda: stack._prepare(name, False)),
    ("Stack._reset", lambda: asyncio.run(stack._reset(name, False))),
    ("Stack._reset_cached_stack", lambda: stack._reset_cached_stack(name, False)),
    ("Stack._terminate_other_backends", lambda: asyncio.run(stack._terminate_other_backends(name))),
    ("Stack.reset_database", lambda: built.reset_database()),
]

results = {}
for label, entry in entries:
    try:
        entry()
    except Exception as error:
        results[label] = {
            "type": type(error).__name__,
            "is_target_refusal": type(error).__name__ == "DestructiveTestDatabaseRefused",
        }
    else:
        results[label] = {"type": "NO_ERROR", "is_target_refusal": False}

print("T1_RESULT " + json.dumps({"results": results, "io_attempts": attempts}))
"""
    )
    env = {
        **os.environ,
        "NARRE_TEST_DATABASE_URL": "postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9",
        "NARRE_DATABASE_URL": (
            "postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9/"
            "malformed_registered_12345678"
        ),
    }
    env.pop("NARRE_E2E_ATTACH", None)
    env.pop("NARRE_TEST_DB_PORT", None)
    completed = _run_child(script, env)
    payload = _parse_child_result(completed)
    assert payload["io_attempts"] == []
    results = cast("dict[str, dict[str, object]]", payload["results"])
    for label, result in results.items():
        assert result["is_target_refusal"], f"{label}: {result}"


async def test_each_destructive_entry_refuses_unregistered_scratch(
    unregistered_scratch_db: str,
) -> None:
    name = unregistered_scratch_db

    class ApiStub:
        def poll(self) -> None:
            return None

    built = stack_support.Stack(
        environment={"NARRE_DATABASE_URL": testsupport.url_for(name)},
        api=ApiStub(),  # pyright: ignore[reportArgumentType]
        web=None,
        database=name,
        seed_user=False,
    )

    entries: list[tuple[str, Callable[[], object]]] = [
        ("ensure_database", lambda: testsupport.ensure_database(name)),
        ("_ensure", lambda: testsupport._ensure(name)),  # pyright: ignore[reportPrivateUsage]
        ("drop_database", lambda: testsupport.drop_database(name)),
        ("_drop", lambda: testsupport._drop(name)),  # pyright: ignore[reportPrivateUsage]
        (
            "drop_every_table",
            lambda: testsupport.drop_every_table(testsupport.url_for(name)),
        ),
        ("reset_schema", lambda: db_init.reset_schema(testsupport.url_for(name))),
        ("db_rows.reset", lambda: db_rows.reset(name)),
        ("Stack._prepare", lambda: stack_support._prepare(name, False)),  # pyright: ignore[reportPrivateUsage]
        ("Stack._reset", lambda: stack_support._reset(name, False)),  # pyright: ignore[reportPrivateUsage]
        (
            "Stack._reset_cached_stack",
            lambda: stack_support._reset_cached_stack(name, False),  # pyright: ignore[reportPrivateUsage]
        ),
        (
            "Stack._terminate_other_backends",
            lambda: stack_support._terminate_other_backends(name),  # pyright: ignore[reportPrivateUsage]
        ),
        ("Stack.reset_database", built.reset_database),
        ("install_empty", lambda: testing_fixtures.install_empty(built)),
    ]
    for label, entry in entries:
        with pytest.raises(DestructiveTestDatabaseRefused, match=r"not minted|refused"):
            result = entry()
            if inspect.isawaitable(result):
                await result
        assert await _sentinel_rows(name) == [("keep",)], label


async def test_reset_tables_refuses_unregistered_session_database(
    unregistered_scratch_db: str,
) -> None:
    name = unregistered_scratch_db
    script = """
import asyncio
from app.kernel.db import testsupport
from app.kernel.testing import db_fixtures

try:
    asyncio.run(db_fixtures.reset_tables())
except Exception as error:
    print("RESULT", type(error).__name__)
else:
    print("RESULT NO_ERROR")
"""
    env = {
        **os.environ,
        "NARRE_DATABASE_URL": testsupport.url_for(name),
    }
    env.pop("NARRE_E2E_ATTACH", None)
    completed = _run_child(script, env)
    assert "RESULT DestructiveTestDatabaseRefused" in completed.stdout
    assert await _sentinel_rows(name) == [("keep",)]


async def test_mapping_between_owned_and_unregistered_databases(
    owned_database: str, unregistered_scratch_db: str
) -> None:
    owned = owned_database
    scratch = unregistered_scratch_db
    await _seed_probe(owned)
    owned_engine = create_async_engine(testsupport.url_for(owned))
    try:
        scratch_engine = create_async_engine(testsupport.url_for(scratch))
        try:
            async with (
                owned_engine.connect() as owned_connection,
                scratch_engine.connect() as scratch_connection,
            ):
                await testsupport.verify_registered_target(
                    owned_connection, owned, "the mapping proof"
                )
                with pytest.raises(DestructiveTestDatabaseRefused):
                    await testsupport.verify_registered_target(
                        owned_connection, scratch, "the mapping proof"
                    )
                with pytest.raises(DestructiveTestDatabaseRefused):
                    await testsupport.verify_registered_target(
                        scratch_connection, owned, "the mapping proof"
                    )
                with pytest.raises(DestructiveTestDatabaseRefused):
                    await testsupport.verify_registered_target(
                        scratch_connection, scratch, "the mapping proof"
                    )
        finally:
            await scratch_engine.dispose()
    finally:
        await owned_engine.dispose()

    with pytest.raises(DestructiveTestDatabaseRefused):
        await testsupport.drop_every_table(testsupport.url_for(scratch))
    assert await _sentinel_rows(scratch) == [("keep",)]

    await testsupport.drop_every_table(testsupport.url_for(owned))
    await _seed_probe(owned)
    await asyncio.to_thread(db_rows.reset, owned)
    assert await _probe_rows(owned) == []
    assert await _sentinel_rows(scratch) == [("keep",)]

    await db_init.reset_schema(testsupport.url_for(owned))
    assert await _sentinel_rows(scratch) == [("keep",)]


async def test_reset_tables_resets_owned_database_and_seeds_local_user(
    unregistered_scratch_db: str,
    schema_owner: None,
) -> None:
    """The parent asks the repo-root owner for its own shared database first:
    the child must reset its own ``reset_tables``-prefix database, and the
    parent's default database is the observation target the check reads (T2
    made creation on demand)."""
    script = """
import asyncio
import json
import os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db import testsupport

name = testsupport.test_database("narrare_v2_reset_tables")
url = testsupport.url_for(name)
os.environ["NARRE_DATABASE_URL"] = url
testsupport.ensure_database(name)

try:
    from app.kernel.auth import LOCAL_USER_ID
    from app.kernel.contracts.models import User
    from app.kernel.db import init as db_init
    from app.kernel.db import session as db_session
    from app.kernel.testing import db_fixtures

    # The child proves the positive reset against its own owned database, so
    # it plays the repo-root schema_owner's part and activates the owner the
    # reset requires (T2).
    db_fixtures.activate_schema_owner()

    async def run():
        await db_init.reset_schema(url)
        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                await connection.execute(text("CREATE TABLE reset_probe (id integer)"))
                await connection.execute(text("INSERT INTO reset_probe (id) VALUES (42)"))
        finally:
            await engine.dispose()
        await db_fixtures.reset_tables()
        async with db_session.Session() as session:
            probe = await session.scalar(text("SELECT count(*) FROM reset_probe"))
            user = await session.get(User, LOCAL_USER_ID)
            return {"probe_count": int(probe or 0), "user": user is not None}

    result = asyncio.run(run())
    print("T1_RESULT " + json.dumps(result))
finally:
    testsupport.drop_database(name)
"""
    env = {**os.environ}
    env.pop("NARRE_E2E_ATTACH", None)
    completed = _run_child(script, env)
    assert _parse_child_result(completed) == {"probe_count": 0, "user": True}
    assert await _sentinel_rows(unregistered_scratch_db) == [("keep",)]
    default = testsupport.test_database()
    default_engine = create_async_engine(testsupport.url_for(default))
    try:
        async with default_engine.connect() as connection:
            assert await connection.scalar(text("SELECT to_regclass('public.reset_probe')")) is None
    finally:
        await default_engine.dispose()


async def test_stack_reset_database_positive_on_owned_database(
    unregistered_scratch_db: str,
) -> None:
    owned = testsupport.test_database(f"narrare_v2_stack_reset_{token_hex(3)}")
    await asyncio.to_thread(testsupport.ensure_database, owned)
    try:
        await db_init.reset_schema(testsupport.url_for(owned))
        await _seed_probe(owned)

        class ApiStub:
            def poll(self) -> None:
                return None

        built = stack_support.Stack(
            environment={"NARRE_DATABASE_URL": testsupport.url_for(owned)},
            api=ApiStub(),  # pyright: ignore[reportArgumentType]
            web=None,
            database=owned,
            seed_user=False,
        )
        built.reset_database()
        assert await _probe_rows(owned) == []
        assert await _sentinel_rows(unregistered_scratch_db) == [("keep",)]
    finally:
        with suppress(Exception):
            await asyncio.to_thread(testsupport.drop_database, owned)


async def test_drop_database_needs_no_target_connection_and_unregisters_on_success() -> None:
    owned = testsupport.test_database(f"narrare_v2_drop_target_{token_hex(3)}")
    await asyncio.to_thread(testsupport.ensure_database, owned)
    observed: tuple[int, str | None] | None = None
    try:
        observed = await _observe_database(owned)
        assert observed is not None
        # A target session would fail to connect while ALLOW_CONNECTIONS is off;
        # the drop still succeeds through the admin database only.
        await _admin_execute(f"ALTER DATABASE {_quoted(owned)} WITH ALLOW_CONNECTIONS false")
        await asyncio.to_thread(testsupport.drop_database, owned)
        assert await _database_exists(owned) is False
        assert testsupport.is_run_database(owned) is False
    finally:
        await _release_owned_databases([(owned, observed)])


async def test_drop_then_ensure_recreates_the_same_minted_name() -> None:
    owned = testsupport.test_database(f"narrare_v2_recreate_{token_hex(3)}")
    await asyncio.to_thread(testsupport.ensure_database, owned)
    try:
        await asyncio.to_thread(testsupport.drop_database, owned)
        assert testsupport.is_run_database(owned) is False
        await asyncio.to_thread(testsupport.ensure_database, owned)
        assert testsupport.is_run_database(owned) is True
        assert await _database_exists(owned) is True
    finally:
        observed = await _observe_database(owned)
        if observed is not None:
            await _drop_observed_database(owned, observed[0])
        _forget_registration(owned)


async def test_ensure_database_refuses_existing_unmarked_name_without_registering() -> None:
    minted = testsupport.test_database(f"narrare_v2_unmarked_{token_hex(3)}")
    oid = await _create_observed_database(minted)
    try:
        with pytest.raises(DestructiveTestDatabaseRefused):
            await asyncio.to_thread(testsupport.ensure_database, minted)
        assert await _database_marker(minted) is None
        assert testsupport.is_run_database(minted) is False
    finally:
        await _drop_observed_database(minted, oid)
        _forget_registration(minted)


async def test_ensure_database_refusal_after_drop_does_not_reregister_unmarked_name() -> None:
    minted = testsupport.test_database(f"narrare_v2_readopt_{token_hex(3)}")
    await asyncio.to_thread(testsupport.ensure_database, minted)
    try:
        await asyncio.to_thread(testsupport.drop_database, minted)
        await _create_observed_database(minted)
        with pytest.raises(DestructiveTestDatabaseRefused):
            await asyncio.to_thread(testsupport.ensure_database, minted)
        assert await _database_marker(minted) is None
        assert testsupport.is_run_database(minted) is False
    finally:
        try:
            observed = await _observe_database(minted)
            if observed is not None:
                await _drop_observed_database(minted, observed[0])
        finally:
            _forget_registration(minted)


async def test_ensure_database_is_idempotent_for_own_marker() -> None:
    owned = testsupport.test_database(f"narrare_v2_idempotent_{token_hex(3)}")
    await asyncio.to_thread(testsupport.ensure_database, owned)
    observed: tuple[int, str | None] | None = None
    try:
        observed = await _observe_database(owned)
        assert observed is not None
        marker = f"narrare-run host={socket.gethostname()} boot={_boot_id()} pid={os.getpid()}"
        assert observed[1] == marker
        await asyncio.to_thread(testsupport.ensure_database, owned)
        second = await _observe_database(owned)
        assert second == observed
    finally:
        await _release_owned_databases([(owned, observed)])


async def test_ensure_preserves_existing_registration_when_admin_fails_before_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owned = testsupport.test_database(f"narrare_v2_keepreg_{token_hex(3)}")
    await asyncio.to_thread(testsupport.ensure_database, owned)
    original_identity = testsupport._database_identity  # pyright: ignore[reportPrivateUsage]
    observed: tuple[int, str | None] | None = None
    try:
        observed = await _observe_database(owned)
        assert observed is not None

        async def fail_identity(
            connection: AsyncConnection, name: str
        ) -> tuple[int, str | None] | None:
            raise RuntimeError("admin connection lost before ownership read")

        monkeypatch.setattr(testsupport, "_database_identity", fail_identity)
        with pytest.raises(RuntimeError, match="admin connection lost before ownership read"):
            await asyncio.to_thread(testsupport.ensure_database, owned)
        assert testsupport.is_run_database(owned) is True
        assert owned in testsupport._RUN_DATABASES  # pyright: ignore[reportPrivateUsage]
    finally:
        monkeypatch.setattr(testsupport, "_database_identity", original_identity)
        await _release_owned_databases([(owned, observed)])


async def test_drop_run_databases_reports_refusal_and_continues() -> None:
    pending = testsupport._RUN_DATABASES  # pyright: ignore[reportPrivateUsage]
    recorded = pending.copy()
    first = testsupport.test_database(f"narrare_v2_dropfirst_{token_hex(3)}")
    second = testsupport.test_database(f"narrare_v2_dropsecond_{token_hex(3)}")
    first_observed: tuple[int, str | None] | None = None
    second_observed: tuple[int, str | None] | None = None
    try:
        await asyncio.to_thread(testsupport.ensure_database, first)
        await asyncio.to_thread(testsupport.ensure_database, second)
        first_observed = await _observe_database(first)
        second_observed = await _observe_database(second)
        assert first_observed is not None and second_observed is not None
        await _mark(first, host="foreign-host.example", boot="foreign-boot", pid=os.getpid())
        pending[:] = [first, second]
        await asyncio.to_thread(testsupport.drop_run_databases)
        assert await _database_exists(first) is True
        assert await _database_exists(second) is False
        assert testsupport.is_run_database(first) is True
        assert testsupport.is_run_database(second) is False
    finally:
        pending[:] = list(dict.fromkeys([*recorded, *pending]))
        await _release_owned_databases([(first, first_observed), (second, second_observed)])


async def test_failed_cleanup_stays_reachable_for_session_drop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pending = testsupport._RUN_DATABASES  # pyright: ignore[reportPrivateUsage]
    recorded = pending.copy()
    primary = RuntimeError("session drop interrupted")
    targets: list[str] = []

    def interrupt_drop() -> None:
        targets.extend(pending)
        raise primary

    drop = _drop_observed_database

    async def fail_second(name: str, expected_oid: int) -> bool:
        if len(targets) == 2 and name == targets[1]:
            raise OSError("temporary cleanup failure")
        return await drop(name, expected_oid)

    with monkeypatch.context() as patch:
        patch.setattr(testsupport, "drop_run_databases", interrupt_drop)
        patch.setattr(sys.modules[__name__], "_drop_observed_database", fail_second)
        with pytest.raises(RuntimeError) as caught:
            await test_drop_run_databases_reports_refusal_and_continues()
    assert caught.value is primary
    assert len(primary.__notes__) == 1
    assert "temporary cleanup failure" in primary.__notes__[0]
    first, second = targets
    assert await _database_exists(first) is False
    assert await _database_exists(second) is True
    assert testsupport.is_run_database(second)
    assert pending == [*recorded, second]
    del pending[: len(recorded)]
    try:
        await asyncio.to_thread(testsupport.drop_run_databases)
        assert await _database_exists(second) is False
        assert not testsupport.is_run_database(second)
    finally:
        pending[:0] = recorded


async def test_drop_database_keeps_registration_after_refusal() -> None:
    owned = testsupport.test_database(f"narrare_v2_drop_keep_{token_hex(3)}")
    await asyncio.to_thread(testsupport.ensure_database, owned)
    observed: tuple[int, str | None] | None = None
    try:
        observed = await _observe_database(owned)
        assert observed is not None
        await _mark(owned, host="foreign-host.example", boot="foreign-boot", pid=os.getpid())
        with pytest.raises(DestructiveTestDatabaseRefused):
            await asyncio.to_thread(testsupport.drop_database, owned)
        assert testsupport.is_run_database(owned) is True
        assert await _database_exists(owned) is True
    finally:
        await _release_owned_databases([(owned, observed)])


async def test_registered_database_with_foreign_marker_refuses_mutation(
    unregistered_scratch_db: str,
) -> None:
    owned = testsupport.test_database(f"narrare_v2_marker_{token_hex(3)}")
    await asyncio.to_thread(testsupport.ensure_database, owned)
    observed: tuple[int, str | None] | None = None
    try:
        observed = await _observe_database(owned)
        assert observed is not None
        await _seed_probe(owned)
        await _mark(owned, host="foreign-host.example", boot="foreign-boot", pid=os.getpid())
        with pytest.raises(DestructiveTestDatabaseRefused):
            await testsupport.drop_every_table(testsupport.url_for(owned))
        with pytest.raises(DestructiveTestDatabaseRefused):
            await db_init.reset_schema(testsupport.url_for(owned))
        with pytest.raises(DestructiveTestDatabaseRefused):
            await asyncio.to_thread(db_rows.reset, owned)
        assert await _probe_rows(owned) == [(42,)]
        assert await _sentinel_rows(unregistered_scratch_db) == [("keep",)]
    finally:
        await _release_owned_databases([(owned, observed)])


_TAG_CHILD_PREAMBLE = """
import os
from app.kernel.db import testsupport

_real_create = testsupport.create_async_engine
_tag = f"t1-lock-{os.getpid()}"
def _tagged_create(url, **kwargs):
    connect_args = dict(kwargs.pop("connect_args", {}) or {})
    settings = dict(connect_args.get("server_settings", {}) or {})
    settings["application_name"] = _tag
    connect_args["server_settings"] = settings
    return _real_create(url, connect_args=connect_args, **kwargs)
testsupport.create_async_engine = _tagged_create
"""

_LOCK_DATABASE_CHILD = (
    _TAG_CHILD_PREAMBLE
    + """
import json, sys

def create_target(name):
    # Capture the exact post-CREATE identity read that _ensure checks under
    # its name lock. An idempotent ensure of an existing DB earns no receipt.
    read = testsupport._database_identity
    reads = []
    async def record(connection, database):
        row = await read(connection, database)
        if database == name:
            reads.append(row)
        return row

    testsupport._database_identity = record
    try:
        testsupport.ensure_database(name)
    finally:
        testsupport._database_identity = read
    if len(reads) != 2 or reads[0] is not None or reads[1] is None or reads[1][1] is not None:
        raise RuntimeError("no confirmed CREATE for " + name)
    created = reads[1][0]
    print("T1_RESULT " + json.dumps({"name": name, "oid": created}), flush=True)
    return created

def wait_for_go():
    if sys.stdin.readline().strip() != "go":
        raise SystemExit("missing go")
"""
)


def _create_lock_child(prefix: str) -> str:
    """A unique minting prefix per test: each fixture sweeps only its own."""
    return (
        _LOCK_DATABASE_CHILD
        + f"""
name = testsupport.test_database({prefix!r})
print("T1_RESULT " + json.dumps({{"name": name, "creating": True}}), flush=True)
wait_for_go()
create_target(name)
"""
    )


def _receipt_refusal_child(prefix: str) -> str:
    """Announces a name this child's ensure_database will refuse to create."""
    return (
        _LOCK_DATABASE_CHILD
        + f"""
import os
name = os.environ["T1_LOCK_NAME"]
testsupport._NAMES[{prefix!r}] = name
testsupport._MINTED[name] = {prefix!r}
print("T1_RESULT " + json.dumps({{"name": name, "creating": True}}), flush=True)
wait_for_go()
create_target(name)
"""
    )


def _creation_receipt(message: dict[str, object], name: str) -> int:
    oid = message.get("oid")
    if message.get("name") != name or type(oid) is not int or oid <= 0:
        raise DestructiveTestDatabaseRefused(f"missing creation identity for {name!r}")
    return oid


@asynccontextmanager
async def _lock_target(
    script: str, env: dict[str, str]
) -> AsyncGenerator[
    tuple[subprocess.Popen[str], str, _Waiter | None, int | None, dict[str, object]]
]:
    """Only a successful child CREATE can authorize parent cleanup."""
    child = _spawn_child(script, env)
    oid = None
    name = ""
    waiter = None
    try:
        first = _read_child_line(child)
        name = str(first["name"])
        if first.get("creating") is True:
            # This child announces its name before creation. Once signalled,
            # it exits after reporting success or failure. Drain its receipt
            # even on a failed waiter assertion, always outside the lock.
            sent = False
            try:
                async with testsupport.admin_name_lock(name):
                    _send_child(child, "go")
                    sent = True
                    waiter = await _wait_for_advisory_waiter(child, name)
                    assert child.poll() is None
            finally:
                if sent:
                    primary = sys.exception()
                    try:
                        oid = _creation_receipt(_read_child_line(child), name)
                    except Exception as error:
                        if primary is None:
                            raise
                        primary.add_note(f"creation not confirmed: {error!r}")
        else:
            oid = _creation_receipt(first, name)
        yield child, name, waiter, oid, first
        _finish_child(child)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        for stream in (child.stdin, child.stdout, child.stderr):
            if stream is not None:
                stream.close()
        if oid is not None:
            # A child-owned name is never a parent session registration.
            primary = sys.exception()
            try:
                if not await _drop_observed_database(name, oid):
                    raise DestructiveTestDatabaseRefused(
                        f"cleanup refused {name!r}: OID changed from {oid}"
                    )
            except Exception as error:
                if primary is None:
                    raise
                primary.add_note(f"cleanup failed: {error!r}")


async def _target_connection_count(name: str) -> int:
    engine = create_async_engine(testsupport.admin_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            count = await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity"
                    " WHERE datname = :name AND pid <> pg_backend_pid()"
                ),
                {"name": name},
            )
            return int(count or 0)
    finally:
        await engine.dispose()


async def test_drop_and_reset_share_the_admin_name_lock() -> None:
    env = {**os.environ}
    env.pop("NARRE_E2E_ATTACH", None)

    async with _lock_target(_create_lock_child("narrare_v2_lock_share"), env) as (
        _,
        name,
        waiter,
        _,
        _,
    ):
        assert waiter is not None and waiter["pid"] > 0
        assert await _database_exists(name) is True
    assert await _database_exists(name) is False

    drop_script = (
        _LOCK_DATABASE_CHILD
        + """
name = testsupport.test_database("narrare_v2_lock_drop")
create_target(name)
wait_for_go()
testsupport.drop_database(name)
print("T1_RESULT " + json.dumps({"registered": testsupport.is_run_database(name)}), flush=True)
"""
    )
    async with _lock_target(drop_script, env) as (child, name, _, _, _):
        async with testsupport.admin_name_lock(name):
            _send_child(child, "go")
            waiter = await _wait_for_advisory_waiter(child, name)
            assert waiter["pid"] > 0
            assert child.poll() is None
            assert await _target_connection_count(name) == 0
        assert _read_child_line(child) == {"registered": False}
        assert await _database_exists(name) is False

    reset_script = (
        _LOCK_DATABASE_CHILD  # noqa: S608  test script text, not a runtime SQL build
        + """
import asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from app.kernel.testing import db_rows

name = testsupport.test_database("narrare_v2_lock_reset")
oid = create_target(name)

async def seed():
    async with testsupport.admin_name_lock(name) as admin:
        identity = await testsupport._database_identity(admin, name)
        if identity != (oid, testsupport._process_marker()):
            raise RuntimeError("reset target changed before seed")
        engine = create_async_engine(testsupport.url_for(name))
        try:
            async with engine.begin() as connection:
                await connection.execute(text("CREATE TABLE reset_probe (id integer)"))
                await connection.execute(text("INSERT INTO reset_probe (id) VALUES (42)"))
        finally:
            await engine.dispose()

asyncio.run(seed())
print("T1_RESULT " + json.dumps({"seeded": True}), flush=True)
wait_for_go()
db_rows.reset(name)
rows = db_rows.rows(name, "SELECT id FROM reset_probe ORDER BY id")
print("T1_RESULT " + json.dumps({"rows": rows}), flush=True)
"""
    )
    async with _lock_target(reset_script, env) as (child, name, _, _, _):
        assert _read_child_line(child) == {"seeded": True}
        async with testsupport.admin_name_lock(name):
            _send_child(child, "go")
            waiter = await _wait_for_advisory_waiter(child, name)
            assert waiter["pid"] > 0
            assert child.poll() is None
        assert _read_child_line(child) == {"rows": []}


async def test_lock_waiter_observation_ignores_an_unrelated_waiter() -> None:
    env = {**os.environ}
    env.pop("NARRE_E2E_ATTACH", None)
    unrelated_name = f"unrelated_advisory_{token_hex(8)}"
    unrelated_script = """
import asyncio, json, os
from app.kernel.db import testsupport

_real_create = testsupport.create_async_engine
_tag = "t1-unrelated-" + str(os.getpid())
def _tagged_create(url, **kwargs):
    connect_args = dict(kwargs.pop("connect_args", {}) or {})
    settings = dict(connect_args.get("server_settings", {}) or {})
    settings["application_name"] = _tag
    connect_args["server_settings"] = settings
    return _real_create(url, connect_args=connect_args, **kwargs)
testsupport.create_async_engine = _tagged_create

async def main():
    async with testsupport.admin_name_lock(__NAME__):
        print("T1_RESULT " + json.dumps({"acquired": True}), flush=True)
asyncio.run(main())
""".replace("__NAME__", repr(unrelated_name))
    unrelated_child: subprocess.Popen[str] | None = None
    try:
        async with testsupport.admin_name_lock(unrelated_name):
            unrelated_child = _spawn_child(unrelated_script, env)
            unrelated_wait = await _wait_for_named_waiter(
                unrelated_child,
                unrelated_name,
                f"t1-unrelated-{unrelated_child.pid}",
            )
            async with _lock_target(_create_lock_child("narrare_v2_lock_observe"), env) as (
                target_child,
                target_name,
                target_wait,
                _,
                _,
            ):
                assert target_wait is not None
                assert target_wait["pid"] != unrelated_wait["pid"]
                assert target_wait["application_name"] == f"t1-lock-{target_child.pid}"
                assert (target_wait["classid"], target_wait["objid"]) == _lock_key_parts(
                    target_name
                )
                assert (unrelated_wait["classid"], unrelated_wait["objid"]) == _lock_key_parts(
                    unrelated_name
                )
                assert await _database_exists(target_name) is True
            assert await _database_exists(target_name) is False
        assert _read_child_line(unrelated_child) == {"acquired": True}
        _finish_child(unrelated_child)
    finally:
        if unrelated_child is not None and unrelated_child.poll() is None:
            unrelated_child.kill()
            unrelated_child.wait()


async def test_lock_cleanup_never_adopts_an_unconfirmed_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refused child CREATE leaves the occupant: no receipt, no parent drop."""
    name = testsupport.test_database("narrare_v2_lock_receipt")
    env = {**os.environ, "T1_LOCK_NAME": name}
    env.pop("NARRE_E2E_ATTACH", None)
    holder = await _create_observed_database(name)
    try:
        engine = create_async_engine(testsupport.url_for(name))
        try:
            async with engine.begin() as connection:
                await connection.execute(text("CREATE TABLE sentinel (val text NOT NULL)"))
                await connection.execute(text("INSERT INTO sentinel (val) VALUES ('keep')"))
        finally:
            await engine.dispose()
        primary = RuntimeError("primary while creation pending")
        real_wait = _wait_for_advisory_waiter

        async def fail_after_waiter(child: subprocess.Popen[str], target: str) -> _Waiter:
            await real_wait(child, target)
            raise primary

        monkeypatch.setattr(sys.modules[__name__], "_wait_for_advisory_waiter", fail_after_waiter)
        with pytest.raises(RuntimeError) as failed:
            async with _lock_target(_receipt_refusal_child("narrare_v2_lock_receipt"), env):
                raise AssertionError("an unconfirmed creation must not reach the test body")
        assert failed.value is primary
        notes = "\n".join(getattr(primary, "__notes__", []))
        assert "creation not confirmed" in notes
        assert "DestructiveTestDatabaseRefused" in notes
        assert await _observe_database(name) == (holder, None)
        assert await _sentinel_rows(name) == [("keep",)]
    finally:
        assert await _drop_observed_database(name, holder) is True
        _forget_registration(name)


async def test_lock_cleanup_refuses_a_replaced_target() -> None:
    """The receipt's OID authorizes the drop; a replacement earns a refusal."""
    env = {**os.environ}
    env.pop("NARRE_E2E_ATTACH", None)
    target = ""
    replacement: int | None = None
    try:
        with pytest.raises(DestructiveTestDatabaseRefused, match="cleanup refused"):
            async with _lock_target(_create_lock_child("narrare_v2_lock_replace"), env) as (
                _child,
                name,
                waiter,
                oid,
                first,
            ):
                target = name
                assert waiter is not None
                assert first.get("creating") is True
                assert oid is not None
                assert await _drop_observed_database(name, oid) is True
                replacement = await _create_observed_database(name)
        assert await _observe_database(target) == (replacement, None)
        assert testsupport.is_run_database(target) is False
    finally:
        if replacement is not None:
            assert await _drop_observed_database(target, replacement) is True


async def test_sweep_takes_the_admin_name_lock_before_check_and_drop(
    unregistered_scratch_db: str,
) -> None:
    suffix = token_hex(8)
    prefix = f"narrare_v2_sweep_{token_hex(4)}"
    candidate = f"{prefix}_{suffix}"
    dead_pid = _dead_pid()
    oid = await _create_observed_database(candidate)
    try:
        await _mark(candidate, host=socket.gethostname(), boot=_boot_id(), pid=dead_pid)
        script = (
            _TAG_CHILD_PREAMBLE
            + f"""
import json

result = "ok"
try:
    testsupport.sweep({prefix!r})
except Exception as error:
    result = type(error).__name__
print("T1_RESULT " + json.dumps({{"result": result}}), flush=True)
"""
        )
        child: subprocess.Popen[str] | None = None
        try:
            async with testsupport.admin_name_lock(candidate):
                try:
                    child = _spawn_child(script, {**os.environ})
                    waiter = await _wait_for_advisory_waiter(child, candidate)
                    assert waiter["pid"] > 0
                    assert child.poll() is None
                except BaseException:
                    # The error path must not outlive the held lock: end the
                    # child here, so it cannot resume the sweep after release.
                    if child is not None and child.poll() is None:
                        child.kill()
                        child.wait()
                    raise
            assert child is not None
            assert _read_child_line(child) == {"result": "ok"}
            _finish_child(child)
        finally:
            if child is not None and child.poll() is None:
                child.kill()
                child.wait()
        assert await _database_exists(candidate) is False
        assert await _sentinel_rows(unregistered_scratch_db) == [("keep",)]
    finally:
        await _drop_observed_database(candidate, oid)


async def test_unregistered_scratch_is_never_swept(
    unregistered_scratch_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = unregistered_scratch_db
    prefix = name.rsplit("_", 1)[0]
    called: list[str] = []
    real_sweep = testsupport.sweep

    def recording(prefix_arg: str = "narrare_v2_test") -> None:
        called.append(prefix_arg)
        real_sweep(prefix_arg)

    monkeypatch.setattr(testsupport, "sweep", recording)
    await asyncio.to_thread(testsupport.sweep, prefix)
    assert called == [prefix]
    assert await _database_marker(name) is None
    assert await _sentinel_rows(name) == [("keep",)]


async def test_reset_tables_binds_admin_lock_to_session_host() -> None:
    script = """
import asyncio, json, os, sys
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from app.kernel.db import testsupport

actual_server = os.environ["T1_ACTUAL_SERVER_URL"]
name = testsupport.test_database("narrare_v2_host_lock")
target_url = f"{actual_server}/{name}"
os.environ["NARRE_DATABASE_URL"] = target_url
created_oid = None
session_module = None
primary_error = None

async def prepare():
    global created_oid
    async with testsupport.admin_name_lock(name, server_url=actual_server) as connection:
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
        oid = await connection.scalar(
            text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": name}
        )
        if oid is None:
            raise RuntimeError("newly created database has no OID")
        created_oid = int(oid)
        await connection.execute(
            text(
                f'COMMENT ON DATABASE "{name}" IS '
                f"'{testsupport._process_marker()}'"
            )
        )

async def cleanup():
    errors = []
    if session_module is not None:
        try:
            await session_module.engine.dispose()
        except Exception as error:
            errors.append(error)
    if created_oid is not None:
        try:
            async with testsupport.admin_name_lock(name, server_url=actual_server) as connection:
                oid = await connection.scalar(
                    text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": name}
                )
                if oid is not None and int(oid) == created_oid:
                    await connection.execute(
                        text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
                    )
        except Exception as error:
            errors.append(error)
    return errors

try:
    asyncio.run(prepare())
    from app.kernel.auth import LOCAL_USER_ID
    from app.kernel.contracts.models import User
    from app.kernel.db import init as db_init
    from app.kernel.db import session as session_module
    from app.kernel.db.base import Base
    from app.kernel.db.migrate import ensure_extensions, register_models
    from app.kernel.testing import db_fixtures

    # The child proves the lock binding of the positive reset against its own
    # owned database, so it plays the repo-root schema_owner's part and
    # activates the owner the reset requires (T2).
    db_fixtures.activate_schema_owner()

    async def run():
        await ensure_extensions(target_url)
        engine = create_async_engine(target_url)
        try:
            async with engine.begin() as connection:
                register_models()
                await connection.run_sync(Base.metadata.create_all)
                await connection.execute(text("CREATE TABLE reset_probe (id integer)"))
                await connection.execute(text("INSERT INTO reset_probe (id) VALUES (42)"))
        finally:
            await engine.dispose()
        await db_fixtures.reset_tables()
        async with session_module.Session() as session:
            probe = await session.scalar(text("SELECT count(*) FROM reset_probe"))
            user = await session.get(User, LOCAL_USER_ID)
            return {"probe_count": int(probe or 0), "user": user is not None}

    print("T1_RESULT " + json.dumps(asyncio.run(run())))
except BaseException as error:
    primary_error = error
    raise
finally:
    try:
        cleanup_errors = asyncio.run(cleanup())
    except BaseException as error:
        cleanup_errors = [error]
    if cleanup_errors:
        if primary_error is not None:
            for cleanup_error in cleanup_errors:
                primary_error.add_note(f"cleanup failed: {cleanup_error!r}")
        else:
            raise ExceptionGroup("host-binding child cleanup failed", cleanup_errors)
"""
    env = {
        **os.environ,
        "NARRE_TEST_DATABASE_URL": "postgresql+asyncpg://sentinel:sentinel@127.0.0.1:1",
        "T1_ACTUAL_SERVER_URL": testsupport.SERVER,
    }
    env.pop("NARRE_E2E_ATTACH", None)
    env.pop("NARRE_DATABASE_URL", None)
    completed = _run_child(script, env)
    assert _parse_child_result(completed) == {"probe_count": 0, "user": True}


async def test_drop_schema_objects_refuses_direct_unowned_connection(
    unregistered_scratch_db: str,
) -> None:
    engine = create_async_engine(testsupport.url_for(unregistered_scratch_db))
    try:
        async with engine.connect() as connection:
            with pytest.raises(DestructiveTestDatabaseRefused):
                await testsupport.drop_schema_objects(connection)
    finally:
        await engine.dispose()
    assert await _sentinel_rows(unregistered_scratch_db) == [("keep",)]


async def test_ensure_marker_failure_compensates_the_created_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    minted = testsupport.test_database(f"narrare_v2_markfail_{token_hex(3)}")

    async def fail_marker(connection: AsyncConnection, database: str, marker: str) -> None:
        raise RuntimeError("forced marker failure")

    monkeypatch.setattr(testsupport, "_write_database_marker", fail_marker)
    with pytest.raises(RuntimeError, match="forced marker failure") as failed:
        await asyncio.to_thread(testsupport.ensure_database, minted)
    notes = getattr(failed.value, "__notes__", [])
    assert any("removed newly created" in note for note in notes), notes
    assert await _database_exists(minted) is False
    assert testsupport.is_run_database(minted) is False
    _forget_registration(minted)


async def test_ensure_marker_failure_without_identity_refuses_blind_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    minted = testsupport.test_database(f"narrare_v2_markleft_{token_hex(3)}")
    observed: dict[str, int] = {}

    async def fail_with_foreign_marker(
        connection: AsyncConnection, database: str, marker: str
    ) -> None:
        oid = await connection.scalar(
            text("SELECT oid FROM pg_database WHERE datname = :name"), {"name": database}
        )
        if oid is not None:
            observed["oid"] = int(oid)
        assert oid is not None
        await connection.execute(
            text(
                f"COMMENT ON DATABASE {_quoted(database)} IS "
                "'narrare-run host=foreign-host.example boot=foreign-boot pid=1'"
            )
        )
        raise RuntimeError("forced marker failure after foreign marker")

    monkeypatch.setattr(testsupport, "_write_database_marker", fail_with_foreign_marker)
    primary_error: BaseException | None = None
    try:
        with pytest.raises(DestructiveTestDatabaseRefused, match="left database") as failed:
            await asyncio.to_thread(testsupport.ensure_database, minted)
        assert "forced marker failure after foreign marker" in str(failed.value.__cause__)
        assert await _database_exists(minted) is True
        assert await _database_marker(minted) == (
            "narrare-run host=foreign-host.example boot=foreign-boot pid=1"
        )
        assert testsupport.is_run_database(minted) is False
        assert observed.get("oid", 0) > 0
    except BaseException as error:
        primary_error = error
        raise
    finally:
        cleanup_errors: list[Exception] = []
        oid = observed.get("oid")
        if oid is not None:
            try:
                await _drop_observed_database(minted, oid)
            except Exception as error:
                cleanup_errors.append(error)
        try:
            _forget_registration(minted)
        except Exception as error:
            cleanup_errors.append(error)
        if cleanup_errors:
            if primary_error is not None:
                for cleanup_error in cleanup_errors:
                    primary_error.add_note(f"cleanup failed: {cleanup_error!r}")
            elif len(cleanup_errors) == 1:
                raise cleanup_errors[0]
            else:
                raise ExceptionGroup("marker-failure test cleanup failed", cleanup_errors)


async def test_cleanup_does_not_drop_a_replaced_database_with_a_different_oid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pending = testsupport._RUN_DATABASES  # pyright: ignore[reportPrivateUsage]
    name = testsupport.test_database(f"cleanup_probe_{token_hex(3)}")
    current: tuple[int, str | None] | None = None
    try:
        await asyncio.to_thread(testsupport.ensure_database, name)
        current = await _observe_database(name)
        assert current is not None
        original = current
        assert await _drop_observed_database(name, original[0]) is True
        current = None
        # Even the same process marker cannot authorize a different OID.
        await asyncio.to_thread(testsupport.ensure_database, name)
        current = await _observe_database(name)
        assert current is not None
        assert current[0] != original[0]
        assert current[1] == original[1]
        assert await _drop_observed_database(name, original[0]) is False
        # Isolate the stale owner's session from this test's replacement cleanup.
        stale = [n for n in pending if n == name]
        assert stale == [name]
        with monkeypatch.context() as patch:
            patch.setattr(testsupport, "_RUN_DATABASES", stale)
            with pytest.raises(DestructiveTestDatabaseRefused, match="OID"):
                await _release_owned_databases([(name, original)])
            assert stale == []
            assert testsupport.is_run_database(name)
            await asyncio.to_thread(testsupport.drop_run_databases)
        assert name in pending
        assert await _observe_database(name) == current
    finally:
        await _release_owned_databases([(name, current)])
