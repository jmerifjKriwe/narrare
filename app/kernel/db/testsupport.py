"""Throwaway databases for tests that run against a real Postgres.

Each run gets its own database: the name carries the worktree and a per-run
token minted once per process, and the database itself carries a marker on
the server — host, boot id, pid — that a sweep requires before it drops
anything. A run that died mid-suite leaves its database behind; the next
run's sweep reclaims it, but only when the marker names this host and either
names another boot or a pid that is no longer alive. A name without a marker,
or from another host, is never ours to drop. One shared name would carry one
suite's rows into the next and let two concurrent runs truncate each other's
tables mid-test (#611).

The server itself is the compose default unless the environment says
otherwise: two checkouts share one machine, and ``NARRE_TEST_DATABASE_URL``
is how the second one aims its suites — and its E2E stacks — at its own
Postgres instead of waiting for the port's first holder. The name a run
mints on that server is still its own; the env var chooses the door, never
the room behind it.

Destructive test helpers are guarded at the primitives: an attached process,
an unregistered name, a marker mismatch, a foreign host or a name for another
database refuse with :class:`DestructiveTestDatabaseRefused`. The guard is
test infrastructure, not a product contract: production database helpers are
untouched.
"""

import asyncio
import re
import sys
from collections.abc import AsyncGenerator  # noqa: TC003
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from hashlib import blake2s
from os import environ, getpid, kill
from pathlib import Path
from secrets import token_hex
from socket import gethostname
from typing import TYPE_CHECKING, Any
from uuid import UUID  # noqa: TC003

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from sqlalchemy.ext.asyncio import AsyncConnection

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine

# The refusal class lives in a small stable module of its own so a module
# reload of this guard keeps one class identity for every cached importer.
from app.kernel.db.refusals import DestructiveTestDatabaseRefused

__all__ = ["DestructiveTestDatabaseRefused"]


_ATTACH_URL = environ.get("NARRE_E2E_ATTACH", "").strip().rstrip("/")

# Attached to a running instance, exactly one database exists — the instance's
# own — and that is what every test-database name resolves to. The name is
# never recorded, so no session finish and no sweep can drop its data.
if _ATTACH_URL and not environ.get("NARRE_DATABASE_URL"):
    raise RuntimeError(
        "NARRE_E2E_ATTACH needs NARRE_DATABASE_URL: the attached instance's"
        " database is where the preconditions are seeded"
    )

_ATTACH = make_url(environ["NARRE_DATABASE_URL"]) if _ATTACH_URL else None

# The test Postgres server. Two doors for a second checkout on one machine:
#   - NARRE_TEST_DATABASE_URL: full URL override (wins, e.g. for an attached
#     or remote server).
#   - NARRE_TEST_DB_PORT: port-only override (host, user, password stay the
#     compose defaults) — the convenient knob for parallel worktrees.
# Attached runs never read it: their database is the instance's own.
_test_db_url_override = (environ.get("NARRE_TEST_DATABASE_URL") or "").strip()
_test_db_port_override = (environ.get("NARRE_TEST_DB_PORT") or "").strip()
if _test_db_url_override:
    _server = _test_db_url_override
elif _test_db_port_override:
    _server = f"postgresql+asyncpg://narrare:narrare@localhost:{int(_test_db_port_override)}"
else:
    _server = "postgresql+asyncpg://narrare:narrare@localhost:5433"
SERVER = _server


def admin_url(database: str) -> str:
    """A connection to `database` on the server the run may administer.

    Attached to a running instance, that is the instance's server: creating and
    dropping databases is how the default path prepares too, and a hardcoded
    localhost here sent every admin step to the wrong machine.
    """
    if _ATTACH is not None:
        return _ATTACH.set(database=database).render_as_string(hide_password=False)
    return f"{SERVER}/{database}"


REPO_ROOT = Path(__file__).resolve().parents[3]

