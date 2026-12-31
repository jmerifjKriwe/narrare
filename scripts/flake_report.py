"""Measure first-attempt CI job failure rates from recent workflow runs.

The flake baseline (scripts/flake_baseline.py) freezes workarounds already in
the tree. This report answers the second question: how often does a job fail
on its first attempt? A rerun can hide a failure behind a green final check,
so each sampled run is inspected at attempt 1 and, for first-attempt
failures, across later attempts as needed. Jobs are classified by name (the
check name GitHub reports, e.g. `tests / tests (1)` or
`e2e-suites (writing, 1, 4) / e2e`):

- first-attempt-pass — attempt 1 succeeded;
- first-attempt-fail-recovered — attempt 1 failed and the job's LATEST
  available result across later attempts (2..final) is `success` (a rerun
  resolved the failure, so it is NOT counted as a pass);
- first-attempt-fail-final — attempt 1 failed and its latest available later
  result is not `success` (including an intermediate `cancelled`/`skipped`
  conclusion) or the job never reappears in any later attempt. This is a
  persistent failure, NOT a proven flake: it can be a real product, test or
  contract failure, and job-level data cannot tell the two apart;
- excluded — attempt 1 was cancelled or skipped (these never enter the
  denominator; counts are shown separately).

Aggregate and notification jobs are excluded from classification as a
reporting policy: `AGGREGATE_JOBS` names the plumbing/collection jobs
`ci-required`, `release-gates-required` and `nightly-result`, whose own
independent results (for example the current-head approval check in
`release-gates-required`, or the failure-issue notification in
`nightly-result`) do not belong to the measured test-job population. Some of
results also partly repeat upstream test jobs, which would double-count one
failure and invent a rate for a job that runs no tests, but they are not pure
mirrors of `needs`. They are filtered out of every attempt source before
duplicate-name validation and bucket counting, and are never counted as
`excluded`. Domain jobs such as `tests / merge-coverage`, `sonar` or
`lint-types` run real checks and stay in.

Latest-available semantics: for each job, the result at the highest-numbered
later attempt in which that job appears wins. A partial (failed-jobs-only)
rerun can omit a job that already succeeded, so an attempt-2 success absent
from attempt 3 stays `recovered`; a full rerun that includes the job again
and fails it supersedes that success and yields `fail-final`.

Per job the denominator is `attempts = pass + recovered + fail-final`. The
honest headline is the first-attempt failure rate,
`(recovered + fail_final) / attempts`, which deliberately includes
persistent failures and is not a flake rate. The recovered rate,
`recovered / attempts`, isolates the failures a rerun resolved; there is no
"confirmed flake" rate because job-level results cannot prove a failure was
flaky. v1 is job-level granularity: the Actions jobs API has no per-test
results, which would require downloading and parsing job logs.

REST recipe (gh api, read-only):
- workflow runs list: `repos/{owner}/{repo}/actions/workflows/<workflow>/runs`;
- run detail: `repos/{owner}/{repo}/actions/runs/<id>` supplies `.run_attempt`
  (`gh run list` shows only the latest attempt);
- jobs per attempt: `repos/{owner}/{repo}/actions/runs/<id>/attempts/<n>/jobs`.

Edge cases:
- runs still in progress (or queued) are skipped and counted;
- runs whose final conclusion is `cancelled` (superseded PR runs stopped by
  `concurrency`) are excluded from denominators and counted;
- duplicate job names within one attempt (including intermediate attempts)
  are rejected as a per-run error rather than matched in an order-dependent
  way;
- duplicate run ids across pagination pages are skipped so a shifted page
  boundary cannot select or analyze the same run twice;
- the run detail response is rechecked before classifying: a run that is no
  longer completed or became cancelled is excluded and counted like a
  list-stage exclusion, and its detail `run_attempt` drives the final fetch;
- a failed job fetch for one run is recorded in the report and the remaining
  runs still report;
- pagination follows the durations_refresh precedent: workflow runs are read
  page by page (100 per page) until `--runs` completed, non-cancelled runs are
  selected or the history ends; job lists are read page by page (100 per page)
  until a short page. `--runs` is the target number of analyzed runs, so
  skipped cancelled/in-progress entries do not shrink the sample.
- when a run has `run_attempt == 1`, the attempt-1 jobs are also its final
  jobs, so they are reused rather than fetched twice.
- intermediate attempts (2..final-1) are fetched only when at least one
  attempt-1 failure job is absent from the final attempt; in that case every
  intermediate is walked in order because a later full rerun can supersede an
  earlier intermediate success. Runs whose final attempt already contains every
  attempt-1 failure job skip intermediate fetches.
- a zero-attempt job or total has no measurable rate: the table shows `n/a`
  and JSON carries `null`.
- `--repo` falls back to `GH_REPO`, else resolves once via
  `gh repo view --json nameWithOwner -q .nameWithOwner`.

CLI: `uv run python -m scripts.flake_report [--repo owner/name] [--runs N]
[--workflow ci.yml] [--json]`. Stdlib only. Advisory measurement, not a gate.
Exit status: 0 when the report was produced and at least one run was analyzed
(even if some runs errored); 1 when the report was printed but no run was
analyzed (empty history, all excluded, or all errored); 2 on configuration or
top-level fetch errors.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess  # nosec B404 - fixed argv gh invocations, no shell
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WORKFLOW_FILE = "ci.yml"
RUN_LIMIT = 60
RUN_PAGE_SIZE = 100
PAGE_SIZE = 100

OUTCOME_PASS = "pass"
OUTCOME_RECOVERED = "recovered"
OUTCOME_FAIL_FINAL = "fail_final"
OUTCOME_EXCLUDED = "excluded"

EXCLUDED_CONCLUSIONS = frozenset({"cancelled", "skipped"})

# Reporting policy: plumbing/collection jobs whose own independent results
# (for example approval checks in `release-gates-required`, or the
# failure-issue notification in `nightly-result`) are not part of the
# measured test-job population. They are not pure mirrors of `needs`, but
# counting them would also repeat upstream test failures, double-counting one
# failure and inventing a rate for a job that runs no tests. `ci-required`
# and `release-gates-required` are the ruleset's two required checks;
# `nightly-result` collects and reports the nightly gate results.
AGGREGATE_JOBS = frozenset({"ci-required", "release-gates-required", "nightly-result"})


class ReportError(Exception):
    """The flake report could not read or interpret CI data."""


class RunExcludedError(Exception):
    """A selected run that became ineligible in its detail response."""

    def __init__(self, run_id: int, kind: str) -> None:
        super().__init__(f"run {run_id} excluded at detail fetch: {kind}")
        self.run_id = run_id
        self.kind = kind


@dataclass(frozen=True)
class WorkflowRun:
    run_id: int
    status: str
    conclusion: str | None


@dataclass(frozen=True)
class RunDetail:
    run_attempt: int
    status: str
    conclusion: str | None


@dataclass(frozen=True)
class RunSelection:
    runs: tuple[WorkflowRun, ...]
    cancelled: int
    incomplete: int


@dataclass(frozen=True)
class JobAttempt:
    name: str
    conclusion: str


@dataclass(frozen=True)
class JobResult:
    name: str
    outcome: str
    excluded_reason: str | None = None


@dataclass(frozen=True)
class RunEvaluation:
    run_id: int
    results: tuple[JobResult, ...]


@dataclass(frozen=True)
class RunError:
    run_id: int
    message: str


def _rate(count: int, attempts: int) -> float | None:
    """A count per attempt (failure or recovered), or None when attempts are zero."""
    if attempts == 0:
        return None
    return count / attempts


@dataclass(frozen=True)
class JobStats:
    name: str
    attempts: int
    first_attempt_pass: int
    first_attempt_fail_recovered: int
    first_attempt_fail_final: int
    excluded: int

    @property
    def first_attempt_failures(self) -> int:
        return self.first_attempt_fail_recovered + self.first_attempt_fail_final

    @property
    def first_attempt_failure_rate(self) -> float | None:
        return _rate(self.first_attempt_failures, self.attempts)

    @property
    def first_attempt_recovered_rate(self) -> float | None:
        return _rate(self.first_attempt_fail_recovered, self.attempts)


@dataclass(frozen=True)
class FlakeReport:
    repo: str
    workflow: str
    runs_requested: int
    runs_analyzed: int
    runs_cancelled: int
    runs_in_progress: int
    runs_errored: int
    jobs: tuple[JobStats, ...]
    cancelled_jobs: int
    skipped_jobs: int
    errors: tuple[RunError, ...]


@dataclass(frozen=True)
class ReportTotals:
    attempts: int
    first_attempt_pass: int
    first_attempt_fail_recovered: int
    first_attempt_fail_final: int
    excluded: int

    @property
    def first_attempt_failures(self) -> int:
        return self.first_attempt_fail_recovered + self.first_attempt_fail_final

    @property
    def first_attempt_failure_rate(self) -> float | None:
        return _rate(self.first_attempt_failures, self.attempts)

    @property
    def first_attempt_recovered_rate(self) -> float | None:
        return _rate(self.first_attempt_fail_recovered, self.attempts)


def report_totals(report: FlakeReport) -> ReportTotals:
    """Sum the per-job rows into the report's total row."""
    return ReportTotals(
        attempts=sum(job.attempts for job in report.jobs),
        first_attempt_pass=sum(job.first_attempt_pass for job in report.jobs),
        first_attempt_fail_recovered=sum(job.first_attempt_fail_recovered for job in report.jobs),
        first_attempt_fail_final=sum(job.first_attempt_fail_final for job in report.jobs),
        excluded=sum(job.excluded for job in report.jobs),
    )


