"""Refresh scripts/test_durations.json from successful ci.yml test job logs.

Without arguments the CLI resolves the last three successful ci.yml push
runs on main that actually ran successful test jobs through `gh api` (paging
past docs-only or unchanged runs that skipped tests), fetches every successful
`tests / tests...` matrix job's log, parses pytest's `--durations` lines with
``scripts.pytest_durations``, keeps the slowest observed seconds per test file
across all jobs and runs, rounds to integer seconds (at least 1) and writes
``scripts/test_durations.json``. Passing explicit run ids reads those runs
instead of querying the latest ci.yml history.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv gh invocations, no shell
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.pytest_durations import parse_durations, summarize  # noqa: E402  # run by path

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

DURATIONS_PATH = ROOT / "scripts" / "test_durations.json"
WORKFLOW_FILE = "ci.yml"
RUN_LIMIT = 3
RUN_PAGE_SIZE = 20
_TEST_JOB_NAME = re.compile(r"^tests / tests(?: \(.+\))?$")
_PAGE_SIZE = 100


class DurationError(Exception):
    """The duration refresh could not read or interpret CI data."""


def _object(value: object, what: str) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise DurationError(f"{what} is not an object")
    return cast("Mapping[str, object]", value)


def _items(value: object, what: str) -> list[object]:
    if not isinstance(value, list):
        raise DurationError(f"{what} is not a list")
    return cast("list[object]", value)


def _integer_id(value: object, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DurationError(f"{what} has no integer id")
    return value


def is_successful_test_job(job: Mapping[str, object]) -> bool:
    """Whether a workflow job is a successful `tests / tests` shard job."""
    if job.get("conclusion") != "success":
        return False
    name = job.get("name")
    return isinstance(name, str) and _TEST_JOB_NAME.match(name) is not None


def select_job_ids(jobs: Iterable[Mapping[str, object]]) -> list[int]:
    """Ids of successful test jobs, in the order the API returned them."""
    ids: list[int] = []
    for job in jobs:
        if not is_successful_test_job(job):
            continue
        job_id = job.get("id")
        if isinstance(job_id, bool) or not isinstance(job_id, int):
            raise DurationError(f"successful test job {job.get('name')!r} has no integer id")
        ids.append(job_id)
    return ids


def merge_max_durations(measurements: Iterable[Mapping[str, float]]) -> dict[str, float]:
    """Keep the slowest observed seconds per test file across jobs and runs."""
    merged: dict[str, float] = {}
    for measurement in measurements:
        for path, seconds in measurement.items():
            merged[path] = max(merged.get(path, 0.0), seconds)
    return dict(sorted(merged.items()))


def round_seconds(seconds: float) -> int:
    """Round a duration to whole seconds, never below one."""
    return max(1, round(seconds))


def round_durations(files: Mapping[str, float]) -> dict[str, int]:
    """Round each measured file duration and return sorted keys."""
    return {path: round_seconds(seconds) for path, seconds in sorted(files.items())}


def source_note(run_ids: Sequence[int]) -> str:
    """The JSON source note naming the measured runs and refresh command."""
    ids = ", ".join(str(run_id) for run_id in sorted(set(run_ids)))
    return (
        f"Measured from successful test jobs of ci.yml run(s) {ids}; "
        "refresh with uv run python -m scripts.suite_durations"
    )


def runs_endpoint(page: int = 1) -> str:
    return (
        f"repos/{{owner}}/{{repo}}/actions/workflows/{WORKFLOW_FILE}/runs"
        f"?branch=main&event=push&status=success&per_page={RUN_PAGE_SIZE}&page={page}"
    )


def jobs_endpoint(run_id: int, page: int = 1) -> str:
    return f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/jobs?per_page={_PAGE_SIZE}&page={page}"


def job_log_endpoint(job_id: int) -> str:
    return f"repos/{{owner}}/{{repo}}/actions/jobs/{job_id}/logs"


def fetch_run_ids(call_json: Callable[[str], object], *, limit: int = RUN_LIMIT) -> list[int]:
    """Resolve the latest successful ci.yml push runs with test jobs.

    Docs-only and unchanged main runs can skip the test job entirely, so only
    runs carrying at least one successful `tests / tests...` job count. Pages
    through run history until `limit` such runs are found or the history
    ends; fails only when none are found.
    """
    run_ids: list[int] = []
    page = 1
    while len(run_ids) < limit:
        payload = _object(call_json(runs_endpoint(page)), "workflow runs answer")
        raw_runs = _items(payload.get("workflow_runs"), "workflow runs answer workflow_runs")
        if not raw_runs:
            break
        for raw_run in raw_runs:
            run = _object(raw_run, "workflow run entry")
            run_id = _integer_id(run.get("id"), "workflow run")
            if fetch_job_ids(run_id, call_json):
                run_ids.append(run_id)
                if len(run_ids) == limit:
                    break
        if len(raw_runs) < RUN_PAGE_SIZE:
            break
        page += 1
    if not run_ids:
        raise DurationError("no successful ci.yml push runs on main with test jobs")
    return run_ids


def fetch_job_ids(run_id: int, call_json: Callable[[str], object]) -> list[int]:
    """Fetch every page of a run's jobs and select the successful test shards."""
    job_ids: list[int] = []
    page = 1
    while True:
        payload = _object(call_json(jobs_endpoint(run_id, page)), f"jobs answer for run {run_id}")
        raw_jobs = _items(payload.get("jobs"), f"jobs answer for run {run_id} jobs")
        jobs = [_object(raw_job, "job entry") for raw_job in raw_jobs]
        job_ids.extend(select_job_ids(jobs))
        if len(raw_jobs) < _PAGE_SIZE:
            break
        page += 1
    return job_ids