# The per-run token: eight hex characters minted once per process. The same
# process, the same prefix — the same name, always; two runs differ even when
# their pids would be reused across the runs.
#
# The ``or`` is reload safety: ``importlib.reload`` re-executes the module in
# this same dict (the SERVER tests do), and a token re-minted mid-run hands
# every later ``test_database`` caller a name nobody ensured — or a sweep
# inside a running loop. Carried, not re-minted; the caches below agree.
_RUN_TOKEN: str = globals().get("_RUN_TOKEN") or token_hex(4)
# ``test_database``'s suffix — which the sweep matches on: the worktree token
# plus the run token, 16 lowercase hex characters in total.
_RUN_SUFFIX = re.compile(r"[0-9a-f]{16}")
_SHAPED_NAME = re.compile(r".+_[0-9a-f]{16}")

# The marker ``_ensure`` writes and the sweep reads. A drop needs it to name
# this host — a database owned by a run on another box, even against a shared
# server, is never this run's to drop (which leaves a pid-namespace run safe).
_OWNER = re.compile(r"narrare-run host=(\S*) boot=(\S*) pid=(\d+)")

_HOSTNAME = gethostname()


def _boot_id() -> str:
    """This boot's id, or an empty string outside Linux."""
    with suppress(OSError):
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return ""


_BOOT = _boot_id()

# Carried across a reload (see ``_RUN_TOKEN``): the run's sweeps and names
# are this process's, not this import's.
_SWEPT: set[str] = globals().get("_SWEPT") or set()
_NAMES: dict[str, str] = globals().get("_NAMES") or {}
_RUN_DATABASES: list[str] = globals().get("_RUN_DATABASES") or []
# Names ever minted by this process, name -> prefix. Kept across a successful
# drop so a legitimate drop-then-recreate (the migration gates' fresh-database
# helper) can create the same owned name again; registration for drop is the
# active _NAMES/_RUN_DATABASES pair above.
_MINTED: dict[str, str] = globals().get("_MINTED") or {}


def url_for(database: str) -> str:
    if _ATTACH is not None:
        # Built from the URL, so a query option (`?ssl=require`) survives.
        return _ATTACH.set(database=database).render_as_string(hide_password=False)
    return f"{SERVER}/{database}"


def attached() -> bool:
    """Whether this process is attached to a live E2E instance."""
    return _ATTACH is not None


def require_unattached(context: str) -> None:
    """Refuse a destructive test helper in attached mode.

    An attached run drives the live instance's one database; it is never
    this process's to reset, migrate or drop (see test_database's contract).
    """
    if _ATTACH is not None:
        raise DestructiveTestDatabaseRefused(
            f"{context} is destructive and refuses NARRE_E2E_ATTACH: "
            "the attached instance's database is never reset or dropped by tests"
        )


def _process_marker() -> str:
    """The ownership comment this process writes on its own databases."""
    return f"narrare-run host={_HOSTNAME} boot={_BOOT} pid={getpid()}"


def is_run_database(name: str) -> bool:
    """Whether this process currently registers `name` as its own test database."""
    registered = name in _NAMES.values() or name in _RUN_DATABASES
    return registered and _SHAPED_NAME.fullmatch(name) is not None


def ensured_prefixes() -> frozenset[str]:
    """The prefixes this process has reached the server for, via ``ensure_database``.

    The repo-root conftest's ``pytest_sessionfinish`` reads this to decide
    whether this run ever created a database: a process that only minted names
    — collection-only sessions, idle xdist workers — has ensured nothing and
    must not open a connection just to drop names nobody created. Read-only:
    the once-per-prefix sweep bookkeeping never shrinks, so this stays the
    creation signal a drop cannot undo.
    """
    return frozenset(_SWEPT)


def _was_minted(name: str) -> bool:
    return name in _MINTED and _SHAPED_NAME.fullmatch(name) is not None


def require_owned_name(name: str, operation: str) -> None:
    """Refuse a database name not minted by this test process (before any I/O)."""
    if not is_run_database(name):
        raise DestructiveTestDatabaseRefused(
            f"{operation} refused database {name!r}: it was not minted as a "
            "throwaway database by this test process"
        )


