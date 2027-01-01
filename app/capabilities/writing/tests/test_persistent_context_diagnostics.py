"""Unit tests for the manual persistent-context diagnostics recorder."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from app.capabilities.writing.e2e.persistent_context_diagnostics import (
    PersistentContextRecorder,
)


class _Tracing:
    def __init__(self) -> None:
        self.started: dict[str, Any] | None = None

    def start(self, **kwargs: Any) -> None:
        self.started = kwargs

    def stop(self, *, path: str) -> None:
        Path(path).write_bytes(b"trace")


class _Emitter:
    def __init__(self) -> None:
        self.listeners: dict[str, list[Any]] = {}

    def on(self, event: str, callback: Any) -> None:
        self.listeners.setdefault(event, []).append(callback)

    def emit(self, event: str, *args: Any) -> None:
        for callback in self.listeners.get(event, []):
            callback(*args)


class _Page(_Emitter):
    def is_closed(self) -> bool:
        return False

    def screenshot(self, *, path: str, timeout: int | None = None) -> None:
        Path(path).write_bytes(b"png")


class _Context(_Emitter):
    def __init__(self) -> None:
        super().__init__()
        self.pages = [_Page()]
        self.tracing = _Tracing()
        self.close_calls = 0

    def close(self) -> None:
        self.close_calls += 1


def _recorder(tmp_path: Path, name: str) -> tuple[PersistentContextRecorder, Path]:
    output = tmp_path / "test-results"
    return PersistentContextRecorder(nodeid=f"tests/test_x.py::{name}", output_dir=output), output


def test_recorder_commits_screenshot_trace_and_notes_on_failure(tmp_path: Path) -> None:
    recorder, output = _recorder(tmp_path, "test_failure")
    context: Any = _Context()
    page: Any = context.pages[0]
    recorder.watch(context)
    assert context.tracing.started == {
        "title": "tests-test_x.py-test_failure",
        "screenshots": True,
        "snapshots": True,
        "sources": True,
    }
    page.emit(
        "console",
        SimpleNamespace(
            type="error",
            text="boom",
            location={
                "url": "http://x/a.js",
                "line": 7,
                "column": 3,
                "lineNumber": 7,
                "columnNumber": 3,
            },
        ),
    )
    page.emit("console", SimpleNamespace(type="log", text="ignored", location={}))
    page.emit("pageerror", RuntimeError("kaputt"))
    page.emit(
        "requestfailed", SimpleNamespace(method="GET", url="http://x/api", failure="net::ERR")
    )
    context.close()
    assert context.close_calls == 1
    leaked: Any = _Context()
    recorder.watch(leaked)
    recorder.close_open_contexts()
    assert leaked.close_calls == 1
    recorder.commit(failed=True)

    folder = next(output.iterdir())
    assert (folder / "screenshot-1.png").read_bytes() == b"png"
    assert (folder / "trace-1.zip").read_bytes() == b"trace"
    notes = (folder / "diagnostics.txt").read_text(encoding="utf-8")
    assert "console.error: boom (http://x/a.js:7)" in notes
    assert "ignored" not in notes
    assert "pageerror: kaputt" in notes
    assert "requestfailed: GET http://x/api (net::ERR)" in notes

    passed, passed_output = _recorder(tmp_path / "pass", "test_pass")
    passing: Any = _Context()
    passed.watch(passing)
    passing.close()
    passed.commit(failed=False)
    assert not passed_output.exists()
