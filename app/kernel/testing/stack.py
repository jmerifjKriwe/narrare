"""A real stack for capability E2E tests: own database, real API, real web app.

Nothing here is a fake. The browser, the HTTP API and Postgres are the ones the
product runs; only the LLM provider will ever be replaced, and only at its own
boundary.

Each capability's ``e2e/conftest.py`` wraps :func:`run_stack` in a module-scoped
fixture. The API and its database are what the module scope is for: the API
serves one database, and the next capability's schema rebuild must not reach a
server the module before it still drives. The web server is the exception — it
is stateless and the slowest piece to start, so one Vite process serves every
stack in a pytest process (:func:`stop_shared_web` ends it at session teardown).

Under ``pytest-xdist`` every worker is a process of its own, so each owns one
shared Vite and one port pair: the configured pair moved by
``WORKER_PORT_SPACING`` per worker (``-n 2`` gives gw0 8000/3100 and gw1
8010/3110).

``NARRE_E2E_ATTACH`` points the same suites at an instance that is already
running — the container image, which serves the shell and the API on one origin
where a development stack serves them on two. Nothing is spawned and nothing is
reset, because the database under test is the artefact's own: the release gate
runs a suite against a virgin instance and reads what that first boot produced.
"""

import asyncio
import atexit
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Generator, Mapping  # noqa: TC003
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from hashlib import blake2s
from os import environ
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.init import reset_schema
from app.kernel.db.migrate import prepare_database
from app.kernel.db.testsupport import (
    DestructiveTestDatabaseRefused,
    admin_name_lock,
    ensure_database,
    require_owned_name,
    require_unattached,
    url_for,
    verify_registered_target,
)
from app.kernel.testing import db_rows
from app.kernel.testing.e2e_guard import (
    RUN_ID_ENV,
    RUN_OWNER_ENV,
    ProcessRecord,
    forget_process,
    record_process,
)

ROOT = Path(__file__).resolve().parents[3]

E2E_SECRET_KEY = "W1Ap61h7AxVPB6qFGKd5SSVMnN5mXFwFAzkA1wEXT_M="
"""A fixed Fernet key for every E2E stack's key store.

Public on purpose: it is test infrastructure, not a secret — it exists so a
profile's ``api_key`` column deterministically holds Fernet ciphertext (and a
restored row stays decryptable across runs), never so that it hides anything.
"""


# Ports and shutdown grace are configuration: a second stack, or a busy port on
# this machine, must not need a code edit. The defaults are the ones the docs use.


def _worker_index() -> int:
    """This process's pytest-xdist worker number, or 0 without xdist.

    ``pytest-xdist`` names each worker ``gw0``, ``gw1``, … in its environment;
    the controller and a serial run have no such variable.
    """
    worker = environ.get("PYTEST_XDIST_WORKER", "")
    if not worker:
        return 0
    if not worker.startswith("gw") or not worker[2:].isdigit():
        raise RuntimeError(f"PYTEST_XDIST_WORKER={worker!r} is not a worker name like 'gw0'")
    return int(worker[2:])


WORKER_PORT_SPACING = 10
"""How far apart two workers' port pairs sit.

Ten, not one: the pair stays recognisable (8000/3100, 8010/3110, …) and a
neighbouring port another service happens to hold is less likely to be in the
way.
"""

WORKTREE_PORT_SPACING = 100
"""How far apart two worktrees' port bases sit.

A worktree owns a whole slice of the port space (base + up to nine workers of
ten ports each) so two worktrees never bind the same port. The slice is
derived from the worktree's path, the same way its test database name is:
deterministic per checkout, so a second run of the same worktree lands on the
same ports.
"""


def _worktree_slot() -> int:
    """This worktree's slot, deterministically derived from its path.

    ``NARRE_E2E_WORKTREE_SLOT`` overrides it (tests pin slot 0).
    """
    raw = environ.get("NARRE_E2E_WORKTREE_SLOT", "")
    if raw.isdigit():
        return int(raw)
    return int(blake2s(str(ROOT).encode(), digest_size=2).hexdigest(), 16) % 20


_WORKER_INDEX = _worker_index()
_WORKTREE_SLOT = _worktree_slot()