@dataclass
class _JobCounts:
    first_attempt_pass: int = 0
    first_attempt_fail_recovered: int = 0
    first_attempt_fail_final: int = 0
    excluded: int = 0


def _object(value: object, what: str) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise ReportError(f"{what} is not an object")
    return cast("Mapping[str, object]", value)


def _items(value: object, what: str) -> list[object]:
    if not isinstance(value, list):
        raise ReportError(f"{what} is not a list")
    return cast("list[object]", value)


def _integer(value: object, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReportError(f"{what} is not an integer")
    return value


def _conclusion(value: object, what: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ReportError(f"{what} conclusion is not a string: {value!r}")
    return value.strip().lower()


def parse_workflow_run(raw: object) -> WorkflowRun:
    """Parse one workflow-runs list entry."""
    entry = _object(raw, "workflow run entry")
    run_id = _integer(entry.get("id"), "workflow run id")
    status_raw = entry.get("status")
    if not isinstance(status_raw, str) or not status_raw.strip():
        raise ReportError(f"workflow run {run_id} has no status")
    conclusion_raw = entry.get("conclusion")
    if conclusion_raw is None:
        conclusion: str | None = None
    elif isinstance(conclusion_raw, str):
        conclusion = conclusion_raw.strip().lower() or None
    else:
        raise ReportError(f"workflow run {run_id} has an invalid conclusion")
    return WorkflowRun(run_id=run_id, status=status_raw.strip().lower(), conclusion=conclusion)


def parse_job_attempt(raw: object) -> JobAttempt:
    """Parse one attempt-jobs entry."""
    entry = _object(raw, "job entry")
    name = entry.get("name")
    if not isinstance(name, str) or not name:
        raise ReportError(f"job entry has no name: {name!r}")
    return JobAttempt(
        name=name,
        conclusion=_conclusion(entry.get("conclusion"), f"job {name!r}"),
    )


def is_aggregate_job(name: str) -> bool:
    """Whether a job is excluded plumbing outside the measured test-job population."""
    return name.strip() in AGGREGATE_JOBS


def _without_aggregate_jobs(jobs: Sequence[JobAttempt]) -> list[JobAttempt]:
    return [job for job in jobs if not is_aggregate_job(job.name)]


def _is_first_attempt_failure(conclusion: str) -> bool:
    normalized = conclusion.strip().lower()
    return normalized != "success" and normalized not in EXCLUDED_CONCLUSIONS


def classify_job(name: str, first_conclusion: str, latest_conclusion: str | None) -> JobResult:
    """Classify one attempt-1 job given its first and latest later conclusion."""
    first = first_conclusion.strip().lower()
    latest = latest_conclusion.strip().lower() if latest_conclusion is not None else None
    if first == "success":
        return JobResult(name=name, outcome=OUTCOME_PASS)
    if first in EXCLUDED_CONCLUSIONS:
        return JobResult(name=name, outcome=OUTCOME_EXCLUDED, excluded_reason=first)
    if latest == "success":
        return JobResult(name=name, outcome=OUTCOME_RECOVERED)
    return JobResult(name=name, outcome=OUTCOME_FAIL_FINAL)


def _unique_job_names(jobs: Sequence[JobAttempt], label: str) -> dict[str, str]:
    """Map job name to conclusion, rejecting duplicate names in one attempt."""
    by_name: dict[str, str] = {}
    for job in jobs:
        if job.name in by_name:
            raise ReportError(f"duplicate job name {job.name!r} in {label}")
        by_name[job.name] = job.conclusion
    return by_name


def classify_attempt(
    first_jobs: Sequence[JobAttempt],
    final_jobs: Sequence[JobAttempt],
    *,
    intermediate_attempts: Sequence[Sequence[JobAttempt]] = (),
) -> tuple[JobResult, ...]:
    """Classify every attempt-1 job against the latest available later result.

    `intermediate_attempts` are attempts 2..final-1 in order; `final_jobs` is
    the final attempt. Each job's latest available later conclusion is the one
    at the highest-numbered attempt in which it appears (attempt-1 failures
    absent from all later attempts stay without a later result and are
    fail-final). Duplicate job names within any attempt are rejected: matching
    by name would otherwise be order-dependent. Jobs that exist only in later
    attempts have no first attempt to measure and are ignored.
    """
    first_by_name = _unique_job_names(_without_aggregate_jobs(first_jobs), "attempt 1")
    latest_by_name: dict[str, str] = {}
    for attempt_number, jobs in enumerate(intermediate_attempts, start=2):
        latest_by_name.update(
            _unique_job_names(_without_aggregate_jobs(jobs), f"attempt {attempt_number}")
        )
    latest_by_name.update(_unique_job_names(_without_aggregate_jobs(final_jobs), "final attempt"))
    return tuple(
        classify_job(name, conclusion, latest_by_name.get(name))
        for name, conclusion in first_by_name.items()
    )


def aggregate(
    evaluations: Sequence[RunEvaluation],
    *,
    repo: str,
    workflow: str,
    runs_requested: int,
    runs_cancelled: int,
    runs_in_progress: int,
    errors: Sequence[RunError] = (),
) -> FlakeReport:
    """Aggregate per-run classifications into per-job statistics."""
    counts: dict[str, _JobCounts] = {}
    cancelled_jobs = 0
    skipped_jobs = 0
    for evaluation in evaluations:
        for result in evaluation.results:
            if is_aggregate_job(result.name):
                continue
            bucket = counts.setdefault(result.name, _JobCounts())
            if result.outcome == OUTCOME_PASS:
                bucket.first_attempt_pass += 1
            elif result.outcome == OUTCOME_RECOVERED:
                bucket.first_attempt_fail_recovered += 1
            elif result.outcome == OUTCOME_FAIL_FINAL:
                bucket.first_attempt_fail_final += 1
            elif result.outcome == OUTCOME_EXCLUDED:
                bucket.excluded += 1
                if result.excluded_reason == "cancelled":
                    cancelled_jobs += 1
                elif result.excluded_reason == "skipped":
                    skipped_jobs += 1
                else:
                    raise ReportError(
                        f"job {result.name!r} has unknown excluded reason "
                        f"{result.excluded_reason!r}"
                    )
            else:
                raise ReportError(f"job {result.name!r} has unknown outcome {result.outcome!r}")
    jobs = tuple(
        JobStats(
            name=name,
            attempts=(
                bucket.first_attempt_pass
                + bucket.first_attempt_fail_recovered
                + bucket.first_attempt_fail_final
            ),
            first_attempt_pass=bucket.first_attempt_pass,
            first_attempt_fail_recovered=bucket.first_attempt_fail_recovered,
            first_attempt_fail_final=bucket.first_attempt_fail_final,
            excluded=bucket.excluded,
        )
        for name, bucket in sorted(counts.items())
    )
    return FlakeReport(
        repo=repo,
        workflow=workflow,
        runs_requested=runs_requested,
        runs_analyzed=len(evaluations),
        runs_cancelled=runs_cancelled,
        runs_in_progress=runs_in_progress,
        runs_errored=len(errors),
        jobs=jobs,
        cancelled_jobs=cancelled_jobs,
        skipped_jobs=skipped_jobs,
        errors=tuple(errors),
    )


def runs_endpoint(repo: str, *, workflow: str = WORKFLOW_FILE, page: int = 1) -> str:
    return f"repos/{repo}/actions/workflows/{workflow}/runs?per_page={RUN_PAGE_SIZE}&page={page}"


def run_endpoint(repo: str, run_id: int) -> str:
    return f"repos/{repo}/actions/runs/{run_id}"


def attempt_jobs_endpoint(repo: str, run_id: int, attempt: int, *, page: int = 1) -> str:
    return (
        f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs"
        f"?per_page={PAGE_SIZE}&page={page}"
    )


def fetch_workflow_runs(
    repo: str,
    *,
    limit: int = RUN_LIMIT,
    workflow: str = WORKFLOW_FILE,
    api: Callable[[str], object] | None = None,
) -> RunSelection:
    """Select up to `limit` completed, non-cancelled workflow runs."""
    if limit < 1:
        raise ReportError("--runs must be at least 1")
    call = api if api is not None else _gh_api
    selected: list[WorkflowRun] = []
    seen_ids: set[int] = set()
    cancelled = 0
    incomplete = 0
    page = 1
    while len(selected) < limit:
        payload = call(runs_endpoint(repo, workflow=workflow, page=page))
        answer = _object(payload, "workflow runs answer")
        raw_runs = _items(answer.get("workflow_runs"), "workflow runs answer workflow_runs")
        if not raw_runs:
            break
        for raw_run in raw_runs:
            run = parse_workflow_run(raw_run)
            if run.run_id in seen_ids:
                continue
            seen_ids.add(run.run_id)
            if run.status != "completed":
                incomplete += 1
                continue
            if run.conclusion == "cancelled":
                cancelled += 1
                continue
            selected.append(run)
            if len(selected) == limit:
                break
        if len(raw_runs) < RUN_PAGE_SIZE:
            break
        page += 1
    return RunSelection(runs=tuple(selected), cancelled=cancelled, incomplete=incomplete)


def parse_run_detail(raw: object, run_id: int) -> RunDetail:
    """Parse a run detail response, including its live status and attempt."""
    detail = _object(raw, f"run {run_id} answer")
    attempt = _integer(detail.get("run_attempt"), f"run {run_id} run_attempt")
    if attempt < 1:
        raise ReportError(f"run {run_id} has invalid run_attempt {attempt}")
    status_raw = detail.get("status")
    if not isinstance(status_raw, str) or not status_raw.strip():
        raise ReportError(f"run {run_id} detail has no status")
    conclusion_raw = detail.get("conclusion")
    if conclusion_raw is None:
        conclusion: str | None = None
    elif isinstance(conclusion_raw, str):
        conclusion = conclusion_raw.strip().lower() or None
    else:
        raise ReportError(f"run {run_id} detail has an invalid conclusion")
    return RunDetail(
        run_attempt=attempt,
        status=status_raw.strip().lower(),
        conclusion=conclusion,
    )


def fetch_run_detail(
    repo: str,
    run_id: int,
    api: Callable[[str], object] | None = None,
) -> RunDetail:
    """Read the run detail endpoint's attempt, status and conclusion."""
    call = api if api is not None else _gh_api
    payload = call(run_endpoint(repo, run_id))
    return parse_run_detail(payload, run_id)


def fetch_run_attempt(
    repo: str,
    run_id: int,
    api: Callable[[str], object] | None = None,
) -> int:
    """Read the run's final attempt number from the run detail endpoint."""
    return fetch_run_detail(repo, run_id, api).run_attempt


def fetch_attempt_jobs(
    repo: str,
    run_id: int,
    attempt: int,
    api: Callable[[str], object] | None = None,
) -> list[JobAttempt]:
    """Fetch every page of one attempt's jobs for a run."""
    call = api if api is not None else _gh_api
    jobs: list[JobAttempt] = []
    page = 1
    while True:
        payload = call(attempt_jobs_endpoint(repo, run_id, attempt, page=page))
        answer = _object(payload, f"jobs answer for run {run_id} attempt {attempt}")
        raw_jobs = _items(
            answer.get("jobs"),
            f"jobs answer for run {run_id} attempt {attempt} jobs",
        )
        jobs.extend(parse_job_attempt(raw_job) for raw_job in raw_jobs)
        if len(raw_jobs) < PAGE_SIZE:
            break
        page += 1
    return jobs


def evaluate_run(
    repo: str,
    run_id: int,
    api: Callable[[str], object] | None = None,
) -> RunEvaluation:
    """Fetch attempt 1, the final attempt and needed intermediates; classify."""
    call = api if api is not None else _gh_api
    detail = fetch_run_detail(repo, run_id, call)
    if detail.status != "completed":
        raise RunExcludedError(run_id, "incomplete")
    if detail.conclusion == "cancelled":
        raise RunExcludedError(run_id, "cancelled")
    final_attempt = detail.run_attempt
    first_jobs = fetch_attempt_jobs(repo, run_id, 1, call)
    if not first_jobs:
        raise ReportError(f"attempt 1 of run {run_id} has no jobs")
    if final_attempt == 1:
        final_jobs = first_jobs
        intermediate_attempts: list[list[JobAttempt]] = []
    else:
        final_jobs = fetch_attempt_jobs(repo, run_id, final_attempt, call)
        first_by_name = _unique_job_names(_without_aggregate_jobs(first_jobs), "attempt 1")
        final_by_name = _unique_job_names(_without_aggregate_jobs(final_jobs), "final attempt")
        needs_intermediates = any(
            _is_first_attempt_failure(conclusion) and name not in final_by_name
            for name, conclusion in first_by_name.items()
        )
        intermediate_attempts = []
        if needs_intermediates:
            for attempt in range(2, final_attempt):
                intermediate_attempts.append(fetch_attempt_jobs(repo, run_id, attempt, call))
    return RunEvaluation(
        run_id=run_id,
        results=classify_attempt(
            first_jobs,
            final_jobs,
            intermediate_attempts=intermediate_attempts,
        ),
    )


def _gh_repo_slug() -> str:
    """Resolve the current repository slug via gh repo view."""
    executable = shutil.which("gh")
    if executable is None:
        raise ReportError("gh is not on PATH")
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        reason = completed.stderr.strip() or "no error output"
        raise ReportError(f"could not resolve repository with gh repo view: {reason}")
    repo = completed.stdout.strip()
    if not repo:
        raise ReportError("could not resolve repository: gh repo view returned an empty name")
    return repo


def resolve_repo(repo: str, *, resolver: Callable[[], str] | None = None) -> str:
    """Return an explicit slug, else resolve the current repo once."""
    explicit = repo.strip()
    if explicit:
        return explicit
    resolve = resolver if resolver is not None else _gh_repo_slug
    resolved = resolve().strip()
    if not resolved:
        raise ReportError("could not resolve repository: resolver returned an empty name")
    return resolved


def collect_report(
    repo: str,
    *,
    limit: int = RUN_LIMIT,
    workflow: str = WORKFLOW_FILE,
    api: Callable[[str], object] | None = None,
    resolver: Callable[[], str] | None = None,
) -> FlakeReport:
    """Fetch the sampled runs, classify every run and aggregate the report."""
    call = api if api is not None else _gh_api
    resolved_repo = resolve_repo(repo, resolver=resolver)
    selection = fetch_workflow_runs(resolved_repo, limit=limit, workflow=workflow, api=call)
    evaluations: list[RunEvaluation] = []
    errors: list[RunError] = []
    detail_cancelled = 0
    detail_incomplete = 0
    for run in selection.runs:
        try:
            evaluations.append(evaluate_run(resolved_repo, run.run_id, call))
        except RunExcludedError as excluded:
            if excluded.kind == "cancelled":
                detail_cancelled += 1
            else:
                detail_incomplete += 1
        except ReportError as error:
            errors.append(RunError(run_id=run.run_id, message=str(error)))
    return aggregate(
        evaluations,
        repo=resolved_repo,
        workflow=workflow,
        runs_requested=limit,
        runs_cancelled=selection.cancelled + detail_cancelled,
        runs_in_progress=selection.incomplete + detail_incomplete,
        errors=errors,
    )


def _gh_api(endpoint: str) -> object:
    executable = shutil.which("gh")
    if executable is None:
        raise ReportError("gh is not on PATH")
    completed = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
        [executable, "api", endpoint],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        reason = completed.stderr.strip() or "no error output"
        raise ReportError(f"gh api {endpoint} failed: {reason}")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ReportError(f"gh api {endpoint} returned invalid JSON: {error}") from error


def report_payload(report: FlakeReport) -> dict[str, object]:
    """The JSON representation of a report."""
    total = report_totals(report)
    return {
        "repo": report.repo,
        "workflow": report.workflow,
        "runs_requested": report.runs_requested,
        "runs_analyzed": report.runs_analyzed,
        "runs_cancelled": report.runs_cancelled,
        "runs_in_progress": report.runs_in_progress,
        "runs_errored": report.runs_errored,
        "excluded_jobs": {
            "cancelled": report.cancelled_jobs,
            "skipped": report.skipped_jobs,
        },
        "total": {
            "attempts": total.attempts,
            "first_attempt_pass": total.first_attempt_pass,
            "first_attempt_fail_recovered": total.first_attempt_fail_recovered,
            "first_attempt_fail_final": total.first_attempt_fail_final,
            "first_attempt_failures": total.first_attempt_failures,
            "first_attempt_failure_rate": total.first_attempt_failure_rate,
            "first_attempt_recovered_rate": total.first_attempt_recovered_rate,
            "excluded": total.excluded,
        },
        "jobs": [
            {
                "name": job.name,
                "attempts": job.attempts,
                "first_attempt_pass": job.first_attempt_pass,
                "first_attempt_fail_recovered": job.first_attempt_fail_recovered,
                "first_attempt_fail_final": job.first_attempt_fail_final,
                "first_attempt_failures": job.first_attempt_failures,
                "first_attempt_failure_rate": job.first_attempt_failure_rate,
                "first_attempt_recovered_rate": job.first_attempt_recovered_rate,
                "excluded": job.excluded,
            }
            for job in report.jobs
        ],
        "errors": [{"run_id": error.run_id, "error": error.message} for error in report.errors],
    }


def _format_rate(count: int, attempts: int) -> str:
    if attempts == 0:
        return "n/a"
    return f"{count / attempts * 100:.2f}%"


def format_report(report: FlakeReport) -> str:
    """Render the human-readable report table."""
    lines = [
        f"CI first-attempt job failure report — {report.repo} ({report.workflow})",
        "",
        (
            f"Runs: {report.runs_analyzed} analyzed (requested {report.runs_requested}); "
            f"{report.runs_cancelled} cancelled excluded; "
            f"{report.runs_in_progress} incomplete skipped; "
            f"{report.runs_errored} errored"
        ),
        (f"Excluded jobs: {report.cancelled_jobs} cancelled, {report.skipped_jobs} skipped"),
    ]
    if report.jobs:
        lines.extend(
            [
                "",
                (
                    "| Job | Attempts | Pass | Recovered | Fail-final | Excluded | "
                    "Recovered rate | First-attempt failure rate |"
                ),
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for job in report.jobs:
            lines.append(
                f"| {job.name} | {job.attempts} | {job.first_attempt_pass} | "
                f"{job.first_attempt_fail_recovered} | {job.first_attempt_fail_final} | "
                f"{job.excluded} | "
                f"{_format_rate(job.first_attempt_fail_recovered, job.attempts)} | "
                f"{_format_rate(job.first_attempt_failures, job.attempts)} |"
            )
        total = report_totals(report)
        lines.append(
            f"| **total** | {total.attempts} | {total.first_attempt_pass} | "
            f"{total.first_attempt_fail_recovered} | {total.first_attempt_fail_final} | "
            f"{total.excluded} | "
            f"{_format_rate(total.first_attempt_fail_recovered, total.attempts)} | "
            f"{_format_rate(total.first_attempt_failures, total.attempts)} |"
        )
    else:
        lines.extend(["", "No jobs classified."])
    if report.errors:
        lines.extend(["", f"Fetch errors ({len(report.errors)}):"])
        lines.extend(f"- run {error.run_id}: {error.message}" for error in report.errors)
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flake_report.py",
        description=("Measure first-attempt CI job failure rates from recent workflow runs."),
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GH_REPO", ""),
        help=(
            "owner/name; defaults to GH_REPO, else the current gh repository "
            "(gh repo view --json nameWithOwner)"
        ),
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=RUN_LIMIT,
        help=f"completed, non-cancelled runs to analyze (default: {RUN_LIMIT})",
    )
    parser.add_argument(
        "--workflow",
        default=WORKFLOW_FILE,
        help=f"workflow file name under .github/workflows (default: {WORKFLOW_FILE})",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the machine-readable report as JSON",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.runs < 1:
            raise ReportError("--runs must be at least 1")
        repo = args.repo.strip()
        workflow = args.workflow.strip()
        if not workflow:
            raise ReportError("--workflow must not be empty")
        report = collect_report(repo, limit=args.runs, workflow=workflow)
    except ReportError as error:
        print(f"flake_report: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report_payload(report)))
    else:
        print(format_report(report))
    if report.runs_analyzed == 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
