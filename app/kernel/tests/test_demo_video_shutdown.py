"""Subprocess contracts for the demo-video shutdown watchdog."""

from __future__ import annotations

import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import TYPE_CHECKING

from scripts.demo_video import shutdown

if TYPE_CHECKING:
    import pytest

ROOT = Path(__file__).resolve().parents[3]


def _run(script: str, *, timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 fixed argv, no shell
        [sys.executable, "-c", textwrap.dedent(script)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def test_a_hung_shutdown_exits_124_with_the_stage_and_thread_stacks() -> None:
    completed = _run(
        """
        import time
        from scripts.demo_video.shutdown import shutdown_watchdog

        with shutdown_watchdog("context.close entity_interview", timeout=0.2):
            time.sleep(5)
        """,
        timeout=10,
    )

    assert completed.returncode == 124
    assert "context.close entity_interview" in completed.stderr
    assert "Thread" in completed.stderr
    assert 'File "<string>"' in completed.stderr


def test_a_fast_shutdown_cancels_the_timer_and_exits_zero() -> None:
    started = time.monotonic()
    completed = _run(
        """
        from scripts.demo_video.shutdown import DEFAULT_SHUTDOWN_TIMEOUT, shutdown_watchdog

        assert DEFAULT_SHUTDOWN_TIMEOUT == 60.0
        with shutdown_watchdog("page.close entity_interview", timeout=30):
            pass
        print("completed")
        """,
        timeout=10,
    )
    elapsed = time.monotonic() - started

    assert completed.returncode == 0
    assert completed.stdout.strip() == "completed"
    assert elapsed < 5


def test_cleanup_runs_before_the_watchdog_exits(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, int | None]] = []

    def ignore_traceback(**_kwargs: object) -> None:
        pass

    def record_exit(code: int) -> None:
        events.append(("exit", code))

    monkeypatch.setattr(shutdown.faulthandler, "dump_traceback", ignore_traceback)
    monkeypatch.setattr(shutdown.os, "_exit", record_exit)

    shutdown._expire(  # pyright: ignore[reportPrivateUsage]  the expiry order is the unit under test
        "browser.close",
        timeout=0.2,
        cleanup=lambda: events.append(("cleanup", None)),
    )

    assert events == [("cleanup", None), ("exit", 124)]


def test_a_hung_cleanup_cannot_outlive_the_watchdog() -> None:
    completed = _run(
        """
        import time
        from scripts.demo_video.shutdown import shutdown_watchdog

        def cleanup():
            time.sleep(5)

        with shutdown_watchdog(
            "browser.close", timeout=0.2, cleanup=cleanup, cleanup_timeout=0.1
        ):
            time.sleep(5)
        """,
        timeout=3,
    )

    assert completed.returncode == 124
