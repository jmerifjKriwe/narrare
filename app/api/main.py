"""The FastAPI app: startup validation and every registered capability router.

Adding a capability touches only its folder (spec §12.1): the generated
``REGISTERED`` registry names each active capability, and only those
``app/capabilities/<name>/router.py`` modules are mounted, in registry order.

One process serves the product. ``/api`` is the backend; when a build exists,
the shell and its hashed assets answer everything else. Leaner than a second
web server in production, and the reason the catch-all is guarded: an unknown
``/api`` path must stay JSON, and a missing bundle must stay a 404 instead of
turning into HTML the browser parses as JavaScript.
"""

import asyncio
import importlib.util
import json
import logging
from collections.abc import AsyncGenerator  # noqa: TC003
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from importlib import import_module
from inspect import iscoroutinefunction
from logging import INFO, Formatter, basicConfig, getLogger
from pathlib import Path
from traceback import extract_tb
from typing import TYPE_CHECKING

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api import error_handlers, static_delivery
from app.api.operations_router import router as operations_router
from app.api.origin_guard import OriginGuard
from app.generated.capabilities import CAPABILITIES as REGISTERED
from app.kernel.configuration import allowed_origins, hostnames_of, validate_configuration
from app.kernel.db.bootstrap import runtime_startup_checks
from app.kernel.db.roles import verify_database_ready
from app.kernel.db.session import CONFIG, DATABASE_URL, Session, engine
from app.kernel.jobs.router import router as jobs_router
from app.kernel.jobs.runtime import start_worker, stop_worker
from app.kernel.llm.router import router as llm_calls_router
from app.kernel.startup import StartupContext, StartupHook, start_hooks, stop_hooks
from app.kernel.updates.router import router as updates_router
from app.kernel.version import __version__

if TYPE_CHECKING:
    from app.kernel.jobs.worker import JobHandler

CAPABILITIES = Path(__file__).resolve().parent.parent / "capabilities"

READINESS_TIMEOUT_SECONDS = 2.0
"""Upper bound for the readiness query, below the Compose probe timeout."""


