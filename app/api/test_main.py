"""Router discovery: only REGISTERED capabilities mount their router modules.

A capability is active through the generated registry, and main.py refuses a
filesystem/registry mismatch at import rather than mounting by convention. The
reviewer's §12.1 check: adding a capability must touch only its folder. The
probe in the fix round proves it live; this test keeps it true afterwards.

The lifespan tests live here too: startup is where the schema, the
configuration check and the jobs lane meet, so their order is pinned next to
the wiring it governs.
"""

import asyncio
import os
from asyncio import run
from importlib.machinery import ModuleSpec
from pathlib import Path
from sys import modules
from time import monotonic
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.api import main
from app.kernel.db.migrate import MigrationRefused, head_revision
from app.kernel.db.session import Session
from app.kernel.db.testsupport import test_database as the_suite_database
from app.kernel.db.testsupport import url_for
from app.kernel.startup import StartupContext, StartupHook

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractContextManager

    from fastapi.testclient import TestClient

CAPABILITIES = Path(main.__file__).parent.parent / "capabilities"

DATABASE = the_suite_database()


async def _version_rows(database: str) -> list[str]:
    """The ``alembic_version`` rows — reading the table proves it exists."""
    engine = create_async_engine(database)
    try:
        async with engine.connect() as connection:
            # The existence probe first, then the row it guards.
            await connection.execute(text("SELECT 1 FROM alembic_version"))
            return [
                str(row[0])
                for row in (
                    await connection.execute(text("SELECT version_num FROM alembic_version"))
                ).fetchall()
            ]
    finally:
        await engine.dispose()


async def _version_table_exists(database: str) -> bool:
    engine = create_async_engine(database)
    try:
        async with engine.connect() as connection:
            return bool(
                await connection.scalar(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM pg_tables"
                        " WHERE schemaname = 'public' AND tablename = 'alembic_version')"
                    )
                )
            )
    finally:
        await engine.dispose()


async def _set_version(database: str, revision: str) -> None:
    engine = create_async_engine(database)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("UPDATE alembic_version SET version_num = :revision"),
                {"revision": revision},
            )
    finally:
        await engine.dispose()


async def _restore_head(database: str, revision: str) -> None:
    """Put the shared database back at head after a startup-refusal test."""
    if await _version_table_exists(database):
        await _set_version(database, revision)
    else:
        from app.kernel.db.migrate import prepare_database

        await prepare_database(database, backup=False)


def _previous_revision() -> str:
    from alembic.script import ScriptDirectory

    from app.kernel.db.revisions import default_config

    revision = ScriptDirectory.from_config(default_config()).get_revision(head_revision())
    assert revision is not None
    previous = revision.down_revision
    if isinstance(previous, str):
        return previous
    assert previous is not None
    return str(previous[0])


def test_startup_checks_the_head_before_the_worker(client: TestClient) -> None:
    """Startup verifies the schema head and starts the worker; it never migrates."""
    assert run(_version_rows(url_for(DATABASE))) == [head_revision()]
    assert not hasattr(main, "prepare_database")
    # The worker the lifespan starts after the verification: up, not done.
    task = main.app.state.jobs_task
    assert task is not None and not task.done()


_MISSING = object()


async def _database_ready_without_database(_database_url: str) -> None:
    """Stub readiness for lane/hook tests; the head check has its own gates."""
    return None


async def test_startup_refuses_an_old_server_before_hooks_or_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def wrong_major(database_url: str) -> None:
        assert database_url == main.DATABASE_URL
        raise MigrationRefused("PostgreSQL 19 is required")

    async def must_not_run(*args: object, **kwargs: object) -> None:
        pytest.fail("startup went past the server-major check")

    monkeypatch.setattr(main, "runtime_startup_checks", wrong_major)
    monkeypatch.setattr(main, "verify_database_ready", must_not_run)
    monkeypatch.setattr(main, "start_hooks", must_not_run)
    monkeypatch.setattr(main, "start_worker", must_not_run)
    with pytest.raises(MigrationRefused, match="PostgreSQL 19"):
        async with main.lifespan(main.create_app()):
            pytest.fail("a process on the wrong major must not serve requests")


