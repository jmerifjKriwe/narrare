"""Refresh scripts/e2e_durations.json from successful Nightly E2E job logs.

Without arguments the CLI resolves the last three successful scheduled
Nightly runs on main that actually ran successful E2E legs through
`gh api` (paging past runs that skipped E2E on unchanged main), fetches
every successful `e2e-suites (...) / e2e` matrix job's log, parses pytest's
`--durations` lines with ``scripts.pytest_durations``, keeps the slowest
observed seconds per spec file across all jobs and runs, rounds to integer
seconds (at least 1) and writes ``scripts/e2e_durations.json``. Passing
explicit run ids reads those runs instead of querying the latest Nightly
history.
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
from pathlib import Path
from typing import TYPE_CHECKING, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.pytest_durations import parse_durations, summarize  # noqa: E402  # run by path

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

DURATIONS_PATH = ROOT / "scripts" / "e2e_durations.json"
WORKFLOW_FILE = "nightly.yml"
RUN_LIMIT = 3
RUN_PAGE_SIZE = 20
_E2E_JOB_NAME = re.compile(r"^e2e-suites \(.+\) / e2e$")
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


def is_successful_e2e_job(job: Mapping[str, object]) -> bool:
    """Whether a workflow job is a successful `e2e-suites (...) / e2e` leg."""
    if job.get("conclusion") != "success":
        return False
    name = job.get("name")
    return isinstance(name, str) and _E2E_JOB_NAME.match(name) is not None


def select_job_ids(jobs: Iterable[Mapping[str, object]]) -> list[int]:
    """Ids of successful E2E leg jobs, in the order the API returned them."""
    ids: list[int] = []
    for job in jobs:
        if not is_successful_e2e_job(job):
            continue
        job_id = job.get("id")
        if isinstance(job_id, bool) or not isinstance(job_id, int):
            raise DurationError(f"successful E2E job {job.get('name')!r} has no integer id")
        ids.append(job_id)
    return ids


def merge_max_durations(measurements: Iterable[Mapping[str, float]]) -> dict[str, float]:
    """Keep the slowest observed seconds per spec file across jobs and runs."""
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
        f"Measured from successful e2e jobs of Nightly run(s) {ids}; "
        "refresh with uv run python -m scripts.e2e_durations"
    )


def runs_endpoint(page: int = 1) -> str:
    return (
        f"repos/{{owner}}/{{repo}}/actions/workflows/{WORKFLOW_FILE}/runs"
        f"?branch=main&event=schedule&status=success&per_page={RUN_PAGE_SIZE}&page={page}"
    )


def jobs_endpoint(run_id: int, page: int = 1) -> str:
    return f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/jobs?per_page={_PAGE_SIZE}&page={page}"


def job_log_endpoint(job_id: int) -> str:
    return f"repos/{{owner}}/{{repo}}/actions/jobs/{job_id}/logs"


def fetch_run_ids(call_json: Callable[[str], object], *, limit: int = RUN_LIMIT) -> list[int]:
    """Resolve the latest successful scheduled Nightly runs with E2E jobs.

    Successful runs on unchanged main can skip the E2E matrix entirely, so
    only runs carrying at least one successful ``e2e-suites (...) / e2e``
    job count. Pages through run history until ``limit`` such runs are
    found or the history ends; fails only when none are found.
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
        raise DurationError("no successful scheduled Nightly runs on main with E2E jobs")
    return run_ids


def fetch_job_ids(run_id: int, call_json: Callable[[str], object]) -> list[int]:
    """Fetch every page of a run's jobs and select the successful E2E legs."""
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
        raise DurationError("no successful e2e jobs found for the selected Nightly run(s)")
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


def write_durations(path: Path, text: str) -> None:
    """Atomically write ``text`` to ``path`` via a sibling temp file then replace.

    A failed write or replace removes the temporary file and leaves any
    existing destination untouched, so the JSON never becomes invalid.
    """
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temp_path = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    except BaseException:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scripts.e2e_durations",
        description=(
            "Measure per-spec E2E durations from Nightly e2e job logs and write "
            "scripts/e2e_durations.json."
        ),
    )
    parser.add_argument(
        "run_ids",
        nargs="*",
        type=int,
        help="Nightly run ids to read; default: latest 3 scheduled runs on main with E2E jobs",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        resolved, files = gather_durations(args.run_ids, call_json=_gh_json, call_text=_gh_text)
        write_durations(DURATIONS_PATH, summarize(source_note(resolved), files))
    except (DurationError, OSError) as error:
        print(f"e2e_durations: {error}", file=sys.stderr)
        return 2
    display = (
        DURATIONS_PATH.relative_to(ROOT).as_posix()
        if DURATIONS_PATH.is_relative_to(ROOT)
        else str(DURATIONS_PATH)
    )
    print(f"e2e_durations: wrote {len(files)} file duration(s) to {display}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