def gather_durations(
    run_ids: Sequence[int],
    *,
    call_json: Callable[[str], object],
    call_text: Callable[[str], str],
) -> tuple[list[int], dict[str, int]]:
    """Resolve runs, parse the selected job logs and return rounded file seconds."""
    resolved = list(run_ids) if run_ids else fetch_run_ids(call_json)
    measurements: list[dict[str, float]] = []
    job_count = 0
    for run_id in resolved:
        for job_id in fetch_job_ids(run_id, call_json):
            job_count += 1
            measurements.append(parse_durations(call_text(job_log_endpoint(job_id))))
    if job_count == 0:
        raise DurationError("no successful test jobs found for the selected ci.yml run(s)")
    merged = merge_max_durations(measurements)
    if not merged:
        raise DurationError("no pytest durations found in the selected job logs")
    return resolved, round_durations(merged)


def _run_gh_api(endpoint: str) -> str:
    executable = shutil.which("gh")
    if executable is None:
        raise DurationError("gh is not on PATH")
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, "api", endpoint],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        reason = completed.stderr.strip() or "no error output"
        raise DurationError(f"gh api {endpoint} failed: {reason}")
    return completed.stdout


def _gh_json(endpoint: str) -> object:
    output = _run_gh_api(endpoint)
    try:
        return json.loads(output)
    except json.JSONDecodeError as error:
        raise DurationError(f"gh api {endpoint} returned invalid JSON: {error}") from error


def _gh_text(endpoint: str) -> str:
    return _run_gh_api(endpoint)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scripts.suite_durations",
        description=(
            "Measure per-file Python test durations from ci.yml test job logs and write "
            "scripts/test_durations.json."
        ),
    )
    parser.add_argument(
        "run_ids",
        nargs="*",
        type=int,
        help=(
            "ci.yml run ids to read; default: latest 3 successful push runs on main with test jobs"
        ),
    )
    return parser


def _atomic_write_text(path: Path, text: str) -> None:
    """Write text to a sibling temporary file, flush it and replace path atomically."""
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        try:
            handle = os.fdopen(fd, "w", encoding="utf-8")
        except OSError:
            with suppress(OSError):
                os.close(fd)
            raise
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except BaseException:
        with suppress(OSError):
            temp_path.unlink()
        raise


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        resolved, files = gather_durations(args.run_ids, call_json=_gh_json, call_text=_gh_text)
        _atomic_write_text(DURATIONS_PATH, summarize(source_note(resolved), files))
    except (DurationError, OSError) as error:
        print(f"suite_durations: {error}", file=sys.stderr)
        return 2
    display = (
        DURATIONS_PATH.relative_to(ROOT).as_posix()
        if DURATIONS_PATH.is_relative_to(ROOT)
        else str(DURATIONS_PATH)
    )
    print(f"suite_durations: wrote {len(files)} file duration(s) to {display}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