def test_verify_database_ready_runs_before_the_worker_starts(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The worker must not exist while verify_database_ready runs: a reordering
    # that starts it first would otherwise leave this suite green (#500).
    started: list[bool] = []
    verified: list[bool] = []
    original_verify = main.verify_database_ready
    original_start = main.start_worker

    async def patched_verify(database_url: str) -> None:
        # The worker must not have been started yet.
        assert not started, "start_worker ran before verify_database_ready"
        verified.append(True)
        await original_verify(database_url)

    from typing import Any

    async def patched_start(app: Any, handlers: Any) -> Any:
        started.append(True)
        return await original_start(app, handlers)

    monkeypatch.setattr(main, "verify_database_ready", patched_verify)
    monkeypatch.setattr(main, "start_worker", patched_start)
    with client_factory():
        pass
    assert verified, "verify_database_ready was never called"
    assert started, "worker never started"


def test_startup_refuses_a_missing_head_without_ddl(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
) -> None:
    """No history is a named startup refusal; startup neither migrates nor runs DDL."""
    from app.kernel.db.roles import DatabaseNotReady

    url = url_for(DATABASE)
    head = head_revision()

    async def forget_history() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                await connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        finally:
            await engine.dispose()

    run(forget_history())
    try:
        with pytest.raises(DatabaseNotReady) as refused, client_factory():
            pass
        message = str(refused.value)
        assert head in message
        assert "python -m app.kernel.db.migrate" in message
        assert not run(_version_table_exists(url))  # no automatic migration/stamp
    finally:
        run(_restore_head(url, head))


def test_startup_refuses_a_behind_head_without_migrating(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
) -> None:
    """A database behind head is refused by name and left untouched."""
    from app.kernel.db.roles import DatabaseNotReady

    url = url_for(DATABASE)
    head = head_revision()
    previous = _previous_revision()
    run(_set_version(url, previous))
    try:
        with pytest.raises(DatabaseNotReady) as refused, client_factory():
            pass
        message = str(refused.value)
        assert previous in message and head in message
        assert "python -m app.kernel.db.migrate" in message
        assert run(_version_rows(url)) == [previous]  # nothing migrated
    finally:
        run(_set_version(url, head))


def test_the_api_suite_restores_the_head_after_a_models_built_schema() -> None:
    """A capability suite's reset_schema leaves no history; the API fixture heals it."""
    from app.api import conftest as api_conftest
    from app.kernel.db.init import reset_schema

    url = url_for(DATABASE)
    run(reset_schema(url))
    assert not run(_version_table_exists(url))
    run(api_conftest.ensure_database_head())
    assert run(_version_rows(url)) == [head_revision()]


def test_startup_strict_role_check_refuses_a_privileged_runtime(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1 refuses the superuser test role by name."""
    from app.kernel.db.roles import PrivilegedRuntimeRole

    monkeypatch.setenv("NARRE_REQUIRE_UNPRIVILEGED_RUNTIME", "1")
    with pytest.raises(PrivilegedRuntimeRole) as refused, client_factory():
        pass
    message = str(refused.value).lower()
    assert "superuser" in message
    assert "narrare" in message


def test_a_startup_failure_after_a_worker_connection_is_drained(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lifespan that fails after checkout must drain on its own loop (#501).

    The worker's first statement checks out a connection on the portal loop
    and returns it to the shared pool. If startup then fails, TestClient tears
    the portal down inside ``__enter__``; the pool keeps a connection owned by
    a closed loop unless the drain runs on that loop while it is still alive.
    """
    from asyncio import get_running_loop
    from typing import Any

    from app.kernel.db.session import Session, engine

    opened: list[Any] = []
    disposed: list[Any] = []

    async def failing_start(app: Any, handlers: Any) -> None:
        async with Session() as session:
            await session.execute(text("SELECT 1"))
            await session.commit()
            opened.append(get_running_loop())
        raise RuntimeError("startup failed after the worker connected")

    engine_type = type(engine)
    original_dispose = engine_type.dispose

    async def recording_dispose(self: Any, *args: Any, **kwargs: Any) -> None:
        if self is engine:  # only the shared pool the client's loop owns
            disposed.append(get_running_loop())
        await original_dispose(self, *args, **kwargs)

    monkeypatch.setattr(main, "start_worker", failing_start)
    monkeypatch.setattr(engine_type, "dispose", recording_dispose)

    with (
        pytest.raises(RuntimeError, match="startup failed after the worker connected"),
        client_factory(),
    ):
        pass

    assert opened, "the simulated worker never opened a connection"
    assert opened[0] in disposed, (
        "the startup failure was not drained on the loop that owned the connection"
    )


def test_a_raising_stop_worker_still_disposes_the_pool(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The drain is unconditional: a raising shutdown must not skip it (#501).

    The real lifespan's own stop_worker (``main.stop_worker``) already ran; the
    wrapper imports the runtime function fresh, so patching it there proves the
    disposal sits in a ``finally``, not after a successful stop.
    """
    from typing import Any

    from app.kernel.db.session import engine
    from app.kernel.jobs import runtime

    disposed: list[bool] = []
    engine_type = type(engine)
    original_dispose = engine_type.dispose

    async def recording_dispose(self: Any, *args: Any, **kwargs: Any) -> None:
        if self is engine:
            disposed.append(True)
        await original_dispose(self, *args, **kwargs)

    async def raising_stop(app: Any) -> None:
        raise RuntimeError("the lane refused to stop")

    monkeypatch.setattr(runtime, "stop_worker", raising_stop)
    monkeypatch.setattr(engine_type, "dispose", recording_dispose)

    with (
        pytest.raises(RuntimeError, match="the lane refused to stop"),
        client_factory(),
    ):
        pass

    assert disposed, "a raising stop_worker skipped the pool disposal"


def test_the_suite_sets_the_backup_skip() -> None:
    # Deleting the conftest's skip makes every suite run dump; retention can evict a developer's.
    assert os.environ.get("NARRE_MIGRATION_BACKUP") == "skip"


def test_the_json_formatter_logs_exception_frames_but_never_its_message() -> None:
    """The formatter carries exception class and frames, never the sentinel message.

    Finding 18's sentinel guarantee lives at the API layer because the
    formatter belongs to application assembly: the kernel streaming suite
    must not import `app.api.main`. The log record's own message stays as
    written while the exception's message (the sentinel) is discarded in
    favour of the stack frames and class name.
    """
    import json
    import sys
    from logging import ERROR, LogRecord

    key, prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{key} {prose}"

    def raises_marker() -> None:
        raise RuntimeError(marker)

    rendered: str | None = None
    try:
        raises_marker()
    except RuntimeError:
        rendered = main._JsonFormatter().format(  # pyright: ignore[reportPrivateUsage]
            LogRecord("narrare", ERROR, __file__, 1, "failed", (), sys.exc_info())
        )
    assert rendered is not None
    assert key not in rendered and prose not in rendered
    payload = json.loads(rendered)
    assert payload["message"] == "failed"
    exception_log = payload["exc"]
    assert exception_log.endswith("\nRuntimeError")
    assert __file__ in exception_log
    assert " in raises_marker" in exception_log


async def test_the_lifespan_starts_and_stops_the_jobs_lane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The lane is part of startup: the lifespan starts the worker (whose
    # stuck-row reset writes to jobs) with whatever handlers the capability
    # convention found, and stops it without abandoning a job mid-flight. The
    # E2E stacks drive the same startup for real; this keeps the wiring honest
    # at unit speed. Readiness is verified before the worker by its own test,
    # so this lane test does not depend on the scheduler's database history.
    monkeypatch.setattr(main, "verify_database_ready", _database_ready_without_database)
    async with main.lifespan(main.app):
        task = main.app.state.jobs_task
        assert task is not None and not task.done()
    assert task.done()


def test_every_registered_capability_is_mounted() -> None:
    # FastAPI mounts lazily: the built OpenAPI document is the flat route truth.
    mounted = set(main.app.openapi()["paths"])
    for capability in main.REGISTERED:
        assert any(path.startswith(f"/api/{capability.id}") for path in mounted), (
            f"{capability.id} is registered but has no mounted route"
        )


def test_a_capability_not_in_the_registry_contributes_no_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.kernel.embeddings.jobs import handlers as kernel_handlers

    monkeypatch.setattr(
        main,
        "REGISTERED",
        tuple(capability for capability in main.REGISTERED if capability.id != "knowledge"),
    )
    app = main.create_app()
    mounted = set(app.openapi()["paths"])
    assert not any(path.startswith("/api/knowledge") for path in mounted)
    assert any(path.startswith("/api/settings") for path in mounted)

    async def start(_ctx: StartupContext) -> None:
        return None

    startup = ModuleType("app.capabilities.knowledge.startup")
    startup.start = start  # pyright: ignore[reportAttributeAccessIssue]
    startup.__spec__ = ModuleSpec("app.capabilities.knowledge.startup", loader=None)
    monkeypatch.setitem(modules, "app.capabilities.knowledge.startup", startup)
    assert main._job_handlers() == kernel_handlers  # pyright: ignore[reportPrivateUsage]
    assert main._startup_hooks() == []  # pyright: ignore[reportPrivateUsage]


def test_job_handlers_are_the_kernel_and_registered_capability_modules() -> None:
    from app.capabilities.knowledge.jobs import handlers as knowledge_handlers
    from app.kernel.embeddings.jobs import handlers as kernel_handlers

    handlers = main._job_handlers()  # pyright: ignore[reportPrivateUsage]
    assert handlers == {**kernel_handlers, **knowledge_handlers}
    assert len(handlers) == len(kernel_handlers) + len(knowledge_handlers)


@pytest.mark.parametrize("module_file", ["jobs.py", "startup.py"])
def test_an_unregistered_capability_folder_with_modules_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, module_file: str
) -> None:
    (tmp_path / "active").mkdir()
    (tmp_path / "active" / "router.py").touch()
    (tmp_path / "inactive").mkdir()
    (tmp_path / "inactive" / module_file).touch()
    monkeypatch.setattr(main, "CAPABILITIES", tmp_path)
    monkeypatch.setattr(main, "REGISTERED", (SimpleNamespace(id="active", needs=()),))

    with pytest.raises(RuntimeError, match=r"jobs.py or startup.py") as refused:
        main._verify_capability_registration()  # pyright: ignore[reportPrivateUsage]

    assert "inactive" in str(refused.value)


def test_the_generated_registry_names_exactly_the_mounted_capabilities() -> None:
    # The facts files and the routers are two hands writing one truth; the
    # startup cross-check in main.py refuses to boot on a disagreement, and
    # this test keeps that disagreement from ever reaching a boot.
    from app.generated import capabilities as generated

    mounted = {
        folder.name
        for folder in CAPABILITIES.iterdir()
        if folder.is_dir() and (folder / "router.py").exists()
    }
    assert {capability.id for capability in generated.CAPABILITIES} == mounted, (
        "capability folders and capability.yaml disagree: run `just generate`"
    )


def _seed_startup_module(
    monkeypatch: pytest.MonkeyPatch, capability_id: str, module: ModuleType
) -> None:
    name = f"app.capabilities.{capability_id}.startup"
    module.__spec__ = ModuleSpec(name, loader=None)
    monkeypatch.setitem(modules, name, module)
    monkeypatch.setattr(main, "REGISTERED", (SimpleNamespace(id=capability_id, needs=()),))


def test_startup_module_without_functions_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    # A startup.py is the declaration: defining neither start nor stop is a
    # half-built capability and refuses collection by name, before any hook
    # starts — and a present symbol that is not a coroutine function is the
    # same assembly bug, not a hook to await and fail on later.
    _seed_startup_module(monkeypatch, "fake", ModuleType("app.capabilities.fake.startup"))
    with pytest.raises(RuntimeError, match="fake"):
        main._startup_hooks()  # pyright: ignore[reportPrivateUsage]

    def start(_ctx: StartupContext) -> None:
        pass

    module = ModuleType("app.capabilities.fake.startup")
    module.start = start  # pyright: ignore[reportAttributeAccessIssue]
    _seed_startup_module(monkeypatch, "fake", module)
    with pytest.raises(RuntimeError, match="fake"):
        main._startup_hooks()  # pyright: ignore[reportPrivateUsage]


def test_capabilities_without_startup_module_are_skipped() -> None:
    # No production startup.py exists in this branch: on the real registry
    # the convention finds nothing and boot is unchanged.
    assert main._startup_hooks() == []  # pyright: ignore[reportPrivateUsage]


def _recording_hooks(events: list[str]) -> list[StartupHook]:
    def make(capability_id: str) -> StartupHook:
        async def start(ctx: StartupContext) -> None:
            assert ctx.session_factory is Session
            events.append(f"start:{capability_id}")

        async def stop(_ctx: StartupContext) -> None:
            events.append(f"stop:{capability_id}")

        return StartupHook(capability_id, start, stop)

    return [make("a"), make("b")]


async def test_lifespan_starts_and_stops_capability_hooks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Hooks start inside the lifespan, before the worker serves, and stop
    # after yield once the worker has drained — in reverse order.
    events: list[str] = []
    monkeypatch.setattr(main, "_startup_hooks", lambda: _recording_hooks(events))
    monkeypatch.setattr(main, "verify_database_ready", _database_ready_without_database)

    async def start_worker(app: object, handlers: object) -> None:
        events.append("worker:start")

    async def stop_worker(app: object) -> None:
        events.append("worker:stop")

    monkeypatch.setattr(main, "start_worker", start_worker)
    monkeypatch.setattr(main, "stop_worker", stop_worker)

    async with main.lifespan(main.app):
        assert events == ["start:a", "start:b", "worker:start"]
    assert events == [
        "start:a",
        "start:b",
        "worker:start",
        "worker:stop",
        "stop:b",
        "stop:a",
    ]


async def test_lifespan_stops_started_hooks_when_worker_start_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The try opens before hook start: a worker that refuses to start still
    # drains through the finally, the started hooks stop in reverse, and
    # the worker's error is the one that propagates.
    events: list[str] = []
    monkeypatch.setattr(main, "_startup_hooks", lambda: _recording_hooks(events))
    monkeypatch.setattr(main, "verify_database_ready", _database_ready_without_database)

    async def start_worker(app: object, handlers: object) -> None:
        events.append("worker:start")
        raise RuntimeError("the lane refused to start")

    async def stop_worker(app: object) -> None:
        events.append("worker:stop")

    monkeypatch.setattr(main, "start_worker", start_worker)
    monkeypatch.setattr(main, "stop_worker", stop_worker)

    with pytest.raises(RuntimeError, match="the lane refused to start") as refused:
        async with main.lifespan(main.app):
            pass
    assert refused.value.__context__ is None, "startup failure masked by lane error"
    assert events == [
        "start:a",
        "start:b",
        "worker:start",
        "worker:stop",
        "stop:b",
        "stop:a",
    ]


async def test_lifespan_runs_hook_stops_when_worker_stop_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The finally is nested: a raising stop_worker cannot skip the hook
    # stops, and they still run in reverse after the worker drain attempt.
    events: list[str] = []
    monkeypatch.setattr(main, "_startup_hooks", lambda: _recording_hooks(events))
    monkeypatch.setattr(main, "verify_database_ready", _database_ready_without_database)

    async def start_worker(app: object, handlers: object) -> None:
        events.append("worker:start")

    async def stop_worker(app: object) -> None:
        events.append("worker:stop")
        raise RuntimeError("the lane refused to stop")

    monkeypatch.setattr(main, "start_worker", start_worker)
    monkeypatch.setattr(main, "stop_worker", stop_worker)

    with pytest.raises(RuntimeError, match="the lane refused to stop") as refused:
        async with main.lifespan(main.app):
            pass
    assert refused.value.__context__ is None, "startup failure masked as a stop failure"
    assert events == [
        "start:a",
        "start:b",
        "worker:start",
        "worker:stop",
        "stop:b",
        "stop:a",
    ]


class _FailingEngine:
    """A runtime engine whose connect step fails like an unreachable database."""

    def __init__(self) -> None:
        self.connect_calls = 0

    def connect(self) -> object:
        self.connect_calls += 1
        raise OSError(
            "could not connect to db.internal.test:5432 database narrare_test password=secret"
        )


class _HangingConnection:
    async def __aenter__(self) -> _HangingConnection:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def execute(self, _statement: object) -> None:
        await asyncio.sleep(60)


class _HangingEngine:
    """A runtime engine whose query never finishes inside the readiness budget."""

    def connect(self) -> _HangingConnection:
        return _HangingConnection()


def test_ready_returns_200_when_the_database_is_reachable(client: TestClient) -> None:
    response = client.get("/api/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    assert main.READINESS_TIMEOUT_SECONDS <= 5.0


def test_ready_returns_503_without_details_on_a_connection_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _FailingEngine()
    monkeypatch.setattr(main, "engine", engine)
    response = client.get("/api/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not ready"}
    assert engine.connect_calls == 1
    for secret in ("db.internal.test", "narrare_test", "password", "secret", "OSError"):
        assert secret not in response.text


def test_ready_returns_503_on_a_hanging_query_within_the_timeout(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "READINESS_TIMEOUT_SECONDS", 0.05, raising=False)
    monkeypatch.setattr(main, "engine", _HangingEngine())
    started = monotonic()
    response = client.get("/api/ready")
    elapsed = monotonic() - started
    assert response.status_code == 503
    assert response.json() == {"status": "not ready"}
    assert elapsed < 2.0
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "version": main.__version__}


def test_health_stays_200_without_touching_a_down_database(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _FailingEngine()
    monkeypatch.setattr(main, "engine", engine)
    ready = client.get("/api/ready")
    assert ready.status_code == 503
    assert engine.connect_calls == 1
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "version": main.__version__}
    assert engine.connect_calls == 1


def test_ready_never_calls_a_model_provider(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.kernel import embeddings
    from app.kernel.llm import resolution

    calls: list[str] = []

    async def refuse(*_args: object, **_kwargs: object) -> None:
        calls.append("provider")
        raise AssertionError("readiness must not resolve or call a model provider")

    def refuse_sync(*_args: object, **_kwargs: object) -> None:
        calls.append("provider")
        raise AssertionError("readiness must not resolve a model provider")

    monkeypatch.setattr(resolution, "resolve_provider", refuse)
    monkeypatch.setattr(resolution, "require_provider", refuse)
    monkeypatch.setattr(resolution, "environment_provider", refuse_sync)
    monkeypatch.setattr(embeddings, "resolve_embedding_provider", refuse)
    monkeypatch.setattr(embeddings, "get_embedding_provider_from_environment", refuse_sync)
    monkeypatch.setattr(embeddings, "require_embedding_provider", refuse_sync)

    ready = client.get("/api/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready"}

    monkeypatch.setattr(main, "engine", _FailingEngine())
    unreachable = client.get("/api/ready")
    assert unreachable.status_code == 503
    assert unreachable.json() == {"status": "not ready"}
    assert calls == []