# Uvicorn configures its own loggers, not the root one, so the kernel's startup
# line about the configured providers would be dropped as an INFO record without
# this. One handler, installed once, for the app's own logger. JSON formatting
# keeps the records machine-readable for log aggregation and the usage audit.
class _JsonFormatter(Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            exc_type, _, tb = record.exc_info
            frames = (
                []
                if tb is None
                else [
                    f"{frame.filename}:{frame.lineno} in {frame.name}" for frame in extract_tb(tb)
                ]
            )
            name = exc_type.__name__ if exc_type is not None else "Exception"
            payload["exc"] = "\n".join([*frames, name])
        return json.dumps(payload, ensure_ascii=False)


_handler = logging.StreamHandler()
_handler.setFormatter(_JsonFormatter())
_logger = getLogger("narrare")
_logger.handlers = [_handler]
_logger.setLevel(INFO)
_logger.propagate = False
# Keep the root logger aligned for any code that logs through it directly.
basicConfig(level=INFO, handlers=[_handler])


def _job_handlers() -> dict[str, JobHandler]:
    """The kernel's background handlers, then every registered capability's.

    A capability that wants the lane writes ``jobs.py`` exporting ``handlers``;
    nothing else changes (spec §12.1). The kernel's own handlers are the
    first source: the download job is the lane's machinery since it became
    the installation work (spec §5.6, build fact 2026-12-07) — the wizard's
    pre-user download drives it with no capability folder behind it. Active
    capabilities are walked in ``REGISTERED`` order, the same registry the
    routers and startup hooks follow; a capability without ``jobs.py`` is
    skipped. A kind two sources register is an assembly bug the merge
    refuses before the jobs worker starts, naming both registering modules.
    """
    handlers: dict[str, JobHandler] = {}
    sources: dict[str, str] = {}
    # Imported here: the kernel's handler module imports the lane's models,
    # and the api app imports both anyway — the explicit local import keeps
    # the registration order readable (kernel first, capabilities after).
    from app.kernel.embeddings.jobs import handlers as kernel_handlers

    kernel_module = "app.kernel.embeddings.jobs"
    for kind, handler in kernel_handlers.items():
        handlers[kind] = handler
        sources[kind] = kernel_module
    for capability in REGISTERED:
        if not (CAPABILITIES / capability.id / "jobs.py").is_file():
            continue
        module_name = f"app.capabilities.{capability.id}.jobs"
        # nosemgrep
        found = import_module(module_name).handlers
        for kind, handler in found.items():
            if kind in handlers:
                raise RuntimeError(
                    f"duplicate job kind {kind!r} from {sources[kind]} and {module_name}"
                )
            handlers[kind] = handler
            sources[kind] = module_name
    return handlers


def _startup_hooks() -> list[StartupHook]:
    """Every capability's declared start-up hooks, in registry order.

    A capability that wants work at boot writes ``startup.py`` exporting
    async ``start(ctx)`` and/or async ``stop(ctx)``; at least one must be
    present (spec §12.1's convention, beside ``_job_handlers``). Presence
    is probed with ``find_spec`` so an absent module is no import and no
    side effect, and the walk follows the generated registry's order —
    ``REGISTERED``, the ``CAPABILITIES`` of ``app.generated.capabilities``
    — not the filesystem. A module defining neither function, or a
    present symbol that is not a coroutine function, is an assembly bug:
    collection refuses it by capability name before any hook has started,
    the same fail-fast as the registry cross-check below.
    """
    hooks: list[StartupHook] = []
    for capability in REGISTERED:
        if importlib.util.find_spec(f"app.capabilities.{capability.id}.startup") is None:
            continue
        # nosemgrep
        module = importlib.import_module(f"app.capabilities.{capability.id}.startup")
        start = getattr(module, "start", None)
        stop = getattr(module, "stop", None)
        if start is None and stop is None:
            raise RuntimeError(
                f"capability {capability.id} startup.py defines neither start nor stop"
            )
        for name, fn in (("start", start), ("stop", stop)):
            if fn is not None and not iscoroutinefunction(fn):
                raise RuntimeError(
                    f"capability {capability.id} startup {name} is not a coroutine function"
                )
        hooks.append(StartupHook(capability.id, start, stop))
    return hooks


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Verify the database head, then validate configuration and run the jobs
    worker for the app's lifetime.

    The readiness check runs first and performs no DDL and no migration: a
    missing or behind Alembic head is refused by name, so a configuration
    check never reports a missing column as bad configuration instead of an
    upgrade that has not run. Capability start-up hooks then run in registry
    order, before the worker starts; they stop in reverse after the worker
    drains, so jobs may still use hooked resources while they finish.
    Startup errors (a refused database, bad configuration, a handler
    collision, a failed hook) propagate; after a successful startup, exiting
    the context stops the worker and then the hooks.
    """
    # Before the head check: when it fails, this line is how the operator learns
    # which database the app tried — the default included.
    getLogger("narrare").info("database %s", CONFIG.source)
    # The try opens before the hooks start, and ctx stays None until the
    # context exists: a failure in the readiness check, the validation or the
    # handler collection then stops nothing, while a failure after the
    # hooks started stops exactly the hooks start_hooks returned. When
    # start_hooks itself raises it has already unwound internally and
    # started is still empty, so nothing is stopped twice.
    started: list[StartupHook] = []
    ctx: StartupContext | None = None
    try:
        await runtime_startup_checks(DATABASE_URL)
        await verify_database_ready(DATABASE_URL)
        validate_configuration()
        handlers = _job_handlers()
        ctx = StartupContext(session_factory=Session)
        started = await start_hooks(_startup_hooks(), ctx)
        await start_worker(app, handlers)
        yield
    finally:
        try:
            await stop_worker(app)
        finally:
            if ctx is not None:
                await stop_hooks(started, ctx)


async def _database_ready() -> bool:
    """One bounded ``SELECT 1`` through the runtime engine.

    Readiness is a process probe plus a single query over the app's own
    connection: no DDL, no migration, no provider resolution. Timeout,
    connection failure and any database error all collapse to ``False`` so
    the response carries no exception text, host or database detail;
    cancellation of the request itself stays cancellation.
    """
    try:
        async with asyncio.timeout(READINESS_TIMEOUT_SECONDS):
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
    except Exception:
        return False
    return True


def create_app(dist: Path | None = None) -> FastAPI:
    """Build the API with registered capability routers and the shared routes.

    Capability routers come only from ``REGISTERED``; a filesystem/registry
    mismatch is refused at import before this runs. ``dist`` selects the web
    build; otherwise use NARRE_WEB_DIST or DEFAULT_DIST. Mount the web shell
    only when that directory contains index.html.
    """
    app = FastAPI(title="Narrare", version=__version__, lifespan=lifespan)
    # The boundary comes before every router: a foreign Host, or an unsafe
    # request with a foreign Origin, is refused before a route, dependency
    # or session runs.
    origins = allowed_origins()
    app.add_middleware(OriginGuard, allowed_origins=origins, allowed_hosts=hostnames_of(origins))
    error_handlers.register(app)

    for capability in REGISTERED:
        # nosemgrep
        app.include_router(import_module(f"app.capabilities.{capability.id}.router").router)

    # Kernel machinery beside the capability routers: the jobs lane's one read
    # route and the update check's two routes, which every capability's UI shares
    # (spec §12.1 keeps capability folders self-contained; these routes belong to
    # no capability).
    app.include_router(jobs_router)
    app.include_router(llm_calls_router)
    app.include_router(updates_router)
    app.include_router(operations_router)

    @app.get("/api/health", include_in_schema=False)
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/ready", include_in_schema=False)
    async def ready() -> JSONResponse:
        if await _database_ready():
            return JSONResponse({"status": "ready"}, status_code=200)
        return JSONResponse({"status": "not ready"}, status_code=503)

    static_delivery.mount(app, dist)
    return app


def _verify_capability_registration() -> None:
    """Refuse any router, job or hook folder the registry does not name.

    The facts files and the routers must name the same capabilities: a folder
    with a router but no capability.yaml is a half-built capability, and it
    stops here instead of shipping silently. A job or startup module outside
    the registry would otherwise be an inactive handler nobody meant to keep;
    `just generate` writes the registry back.
    """
    mounted = {folder.name for folder in CAPABILITIES.iterdir() if (folder / "router.py").exists()}
    registered = {capability.id for capability in REGISTERED}
    if mounted != registered:
        raise RuntimeError(
            f"capability folders and capability.yaml disagree on {sorted(mounted ^ registered)};"
            " run `just generate` and commit the result"
        )
    inactive = {
        folder.name
        for folder in CAPABILITIES.iterdir()
        if (folder / "jobs.py").is_file() or (folder / "startup.py").is_file()
    } - registered
    if inactive:
        raise RuntimeError(
            "capability folders carry jobs.py or startup.py but capability.yaml does not"
            f" register them: {sorted(inactive)}; run `just generate` and commit the result"
        )


_verify_capability_registration()

getLogger("narrare").info(
    "capabilities %s",
    ", ".join(
        f"{capability.id}({', '.join(capability.needs)})" if capability.needs else capability.id
        for capability in REGISTERED
    ),
)

app = create_app()
