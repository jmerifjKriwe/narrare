"""The FastAPI app: startup validation and every capability router, found by
convention. Adding a capability touches only its folder (spec §12.1): every
``app/capabilities/<name>/router.py`` is mounted, in alphabetical order.

One process serves the product. ``/api`` is the backend; when a build exists,
the shell and its hashed assets answer everything else. Leaner than a second
web server in production, and the reason the catch-all is guarded: an unknown
``/api`` path must stay JSON, and a missing bundle must stay a 404 instead of
turning into HTML the browser parses as JavaScript.
"""

import json
import logging
from collections.abc import AsyncGenerator  # noqa: TC003
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from email.utils import parsedate
from importlib import import_module
from logging import INFO, Formatter, basicConfig, getLogger
from os import environ
from os.path import isfile, realpath, sep
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response

from app.api.origin_guard import OriginGuard
from app.generated.capabilities import CAPABILITIES as REGISTERED
from app.kernel.configuration import allowed_origins, validate_configuration
from app.kernel.db.migrate import prepare_database
from app.kernel.db.session import CONFIG, DATABASE_URL
from app.kernel.jobs.router import router as jobs_router
from app.kernel.jobs.runtime import start_worker, stop_worker
from app.kernel.updates.router import router as updates_router
from app.kernel.version import __version__

if TYPE_CHECKING:
    from app.kernel.jobs.worker import JobHandler

CAPABILITIES = Path(__file__).resolve().parent.parent / "capabilities"
DEFAULT_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"


