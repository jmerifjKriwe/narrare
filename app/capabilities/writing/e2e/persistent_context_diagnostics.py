"""Trace/screenshot diagnostics for manually launched persistent contexts.

With `NARRE_E2E_TRACE=1` the writing E2E conftest wraps
`browser_type.launch_persistent_context`, snapshots each context before close,
closes leaked contexts, and commits artifacts under test-results on failure.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import uuid
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, ConsoleMessage, Page, Request

_SCREENSHOT_TIMEOUT_MS = 5000
_MAX_NOTES = 500


def _slug(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", text).strip("-.")
    return slug[:100] or "test"


def _one_line(text: object) -> str:
    return str(text).replace("\r", "\\r").replace("\n", "\\n")


class _ContextState:
    def __init__(self, index: int, context: BrowserContext) -> None:
        self.index = index
        self.context = context
        self.original_close = context.close
        self.tracing = False
        self.captured = False
        self.closed = False
        self.watched_pages: set[int] = set()


class PersistentContextRecorder:
    def __init__(self, *, nodeid: str, output_dir: Path) -> None:
        self.output_dir = output_dir
        self._slug = _slug(nodeid)
        self._temp_dir = Path(tempfile.mkdtemp(prefix="narre-persistent-context-"))
        self._contexts: list[_ContextState] = []
        self._artifacts: list[tuple[str, Path]] = []
        self._notes: list[str] = []
        self._screenshot_count = 0
        self._trace_count = 0

    def watch(self, context: BrowserContext) -> BrowserContext:
        state = _ContextState(len(self._contexts) + 1, context)
        self._contexts.append(state)

        def on_page(page: Page) -> None:
            self._watch_page(state, page)

        try:
            context.on("page", on_page)
        except Exception as error:
            self._note(state, f"page listener failed: {error!r}")
        try:
            for page in list(context.pages):
                on_page(page)
        except Exception as error:
            self._note(state, f"existing pages failed: {error!r}")

        try:
            context.tracing.start(
                title=self._slug,
                screenshots=True,
                snapshots=True,
                sources=True,
            )
            state.tracing = True
        except Exception as error:
            self._note(state, f"tracing.start failed: {error!r}")

        def close(*args: Any, **kwargs: Any) -> None:
            try:
                self._capture(state)
            except Exception as error:
                self._note(state, f"capture failed: {error!r}")
            state.closed = True
            state.original_close(*args, **kwargs)

        cast("Any", context).close = close
        return context

    def _watch_page(self, state: _ContextState, page: Page) -> None:
        key = id(page)
        if key in state.watched_pages:
            return
        state.watched_pages.add(key)
        try:
            page.on("console", lambda message: self._on_console(state, message))
            page.on("pageerror", lambda error: self._on_page_error(state, error))
            page.on(
                "requestfailed",
                lambda request: self._on_request_failed(state, request),
            )
        except Exception as error:
            self._note(state, f"page listeners failed: {error!r}")

    def _on_console(self, state: _ContextState, message: ConsoleMessage) -> None:
        with suppress(Exception):
            kind = message.type
            if kind not in ("error", "warning"):
                return
            location = message.location
            url = location.get("url", "")
            line = location.get("line", location.get("lineNumber", 0))
            suffix = f" ({url}:{line})" if url else ""
            self._note(state, f"console.{kind}: {_one_line(message.text)}{suffix}")

    def _on_page_error(self, state: _ContextState, error: object) -> None:
        with suppress(Exception):
            self._note(state, f"pageerror: {_one_line(error)}")

    def _on_request_failed(self, state: _ContextState, request: Request) -> None:
        with suppress(Exception):
            failure = request.failure or ""
            self._note(state, f"requestfailed: {request.method} {request.url} ({failure})")

    def _note(self, state: _ContextState, message: str) -> None:
        if len(self._notes) >= _MAX_NOTES:
            return
        self._notes.append(f"[context {state.index}] {message}")

    def _capture(self, state: _ContextState) -> None:
        if state.captured:
            return
        state.captured = True

        try:
            pages = list(state.context.pages)
        except Exception as error:
            pages = []
            self._note(state, f"pages read failed: {error!r}")
        for page in pages:
            self._screenshot_count += 1
            path = self._temp_dir / f"screenshot-{self._screenshot_count}.png"
            try:
                if page.is_closed():
                    continue
                page.screenshot(path=str(path), timeout=_SCREENSHOT_TIMEOUT_MS)
            except Exception as error:
                with suppress(OSError):
                    path.unlink(missing_ok=True)
                self._note(state, f"screenshot failed: {error!r}")
            else:
                self._artifacts.append(("screenshot", path))

        if state.tracing:
            state.tracing = False
            self._trace_count += 1
            trace_path = self._temp_dir / f"trace-{self._trace_count}.zip"
            try:
                state.context.tracing.stop(path=str(trace_path))
            except Exception as error:
                with suppress(OSError):
                    trace_path.unlink(missing_ok=True)
                self._note(state, f"tracing.stop failed: {error!r}")
            else:
                self._artifacts.append(("trace", trace_path))

    def close_open_contexts(self) -> None:
        for state in self._contexts:
            if state.closed:
                continue
            try:
                self._capture(state)
            except Exception as error:
                self._note(state, f"capture failed: {error!r}")
            state.closed = True
            with suppress(Exception):
                state.original_close()

    def _write_notes(self) -> None:
        if not self._notes:
            return
        path = self._temp_dir / "diagnostics.txt"
        try:
            path.write_text("\n".join(self._notes) + "\n", encoding="utf-8")
        except OSError:
            return
        self._artifacts.append(("diagnostics", path))

    def _move_artifacts(self) -> None:
        destination = self.output_dir / f"{self._slug}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        moved = 0
        for _kind, path in self._artifacts:
            if not path.exists():
                continue
            try:
                destination.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(destination / path.name))
            except OSError:
                continue
            moved += 1
        if moved == 0:
            with suppress(OSError):
                destination.rmdir()

    def commit(self, *, failed: bool) -> None:
        try:
            if failed:
                self._write_notes()
                self._move_artifacts()
        finally:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