# An explicit port overrides the worktree slot: a developer (or a test) that
# names a port wants exactly that port, without a hidden offset on top.
_api_base_env = environ.get("NARRE_E2E_API_PORT")
_api_base = (
    int(_api_base_env)
    if _api_base_env is not None
    else 8000 + _WORKTREE_SLOT * WORKTREE_PORT_SPACING
)
_web_base_env = environ.get("NARRE_E2E_WEB_PORT")
_web_base = (
    int(_web_base_env)
    if _web_base_env is not None
    else 3100 + _WORKTREE_SLOT * WORKTREE_PORT_SPACING
)

API_PORT = _api_base + _WORKER_INDEX * WORKER_PORT_SPACING
WEB_PORT = _web_base + _WORKER_INDEX * WORKER_PORT_SPACING

_ATTACH_URL = environ.get("NARRE_E2E_ATTACH", "").strip().rstrip("/")

ATTACH = bool(_ATTACH_URL)
"""A running instance to drive instead of spawning one; empty means spawn."""

ATTACH_INTERCHANGE_HOST_ENV = "NARRE_E2E_INTERCHANGE_HOST_ROOT"
"""Host directory bind-mounted at an attached API's interchange root."""

ATTACH_INTERCHANGE_CONTAINER_ENV = "NARRE_E2E_INTERCHANGE_CONTAINER_ROOT"
"""Container path where the attached API sees the shared interchange root."""

ATTACH_INTERCHANGE_DEFAULT_CONTAINER_ROOT = "/archives"
"""The packaged image's interchange root, used when the mount path is omitted."""

if ATTACH and _WORKER_INDEX > 0:
    # An attached instance has one origin and one database, and no stack of
    # its own to give a worker — parallel workers would race in that one
    # database. Fail at import, before a test reports a phantom pass.
    raise RuntimeError(
        "NARRE_E2E_ATTACH drives one instance and one database; it runs"
        " serially. Run the suite with -n 0 (`just test-e2e` does this for an"
        " attached run)."
    )

# One origin when attached, as the image serves it: the shell and the API answer
# on the same port, so a suite that named two would test a shape the product
# does not have in production.
API_URL = _ATTACH_URL or f"http://127.0.0.1:{API_PORT}"
WEB_URL = _ATTACH_URL or f"http://127.0.0.1:{WEB_PORT}"
SHUTDOWN_TIMEOUT = float(environ.get("NARRE_E2E_SHUTDOWN_TIMEOUT", "15"))


def _read_log(process: subprocess.Popen[bytes]) -> str:
    """Whatever the child wrote, read back from the object that holds it.

    The log is an open file object over a ``mkstemp`` descriptor, not a path:
    ``fdopen`` names the object after the descriptor, an integer, so a
    ``Path(...)`` here raised before the child's own words could be shown —
    and the report about a stack that would not start became a TypeError.
    """
    log_file = getattr(process, "_log_file", None)
    if log_file is None:
        return ""
    try:
        log_file.flush()
        log_file.seek(0)
        return log_file.read().decode(errors="replace")
    except OSError, ValueError:
        return ""


