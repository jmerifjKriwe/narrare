"""Shared CI duration-refresh plumbing for E2E and Python suites.

Both ``scripts/e2e_durations`` and ``scripts/suite_durations`` refresh a
committed per-file durations JSON from successful workflow job logs via
`gh api`. This module owns the generic parts: response validation,
successful-job selection against a supplied job-name pattern, duration
merging/rounding, endpoint construction, run/job pagination, log gathering,
the `gh` API wrappers, the atomic JSON writer and the CLI runner. Each
wrapper module supplies only a small :class:`RefreshPolicy` and binds the
policy-bound public API into its module globals.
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
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.pytest_durations import parse_durations, summarize  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from types import ModuleType
    from typing import Any, Protocol

    class FetchRunIds(Protocol):
        def __call__(
            self, call_json: Callable[[str], object], *, limit: int = ...
        ) -> list[int]: ...

    class FetchJobIds(Protocol):
        def __call__(self, run_id: int, call_json: Callable[[str], object]) -> list[int]: ...

    class GatherDurations(Protocol):
        def __call__(
            self,
            run_ids: Sequence[int],
            *,
            call_json: Callable[[str], object],
            call_text: Callable[[str], str],
        ) -> tuple[list[int], dict[str, int]]: ...


RUN_LIMIT = 3
RUN_PAGE_SIZE = 20
PAGE_SIZE = 100


class DurationError(Exception):
    """The duration refresh could not read or interpret CI data."""


@dataclass(frozen=True)
class RefreshPolicy:
    """The per-module policy a duration-refresh wrapper binds."""

    module_name: str
    workflow_file: str
    event: str
    job_pattern: re.Pattern[str]
    job_label: str
    job_error_label: str
    source_label: str
    runs_error: str
    jobs_error: str
    description: str
    run_ids_help: str
    durations_path: Path


def compile_pattern(expression: str) -> re.Pattern[str]:
    """Compile a wrapper's job-name pattern without importing `re` there."""
    return re.compile(expression)


def module_getattr(name: str) -> Any:
    """Module `__getattr__` seam; bound names live in the wrapper globals."""
    raise AttributeError(name)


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


def is_successful_job(policy: RefreshPolicy, job: Mapping[str, object]) -> bool:
    """Whether a workflow job succeeded and matches the policy's job pattern."""
    if job.get("conclusion") != "success":
        return False
    name = job.get("name")
    return isinstance(name, str) and policy.job_pattern.match(name) is not None


def select_job_ids(policy: RefreshPolicy, jobs: Iterable[Mapping[str, object]]) -> list[int]:
    """Ids of successful matching jobs, in the order the API returned them."""
    ids: list[int] = []
    for job in jobs:
        if not is_successful_job(policy, job):
            continue
        job_id = job.get("id")
        if isinstance(job_id, bool) or not isinstance(job_id, int):
            raise DurationError(
                f"successful {policy.job_error_label} job {job.get('name')!r} has no integer id"
            )
        ids.append(job_id)
    return ids


def merge_max_durations(measurements: Iterable[Mapping[str, float]]) -> dict[str, float]:
    """Keep the slowest observed seconds per file across jobs and runs."""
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


def source_note(policy: RefreshPolicy, run_ids: Sequence[int]) -> str:
    """The JSON source note naming the measured runs and refresh command."""
    ids = ", ".join(str(run_id) for run_id in sorted(set(run_ids)))
    return f"{policy.source_label} {ids}; refresh with uv run python -m {policy.module_name}"


def runs_endpoint(policy: RefreshPolicy, page: int = 1) -> str:
    return (
        f"repos/{{owner}}/{{repo}}/actions/workflows/{policy.workflow_file}/runs"
        f"?branch=main&event={policy.event}&status=success&per_page={RUN_PAGE_SIZE}&page={page}"
    )


def jobs_endpoint(run_id: int, page: int = 1) -> str:
    return f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/jobs?per_page={PAGE_SIZE}&page={page}"


def job_log_endpoint(job_id: int) -> str:
    return f"repos/{{owner}}/{{repo}}/actions/jobs/{job_id}/logs"


def fetch_run_ids(
    policy: RefreshPolicy,
    call_json: Callable[[str], object],
    *,
    limit: int = RUN_LIMIT,
) -> list[int]:
    """Resolve the latest successful runs carrying a successful job."""
    run_ids: list[int] = []
    page = 1
    while len(run_ids) < limit:
        payload = _object(call_json(runs_endpoint(policy, page)), "workflow runs answer")
        raw_runs = _items(payload.get("workflow_runs"), "workflow runs answer workflow_runs")
        if not raw_runs:
            break
        for raw_run in raw_runs:
            run = _object(raw_run, "workflow run entry")
            run_id = _integer_id(run.get("id"), "workflow run")
            if fetch_job_ids(policy, run_id, call_json):
                run_ids.append(run_id)
                if len(run_ids) == limit:
                    break
        if len(raw_runs) < RUN_PAGE_SIZE:
            break
        page += 1
    if not run_ids:
        raise DurationError(policy.runs_error)
    return run_ids


