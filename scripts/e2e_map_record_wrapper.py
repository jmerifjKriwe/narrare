"""The recording pilot's measuring ASGI wrapper (uvicorn target only).

This module is imported exclusively as the uvicorn application
(scripts.e2e_map_record_wrapper:recorded_app) inside the API subprocess,
where NARRE_E2E_RECORD_DIR is armed. The recording pytest child never
imports it: its plugin module carries no wrapper, so loading the plugin
starts no Coverage, imports no app and traces nothing - the measured run
is instrumented exactly once, in the process whose requests are measured.

Attribution is task-aware: every request gets its own fresh Coverage
handle, started when the request begins and charged to the node named at
the request's start. coverage.py's collector stack only stops the top
collector, so a request finishing out of start order DEFERS its stop: the
registry marks it finished, the response goes out immediately, and the
drain stops collectors strictly in reverse start order - each handle's
data is saved at its true stop, nothing crashes, nothing is lost. Serial
requests drain immediately, exactly as a single-handle run would. Work
outside any request is measured by no handle at all - the builder's
unattributed case - and a request whose marker is empty or missing lands
in __uncorrelated__. Two OVERLAPPING requests with different node labels
cannot be attributed apart by coverage's process-global tracer: the
wrapper records the overlap and the builder refuses to publish (same-node
overlap shares one context and stays valid). The lifespan teardown keeps one process-wide handle
under __startup__ and drains everything remaining at shutdown. The
builder reads every .coverage.* file and counts only contexts that name
inventory nodes.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

RECORD_ENV = "NARRE_E2E_RECORD_DIR"

_UNCORRELATED = "__uncorrelated__"


class _RequestCollectors:
    """Active request handles, in start order, drained in reverse.

    coverage.py's collector stack stops only the top collector, so the
    registry enforces LIFO: a request finishing out of start order is
    marked finished and its stop is deferred; the drain stops finished
    entries strictly from the tail, saving each handle's data at its true
    stop. Completion is tracked by HANDLE identity, never by node label:
    overlapping requests may share one node marker, and a label-keyed set
    would let one request's finish pop another's running handle.
    drain_all flushes whatever remains at shutdown.
    """

    def __init__(
        self,
        new_handle: Callable[[str], object],
        on_overlap: Callable[[str, str], None] | None = None,
    ) -> None:
        self._new_handle = new_handle
        self._on_overlap = on_overlap
        self._order: list[object] = []
        self._finished: set[object] = set()
        self._labels: dict[object, str] = {}
        self._active: dict[str, int] = {}

    def _active_nodes(self) -> list[str]:
        return [node for node, count in self._active.items() if count > 0]

    def start(self, node: str) -> object:
        handle = self._new_handle(node)
        handle.start()  # type: ignore[attr-defined]
        handle.switch_context(node)  # type: ignore[attr-defined]
        self._order.append(handle)
        self._labels[handle] = node
        others = [active for active in self._active_nodes() if active != node]
        self._active[node] = self._active.get(node, 0) + 1
        if others and self._on_overlap is not None:
            # process-global tracer: two different active nodes cannot be
            # attributed apart - the recording is marked incomplete
            self._on_overlap(others[0], node)
        return handle

    def finish(self, handle: object) -> None:
        """Mark this handle finished; the drain does the actual stop."""
        node = self._labels.get(handle, "")
        if node:
            count = self._active.get(node, 0) - 1
            if count > 0:
                self._active[node] = count
            else:
                self._active.pop(node, None)
        self._finished.add(handle)
        self._drain()

    def _drain(self) -> None:
        # stop finished handles strictly from the tail: coverage.py's
        # collector stack only ever stops the top collector
        while self._order and self._order[-1] in self._finished:
            handle = self._order.pop()
            self._finished.discard(handle)
            self._labels.pop(handle, None)
            handle.stop()  # type: ignore[attr-defined]
            handle.save()  # type: ignore[attr-defined]

    def drain_all(self) -> None:
        self._finished.update(self._order)
        self._drain()


def _build_wrapper_app() -> Callable[[Mapping[str, object], object, object], object]:
    """Build the measuring wrapper around the real API app."""
    from coverage import Coverage

    out = Path(os.environ[RECORD_ENV])
    current = out / "current"
    files = itertools.count()

    def _new_handle(name: str) -> Coverage:
        # node ids carry slashes: flatten the name so the data file stays one
        # file beside the record dir instead of materializing a directory
        # tree that the builder would later try to read as SQLite
        flat = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)[:60]
        return Coverage(
            source=["app"],
            concurrency=["greenlet", "thread"],
            config_file=False,
            data_file=str(out / f".coverage.{os.getpid()}.{next(files)}.{flat or 'request'}"),
        )

    lifespan_cov = _new_handle("lifespan")
    lifespan_cov.start()
    lifespan_cov.switch_context("__startup__")

    def _note_overlap(first: str, second: str) -> None:
        with (
            contextlib.suppress(OSError),
            (out / "overlap.jsonl").open("a", encoding="utf-8") as handle,
        ):
            handle.write(json.dumps({"first": first, "second": second}) + "\n")

    collectors = _RequestCollectors(_new_handle, on_overlap=_note_overlap)

    from app.api.main import app as real_app

    async def recorded_app(scope: Mapping[str, object], receive: object, send: object) -> object:
        if scope.get("type") == "lifespan":
            try:
                return await real_app(scope, receive, send)  # type: ignore[arg-type,misc]
            finally:
                # LIFO: the lifespan handle started first, so it stops last.
                # Draining the request handles first keeps the collector
                # stack honest even for requests still in flight (their
                # data is saved), and the lifespan save still runs.
                collectors.drain_all()
                lifespan_cov.stop()
                lifespan_cov.save()
        try:
            node = current.read_text().strip() or _UNCORRELATED
        except OSError:
            node = _UNCORRELATED
        handle = collectors.start(str(node))
        try:
            return await real_app(scope, receive, send)  # type: ignore[arg-type,misc]
        finally:
            collectors.finish(handle)

    return recorded_app


recorded_app: Callable[[Mapping[str, object], object, object], object] | None = None
if os.environ.get(RECORD_ENV):
    recorded_app = _build_wrapper_app()
