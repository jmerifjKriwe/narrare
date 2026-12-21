"""The built web app, served by the API: hashed assets, revalidated root files, uncached shell.

One process serves the product: ``/api`` is the backend; when a build exists, the shell and its
hashed assets answer everything else. ``mount`` is the one entry ``create_app`` calls: it resolves
the dist (explicit argument, else ``$NARRE_WEB_DIST``, else ``DEFAULT_DIST``) and registers the
routes only when that directory contains ``index.html``. The catch-all stays guarded: an unknown
``/api`` path stays JSON, and a missing bundle stays a 404 instead of turning into HTML the browser
parses as JavaScript.
"""

from email.utils import parsedate
from os import environ
from os.path import isfile, realpath, sep
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response

if TYPE_CHECKING:
    from fastapi import FastAPI

DEFAULT_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"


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


def _serve_recovery(app: FastAPI, root: Path) -> None:
    """Mount the recovery reader at its fixed address ``/recovery/``.

    The reader is a separate document, not a route of the SPA catch-all: a
    missing reader asset stays a 404 (the browser then falls back to the
    worker's cached generation), the page itself is ``no-store`` so a release
    is picked up on the next load, and the traversal rules match the shell's
    (NUL bytes and dot segments are a 404, realpath keeps symlinks inside).
    """

    @app.get("/recovery/", include_in_schema=False)
    async def recovery_page() -> FileResponse:
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/recovery", include_in_schema=False)
    async def recovery_scope(request: Request) -> RedirectResponse:
        # The slashless address is a miss of the fixed scope, not a second
        # copy: the browser lands on the scope's own document (the worker
        # intercepts exactly the scope URL). Query preserved.
        query = request.url.query
        return RedirectResponse("/recovery/" + (f"?{query}" if query else ""), status_code=308)

    @app.get("/recovery/{path:path}", include_in_schema=False)
    async def recovery_asset(path: str) -> FileResponse:
        if "\x00" in path or ".." in Path(path).parts:
            raise HTTPException(status_code=404)
        resolved = realpath(root / path)
        inside = f"{root.resolve()}{sep}"
        if not resolved.startswith(inside) or not isfile(resolved):
            raise HTTPException(status_code=404)
        return FileResponse(resolved, headers={"Cache-Control": "no-store"})


def mount(app: FastAPI, dist: Path | None) -> None:
    """Resolve the web build and mount it, if that directory contains ``index.html``.

    ``dist`` selects the web build; otherwise use ``NARRE_WEB_DIST`` or ``DEFAULT_DIST``.
    """
    shell = dist if dist is not None else Path(environ.get("NARRE_WEB_DIST", str(DEFAULT_DIST)))
    # The recovery reader's routes register BEFORE the catch-all: the SPA's
    # ``/{full_path}`` would otherwise swallow ``/recovery/`` and answer with
    # the app shell.
    recovery = shell / "recovery"
    if (recovery / "index.html").is_file():
        _serve_recovery(app, recovery)
    if (shell / "index.html").is_file():
        _serve_shell(app, shell)
