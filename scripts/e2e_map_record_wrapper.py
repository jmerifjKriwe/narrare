"""The recording pilot's measuring ASGI wrapper (uvicorn target only).

This module is imported exclusively as the uvicorn application
(scripts.e2e_map_record_wrapper:recorded_app) inside the API subprocess,
where NARRE_E2E_RECORD_DIR is armed. The recording pytest child never
imports it: its plugin module carries no wrapper, so loading the plugin
starts no Coverage, imports no app and traces nothing - the measured run
is instrumented exactly once, in the process whose requests are measured.

Import-time coverage start, lifespan-time save; every request switches the
dynamic context to the node named when the request began, so the whole
request - overlapping or slow work included - is charged to its origin
node. The finally resets the context: between requests, and for any
request that started outside a node, coverage lands in __background__
instead of staying on whichever node ran last. Startup imports land in the
__startup__ context and never count towards a node.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

RECORD_ENV = "NARRE_E2E_RECORD_DIR"

# Coverage contexts that never belong to a node, by construction.
_UNCORRELATED = "__uncorrelated__"
_BACKGROUND = "__background__"


def _build_wrapper_app() -> Callable[[Mapping[str, object], object, object], object]:
    """Build the measuring wrapper around the real API app."""
    from coverage import Coverage

    out = Path(os.environ[RECORD_ENV])
    current = out / "current"
    cov = Coverage(
        source=["app"],
        concurrency=["greenlet", "thread"],
        config_file=False,
        data_file=str(out / f".coverage.{os.getpid()}"),
    )
    cov.start()
    cov.switch_context("__startup__")

    from app.api.main import app as real_app

    async def recorded_app(scope: Mapping[str, object], receive: object, send: object) -> object:
        if scope.get("type") == "lifespan":
            try:
                return await real_app(scope, receive, send)  # type: ignore[arg-type,misc]
            finally:
                cov.stop()
                cov.save()
        try:
            node = current.read_text().strip() or _UNCORRELATED
        except OSError:
            node = _UNCORRELATED
        cov.switch_context(node)
        try:
            return await real_app(scope, receive, send)  # type: ignore[arg-type,misc]
        finally:
            cov.switch_context(_BACKGROUND)

    return recorded_app


recorded_app: Callable[[Mapping[str, object], object, object], object] | None = None
if os.environ.get(RECORD_ENV):
    recorded_app = _build_wrapper_app()