def _wait_for(
    url: str, timeout: float = 180.0, process: subprocess.Popen[bytes] | None = None
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ready = False
        try:
            with urlopen(url, timeout=2) as response:  # noqa: S310  fixed localhost URL
                ready = response.status < 500
        except URLError, TimeoutError, ConnectionError:
            time.sleep(0.5)
        if process is not None and process.poll() is not None:
            output = _read_log(process)
            raise RuntimeError(
                f"{url} did not answer within {timeout}s; process exited "
                f"{process.returncode}:\n{output}"
            )
        if ready:
            return
    # Timed out: capture whatever the process printed.
    output = _read_log(process) if process is not None else ""
    raise RuntimeError(f"{url} did not answer within {timeout}s:\n{output}")


async def _terminate_other_backends(database: str) -> None:
    """End every session but this one on a throwaway database.

    Before the schema is rebuilt, not after: ``reset_schema`` drops tables, and
    a previous capability's API can still be draining on a session whose locks
    would block that drop — the reset then waits on a process nobody owns.
    """
    require_unattached("Stack._terminate_other_backends")
    require_owned_name(database, "Stack._terminate_other_backends")
    target_url = url_for(database)
    async with admin_name_lock(database, server_url=target_url):
        engine = create_async_engine(target_url)
        try:
            async with engine.begin() as connection:
                await verify_registered_target(
                    connection, database, "Stack._terminate_other_backends"
                )
                await connection.execute(
                    text(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname = current_database() AND pid <> pg_backend_pid()"
                    )
                )
        finally:
            await engine.dispose()


async def _reset(database: str, seed_user: bool) -> None:
    require_unattached("Stack._reset")
    require_owned_name(database, "Stack._reset")
    # Derive the table list from the models so it cannot drift from the schema
    # the way the previous hard-coded list did (it had fallen to 5 tables).
    from app.kernel.db.base import Base
    from app.kernel.db.migrate import register_models

    register_models()
    tables = ", ".join(sorted(Base.metadata.tables))
    target_url = url_for(database)
    async with admin_name_lock(database, server_url=target_url):
        engine = create_async_engine(target_url)
        try:
            async with engine.begin() as connection:
                await verify_registered_target(connection, database, "Stack._reset")
                await connection.execute(text(f"TRUNCATE {tables} CASCADE"))
                if seed_user:
                    # An installed instance: setup only asks whether the local user exists.
                    await connection.execute(
                        text("INSERT INTO users (id, created_at) VALUES (:id, now())"),
                        {"id": LOCAL_USER_ID},
                    )
        finally:
            await engine.dispose()


def _prepare(database: str, seed_user: bool) -> None:
    """Schema from the models, then clean tables.

    Runs in a worker thread: pytest-asyncio keeps a session loop running, and
    ``asyncio.run`` refuses to start a second one in the same thread.
    """
    require_unattached("Stack._prepare")
    require_owned_name(database, "Stack._prepare")
    _require_reset_database_available(database)
    ensure_database(database)
    # Explicit URL per stack: the process environment is set once, but several
    # capability stacks run one after another in the same pytest process.
    # Reset, not just create: an E2E database is throwaway, and rebuilding it
    # from the models is what proves the schema the tests run against.
    # The termination comes first: reset_schema drops tables, and a stale
    # session's locks would block that drop before any cleanup could run.
    asyncio.run(_terminate_other_backends(database))
    asyncio.run(reset_schema(url_for(database)))
    # The API's lifespan verifies the Alembic head and runs no DDL; stamp the
    # models-built test schema at head here, with the privileged test role and
    # without a pre-migration dump.
    asyncio.run(prepare_database(url_for(database), backup=False))
    asyncio.run(_reset(database, seed_user))


async def _seed_local_user(database_url: str, seed_user: bool) -> None:
    """The one precondition an attached instance cannot get from ``_prepare``.

    There is no reset: the attached database belongs to the artefact, and
    truncating it would destroy the state under test. Only the local user row
    is added, and only when the caller asked for an installed instance.
    """
    if not seed_user:
        return
    engine = create_async_engine(database_url)
    async with engine.begin() as connection:
        await connection.execute(
            text("INSERT INTO users (id, created_at) VALUES (:id, now()) ON CONFLICT DO NOTHING"),
            {"id": LOCAL_USER_ID},
        )
    await engine.dispose()


def _run_identity() -> tuple[str, int] | None:
    """This run's identity from the environment, or None without one.

    A run identity is present only under the E2E runner; screenshots and
    direct pytest runs carry none, and then nothing is recorded.
    """
    run_id_raw = environ.get(RUN_ID_ENV)
    if run_id_raw is None:
        return None
    run_id = run_id_raw.strip()
    owner_raw = environ.get(RUN_OWNER_ENV)
    if not run_id or owner_raw is None:
        return None
    try:
        owner_pid = int(owner_raw)
    except ValueError:
        return None
    if owner_pid <= 0:
        return None
    return (run_id, owner_pid)


def _spawn_api(
    environment: dict[str, str], *, socket_fd: int | None = None
) -> subprocess.Popen[bytes]:
    _fd, _ = tempfile.mkstemp(prefix="narrare-api-")
    log_file = os.fdopen(_fd, "w+b")
    command = [sys.executable, "-m", "uvicorn", "app.api.main:app", "--port", str(API_PORT)]
    # Keep --port in argv for the orphan reaper's identity check. --fd
    # tells Uvicorn to serve the socket we already bound instead.
    if socket_fd is not None:
        command.extend(["--fd", str(socket_fd)])
    try:
        proc = subprocess.Popen(  # noqa: S603  fixed argument list, this interpreter
            command,
            cwd=ROOT,
            env=environment,
            start_new_session=True,
            pass_fds=(socket_fd,) if socket_fd is not None else (),
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
    except BaseException:
        log_file.close()
        raise
    proc._log_file = log_file  # type: ignore[attr-defined]
    identity = _run_identity()
    if identity is not None:
        run_id, owner_pid = identity
        try:
            record_process(
                ProcessRecord(
                    run_id=run_id,
                    owner_pid=owner_pid,
                    pid=proc.pid,
                    pgid=proc.pid,
                    port=API_PORT,
                    kind="api",
                    marker="uvicorn",
                )
            )
        except BaseException:
            # Cleanup must never mask the registration failure itself.
            with suppress(Exception):
                _stop(proc)
            raise
    return proc


def _wait_for_free_port(port: int, timeout: float = 30.0) -> None:
    """Wait until nothing answers on a port a stack is about to bind.

    ``_wait_for`` cannot tell this stack's server from the previous one still
    shutting down: a leftover process on the port answers the health check
    while the freshly spawned one died on the bind, and every request then
    reaches a server whose database was just rebuilt underneath it. Waiting
    for the port to fall silent is what makes the health check mean "ours".
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", port)) != 0:
                return
        time.sleep(0.25)
    raise RuntimeError(f"port {port} still answers after {timeout}s: a previous stack did not stop")


def _signal_group(pgid: int, sig: signal.Signals) -> None:
    """Send ``sig`` to exactly this process group; gone or foreign is a no-op."""
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        return
    except PermissionError:
        # A group we spawned is ours; permission denied means the id now
        # names someone else's group. Never signal that.
        return


def _group_exists(pgid: int) -> bool:
    """Whether any process still belongs to ``pgid``."""
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _stop(process: subprocess.Popen[bytes]) -> None:
    """End exactly the process group this stack spawned, and only that group.

    ``start_new_session=True`` makes the child its own group leader, so the
    group id is its pid and every descendant stays in it. Signal the group,
    not the leader: pnpm hands the dev server to Vite and exits, and a
    leader-only wait then read "stopped" while the child kept the port (#449).
    Escalate to SIGKILL when the group outlives the grace, still only for this
    group; a group that is already gone is a no-op.
    """
    pgid = process.pid
    _signal_group(pgid, signal.SIGTERM)
    deadline = time.monotonic() + SHUTDOWN_TIMEOUT
    while _group_exists(pgid) and time.monotonic() < deadline:
        process.poll()  # reap a dead leader, or the zombie keeps the group
        time.sleep(0.1)
    if _group_exists(pgid):
        _signal_group(pgid, signal.SIGKILL)
        deadline = time.monotonic() + SHUTDOWN_TIMEOUT
        while _group_exists(pgid) and time.monotonic() < deadline:
            process.poll()
            time.sleep(0.1)
    # poll() reaps the leader without blocking. Never discard the log or
    # guard record if any part of the group survived both signal budgets.
    if process.poll() is None or _group_exists(pgid):
        raise RuntimeError(f"process group {pgid} is still running after SIGTERM and SIGKILL")
    log_file = getattr(process, "_log_file", None)
    if log_file is not None:
        log_file.close()
    identity = _run_identity()
    if identity is not None:
        run_id, _owner_pid = identity
        forget_process(run_id, process.pid)


def _web_environment() -> dict[str, str]:
    """The dev server's environment, with this worker's ports pinned.

    ``os.environ`` still holds the pair the run was started with; under
    ``pytest-xdist`` the worker's pair is shifted (see ``API_PORT``), and a
    forwarded stale value would bind the port the neighbour already owns.
    The cache and null-origin flags are the stack's contract (#634): the Zen
    proof's sandboxed frame boots the app only over the dev server's
    null-origin CORS, so the stack sets both and a caller cannot switch
    either off.
    """
    environment = {
        **os.environ,
        "NARRE_E2E_API_PORT": str(API_PORT),
        "NARRE_E2E_WEB_PORT": str(WEB_PORT),
        "NARRE_E2E_NO_HTTP_CACHE": "1",
        "NARRE_E2E_NULL_ORIGIN": "1",
    }
    identity = _run_identity()
    if identity is not None:
        environment[RUN_ID_ENV] = identity[0]
        environment[RUN_OWNER_ENV] = str(identity[1])
    return environment


def _spawn_web() -> subprocess.Popen[bytes]:
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        raise RuntimeError("pnpm is not on PATH")
    _fd, _ = tempfile.mkstemp(prefix="narrare-web-")
    log_file = os.fdopen(_fd, "w+b")
    proc = subprocess.Popen(  # noqa: S603  fixed argument list, resolved path
        [pnpm, "dev"],
        cwd=ROOT / "web",
        env=_web_environment(),
        start_new_session=True,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    proc._log_file = log_file  # type: ignore[attr-defined]
    identity = _run_identity()
    if identity is not None:
        run_id, owner_pid = identity
        try:
            record_process(
                ProcessRecord(
                    run_id=run_id,
                    owner_pid=owner_pid,
                    pid=proc.pid,
                    pgid=proc.pid,
                    port=WEB_PORT,
                    kind="web",
                    marker="vite",
                )
            )
        except BaseException:
            # Cleanup must never mask the registration failure itself.
            with suppress(Exception):
                _stop(proc)
            raise
    return proc


_shared_web: subprocess.Popen[bytes] | None = None

_run_interchange_root_dir: str | None = None


def _run_interchange_root() -> str:
    """One interchange root this process owns, under the run's temp dir.

    Every spawned API gets the same directory: a cache hit restarts the API
    on the same environment, and the path-export E2E creates its target
    below the configured root. Removed when the pytest process exits.
    """
    global _run_interchange_root_dir
    if _run_interchange_root_dir is None:
        root = tempfile.mkdtemp(prefix="narrare-e2e-interchange-")
        atexit.register(shutil.rmtree, root, ignore_errors=True)
        _run_interchange_root_dir = root
    return _run_interchange_root_dir


def attached_interchange_roots(environment: Mapping[str, str]) -> tuple[Path, Path] | None:
    """The host and API roots of an attached stack's shared interchange mount.

    A spawned stack owns a temp root on both sides. An attached API already
    runs inside its container, so the suite cannot create or pass a root it
    sees: the runner bind-mounts a host directory at the API root and names
    both sides explicitly. ``None`` means the runner supplied no shared mount;
    path-mode tests skip rather than guess a host directory the API never sees.
    """
    host = environment.get(ATTACH_INTERCHANGE_HOST_ENV, "").strip()
    if not host:
        return None
    container = (
        environment.get(ATTACH_INTERCHANGE_CONTAINER_ENV, "").strip()
        or ATTACH_INTERCHANGE_DEFAULT_CONTAINER_ROOT
    )
    return Path(host), Path(container)


_FAST_RESET_LOCK_TIMEOUT = "500ms"
"""Keep the live-API reset below Postgres's deadlock timeout (1s by default):
a conflicting request makes the bounded attempt fail cleanly instead of the
deadlock detector choosing a victim, and the stack falls back to stop/drain."""

_LOCK_CONFLICT_SQLSTATES = frozenset({"55P03", "40P01"})
"""lock_not_available and deadlock_detected: the fast reset could not proceed."""


def _is_lock_conflict(error: Exception) -> bool:
    orig = getattr(error, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return sqlstate in _LOCK_CONFLICT_SQLSTATES


# Only an opt-in guarded fixture reset can quarantine a database. Keep this
# independent of the cache so handing the port to another key cannot clear it.
_REFUSED_RESET_DATABASES: set[str] = set()


def _require_reset_database_available(database: str) -> None:
    if not ATTACH and database in _REFUSED_RESET_DATABASES:
        raise RuntimeError(f"{database}: reset was refused; database cannot be reused in this run")


def _shared_web_process() -> subprocess.Popen[bytes]:
    """The one Vite dev server this pytest process drives, started on demand.

    Restarting a stack must not restart it: the dev server carries no state a
    test asserts on, and every capability module after the first would
    otherwise pay Vite's cold start again. :func:`stop_shared_web` is its only
    stopper, called once by the session teardown.
    """
    global _shared_web
    if _shared_web is not None and _shared_web.poll() is None:
        return _shared_web
    if _shared_web is not None:
        # A server that died: ``_stop`` still signals its whole group — a dead
        # pnpm leader may have left the Vite child behind — and closes the log
        # descriptor, which the replacement would otherwise leak.
        _stop(_shared_web)
        _shared_web = None
    _wait_for_free_port(WEB_PORT)
    process = _spawn_web()
    try:
        _wait_for(WEB_URL, process=process)
    except BaseException:
        # Spawned but not yet in the shared slot: nobody else knows it exists,
        # so this site is the only owner that can end it (#449).
        _stop(process)
        raise
    _shared_web = process
    return process


def stop_shared_web() -> None:
    """End the shared dev server, if one was started."""
    global _shared_web
    if _shared_web is None:
        return
    _stop(_shared_web)
    _shared_web = None


@dataclass
class Stack:
    """The running pieces, so a test can take one down and bring it back.

    An unreachable backend is a real condition of this product (a local service
    the user has not started). Stopping the real API is how a test produces it;
    nothing is simulated.
    """

    environment: dict[str, str]
    # None when this stack is attached to a running instance: there is no
    # process to signal, and saying so beats a TypeError from a None.
    api: subprocess.Popen[bytes] | None
    # Shared across every stack in this pytest process; the session teardown
    # ends it (``stop_shared_web``), never one module's end.
    web: subprocess.Popen[bytes] | None
    # The database this stack owns: a cache hit resets it between modules,
    # so the reused stack keeps test isolation.
    database: str = ""
    seed_user: bool = False

    def stop_api(self) -> None:
        if self.api is None:
            raise RuntimeError(
                "this stack is attached to a running instance; the API is the"
                " container's process and cannot be stopped from the test"
            )
        _stop(self.api)

    def start_api(self) -> None:
        api = self.api
        if api is None:
            raise RuntimeError(
                "this stack is attached to a running instance; the API is the"
                " container's process and cannot be restarted from the test"
            )
        _require_reset_database_available(self.database)
        if api.poll() is None or _group_exists(api.pid):
            raise RuntimeError(f"API process group {api.pid} is still running; refusing to replace")
        # A foreign listener can win the port while the database is reset.
        # Keep our listening socket open through readiness so only the
        # replacement that inherits it can answer the probe.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", API_PORT))
            listener.listen()
            self.api = _spawn_api(self.environment, socket_fd=listener.fileno())
            try:
                _wait_for(f"{API_URL}/openapi.json", process=self.api)
            except BaseException as error:
                try:
                    self.stop_api()
                except Exception as stop_error:
                    error.add_note(f"Replacement API cleanup failed: {stop_error}")
                raise

    def reset_database(self) -> None:
        """Empty the stack database without losing the API guard.

        For a spawned stack the common case is a lock-bounded TRUNCATE while
        the API stays up: the API's pooled connections are idle and hold no
        table lock, so the reset does not need a stop/start cycle. If an
        in-flight request or transaction still holds a conflicting lock (or
        the attempt deadlocks), the bounded attempt fails and falls back to
        the full guard: stop the API, drain its clients, reset and restart it.
        An attached stack refuses directly: its database is not this process's.
        """
        require_unattached("Stack.reset_database")
        if ATTACH:
            raise DestructiveTestDatabaseRefused(
                "Stack.reset_database is destructive and refuses NARRE_E2E_ATTACH: "
                "the attached instance's database is never reset or dropped by tests"
            )
        api = self.api
        if (
            api is None
            or not self.database
            or self.environment.get("NARRE_DATABASE_URL") != url_for(self.database)
        ):
            raise RuntimeError("this spawned stack does not own the reset database")
        _require_reset_database_available(self.database)
        require_owned_name(self.database, "Stack.reset_database")
        if api.poll() is None:
            try:
                db_rows.reset(self.database, lock_timeout=_FAST_RESET_LOCK_TIMEOUT)
                return
            except Exception as error:
                if not _is_lock_conflict(error):
                    raise
        self.stop_api()
        _wait_for_free_port(API_PORT)
        # If the drain or reset fails, leave the API stopped; never serve a
        # fixture whose data is not known to have been reset.
        try:
            db_rows.reset(self.database, wait_for_clients=True)
        except Exception:
            _REFUSED_RESET_DATABASES.add(self.database)
            raise
        self.start_api()


def _environment(database: str, env: dict[str, str] | None) -> dict[str, str]:
    """The children's environment, with the stack's cache contract last.

    A caller's extras choose a provider stand-in and are merged over the
    pinned keys; the cache flag is not a provider boundary, so a caller cannot
    switch it off (#634).
    """
    if ATTACH:
        # The instance brought its own configuration — and it was already
        # spawned with it, so only its own env can name a release source. The
        # attached browser origin is still the one this suite drives, so the
        # record names it; the instance must have been started with the same
        # value, as its own deployment configuration. Its interchange root is
        # the image's own mounted directory, never a host temp root invented
        # here: the runner names both sides of the shared bind mount.
        host_root = environ.get(ATTACH_INTERCHANGE_HOST_ENV, "").strip()
        container_root = (
            environ.get(ATTACH_INTERCHANGE_CONTAINER_ENV, "").strip()
            or ATTACH_INTERCHANGE_DEFAULT_CONTAINER_ROOT
        )
        return {
            **os.environ,
            "NARRE_ALLOWED_ORIGINS": WEB_URL,
            ATTACH_INTERCHANGE_HOST_ENV: host_root,
            ATTACH_INTERCHANGE_CONTAINER_ENV: container_root,
            **(env or {}),
        }
    base = {
        **os.environ,
        # The browser's writes carry the Vite origin, not the API's: an
        # isolated worktree slice or a moved port would otherwise be refused by
        # the origin guard. It sits after the inherited environment and before
        # the caller's extras, so an explicit per-stack value still wins.
        "NARRE_ALLOWED_ORIGINS": WEB_URL,
        "NARRE_DATABASE_URL": url_for(database),
        "NARRE_SECRET_KEY": E2E_SECRET_KEY,
        "NARRE_KEYRING": "off",
        # Path mode works only under a configured root; the stack owns one
        # per process under the run's temp directory, and a caller extra may
        # still replace it.
        "NARRE_INTERCHANGE_ROOT": _run_interchange_root(),
    }
    # The release check is a network call every stack must opt into, so the
    # default wins over the ambient environment; the caller's `env` below still
    # overrides it (the settings E2E names its own ReleaseVendor).
    base["NARRE_UPDATE_CHECK_URL"] = "off"
    merged = {
        **base,
        **(env or {}),
        # Vite otherwise answers transformed modules with no-cache, and each of
        # the sweep's hard navigations revalidates the whole dev graph with
        # 304s; Chromium drops cached module bodies after enough of them
        # (net::ERR_INSUFFICIENT_RESOURCES) and the page never renders (#634).
        # no-store keeps every E2E load a fresh 200; `just dev-web` keeps the
        # default, so a developer's reloads still cache. Last, not before the
        # extras: a caller cannot switch the stack's contract off.
        "NARRE_E2E_NO_HTTP_CACHE": "1",
    }
    # The spawned API must carry this run's identity in its environment even
    # when a caller extra would drop it: orphan reaping identifies the group
    # by the run id in a member's environ.
    identity = _run_identity()
    if identity is not None:
        merged[RUN_ID_ENV] = identity[0]
        merged[RUN_OWNER_ENV] = str(identity[1])
    return merged


@contextmanager
def run_stack(
    *, database: str, seed_user: bool, env: dict[str, str] | None = None
) -> Generator[Stack]:
    # The handover between capability stacks: both ports must be silent before
    # this stack binds them, or the health check below would pass on a server
    # that belongs to the module before this one.
    if ATTACH:
        database_url = environ.get("NARRE_DATABASE_URL", "")
        if not database_url:
            raise RuntimeError(
                "NARRE_E2E_ATTACH needs NARRE_DATABASE_URL: the attached"
                " instance's database is where the preconditions are seeded"
            )
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(asyncio.run, _seed_local_user(database_url, seed_user)).result()
        yield Stack(
            environment=_environment(database, env),
            api=None,
            web=None,
            database=database,
            seed_user=seed_user,
        )
        return

    _wait_for_free_port(API_PORT)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(_prepare, database, seed_user).result()

    # A caller's extras point a provider at a test-owned stand-in, the one
    # boundary a fake may hold. Everything else is the stack's own: the Fernet
    # tier runs under this test key (never a developer's real OS keychain) and
    # the cache flag stays on, so no capability can bring the 304s back.
    environment = _environment(database, env)
    api_process = _spawn_api(environment)
    try:
        web_process = _shared_web_process()
    except BaseException:
        # A dev server that would not start must not leave the API it was meant
        # to serve behind.
        _stop(api_process)
        raise
    stack = Stack(
        environment=environment,
        api=api_process,
        web=web_process,
        database=database,
        seed_user=seed_user,
    )
    try:
        _wait_for(f"{API_URL}/openapi.json", process=api_process)
        _wait_for(WEB_URL, process=web_process)
        yield stack
    finally:
        # pnpm runs its server in a child process; kill the whole group or the
        # port stays bound after the test run. A test may have stopped the API
        # itself and failed before bringing it back: skip what is already gone.
        # The web server is shared across the process (see ``stop_shared_web``)
        # and outlives this module on purpose.
        if stack.api is not None:
            _stop(stack.api)


# A worker-process-wide cache of capability stacks, keyed by capability,
# environment and seed. The database and the shared web server are reused
# across modules of one key; the API process is not: every cache hit stops it
# and starts a fresh one on the requested environment (see ``acquire_stack``),
# so no process state crosses a module boundary. The port handover happens
# when a different key asks. Nothing here is stopped per module — teardown
# is session-wide (see ``stop_capability_stacks``).

_CAPABILITY_STACKS: dict[tuple[str, frozenset[tuple[str, str]], bool], Stack] = {}


def _cache_key(
    capability: str, env: Mapping[str, str] | None, seed_user: bool
) -> tuple[str, frozenset[tuple[str, str]], bool]:
    return (capability, frozenset((env or {}).items()), seed_user)


def _start_capability_stack(
    capability: str, *, database: str, seed_user: bool, env: dict[str, str] | None
) -> Stack:
    """Spawn one stack for ``capability`` and cache it. Caller holds the lock."""
    if ATTACH:
        database_url = environ.get("NARRE_DATABASE_URL", "")
        if not database_url:
            raise RuntimeError(
                "NARRE_E2E_ATTACH needs NARRE_DATABASE_URL: the attached"
                " instance's database is where the preconditions are seeded"
            )
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(asyncio.run, _seed_local_user(database_url, seed_user)).result()
        stack = Stack(
            environment=_environment(database, env),
            api=None,
            web=None,
            database=database,
            seed_user=seed_user,
        )
        _CAPABILITY_STACKS[_cache_key(capability, env, seed_user)] = stack
        return stack

    _wait_for_free_port(API_PORT)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(_prepare, database, seed_user).result()

    environment = _environment(database, env)
    api_process = _spawn_api(environment)
    try:
        web_process = _shared_web_process()
    except BaseException:
        _stop(api_process)
        raise
    stack = Stack(
        environment=environment,
        api=api_process,
        web=web_process,
        database=database,
        seed_user=seed_user,
    )
    try:
        _wait_for(f"{API_URL}/openapi.json", process=api_process)
        _wait_for(WEB_URL, process=web_process)
    except BaseException:
        _stop(api_process)
        raise
    _CAPABILITY_STACKS[_cache_key(capability, env, seed_user)] = stack
    return stack


def _reset_cached_stack(database: str, seed_user: bool) -> None:
    """Reset a reused stack's database between test modules.

    Terminates lingering backends (so TRUNCATE can acquire its lock) and then
    truncates and re-seeds. Runs in a worker thread: pytest-asyncio keeps a
    session loop running, and ``asyncio.run`` refuses to start a second one
    in the same thread.
    """
    require_unattached("Stack._reset_cached_stack")
    require_owned_name(database, "Stack._reset_cached_stack")
    asyncio.run(_terminate_other_backends(database))
    asyncio.run(_reset(database, seed_user))


def acquire_stack(
    capability: str, *, database: str, seed_user: bool, env: dict[str, str] | None = None
) -> Stack:
    """Return the running stack for ``capability``, starting it on first use.

    A cached stack under any other key is stopped first so the port is free;
    the same key's stack is reused for the rest of the worker process, with
    its database reset and its API restarted on the requested environment.
    """
    key = _cache_key(capability, env, seed_user)
    _require_reset_database_available(database)
    # Hand over the port if another key currently owns it.
    for other in list(_CAPABILITY_STACKS):
        if other != key:
            other_stack = _CAPABILITY_STACKS[other]
            if other_stack.api is not None:
                _stop(other_stack.api)
            del _CAPABILITY_STACKS[other]

    cached = _CAPABILITY_STACKS.get(key)
    if cached is not None and (cached.api is None or cached.api.poll() is None):
        # The stack (and its database) is reused across modules in one
        # worker. Reset the data between modules so tests keep their isolation:
        # every module expects a clean database. The API process is never
        # reused: a live stack is restarted on the environment this call
        # asked for, so no process state and no mutated environment crosses
        # the module boundary. An attached stack (no API process) is neither
        # reset nor restarted.
        _require_reset_database_available(cached.database)
        if cached.api is not None:
            cached.stop_api()
        if not ATTACH and cached.database:
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(_reset_cached_stack, cached.database, cached.seed_user).result()
        if cached.api is not None:
            cached.environment = _environment(database, env)
            cached.start_api()
        return cached
    if cached is not None:
        # The dead leader may still have descendants. Keep the handle if
        # stopping its group fails, rather than rebuilding under that group.
        cached.stop_api()
        del _CAPABILITY_STACKS[key]
    return _start_capability_stack(capability, database=database, seed_user=seed_user, env=env)


def stop_capability_stacks() -> None:
    """End every cached capability stack. Called at session teardown."""
    for key, stack in list(_CAPABILITY_STACKS.items()):
        if stack.api is not None:
            _stop(stack.api)
        del _CAPABILITY_STACKS[key]
