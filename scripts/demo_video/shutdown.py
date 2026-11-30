"""A fail-fast watchdog for Playwright's shutdown calls.

A page close, context close, video save, browser close or the driver's own stop can
stall inside Chromium/CDP with no Python timeout of its own. The watchdog runs a
daemon timer; when it expires it names the stage, dumps every thread's stack,
gives the run-scoped cleanup a bounded chance to stop its processes and database,
and exits 124, so a stalled session cannot hang the capture indefinitely.
"""

from __future__ import annotations

import faulthandler
import os
import sys
import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

DEFAULT_SHUTDOWN_TIMEOUT = 60.0
DEFAULT_CLEANUP_TIMEOUT = 45.0


def _bounded_cleanup(stage: str, cleanup: Callable[[], None], timeout: float) -> None:
    """Run cleanup in one daemon thread without letting it outlive the watchdog."""
    finished = threading.Event()

    def run() -> None:
        try:
            cleanup()
        except Exception as error:
            print(f"shutdown cleanup: {stage}: {error}", file=sys.stderr, flush=True)
        finally:
            finished.set()

    thread = threading.Thread(target=run, name="demo-video-shutdown-cleanup", daemon=True)
    thread.start()
    if not finished.wait(timeout):
        print(
            f"shutdown cleanup: {stage} exceeded {timeout:.1f}s",
            file=sys.stderr,
            flush=True,
        )


def _expire(
    stage: str,
    *,
    timeout: float,
    cleanup: Callable[[], None] | None,
    cleanup_timeout: float = DEFAULT_CLEANUP_TIMEOUT,
) -> None:
    """Dump the stalled stacks, clean this run if possible, then exit 124."""
    print(
        f"shutdown watchdog: {stage} exceeded {timeout:.1f}s",
        file=sys.stderr,
        flush=True,
    )
    faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
    sys.stderr.flush()
    if cleanup is not None:
        _bounded_cleanup(stage, cleanup, cleanup_timeout)
    os._exit(124)


@contextmanager
def shutdown_watchdog(
    stage: str,
    *,
    timeout: float = DEFAULT_SHUTDOWN_TIMEOUT,
    cleanup: Callable[[], None] | None = None,
    cleanup_timeout: float = DEFAULT_CLEANUP_TIMEOUT,
) -> Generator[None]:
    """Bound one shutdown call; clean this run on expiry, then exit 124."""
    timer = threading.Timer(
        timeout,
        _expire,
        args=(stage,),
        kwargs={"timeout": timeout, "cleanup": cleanup, "cleanup_timeout": cleanup_timeout},
    )
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