def fetch_job_ids(
    policy: RefreshPolicy,
    run_id: int,
    call_json: Callable[[str], object],
) -> list[int]:
    """Fetch every page of a run's jobs and select the successful matches."""
    job_ids: list[int] = []
    page = 1
    while True:
        payload = _object(call_json(jobs_endpoint(run_id, page)), f"jobs answer for run {run_id}")
        raw_jobs = _items(payload.get("jobs"), f"jobs answer for run {run_id} jobs")
        jobs = [_object(raw_job, "job entry") for raw_job in raw_jobs]
        job_ids.extend(select_job_ids(policy, jobs))
        if len(raw_jobs) < PAGE_SIZE:
            break
        page += 1
    return job_ids


def gather_durations(
    policy: RefreshPolicy,
    run_ids: Sequence[int],
    *,
    call_json: Callable[[str], object],
    call_text: Callable[[str], str],
) -> tuple[list[int], dict[str, int]]:
    """Resolve runs, parse the selected job logs and return rounded file seconds."""
    resolved = list(run_ids) if run_ids else fetch_run_ids(policy, call_json)
    measurements: list[dict[str, float]] = []
    job_count = 0
    for run_id in resolved:
        for job_id in fetch_job_ids(policy, run_id, call_json):
            job_count += 1
            measurements.append(parse_durations(call_text(job_log_endpoint(job_id))))
    if job_count == 0:
        raise DurationError(policy.jobs_error)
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
    """Atomically write `text` to `path` via a sibling temp file then replace.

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


def _build_parser(policy: RefreshPolicy) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=policy.module_name,
        description=policy.description,
    )
    parser.add_argument(
        "run_ids",
        nargs="*",
        type=int,
        help=policy.run_ids_help,
    )
    return parser


def _module_durations_path(module: ModuleType | None, policy: RefreshPolicy) -> Path:
    if module is not None:
        value = cast("object", getattr(module, "DURATIONS_PATH", None))
        if isinstance(value, Path):
            return value
    return policy.durations_path


def _module_gather(
    module: ModuleType | None,
    policy: RefreshPolicy,
) -> Callable[..., tuple[list[int], dict[str, int]]]:
    if module is not None:
        value = cast("object", getattr(module, "gather_durations", None))
        if callable(value):
            return cast("Callable[..., tuple[list[int], dict[str, int]]]", value)
    return partial(gather_durations, policy)


def _module_source_note(
    module: ModuleType | None,
    policy: RefreshPolicy,
) -> Callable[[Sequence[int]], str]:
    if module is not None:
        value = cast("object", getattr(module, "source_note", None))
        if callable(value):
            return cast("Callable[[Sequence[int]], str]", value)
    return partial(source_note, policy)


def main(policy: RefreshPolicy, argv: Sequence[str] | None = None) -> int:
    args = _build_parser(policy).parse_args(argv)
    module = sys.modules.get(policy.module_name)
    durations_path = _module_durations_path(module, policy)
    gather = _module_gather(module, policy)
    note = _module_source_note(module, policy)
    cli_name = policy.module_name.rsplit(".", 1)[-1]
    try:
        resolved, files = gather(args.run_ids, call_json=_gh_json, call_text=_gh_text)
        write_durations(durations_path, summarize(note(resolved), files))
    except (DurationError, OSError) as error:
        print(f"{cli_name}: {error}", file=sys.stderr)
        return 2
    display = (
        durations_path.relative_to(ROOT).as_posix()
        if durations_path.is_relative_to(ROOT)
        else str(durations_path)
    )
    print(f"{cli_name}: wrote {len(files)} file duration(s) to {display}")
    return 0


def bind(namespace: dict[str, object], policy: RefreshPolicy) -> None:
    """Populate a policy wrapper module's public API and monkeypatch seams."""
    namespace.update(
        {
            "ROOT": ROOT,
            "DURATIONS_PATH": policy.durations_path,
            "WORKFLOW_FILE": policy.workflow_file,
            "RUN_LIMIT": RUN_LIMIT,
            "RUN_PAGE_SIZE": RUN_PAGE_SIZE,
            "DurationError": DurationError,
            "write_durations": write_durations,
            "merge_max_durations": merge_max_durations,
            "round_seconds": round_seconds,
            "round_durations": round_durations,
            "jobs_endpoint": jobs_endpoint,
            "job_log_endpoint": job_log_endpoint,
            "source_note": partial(source_note, policy),
            "runs_endpoint": partial(runs_endpoint, policy),
            "select_job_ids": partial(select_job_ids, policy),
            "fetch_run_ids": partial(fetch_run_ids, policy),
            "fetch_job_ids": partial(fetch_job_ids, policy),
            "gather_durations": partial(gather_durations, policy),
            "main": partial(main, policy),
            "_build_parser": partial(_build_parser, policy),
            "_run_gh_api": _run_gh_api,
            "_gh_json": _gh_json,
            "_gh_text": _gh_text,
            "os": os,
            f"is_successful_{policy.job_label}_job": partial(is_successful_job, policy),
        }
    )
