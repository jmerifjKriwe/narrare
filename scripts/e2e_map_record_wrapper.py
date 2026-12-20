r"""The recording pilot's measuring ASGI wrapper (uvicorn target only).

This module is imported exclusively as the uvicorn application
(scripts.e2e_map_record_wrapper:recorded_app) inside the API subprocess,
where NARRE_E2E_RECORD_DIR is armed. The recording pytest child never
imports it: its plugin module carries no wrapper, so loading the plugin
starts no Coverage, imports no app and traces nothing - the measured run
is instrumented exactly once, in the process whose requests are measured.

Attribution is task-aware: every request gets its own fresh Coverage
handle, started when the request begins and stopped and saved when it
ends, charged to the node named at the request's start. Overlapping
requests therefore each keep their own context - a request still awaiting
database work is never reset or charged to the node that merely ran last
- and work outside any request is measured by no handle at all, which is
the builder's unattributed case. A request whose marker is empty or
missing lands in __uncorrelated__; the lifespan teardown keeps one
process-wide handle saved to its own file. The builder reads every
\.coverage.* file and counts only contexts that name inventory nodes, so
serial recordings attribute exactly as before.
"""

from __future__ import annotations

import itertools
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

RECORD_ENV = "NARRE_E2E_RECORD_DIR"

_UNCORRELATED = "__uncorrelated__"


def _build_wrapper_app() -> Callable[[Mapping[str, object], object, object], object]:
    """Build the measuring wrapper around the real API app."""
    from coverage import Coverage

    out = Path(os.environ[RECORD_ENV])
    current = out / "current"
    files = itertools.count()

    def _new_handle(name: str) -> Coverage:
        return Coverage(
            source=["app"],
            concurrency=["greenlet", "thread"],
            config_file=False,
            data_file=str(out / f".coverage.{os.getpid()}.{next(files)}.{name}"),
        )

    lifespan_cov = _new_handle("lifespan")
    lifespan_cov.start()
    lifespan_cov.switch_context("__startup__")

    from app.api.main import app as real_app

    async def recorded_app(scope: Mapping[str, object], receive: object, send: object) -> object:
        if scope.get("type") == "lifespan":
            try:
                return await real_app(scope, receive, send)  # type: ignore[arg-type,misc]
            finally:
                lifespan_cov.stop()
                lifespan_cov.save()
        try:
            node = current.read_text().strip() or _UNCORRELATED
        except OSError:
            node = _UNCORRELATED
        node_name = str(node)
        cov = _new_handle(node_name.replace("/", "_")[:40] or "request")
        cov.start()
        cov.switch_context(node_name)
        try:
            return await real_app(scope, receive, send)  # type: ignore[arg-type,misc]
        finally:
            cov.stop()
            cov.save()

    return recorded_app


recorded_app: Callable[[Mapping[str, object], object, object], object] | None = None
if os.environ.get(RECORD_ENV):
    recorded_app = _build_wrapper_app()
