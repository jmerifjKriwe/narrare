"""Portable xdist worker sizing for the ``test`` and ``test-e2e`` gates.

The sizing that used to live as two divergent shell blocks in the justfile,
preserving today's numbers verbatim:

- mode ``test``: 4 workers at >= 4000 MB available, 2 at >= 2000 MB, else 1,
  capped at ``os.cpu_count()`` where it returns a count;
- mode ``e2e``: 2 workers at >= 6000 MB available, else 1, never cpu-capped
  (the old ``test-e2e`` read no core count).

Thresholds are the recipes' megabyte figures (their ``MemAvailable`` kB
divided by 1024), not round binary gigabytes: 4000 MB is where the old
``test`` recipe crossed to 4.

Bypass semantics are likewise the recipes', in their order: a non-empty
``NARRE_E2E_ATTACH`` forces 0 (serial on the attached instance) and is tested
first, so it beats an explicit count; an explicit non-empty ``--workers``
wins over sizing and is never capped. An unparseable explicit count raises
``ValueError`` — loud, as pytest receiving it would have been.

Decision order: the attached serial bypass wins first, then an explicit
count, then portable memory probing — and every probe degrades to
the next instead of aborting. The ``/proc/meminfo`` ``MemAvailable`` parse
comes first where readable (Linux: the recipes' own source, so today's
numbers and timing source are preserved exactly), then ``os.sysconf``
(``SC_AVPHYS_PAGES`` * ``SC_PAGE_SIZE``) where both ``os.sysconf`` and
``os.sysconf_names`` exist and name those keys, then the Windows
``GlobalMemoryStatusEx`` available physical memory via ``ctypes``.
Finding nothing yields ``None``, which sizes at the below-lowest threshold
(1 worker) — never an abort, and never a guessed cap: ``cpu_count()`` of
``None`` caps nothing.

CLI: ``uv run python -m scripts.worker_count --mode test|e2e --workers N``
prints the count on stdout and the recipes' human echoes on stderr, so a
recipe line fails loud when this helper fails. Stdlib only.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

Mode = Literal["test", "e2e"]

# The available-pages key is ``SC_AVPHYS_PAGES`` — verified against Python's
# ``os.sysconf_names``, which has no ``SC_AVAIL_PHYS``. Naming these wrong
# would not raise here; it would silently size every sysconf host at 1. The
# unit tests membership-assert both names so a wrong constant fails loudly.
SYS_CONF_AVAILABLE_PAGES = "SC_AVPHYS_PAGES"
SYS_CONF_PAGE_SIZE = "SC_PAGE_SIZE"
SYS_CONF_KEYS: tuple[str, str] = (SYS_CONF_AVAILABLE_PAGES, SYS_CONF_PAGE_SIZE)

PROC_MEMINFO = Path("/proc/meminfo")

_MIB = 1024 * 1024

# (available MB at-or-above, workers), highest first. The recipes' figures.
_THRESHOLDS_MB: dict[Mode, tuple[tuple[int, int], ...]] = {
    "test": ((4000, 4), (2000, 2)),
    "e2e": ((6000, 2),),
}


def _available_from_sysconf() -> int | None:
    # Both attributes are absent entirely on Windows, so the guards must
    # precede any access to either.
    if not hasattr(os, "sysconf") or not hasattr(os, "sysconf_names"):
        return None
    if (
        SYS_CONF_AVAILABLE_PAGES not in os.sysconf_names
        or SYS_CONF_PAGE_SIZE not in os.sysconf_names
    ):
        return None
    try:
        pages = os.sysconf(SYS_CONF_AVAILABLE_PAGES)
        page_size = os.sysconf(SYS_CONF_PAGE_SIZE)
    except KeyError, OSError, ValueError:
        return None
    if pages < 0 or page_size <= 0:
        return None
    return pages * page_size


def _available_from_proc_meminfo() -> int | None:
    try:
        lines = PROC_MEMINFO.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        if line.startswith("MemAvailable:"):
            parts = line.split()
            if len(parts) < 2:
                return None
            try:
                kib = int(parts[1])
            except ValueError:
                return None
            return kib * 1024 if kib >= 0 else None
    return None


def _available_from_windows() -> int | None:
    if os.name != "nt":
        return None

    class MemoryStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_uint32),
            ("dwMemoryLoad", ctypes.c_uint32),
            ("ullTotalPhys", ctypes.c_uint64),
            ("ullAvailPhys", ctypes.c_uint64),
            ("ullTotalPageFile", ctypes.c_uint64),
            ("ullAvailPageFile", ctypes.c_uint64),
            ("ullTotalVirtual", ctypes.c_uint64),
            ("ullAvailVirtual", ctypes.c_uint64),
            ("ullAvailExtendedVirtual", ctypes.c_uint64),
        ]

    status = MemoryStatusEx()
    status.dwLength = ctypes.sizeof(MemoryStatusEx)
    windll = cast("ctypes.WinDLL | None", getattr(ctypes, "windll", None))
    if windll is None:
        return None
    try:
        kernel32 = cast("ctypes.WinDLL", windll.kernel32)
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
    except AttributeError, OSError:
        return None
    available = int(status.ullAvailPhys)
    return available if available >= 0 else None


def available_memory_bytes() -> int | None:
    """Available physical memory in bytes, or ``None`` when no probe answers."""
    for probe in (_available_from_proc_meminfo, _available_from_sysconf, _available_from_windows):
        available = probe()
        if available is not None:
            return available
    return None


def _threshold_workers(mode: Mode, available_bytes: int | None) -> int:
    if available_bytes is None:
        return 1
    available_mb = available_bytes // _MIB
    for threshold_mb, workers in _THRESHOLDS_MB[mode]:
        if available_mb >= threshold_mb:
            return workers
    return 1


def decide_workers(
    mode: Mode,
    workers: str = "",
    *,
    attached: bool = False,
    available_bytes: int | None = None,
    cpu_count: int | None = None,
) -> int:
    """The sizing decision for already-probed inputs; probes nothing itself.

    ``attached`` (a non-empty ``NARRE_E2E_ATTACH``) is tested first, as the
    recipes tested it, so it beats an explicit count. Only auto-sized
    ``test`` workers are cpu-capped, and only when ``cpu_count`` is a count:
    ``None`` (``os.cpu_count()`` found nothing) caps nothing.
    """
    if mode not in _THRESHOLDS_MB:
        raise ValueError(f"unknown worker sizing mode: {mode!r}")
    if attached:
        return 0
    if workers:
        return int(workers)
    sized = _threshold_workers(mode, available_bytes)
    if mode == "test" and cpu_count is not None:
        return min(sized, cpu_count)
    return sized


@dataclass(frozen=True)
class WorkerDecision:
    """A resolved worker count plus the context its echo line needs.

    Public for Task 4's E2E entry, which imports this module and must print
    the recipes' echo strings itself: ``resolve_workers`` probes and
    decides, ``echo_text`` renders the HEAD line for the decision."""

    workers: int
    """The count to hand to pytest's ``-n``."""

    available_mb: int | None
    """Available memory in MB when the count was auto-sized, else ``None``."""

    attached_value: str
    """The ``NARRE_E2E_ATTACH`` value when attached, else ``""``."""

    explicit: bool
    """Whether an explicit ``--workers`` argument supplied the count."""


