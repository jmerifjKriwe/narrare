"""A fail-fast watchdog for Playwright's shutdown calls.

A page close, context close, video save, browser close or the driver's own stop can
stall inside Chromium/CDP with no Python timeout of its own. The watchdog runs a
daemon timer; when it expires it names the stage, dumps every thread's stack and
exits 124, so a stalled session cannot hang the capture indefinitely.
"""

from __future__ import annotations

import faulthandler
import os
import sys
import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator

DEFAULT_SHUTDOWN_TIMEOUT = 60.0


@contextmanager
def shutdown_watchdog(stage: str, *, timeout: float = DEFAULT_SHUTDOWN_TIMEOUT) -> Generator[None]:
    """Bound one shutdown call; on expiry dump the stacks and exit 124."""

    def expire() -> None:
        print(
            f"shutdown watchdog: {stage} exceeded {timeout:.1f}s",
            file=sys.stderr,
            flush=True,
        )
        faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
        sys.stderr.flush()
        os._exit(124)

    timer = threading.Timer(timeout, expire)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
