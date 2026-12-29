"""Run one measured shard of the Python test suite.

The shard recipes `just test-shard K/N` and `just test-cov-shard K/N` call
this module. `--shard K/N` selects the files through `scripts.suite_shards`,
the xdist worker count comes from `scripts.worker_count` in mode `test`
(its human line printed like the recipes), and `--coverage` adds
`--cov --cov-branch` without XML output or the 90% ratchet. In CI each shard
writes its own data file through `COVERAGE_FILE` and the merge job combines
them and applies the ratchet to the whole report.
"""

from __future__ import annotations

import argparse
import subprocess  # nosec B404 - fixed argv pytest invocation, no shell
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

from scripts.suite_shards import select_files
from scripts.worker_count import WorkerDecision, echo_text, resolve_workers

if TYPE_CHECKING:
    from collections.abc import Sequence

Runner = Callable[..., subprocess.CompletedProcess[str]]


def build_command(files: Sequence[str], workers: int, coverage: bool = False) -> list[str]:
    """The pytest argv for the selected files, workers and optional coverage."""
    command = [sys.executable, "-m", "pytest", *files, "-v", "-n", str(workers)]
    if coverage:
        command.extend(["--cov", "--cov-branch"])
    return command


def run_test_shard(
    shard: str,
    coverage: bool = False,
    workers: str = "",
    *,
    runner: Runner | None = None,
    worker_resolver: Callable[[str], WorkerDecision] | None = None,
    file_selector: Callable[[str], Sequence[str]] | None = None,
) -> int:
    """Select the shard, resolve workers, run pytest and return its exit code."""
    run: Runner = runner if runner is not None else subprocess.run
    selected = list(file_selector(shard) if file_selector is not None else select_files(shard))
    decision = (
        worker_resolver(workers)
        if worker_resolver is not None
        else resolve_workers("test", workers)
    )
    print(echo_text("test", decision), flush=True)
    return run(build_command(selected, decision.workers, coverage)).returncode


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scripts.suite_run",
        description="Run one measured shard of the Python test suite.",
    )
    parser.add_argument("--shard", required=True, help="shard spec K/N, for example 1/2")
    parser.add_argument("--coverage", action="store_true", help="add --cov --cov-branch")
    parser.add_argument("--workers", default="", help="explicit xdist count; empty auto-sizes")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        return run_test_shard(args.shard, args.coverage, args.workers)
    except ValueError as error:
        print(f"suite_run: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