def resolve_workers(mode: Mode, workers: str = "") -> WorkerDecision:
    """Resolve the count for ``mode``, probing only what the branch needs,
    as the recipes probed only on the auto-sized path: attached and
    explicit counts never read memory. An attached run's decision is never
    ``explicit``, even when a count was also passed (attach is tested
    first, as in the recipes)."""
    attached_value = os.environ.get("NARRE_E2E_ATTACH", "")
    if attached_value or workers:
        return WorkerDecision(
            workers=decide_workers(mode, workers, attached=bool(attached_value)),
            available_mb=None,
            attached_value=attached_value,
            explicit=bool(workers) and not attached_value,
        )
    available = available_memory_bytes()
    return WorkerDecision(
        workers=decide_workers(
            mode,
            workers,
            available_bytes=available,
            cpu_count=os.cpu_count(),
        ),
        available_mb=available // _MIB if available is not None else None,
        attached_value="",
        explicit=False,
    )


def worker_count(mode: Mode, workers: str = "") -> int:
    """The worker count for ``mode``, probing memory, cpus and the
    ``NARRE_E2E_ATTACH`` environment as the recipes did. Task 4's E2E entry
    imports this (or ``resolve_workers`` + ``echo_text`` when it needs the
    echo line too) rather than shelling out to the CLI."""
    return resolve_workers(mode, workers).workers


def echo_text(mode: Mode, decision: WorkerDecision) -> str:
    """The recipes' human line for a decision, without the trailing newline.

    Public for Task 4's E2E entry: the e2e strings (attached instance and
    auto-sized memory) are reachable here, not only through the CLI."""
    if decision.attached_value:
        if mode == "test":
            return "tests serial on the attached instance"
        return f"E2E attached at {decision.attached_value} on -n 0"
    prefix = "tests" if mode == "test" else "E2E"
    if decision.explicit:
        return f"{prefix} on {decision.workers} worker(s)"
    available_mb = decision.available_mb if decision.available_mb is not None else 0
    return f"{prefix} on {decision.workers} worker(s); {available_mb} MB available"


def _echo(mode: Mode, decision: WorkerDecision) -> None:
    """Print the decision's line on stderr so stdout stays the bare count."""
    print(echo_text(mode, decision), file=sys.stderr)


# Backwards-compatible private aliases for existing internal callers/tests.
_Decision = WorkerDecision
_resolve = resolve_workers


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="scripts.worker_count",
        description="Print the pytest xdist worker count for a mode.",
    )
    parser.add_argument(
        "--mode", required=True, choices=("test", "e2e"), help="sizing thresholds to apply"
    )
    parser.add_argument("--workers", default="", help="explicit count; empty auto-sizes")
    args = parser.parse_args(argv)
    mode = cast("Mode", args.mode)
    try:
        decision = resolve_workers(mode, cast("str", args.workers))
    except ValueError as exc:
        print(f"worker_count: {exc}", file=sys.stderr)
        return 2
    _echo(mode, decision)
    print(decision.workers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