# Uvicorn configures its own loggers, not the root one, so the kernel's startup
# line about the configured providers would be dropped as an INFO record without
# this. One handler, installed once, for the app's own logger. JSON formatting
# keeps the records machine-readable for log aggregation and the llm_calls audit.
class _JsonFormatter(Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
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
    """The kernel's background handlers, then every capability's.

    A capability that wants the lane writes ``jobs.py`` exporting ``handlers``;
    nothing else changes (spec §12.1). The kernel's own handlers are the
    first source: the download job is the lane's machinery since it became
    the installation work (spec §5.6, build fact 2026-12-07) — the wizard's
    pre-user download drives it with no capability folder behind it. A kind
    two sources register is an assembly bug: the later source still takes
    the dict's last word, but the merge says so at startup — a warning
    naming both sources, not a silent overwrite. A hard exit guards
    generated output elsewhere; this is a merge of live modules, and one
    duplicate kind does not outweigh every job.
    """
    logger = getLogger("narrare")
    handlers: dict[str, JobHandler] = {}
    sources: dict[str, str] = {}
    # Imported here: the kernel's handler module imports the lane's models,
    # and the api app imports both anyway — the explicit local import keeps
    # the registration order readable (kernel first, capabilities after).
    from app.kernel.embeddings.jobs import handlers as kernel_handlers

    for kind, handler in kernel_handlers.items():
        handlers[kind] = handler
        sources[kind] = "kernel.embeddings"
    for folder in sorted(CAPABILITIES.iterdir()):
        if not (folder / "jobs.py").is_file():
            continue
        # nosemgrep
        found = import_module(f"app.capabilities.{folder.name}.jobs").handlers
        for kind, handler in found.items():
            if kind in handlers:
                logger.warning(
                    "duplicate job kind %r: %s takes %s's handler",
                    kind,
                    folder.name,
                    sources[kind],
                )
            handlers[kind] = handler
            sources[kind] = folder.name
    return handlers


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Bring the database to the history's head, then validate configuration
    and run the jobs worker for the app's lifetime.

    The migration runs first: a configuration check against an older schema
    reports the wrong problem — a missing column reads as bad configuration
    when the real answer is an upgrade that has not run yet. Startup errors
    (a refused database, bad configuration, a handler collision) propagate;
    after a successful startup, exiting the context stops the worker.
    """
    # Before the migration: when it fails, this line is how the operator learns
    # which database the app tried — the default included.
    getLogger("narrare").info("database %s", CONFIG.source)
    await prepare_database(DATABASE_URL)
    validate_configuration()
    await start_worker(app, _job_handlers())
    try:
        yield
    finally:
        await stop_worker(app)


def _not_modified(request: Request, response: Response) -> bool:
    """Whether the client's copy still matches the file's validators.

    The build-root files carry no content hash, so they are cached but
    revalidated: an unchanged file answers 304, a release that changes it
    answers 200 with the new bytes.
    """
    if_none_match = request.headers.get("if-none-match")
    if if_none_match is not None:
        etag = response.headers["etag"]
        if if_none_match.strip() == "*":
            return True
        return etag in [tag.strip().removeprefix("W/") for tag in if_none_match.split(",")]
    if_modified_since = request.headers.get("if-modified-since")
    if if_modified_since is not None:
        since = parsedate(if_modified_since)
        last = parsedate(response.headers["last-modified"])
        return since is not None and last is not None and since >= last
    return False


def _serve_shell(app: FastAPI, dist: Path) -> None:
    """Mount the built app: immutable assets, revalidated root files, uncached shell."""
    root = dist.resolve()
    inside_root = f"{root}{sep}"
    assets = root / "assets"
    inside_assets = f"{assets}{sep}"

    @app.get("/assets/{path:path}", include_in_schema=False)
    async def asset(path: str) -> FileResponse:
        # The request path arrives from the client, so it is attacker-controlled.
        # A NUL byte cannot name a file and makes realpath raise, so it is a
        # 404 before the resolve rather than a 500. Resolve it first (symlinks
        # included), then require the result to stay inside assets/. realpath
        # plus a prefix check, not resolve() plus is_relative_to(): the same
        # test in the shape static analysis can verify, so a later regression
        # reaches a reviewer as a finding instead of staying silent.
        if "\x00" in path:
            raise HTTPException(status_code=404)
        file = realpath(assets / path)
        if not file.startswith(inside_assets) or not isfile(file):
            raise HTTPException(status_code=404)
        return FileResponse(file, headers={"Cache-Control": "public, max-age=31536000, immutable"})

    @app.get("/THIRD-PARTY-NOTICES.txt", include_in_schema=False)
    async def notices() -> FileResponse:
        # The bundle inlines third-party code whose license comments the
        # minifier strips; this file is where those licenses reach the
        # recipient. Uncached like the shell: it changes with every build.
        file = root / "THIRD-PARTY-NOTICES.txt"
        if not file.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(file, headers={"Cache-Control": "no-store"})

    @app.get("/{full_path:path}", include_in_schema=False)
    async def shell(full_path: str, request: Request) -> Response:
        # Not a route of its own: the API keeps answering, JSON included.
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="not found")
        # A dot segment never names a page and a NUL byte cannot name a file;
        # the latter also makes realpath raise. Both are attacker-controlled
        # shapes, so refuse them before the filesystem check: a traversal is a
        # 404, never the shell, and a NUL byte is a 404, never a 500.
        if "\x00" in full_path or ".." in Path(full_path).parts:
            raise HTTPException(status_code=404)
        # Vite copies web/public/ to the build root, and the shell asks for
        # those files by absolute URL (fonts from the stylesheet, favicons from
        # index.html). The request path is attacker-controlled: resolve it,
        # symlinks included, and require the result to stay inside the build
        # root — the same realpath-prefix check as the assets route. Their
        # names carry no content hash: no-cache lets the browser keep the bytes
        # but revalidate, so an unchanged file costs a 304 and a release
        # replaces a changed one.
        file = realpath(root / full_path)
        if file.startswith(inside_root) and isfile(file):
            response = FileResponse(
                file,
                headers={"Cache-Control": "no-cache"},
                stat_result=Path(file).stat(),
            )
            if _not_modified(request, response):
                return Response(
                    status_code=304,
                    headers={
                        "Cache-Control": "no-cache",
                        "ETag": response.headers["etag"],
                        "Last-Modified": response.headers["last-modified"],
                    },
                )
            return response
        # A path with a suffix names a file. Serving the shell instead would
        # report a missing bundle as a 200 page and turn it into a syntax error.
        if Path(full_path).suffix:
            raise HTTPException(status_code=404)
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-store"})


def create_app(dist: Path | None = None) -> FastAPI:
    """Build the API with discovered capability routers and the shared jobs route.

    ``dist`` selects the web build; otherwise use NARRE_WEB_DIST or DEFAULT_DIST.
    Mount the web shell only when that directory contains index.html.
    """
    app = FastAPI(title="Narrare", version=__version__, lifespan=lifespan)
    # The CSRF boundary comes before every router: an unsafe request with a
    # foreign Origin is refused before a route, dependency or session runs.
    app.add_middleware(OriginGuard, allowed_origins=allowed_origins())

    for folder in sorted(path for path in CAPABILITIES.iterdir() if (path / "router.py").exists()):
        # nosemgrep
        app.include_router(import_module(f"app.capabilities.{folder.name}.router").router)

    # Kernel machinery beside the capability routers: the jobs lane's one read
    # route and the update check's two routes, which every capability's UI shares
    # (spec §12.1 keeps capability folders self-contained; these routes belong to
    # no capability).
    app.include_router(jobs_router)
    app.include_router(updates_router)

    @app.get("/api/health", include_in_schema=False)
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    shell = dist if dist is not None else Path(environ.get("NARRE_WEB_DIST", str(DEFAULT_DIST)))
    if (shell / "index.html").is_file():
        _serve_shell(app, shell)
    return app


# The facts files and the routers must name the same capabilities: a folder with
# a router but no capability.yaml is a half-built capability, and it stops here
# instead of shipping silently. `just generate` writes the registry back.
mounted = {folder.name for folder in CAPABILITIES.iterdir() if (folder / "router.py").exists()}
registered = {capability.id for capability in REGISTERED}
if mounted != registered:
    raise RuntimeError(
        f"capability folders and capability.yaml disagree on {sorted(mounted ^ registered)};"
        " run `just generate` and commit the result"
    )

getLogger("narrare").info(
    "capabilities %s",
    ", ".join(
        f"{capability.id}({', '.join(capability.needs)})" if capability.needs else capability.id
        for capability in REGISTERED
    ),
)

app = create_app()