def _require_minted_name(name: str, operation: str) -> None:
    if not _was_minted(name):
        raise DestructiveTestDatabaseRefused(
            f"{operation} refused database {name!r}: it was not minted as a "
            "throwaway database by this test process"
        )


def _register_minted(name: str) -> None:
    """Restore active registration for a name this process minted earlier."""
    prefix = _MINTED[name]
    _NAMES.setdefault(prefix, name)
    if name not in _RUN_DATABASES:
        _RUN_DATABASES.append(name)


def _unregister(name: str) -> None:
    """Forget a dropped name's active registration; other names keep theirs."""
    for prefix, value in list(_NAMES.items()):
        if value == name:
            del _NAMES[prefix]
    while name in _RUN_DATABASES:
        _RUN_DATABASES.remove(name)


def _quoted_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _quoted_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _name_lock_key(name: str) -> int:
    """The deterministic advisory-lock key for one target database name."""
    digest = blake2s(f"narrare-test-db:{name}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=True)


def _admin_url_for(server_url: str | None) -> str:
    """The postgres admin URL on the same server as `server_url` (or SERVER)."""
    if server_url is None:
        return admin_url("postgres")
    return make_url(server_url).set(database="postgres").render_as_string(hide_password=False)


@asynccontextmanager
async def admin_name_lock(
    name: str, *, server_url: str | None = None
) -> AsyncGenerator[AsyncConnection]:
    """Hold the session advisory lock for `name` on the postgres admin DB.

    The lock is taken once per operation on an admin connection, never on the
    target database; inner helpers receive the held context instead of taking
    the lock again on a second connection. `server_url` binds the lock to the
    same server as the target connection when it is known.
    """
    require_unattached("admin_name_lock")
    key = _name_lock_key(name)
    engine = create_async_engine(_admin_url_for(server_url), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            admin_database = await connection.scalar(text("SELECT current_database()"))
            if admin_database != "postgres":
                raise DestructiveTestDatabaseRefused(
                    f"admin name lock for {name!r} must use the postgres admin database, "
                    f"not {admin_database!r}"
                )
            await connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
            try:
                yield connection
            finally:
                with suppress(Exception):
                    await connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
    finally:
        await engine.dispose()


async def verify_registered_target(connection: AsyncConnection, name: str, operation: str) -> None:
    """Refuse a target connection whose database or marker is not this process's."""
    require_owned_name(name, operation)
    row = (
        await connection.execute(
            text(
                "SELECT current_database(),"
                " (SELECT shobj_description(oid, 'pg_database')"
                "  FROM pg_database WHERE datname = current_database())"
            )
        )
    ).one()
    current, marker = str(row[0]), row[1]
    if current != name:
        raise DestructiveTestDatabaseRefused(
            f"{operation} refused database {name!r}: the connection is bound to {current!r}"
        )
    if marker != _process_marker():
        raise DestructiveTestDatabaseRefused(
            f"{operation} refused database {name!r}: its ownership marker does not "
            "name this test process"
        )


def _alive(pid: int) -> bool:
    """Whether a pid on this host's current boot may still be running.

    ``PermissionError`` is an alive process owned by another user,
    ``ProcessLookupError`` a dead one; a pid this platform cannot signal at
    all does not read as alive.
    """
    try:
        kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OverflowError, ValueError, OSError:
        return False
    return True


def test_database(prefix: str = "narrare_v2_test") -> str:
    """This run's database name: ``prefix_`` + worktree token + run token.

    Same process, same prefix — same name, always; a second pytest run, in a
    second worktree or a second process, names a database of its own (#611).
    The run token is minted once per process, so a name never carries the pid:
    a reused pid can never make a run adopt another run's rows.
    ``ensure_database`` sweeps the prefix before creating, so a run crashed
    mid-test does not leave its database behind on the server.

    Names are capped at PostgreSQL's 63-byte identifier limit; a longer one
    raises ``ValueError`` rather than truncating at the server into somebody
    else's name.

    ``ensure_database`` is the caller's next step: nothing is created here.

    Attached to a running instance (``NARRE_E2E_ATTACH``), the answer is that
    instance's database: there is exactly one, it holds the artefact's state,
    and a run that only drives it neither sweeps nor drops it.
    """
    if _ATTACH is not None:
        return _ATTACH.database or ""
    if prefix in _NAMES:
        return _NAMES[prefix]
    name = f"{prefix}_{blake2s(str(REPO_ROOT).encode(), digest_size=4).hexdigest()}{_RUN_TOKEN}"
    if len(name.encode("utf-8")) > 63:
        raise ValueError(
            f"test database name for prefix {prefix!r} is {len(name.encode('utf-8'))} bytes; "
            f"PostgreSQL limits identifiers to 63 — shorten the prefix"
        )
    _NAMES[prefix] = name
    _MINTED[name] = prefix
    _RUN_DATABASES.append(name)
    return name


def _run[T](coroutine: Coroutine[Any, Any, T]) -> T:
    """Run `coroutine` on a fresh loop, in this thread or a worker thread.

    ``asyncio.run`` refuses to start a second loop in a thread that already
    has one running — pytest-asyncio's session loop is still alive at
    session teardown (#1294), which is exactly when ``drop_database``
    runs. A worker thread has no loop of its own, so ``asyncio.run`` there
    is both legal and isolated: the coroutine builds its own engine on
    that loop and the blocked calling loop is never asked to drive
    anything. Same shape as ``db_rows._off_loop``.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coroutine).result()


def _sweep_marker_qualifies(marker: str | None) -> bool:
    """Whether a marker names this host's gone run and may be swept."""
    if marker is None:
        return False
    owner = _OWNER.fullmatch(str(marker))
    if owner is None:
        return False
    host, boot, pid = owner.group(1), owner.group(2), int(owner.group(3))
    if host != _HOSTNAME:
        return False  # another machine's run, against a shared server
    return not (boot == _BOOT and _alive(pid))  # live on this boot stays


def sweep(prefix: str = "narrare_v2_test") -> None:
    """Drop the prefix's per-run databases whose owner is gone, proven gone.

    A database belongs to this prefix only when its name starts with
    ``prefix_`` followed by 16 lowercase hex characters — the shape and only
    the shape ``test_database`` produces. And a drop needs the owner marker on the
    database itself: it must parse as ``narrare-run host=… boot=… pid=…``, name
    this hostname, and name another boot (crashed machine's leftovers) or a
    pid that is no longer alive — ``PermissionError`` counts as alive. A name
    without a marker (a hand-made database in the namespace), from another
    host, or whose marker does not parse, is skipped: dropping another test's
    server or another box's run would be this run reaching where it has no
    right (finding 1 in the #611 review).

    Each candidate's marker and OID are checked under the admin name lock and
    the database is dropped under that same lock.
    """
    require_unattached("sweep")
    _run(_sweep(prefix))


async def _sweep(prefix: str) -> None:
    require_unattached("sweep")
    candidates: list[tuple[str, int]] = []
    engine = create_async_engine(admin_url("postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT datname, oid, shobj_description(oid, 'pg_database')"
                    " FROM pg_database WHERE datname LIKE :pattern"
                ),
                {"pattern": f"{prefix}\\_%"},
            )
            for name, oid, marker in rows.fetchall():
                if not str(name).startswith(f"{prefix}_"):
                    continue  # the prefix's own underscores matched as wildcards
                suffix = str(name)[len(prefix) + 1 :]
                if _RUN_SUFFIX.fullmatch(suffix) is None:
                    continue
                if not _sweep_marker_qualifies(marker):
                    continue
                candidates.append((str(name), int(oid)))
    finally:
        await engine.dispose()

    for name, observed_oid in candidates:
        async with admin_name_lock(name) as connection:
            row = (
                await connection.execute(
                    text(
                        "SELECT oid, shobj_description(oid, 'pg_database')"
                        " FROM pg_database WHERE datname = :name"
                    ),
                    {"name": name},
                )
            ).one_or_none()
            if row is None or int(row[0]) != observed_oid:
                continue  # the observed database is gone or was replaced
            if not _sweep_marker_qualifies(row[1]):
                continue  # its owner came back or the marker changed
            # nosemgrep
            await connection.execute(
                text(f"DROP DATABASE IF EXISTS {_quoted_identifier(name)} WITH (FORCE)")
            )


async def _drop(name: str) -> None:
    require_unattached("drop_database")
    require_owned_name(name, "drop_database")
    async with admin_name_lock(name) as connection:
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
            return  # a registered name that does not exist yet: harmless
        if row[1] != _process_marker():
            raise DestructiveTestDatabaseRefused(
                f"drop_database refused database {name!r}: its ownership marker "
                "does not name this test process"
            )
        # nosemgrep
        await connection.execute(
            text(f"DROP DATABASE IF EXISTS {_quoted_identifier(name)} WITH (FORCE)")
        )
        _unregister(name)


def drop_database(name: str) -> None:
    """Drop one database, terminating connections still using it."""
    require_unattached("drop_database")
    require_owned_name(name, "drop_database")
    _run(_drop(name))


def drop_run_databases() -> None:
    """Drop every name ``test_database`` handed out this run.

    The repo-root conftest's ``pytest_sessionfinish`` calls it once the last
    test is done; a drop failing here must not bury pytest's real result under an
    INTERNALERROR, so each name is tried on its own and a failure is reported
    to stderr instead of raised — the running-loop error included, as that
    is the teardown shape #1294 hit. Each run drops only the names it
    recorded, so a concurrent run's database is not ours to touch.
    """
    require_unattached("drop_run_databases")
    for name in list(_RUN_DATABASES):
        try:
            drop_database(name)
        except (OSError, RuntimeError, SQLAlchemyError) as error:
            print(f"{name}: {error}", file=sys.stderr)


async def _database_identity(
    connection: AsyncConnection, name: str
) -> tuple[int, str | None] | None:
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


async def _write_database_marker(connection: AsyncConnection, name: str, marker: str) -> None:
    # nosemgrep
    await connection.execute(
        text(f"COMMENT ON DATABASE {_quoted_identifier(name)} IS {_quoted_literal(marker)}")
    )


async def drop_schema_objects(connection: AsyncConnection) -> None:
    """Drop every table and view in the public schema on an owned connection."""
    require_unattached("drop_schema_objects")
    current = await connection.scalar(text("SELECT current_database()"))
    await verify_registered_target(connection, str(current or ""), "drop_schema_objects")
    result = await connection.execute(
        # nosemgrep
        text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    )
    for (table_name,) in result.fetchall():
        # nosemgrep
        await connection.execute(text(f'DROP TABLE IF EXISTS "{table_name}" CASCADE'))
    result = await connection.execute(
        # nosemgrep
        text("SELECT viewname FROM pg_views WHERE schemaname = 'public'")
    )
    for (view_name,) in result.fetchall():
        # nosemgrep
        await connection.execute(text(f'DROP VIEW IF EXISTS "{view_name}" CASCADE'))


def _owned_url_name(database_url: str, operation: str) -> str:
    name = make_url(database_url).database or ""
    require_owned_name(name, operation)
    return name


async def _drop_every_table_locked(database_url: str, name: str, operation: str) -> None:
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            await verify_registered_target(connection, name, operation)
            await drop_schema_objects(connection)
    finally:
        await engine.dispose()


async def drop_every_table(database_url: str) -> None:
    """Drop every table and view in the public schema — a throwaway database again.

    The one drop-everything, shared by ``reset_schema``, the migration
    gates' conftest and the gates themselves. Thoroughness matters: leftover
    tables from an older schema version would turn "empty database" tests
    into "previously migrated" ones, and ``metadata.drop_all`` alone leaves
    those behind and then fails on the next run. Dropping tables (not the
    whole schema) keeps the vector extension's types registered, so pooled
    connections do not hit stale type OIDs. Views can depend on tables;
    they are dropped too.
    """
    require_unattached("drop_every_table")
    name = _owned_url_name(database_url, "drop_every_table")
    async with admin_name_lock(name, server_url=database_url):
        await _drop_every_table_locked(database_url, name, "drop_every_table")


async def seed_user(user_id: UUID) -> None:
    """The users row a user-owned test row needs: the key reaches users."""
    from app.kernel.contracts.models import User
    from app.kernel.db.session import Session

    async with Session() as session:
        await session.execute(insert(User).values(id=user_id).on_conflict_do_nothing())
        await session.commit()


async def _compensate_failed_marker(
    connection: AsyncConnection, database: str, created_oid: int
) -> tuple[bool, str]:
    """Remove only the unmarked database this call just created, proven by OID."""
    try:
        row = await _database_identity(connection, database)
    except Exception as error:
        return False, (
            f"could not re-read {database!r} (oid {created_oid}) after failed marker: "
            f"{error}; it may remain unmarked"
        )
    if row is None:
        return True, f"database {database!r} disappeared after failed marker"
    oid, marker = row
    if oid != created_oid or marker is not None:
        return False, (
            f"left database {database!r} (oid {oid}) after failed marker: it no longer "
            "matches the newly created unmarked database"
        )
    try:
        # nosemgrep
        await connection.execute(text(f"DROP DATABASE IF EXISTS {_quoted_identifier(database)}"))
    except Exception as error:
        return False, (
            f"left database {database!r} (oid {created_oid}) after failed marker: "
            f"compensation drop failed: {error}"
        )
    return True, f"removed newly created {database!r} (oid {created_oid}) after failed marker"


async def _ensure(database: str) -> None:
    require_unattached("ensure_database")
    _require_minted_name(database, "ensure_database")
    marker = _process_marker()
    preserve_registration = is_run_database(database)
    try:
        async with admin_name_lock(database) as connection:
            row = await _database_identity(connection, database)
            if row is not None:
                if row[1] != marker:
                    preserve_registration = False
                    raise DestructiveTestDatabaseRefused(
                        f"ensure_database refused existing database {database!r}: its "
                        "ownership marker does not name this test process"
                    )
                _register_minted(database)
                return  # idempotent for this process's own already-marked database
            preserve_registration = False
            # nosemgrep
            await connection.execute(text(f"CREATE DATABASE {_quoted_identifier(database)}"))
            try:
                created = await _database_identity(connection, database)
            except Exception as error:
                raise DestructiveTestDatabaseRefused(
                    f"ensure_database created {database!r} but could not verify its OID "
                    f"and marker; it may remain unmarked: {error}"
                ) from error
            if created is None or created[1] is not None:
                raise DestructiveTestDatabaseRefused(
                    f"ensure_database created {database!r} but could not prove the new "
                    "database's identity; leaving it for inspection"
                )
            created_oid = created[0]
            # The marker sits outside the CREATE's own suppression: a database
            # created but left unmarked would survive every sweep after its owner is
            # gone — and would make the next call refuse rather than adopt it.
            try:
                await _write_database_marker(connection, database, marker)
            except Exception as error:
                removed, detail = await _compensate_failed_marker(connection, database, created_oid)
                if removed:
                    error.add_note(detail)
                    raise
                raise DestructiveTestDatabaseRefused(
                    f"ensure_database refused to finish marking {database!r}: {detail}"
                ) from error
            _register_minted(database)
    except BaseException:
        if not preserve_registration:
            _unregister(database)
        raise


def ensure_database(database: str) -> None:
    """Create `database` on the run's server, sweeping its prefix first.

    The sweep reclaims databases of crashed runs (see ``sweep``); it runs
    once per prefix per process and lives here rather than in
    ``test_database``, so that merely naming a database - at module import,
    during collection - touches no server.
    """
    require_unattached("ensure_database")
    _require_minted_name(database, "ensure_database")
    prefix = _MINTED[database]
    if prefix not in _SWEPT:
        sweep(prefix)
        _SWEPT.add(prefix)
    _run(_ensure(database))
