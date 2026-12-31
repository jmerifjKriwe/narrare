"""Tests for the first-attempt CI flake report.

All CI responses are synthetic / injected; no test touches the network.
"""

from __future__ import annotations

import json

import pytest

from scripts import flake_report
from scripts.flake_report import (
    JobAttempt,
    JobResult,
    RunError,
    RunEvaluation,
    aggregate,
    classify_attempt,
    classify_job,
    collect_report,
    evaluate_run,
    fetch_attempt_jobs,
    fetch_run_attempt,
    fetch_workflow_runs,
    format_report,
    parse_workflow_run,
    report_payload,
    report_totals,
)


def _response_job(name: str, conclusion: object = "success") -> dict[str, object]:
    return {"id": 1, "name": name, "conclusion": conclusion}


def _response_run_detail(
    attempt: int,
    *,
    status: str = "completed",
    conclusion: str | None = "success",
) -> dict[str, object]:
    return {"run_attempt": attempt, "status": status, "conclusion": conclusion}


def _evaluation(
    run_id: int,
    *results: tuple[str, str, str | None],
) -> RunEvaluation:
    return RunEvaluation(
        run_id=run_id,
        results=tuple(
            JobResult(name=name, outcome=outcome, excluded_reason=reason)
            for name, outcome, reason in results
        ),
    )


# --- classification ------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "final", "outcome", "reason"),
    [
        ("success", "success", "pass", None),
        ("success", "failure", "pass", None),
        ("failure", "success", "recovered", None),
        ("failure", "failure", "fail_final", None),
        ("timed_out", None, "fail_final", None),
        ("startup_failure", "skipped", "fail_final", None),
        ("cancelled", "success", "excluded", "cancelled"),
        ("skipped", None, "excluded", "skipped"),
    ],
)
def test_classify_job_covers_pass_recovered_final_failure_and_exclusions(
    first: str,
    final: str | None,
    outcome: str,
    reason: str | None,
) -> None:
    result = classify_job("tests / tests (1)", first, final)

    assert result == JobResult("tests / tests (1)", outcome, reason)


def test_fail_then_rerun_green_is_recovered_not_pass() -> None:
    first = [
        JobAttempt("tests / tests (1)", "success"),
        JobAttempt("tests / tests (2)", "failure"),
        JobAttempt("build", "failure"),
    ]
    final = [
        JobAttempt("tests / tests (1)", "success"),
        JobAttempt("tests / tests (2)", "success"),
        JobAttempt("build", "failure"),
    ]

    results = {result.name: result for result in classify_attempt(first, final)}

    assert results["tests / tests (1)"].outcome == "pass"
    assert results["tests / tests (2)"].outcome == "recovered"
    assert results["build"].outcome == "fail_final"


def test_missing_final_attempt_jobs_are_fail_final_and_final_only_jobs_ignored() -> None:
    first = [
        JobAttempt("tests / tests (2)", "failure"),
        JobAttempt("build", "success"),
    ]
    final = [
        JobAttempt("tests / tests (1)", "success"),  # added on rerun: no first attempt
        JobAttempt("build", "success"),
    ]

    results = classify_attempt(first, final)

    assert [(result.name, result.outcome) for result in results] == [
        ("tests / tests (2)", "fail_final"),
        ("build", "pass"),
    ]
    assert [result.name for result in classify_attempt(first, [])] == [
        "tests / tests (2)",
        "build",
    ]
    assert classify_attempt([], final) == ()


def test_classify_attempt_rejects_duplicate_job_names_in_either_attempt() -> None:
    unique = [JobAttempt("build", "success")]
    duplicate = [JobAttempt("build", "success"), JobAttempt("build", "failure")]

    with pytest.raises(flake_report.ReportError, match="duplicate job name 'build' in attempt 1"):
        classify_attempt(duplicate, unique)
    with pytest.raises(
        flake_report.ReportError, match="duplicate job name 'build' in final attempt"
    ):
        classify_attempt(unique, duplicate)


@pytest.mark.parametrize(
    "aggregate_name",
    ["ci-required", "release-gates-required", "nightly-result"],
)
def test_aggregate_jobs_are_filtered_before_duplicate_check_and_counting(
    aggregate_name: str,
) -> None:
    first = [
        JobAttempt("tests / tests (1)", "failure"),
        JobAttempt(aggregate_name, "failure"),
        JobAttempt(aggregate_name, "failure"),
    ]
    final = [
        JobAttempt("tests / tests (1)", "success"),
        JobAttempt(aggregate_name, "success"),
        JobAttempt(aggregate_name, "success"),
    ]

    results = classify_attempt(first, final)

    assert results == (JobResult("tests / tests (1)", "recovered", None),)


@pytest.mark.parametrize(
    "aggregate_name",
    ["ci-required", "release-gates-required", "nightly-result"],
)
def test_test_failure_plus_aggregate_failure_counts_only_the_test_job(
    aggregate_name: str,
) -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint == "repos/owner/repo/actions/runs/30":
            return _response_run_detail(2)
        if endpoint.endswith("/runs/30/attempts/1/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _response_job("tests / tests (1)", "failure"),
                    _response_job(aggregate_name, "failure"),
                ]
            }
        if endpoint.endswith("/runs/30/attempts/2/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _response_job("tests / tests (1)", "success"),
                    _response_job(aggregate_name, "success"),
                ]
            }
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    report = aggregate(
        [evaluate_run("owner/repo", 30, fake_api)],
        repo="owner/repo",
        workflow="ci.yml",
        runs_requested=1,
        runs_cancelled=0,
        runs_in_progress=0,
    )

    assert [(job.name, job.attempts, job.first_attempt_fail_recovered) for job in report.jobs] == [
        ("tests / tests (1)", 1, 1)
    ]
    assert report.cancelled_jobs == 0
    assert report.skipped_jobs == 0
    assert report_totals(report).attempts == 1
    assert report_totals(report).first_attempt_failures == 1


def test_ci_required_only_failure_and_recovery_produces_no_job() -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint == "repos/owner/repo/actions/runs/31":
            return _response_run_detail(2)
        if endpoint.endswith("/runs/31/attempts/1/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("ci-required", "failure")]}
        if endpoint.endswith("/runs/31/attempts/2/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("ci-required", "success")]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    evaluation = evaluate_run("owner/repo", 31, fake_api)

    assert evaluation.results == ()
    report = aggregate(
        [evaluation],
        repo="owner/repo",
        workflow="ci.yml",
        runs_requested=1,
        runs_cancelled=0,
        runs_in_progress=0,
    )
    assert report.runs_analyzed == 1
    assert report.jobs == ()
    assert report.cancelled_jobs == 0
    assert report.skipped_jobs == 0
    assert report_totals(report).attempts == 0


def test_aggregate_ignores_injected_aggregate_job_results() -> None:
    report = aggregate(
        [
            _evaluation(
                1,
                ("tests / tests (1)", "pass", None),
                ("ci-required", "fail_final", None),
                ("release-gates-required", "excluded", "skipped"),
            )
        ],
        repo="owner/repo",
        workflow="nightly.yml",
        runs_requested=1,
        runs_cancelled=0,
        runs_in_progress=0,
    )

    assert [job.name for job in report.jobs] == ["tests / tests (1)"]
    assert report.skipped_jobs == 0
    assert report_totals(report).attempts == 1


def test_cancelled_or_skipped_first_attempt_is_excluded_even_if_final_succeeds() -> None:
    results = classify_attempt(
        [
            JobAttempt("merge-coverage", "skipped"),
            JobAttempt("sonar", "cancelled"),
        ],
        [
            JobAttempt("merge-coverage", "success"),
            JobAttempt("sonar", "success"),
        ],
    )

    assert [(result.outcome, result.excluded_reason) for result in results] == [
        ("excluded", "skipped"),
        ("excluded", "cancelled"),
    ]


# --- parsing ------------------------------------------------------------------


def test_parse_workflow_run_normalizes_status_conclusion_and_allows_null() -> None:
    assert parse_workflow_run(
        {"id": 7, "status": "completed", "conclusion": "Success"}
    ) == flake_report.WorkflowRun(run_id=7, status="completed", conclusion="success")
    assert parse_workflow_run(
        {"id": 8, "status": "in_progress", "conclusion": None}
    ) == flake_report.WorkflowRun(run_id=8, status="in_progress", conclusion=None)


@pytest.mark.parametrize(
    "raw",
    [
        {"id": 1, "status": ""},
        {"id": "1", "status": "completed"},
        {"id": True, "status": "completed"},
        {"id": 1, "status": "completed", "conclusion": 5},
        "not an object",
    ],
)
def test_parse_workflow_run_rejects_malformed_entries(raw: object) -> None:
    with pytest.raises(flake_report.ReportError):
        parse_workflow_run(raw)


# --- fetching (injected API) ---------------------------------------------------


def test_fetch_workflow_runs_paginates_and_counts_cancelled_and_incomplete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(flake_report, "RUN_PAGE_SIZE", 2)
    calls: list[str] = []

    def fake_api(endpoint: str) -> object:
        calls.append(endpoint)
        if endpoint.endswith("?per_page=2&page=1"):
            return {
                "workflow_runs": [
                    {"id": 14, "status": "in_progress", "conclusion": None},
                    {"id": 13, "status": "completed", "conclusion": "cancelled"},
                ]
            }
        if endpoint.endswith("?per_page=2&page=2"):
            return {
                "workflow_runs": [
                    {"id": 11, "status": "completed", "conclusion": "failure"},
                    {"id": 10, "status": "completed", "conclusion": "success"},
                ]
            }
        if endpoint.endswith("?per_page=2&page=3"):
            return {"workflow_runs": [{"id": 9, "status": "completed", "conclusion": "success"}]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    selection = fetch_workflow_runs("owner/repo", limit=2, api=fake_api)

    assert [run.run_id for run in selection.runs] == [11, 10]
    assert selection.cancelled == 1
    assert selection.incomplete == 1
    assert calls == [
        "repos/owner/repo/actions/workflows/ci.yml/runs?per_page=2&page=1",
        "repos/owner/repo/actions/workflows/ci.yml/runs?per_page=2&page=2",
    ]


def test_fetch_workflow_runs_deduplicates_run_ids_across_overlapping_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(flake_report, "RUN_PAGE_SIZE", 2)
    calls: list[str] = []

    def fake_api(endpoint: str) -> object:
        calls.append(endpoint)
        if endpoint.endswith("?per_page=2&page=1"):
            return {
                "workflow_runs": [
                    {"id": 12, "status": "completed", "conclusion": "success"},
                    {"id": 13, "status": "completed", "conclusion": "cancelled"},
                ]
            }
        if endpoint.endswith("?per_page=2&page=2"):
            return {
                "workflow_runs": [
                    {"id": 13, "status": "completed", "conclusion": "cancelled"},
                    {"id": 12, "status": "completed", "conclusion": "success"},
                ]
            }
        if endpoint.endswith("?per_page=2&page=3"):
            return {
                "workflow_runs": [
                    {"id": 11, "status": "completed", "conclusion": "success"},
                    {"id": 10, "status": "completed", "conclusion": "success"},
                ]
            }
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    selection = fetch_workflow_runs("owner/repo", limit=2, api=fake_api)

    assert [run.run_id for run in selection.runs] == [12, 11]
    assert selection.cancelled == 1
    assert selection.incomplete == 0
    assert calls == [
        "repos/owner/repo/actions/workflows/ci.yml/runs?per_page=2&page=1",
        "repos/owner/repo/actions/workflows/ci.yml/runs?per_page=2&page=2",
        "repos/owner/repo/actions/workflows/ci.yml/runs?per_page=2&page=3",
    ]


def test_fetch_workflow_runs_stops_on_short_page_or_empty_history() -> None:
    repo = "owner/repo"

    def short_page(endpoint: str) -> object:
        assert endpoint == "repos/owner/repo/actions/workflows/nightly.yml/runs?per_page=100&page=1"
        return {
            "workflow_runs": [
                {"id": 1, "status": "completed", "conclusion": "success"},
            ]
        }

    selection = fetch_workflow_runs(repo, limit=5, workflow="nightly.yml", api=short_page)
    assert [run.run_id for run in selection.runs] == [1]
    assert selection.cancelled == 0
    assert selection.incomplete == 0

    empty = fetch_workflow_runs(repo, limit=5, api=lambda endpoint: {"workflow_runs": []})
    assert empty.runs == ()


def test_fetch_attempt_jobs_paginates_and_parses_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(flake_report, "PAGE_SIZE", 2)
    calls: list[str] = []

    def fake_api(endpoint: str) -> object:
        calls.append(endpoint)
        if endpoint.endswith("/attempts/1/jobs?per_page=2&page=1"):
            return {
                "jobs": [
                    _response_job("tests / tests (1)", "success"),
                    _response_job("tests / tests (2)", "failure"),
                ]
            }
        if endpoint.endswith("/attempts/1/jobs?per_page=2&page=2"):
            return {"jobs": [_response_job("build", "skipped")]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    jobs = fetch_attempt_jobs("owner/repo", 42, 1, fake_api)

    assert jobs == [
        JobAttempt("tests / tests (1)", "success"),
        JobAttempt("tests / tests (2)", "failure"),
        JobAttempt("build", "skipped"),
    ]
    assert calls == [
        "repos/owner/repo/actions/runs/42/attempts/1/jobs?per_page=2&page=1",
        "repos/owner/repo/actions/runs/42/attempts/1/jobs?per_page=2&page=2",
    ]


def test_fetch_attempt_jobs_rejects_malformed_job_answers() -> None:
    with pytest.raises(flake_report.ReportError, match="not a list"):
        fetch_attempt_jobs("owner/repo", 1, 1, lambda endpoint: {"jobs": "nope"})

    with pytest.raises(flake_report.ReportError, match="has no name"):
        fetch_attempt_jobs(
            "owner/repo", 1, 1, lambda endpoint: {"jobs": [{"conclusion": "success"}]}
        )


def test_fetch_run_attempt_reads_detail_endpoint() -> None:
    seen: list[str] = []

    def fake_api(endpoint: str) -> object:
        seen.append(endpoint)
        return _response_run_detail(3, status="completed", conclusion="failure")

    assert fetch_run_attempt("owner/repo", 42, fake_api) == 3
    assert seen == ["repos/owner/repo/actions/runs/42"]

    detail = flake_report.fetch_run_detail("owner/repo", 42, fake_api)
    assert detail == flake_report.RunDetail(run_attempt=3, status="completed", conclusion="failure")

    with pytest.raises(flake_report.ReportError, match="run_attempt"):
        fetch_run_attempt("owner/repo", 42, lambda endpoint: {})
    with pytest.raises(flake_report.ReportError, match="invalid run_attempt"):
        fetch_run_attempt("owner/repo", 42, lambda endpoint: {"run_attempt": 0})
    with pytest.raises(flake_report.ReportError, match="no status"):
        fetch_run_attempt(
            "owner/repo", 42, lambda endpoint: {"run_attempt": 1, "conclusion": "success"}
        )
    with pytest.raises(flake_report.ReportError, match="invalid conclusion"):
        fetch_run_attempt(
            "owner/repo",
            42,
            lambda endpoint: {"run_attempt": 1, "status": "completed", "conclusion": 5},
        )


def test_evaluate_run_reuses_attempt_one_jobs_when_single_attempt() -> None:
    calls: list[str] = []

    def fake_api(endpoint: str) -> object:
        calls.append(endpoint)
        if endpoint == "repos/owner/repo/actions/runs/10":
            return _response_run_detail(1)
        if endpoint.endswith("/attempts/1/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _response_job("tests / tests (1)", "success"),
                    _response_job("tests / tests (2)", "failure"),
                ]
            }
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    evaluation = evaluate_run("owner/repo", 10, fake_api)

    assert evaluation.run_id == 10
    assert [(result.name, result.outcome) for result in evaluation.results] == [
        ("tests / tests (1)", "pass"),
        ("tests / tests (2)", "fail_final"),
    ]
    assert calls == [
        "repos/owner/repo/actions/runs/10",
        "repos/owner/repo/actions/runs/10/attempts/1/jobs?per_page=100&page=1",
    ]


def test_evaluate_run_fetches_final_attempt_jobs_for_a_rerun() -> None:
    calls: list[str] = []

    def fake_api(endpoint: str) -> object:
        calls.append(endpoint)
        if endpoint == "repos/owner/repo/actions/runs/11":
            return _response_run_detail(2)
        if endpoint.endswith("/attempts/1/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("tests / tests (2)", "failure")]}
        if endpoint.endswith("/attempts/2/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("tests / tests (2)", "success")]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    evaluation = evaluate_run("owner/repo", 11, fake_api)

    assert evaluation.results == (JobResult("tests / tests (2)", "recovered", None),)
    assert calls == [
        "repos/owner/repo/actions/runs/11",
        "repos/owner/repo/actions/runs/11/attempts/1/jobs?per_page=100&page=1",
        "repos/owner/repo/actions/runs/11/attempts/2/jobs?per_page=100&page=1",
    ]


def test_evaluate_run_walks_intermediates_for_partial_rerun_recoveries() -> None:
    calls: list[str] = []

    def fake_api(endpoint: str) -> object:
        calls.append(endpoint)
        if endpoint == "repos/owner/repo/actions/runs/20":
            return _response_run_detail(3)
        if endpoint.endswith("/runs/20/attempts/1/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _response_job("job-a", "failure"),
                    _response_job("job-b", "failure"),
                ]
            }
        if endpoint.endswith("/runs/20/attempts/2/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _response_job("job-a", "success"),
                    _response_job("job-b", "failure"),
                ]
            }
        if endpoint.endswith("/runs/20/attempts/3/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("job-b", "success")]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    evaluation = evaluate_run("owner/repo", 20, fake_api)

    assert [(result.name, result.outcome) for result in evaluation.results] == [
        ("job-a", "recovered"),
        ("job-b", "recovered"),
    ]
    assert all(result.outcome != "fail_final" for result in evaluation.results)
    assert calls == [
        "repos/owner/repo/actions/runs/20",
        "repos/owner/repo/actions/runs/20/attempts/1/jobs?per_page=100&page=1",
        "repos/owner/repo/actions/runs/20/attempts/3/jobs?per_page=100&page=1",
        "repos/owner/repo/actions/runs/20/attempts/2/jobs?per_page=100&page=1",
    ]


def test_evaluate_run_latest_full_rerun_failure_supersedes_intermediate_success() -> None:
    calls: list[str] = []

    def fake_api(endpoint: str) -> object:
        calls.append(endpoint)
        if endpoint == "repos/owner/repo/actions/runs/21":
            return _response_run_detail(3)
        if endpoint.endswith("/attempts/1/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("job-a", "failure")]}
        if endpoint.endswith("/attempts/3/jobs?per_page=100&page=1"):
            # Full rerun includes job-a again and it fails; attempt 2's
            # success is superseded, and no intermediate fetch is needed.
            return {"jobs": [_response_job("job-a", "failure")]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    evaluation = evaluate_run("owner/repo", 21, fake_api)

    assert evaluation.results == (JobResult("job-a", "fail_final", None),)
    assert calls == [
        "repos/owner/repo/actions/runs/21",
        "repos/owner/repo/actions/runs/21/attempts/1/jobs?per_page=100&page=1",
        "repos/owner/repo/actions/runs/21/attempts/3/jobs?per_page=100&page=1",
    ]


def test_evaluate_run_job_never_reappearing_is_fail_final() -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint == "repos/owner/repo/actions/runs/22":
            return _response_run_detail(3)
        if endpoint.endswith("/attempts/1/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _response_job("job-a", "failure"),
                    _response_job("job-c", "failure"),
                ]
            }
        if endpoint.endswith("/attempts/3/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("job-a", "success")]}
        if endpoint.endswith("/attempts/2/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("job-a", "success")]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    evaluation = evaluate_run("owner/repo", 22, fake_api)

    assert [(result.name, result.outcome) for result in evaluation.results] == [
        ("job-a", "recovered"),
        ("job-c", "fail_final"),
    ]


def test_evaluate_run_intermediate_non_success_latest_is_fail_final() -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint == "repos/owner/repo/actions/runs/23":
            return _response_run_detail(3)
        if endpoint.endswith("/attempts/1/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("job-a", "failure")]}
        if endpoint.endswith("/attempts/3/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("job-b", "success")]}
        if endpoint.endswith("/attempts/2/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("job-a", "skipped")]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    evaluation = evaluate_run("owner/repo", 23, fake_api)

    assert evaluation.results == (JobResult("job-a", "fail_final", None),)


def test_classify_attempt_uses_latest_intermediate_conclusion_in_order() -> None:
    first = [JobAttempt("job-a", "failure")]
    attempt2 = [JobAttempt("job-a", "success")]
    attempt3 = [JobAttempt("job-a", "failure")]
    final = [JobAttempt("job-b", "success")]

    results = classify_attempt(
        first,
        final,
        intermediate_attempts=[attempt2, attempt3],
    )

    assert results == (JobResult("job-a", "fail_final", None),)


def test_evaluate_run_rejects_empty_attempt_one_jobs() -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint.endswith("/runs/12"):
            return _response_run_detail(1)
        return {"jobs": []}

    with pytest.raises(flake_report.ReportError, match="has no jobs"):
        evaluate_run("owner/repo", 12, fake_api)


# --- aggregation / report ------------------------------------------------------


def test_aggregate_rates_denominators_and_excluded_counts() -> None:
    evaluations = [
        _evaluation(
            1,
            ("tests / tests (1)", "pass", None),
            ("tests / tests (2)", "recovered", None),
            ("build", "fail_final", None),
            ("merge-coverage", "excluded", "cancelled"),
            ("sonar", "excluded", "skipped"),
        ),
        _evaluation(
            2,
            ("tests / tests (1)", "recovered", None),
            ("tests / tests (2)", "pass", None),
            ("build", "fail_final", None),
            ("merge-coverage", "excluded", "skipped"),
        ),
    ]

    report = aggregate(
        evaluations,
        repo="owner/repo",
        workflow="ci.yml",
        runs_requested=5,
        runs_cancelled=2,
        runs_in_progress=1,
        errors=[RunError(run_id=99, message="boom")],
    )

    assert [job.name for job in report.jobs] == [
        "build",
        "merge-coverage",
        "sonar",
        "tests / tests (1)",
        "tests / tests (2)",
    ]
    by_name = {job.name: job for job in report.jobs}

    tests1 = by_name["tests / tests (1)"]
    assert tests1.attempts == 2
    assert tests1.first_attempt_pass == 1
    assert tests1.first_attempt_fail_recovered == 1
    assert tests1.first_attempt_fail_final == 0
    assert tests1.first_attempt_failures == 1
    assert tests1.first_attempt_failure_rate == pytest.approx(0.5)
    assert tests1.first_attempt_recovered_rate == pytest.approx(0.5)
    assert tests1.excluded == 0

    build = by_name["build"]
    assert build.attempts == 2
    assert build.first_attempt_fail_final == 2
    assert build.first_attempt_failure_rate == pytest.approx(1.0)
    assert build.first_attempt_recovered_rate == pytest.approx(0.0)

    merge_coverage = by_name["merge-coverage"]
    assert merge_coverage.attempts == 0
    assert merge_coverage.excluded == 2
    assert merge_coverage.first_attempt_failure_rate is None
    assert merge_coverage.first_attempt_recovered_rate is None

    assert report.runs_analyzed == 2
    assert report.runs_cancelled == 2
    assert report.runs_in_progress == 1
    assert report.runs_errored == 1
    assert report.errors == (RunError(run_id=99, message="boom"),)
    assert report.cancelled_jobs == 1
    assert report.skipped_jobs == 2


def test_aggregate_rejects_unknown_outcome() -> None:
    evaluation = RunEvaluation(
        run_id=1,
        results=(JobResult("build", "mystery", None),),
    )
    with pytest.raises(flake_report.ReportError, match="unknown outcome"):
        aggregate(
            [evaluation],
            repo="owner/repo",
            workflow="ci.yml",
            runs_requested=1,
            runs_cancelled=0,
            runs_in_progress=0,
        )


def test_collect_report_records_per_run_fetch_failures_and_continues() -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint.endswith("/workflows/ci.yml/runs?per_page=100&page=1"):
            return {
                "workflow_runs": [
                    {"id": 15, "status": "in_progress", "conclusion": None},
                    {"id": 14, "status": "completed", "conclusion": "cancelled"},
                    {"id": 10, "status": "completed", "conclusion": "success"},
                    {"id": 11, "status": "completed", "conclusion": "failure"},
                    {"id": 12, "status": "completed", "conclusion": "failure"},
                    {"id": 13, "status": "completed", "conclusion": "failure"},
                ]
            }
        if endpoint == "repos/owner/repo/actions/runs/10":
            return _response_run_detail(2)
        if endpoint.endswith("/runs/10/attempts/1/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _response_job("tests / tests (1)", "success"),
                    _response_job("tests / tests (2)", "failure"),
                ]
            }
        if endpoint.endswith("/runs/10/attempts/2/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _response_job("tests / tests (1)", "success"),
                    _response_job("tests / tests (2)", "success"),
                ]
            }
        if endpoint == "repos/owner/repo/actions/runs/11":
            return _response_run_detail(1, conclusion="failure")
        if endpoint.endswith("/runs/11/attempts/1/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("tests / tests (1)", "failure")]}
        if endpoint == "repos/owner/repo/actions/runs/12":
            return _response_run_detail(1, conclusion="failure")
        if endpoint.endswith("/runs/12/attempts/1/jobs?per_page=100&page=1"):
            raise flake_report.ReportError("gh api jobs failed: HTTP 502")
        if endpoint == "repos/owner/repo/actions/runs/13":
            raise flake_report.ReportError("gh api run failed: HTTP 500")
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    report = collect_report("owner/repo", limit=4, api=fake_api)

    assert report.runs_analyzed == 2
    assert report.runs_cancelled == 1
    assert report.runs_in_progress == 1
    assert report.runs_errored == 2
    assert [error.run_id for error in report.errors] == [12, 13]
    assert "HTTP 502" in report.errors[0].message
    assert "HTTP 500" in report.errors[1].message
    by_name = {job.name: job for job in report.jobs}
    assert by_name["tests / tests (1)"].attempts == 2
    assert by_name["tests / tests (1)"].first_attempt_pass == 1
    assert by_name["tests / tests (1)"].first_attempt_fail_final == 1
    assert by_name["tests / tests (2)"].first_attempt_fail_recovered == 1
    assert by_name["tests / tests (2)"].first_attempt_failure_rate == 1.0


@pytest.mark.parametrize(
    ("detail_status", "detail_conclusion", "excluded_kind"),
    [
        ("completed", "cancelled", "cancelled"),
        ("in_progress", None, "incomplete"),
    ],
)
def test_collect_report_rechecks_run_exclusions_in_detail_response(
    detail_status: str,
    detail_conclusion: str | None,
    excluded_kind: str,
) -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint.endswith("/workflows/ci.yml/runs?per_page=100&page=1"):
            return {
                "workflow_runs": [
                    {"id": 10, "status": "completed", "conclusion": "success"},
                ]
            }
        if endpoint == "repos/owner/repo/actions/runs/10":
            return _response_run_detail(2, status=detail_status, conclusion=detail_conclusion)
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    report = collect_report("owner/repo", limit=1, api=fake_api)

    assert report.runs_analyzed == 0
    assert report.runs_errored == 0
    assert report.errors == ()
    assert report.jobs == ()
    if excluded_kind == "cancelled":
        assert report.runs_cancelled == 1
        assert report.runs_in_progress == 0
    else:
        assert report.runs_in_progress == 1
        assert report.runs_cancelled == 0


def test_collect_report_records_duplicate_job_name_in_intermediate_as_run_error() -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint.endswith("/workflows/ci.yml/runs?per_page=100&page=1"):
            return {
                "workflow_runs": [
                    {"id": 1, "status": "completed", "conclusion": "success"},
                ]
            }
        if endpoint == "repos/owner/repo/actions/runs/1":
            return _response_run_detail(3)
        if endpoint.endswith("/runs/1/attempts/1/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("job-a", "failure")]}
        if endpoint.endswith("/runs/1/attempts/3/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("job-b", "success")]}
        if endpoint.endswith("/runs/1/attempts/2/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _response_job("job-a", "success"),
                    _response_job("job-a", "failure"),
                ]
            }
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    report = collect_report("owner/repo", limit=1, api=fake_api)

    assert report.runs_analyzed == 0
    assert report.runs_errored == 1
    assert report.errors == (RunError(run_id=1, message="duplicate job name 'job-a' in attempt 2"),)
    assert report.jobs == ()
    assert report_totals(report).attempts == 0


def test_collect_report_records_duplicate_job_name_as_run_error_and_excludes_totals() -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint.endswith("/workflows/ci.yml/runs?per_page=100&page=1"):
            return {
                "workflow_runs": [
                    {"id": 1, "status": "completed", "conclusion": "success"},
                ]
            }
        if endpoint == "repos/owner/repo/actions/runs/1":
            return _response_run_detail(2)
        if endpoint.endswith("/runs/1/attempts/1/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("build", "success")]}
        if endpoint.endswith("/runs/1/attempts/2/jobs?per_page=100&page=1"):
            return {
                "jobs": [
                    _response_job("build", "success"),
                    _response_job("build", "failure"),
                ]
            }
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    report = collect_report("owner/repo", limit=1, api=fake_api)

    assert report.runs_analyzed == 0
    assert report.runs_errored == 1
    assert report.errors == (
        RunError(run_id=1, message="duplicate job name 'build' in final attempt"),
    )
    assert report.jobs == ()
    assert report_totals(report).attempts == 0


def _synthetic_report() -> flake_report.FlakeReport:
    return aggregate(
        [
            _evaluation(
                1,
                ("tests / tests (1)", "pass", None),
                ("tests / tests (2)", "recovered", None),
                ("build", "excluded", "skipped"),
            )
        ],
        repo="owner/repo",
        workflow="nightly.yml",
        runs_requested=3,
        runs_cancelled=1,
        runs_in_progress=1,
        errors=[RunError(run_id=99, message="boom")],
    )


def test_report_payload_json_shape_and_rates() -> None:
    payload = report_payload(_synthetic_report())

    assert payload["repo"] == "owner/repo"
    assert payload["workflow"] == "nightly.yml"
    assert payload["runs_requested"] == 3
    assert payload["runs_analyzed"] == 1
    assert payload["runs_cancelled"] == 1
    assert payload["runs_in_progress"] == 1
    assert payload["runs_errored"] == 1
    assert payload["excluded_jobs"] == {"cancelled": 0, "skipped": 1}
    assert payload["errors"] == [{"run_id": 99, "error": "boom"}]
    assert payload["total"] == {
        "attempts": 2,
        "first_attempt_pass": 1,
        "first_attempt_fail_recovered": 1,
        "first_attempt_fail_final": 0,
        "first_attempt_failures": 1,
        "first_attempt_failure_rate": 0.5,
        "first_attempt_recovered_rate": 0.5,
        "excluded": 1,
    }
    assert payload["jobs"] == [
        {
            "name": "build",
            "attempts": 0,
            "first_attempt_pass": 0,
            "first_attempt_fail_recovered": 0,
            "first_attempt_fail_final": 0,
            "first_attempt_failures": 0,
            "first_attempt_failure_rate": None,
            "first_attempt_recovered_rate": None,
            "excluded": 1,
        },
        {
            "name": "tests / tests (1)",
            "attempts": 1,
            "first_attempt_pass": 1,
            "first_attempt_fail_recovered": 0,
            "first_attempt_fail_final": 0,
            "first_attempt_failures": 0,
            "first_attempt_failure_rate": 0.0,
            "first_attempt_recovered_rate": 0.0,
            "excluded": 0,
        },
        {
            "name": "tests / tests (2)",
            "attempts": 1,
            "first_attempt_pass": 0,
            "first_attempt_fail_recovered": 1,
            "first_attempt_fail_final": 0,
            "first_attempt_failures": 1,
            "first_attempt_failure_rate": 1.0,
            "first_attempt_recovered_rate": 1.0,
            "excluded": 0,
        },
    ]


def test_report_payload_zero_attempt_total_rate_is_null() -> None:
    report = aggregate(
        [],
        repo="owner/repo",
        workflow="ci.yml",
        runs_requested=1,
        runs_cancelled=0,
        runs_in_progress=0,
    )
    payload = report_payload(report)

    assert payload["jobs"] == []
    assert payload["total"] == {
        "attempts": 0,
        "first_attempt_pass": 0,
        "first_attempt_fail_recovered": 0,
        "first_attempt_fail_final": 0,
        "first_attempt_failures": 0,
        "first_attempt_failure_rate": None,
        "first_attempt_recovered_rate": None,
        "excluded": 0,
    }
    assert '"first_attempt_failure_rate": null' in json.dumps(payload)
    assert '"first_attempt_recovered_rate": null' in json.dumps(payload)


def test_format_report_renders_table_totals_and_errors() -> None:
    text = format_report(_synthetic_report())

    assert "CI first-attempt job failure report — owner/repo (nightly.yml)" in text
    assert (
        "Runs: 1 analyzed (requested 3); 1 cancelled excluded; 1 incomplete skipped; 1 errored"
        in text
    )
    assert "Excluded jobs: 0 cancelled, 1 skipped" in text
    assert (
        "| Job | Attempts | Pass | Recovered | Fail-final | Excluded | "
        "Recovered rate | First-attempt failure rate |" in text
    )
    assert "| tests / tests (1) | 1 | 1 | 0 | 0 | 0 | 0.00% | 0.00% |" in text
    assert "| tests / tests (2) | 1 | 0 | 1 | 0 | 0 | 100.00% | 100.00% |" in text
    assert "| **total** | 2 | 1 | 1 | 0 | 1 | 50.00% | 50.00% |" in text
    assert "Fetch errors (1):" in text
    assert "- run 99: boom" in text


def test_format_report_empty_jobs_is_explicit() -> None:
    report = aggregate(
        [],
        repo="owner/repo",
        workflow="ci.yml",
        runs_requested=10,
        runs_cancelled=0,
        runs_in_progress=0,
    )
    text = format_report(report)
    assert "No jobs classified." in text


# --- CLI ----------------------------------------------------------------------


def test_main_json_contract(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen: dict[str, object] = {}

    def fake_collect(
        repo: str,
        *,
        limit: int = flake_report.RUN_LIMIT,
        workflow: str = flake_report.WORKFLOW_FILE,
    ) -> flake_report.FlakeReport:
        seen.update({"repo": repo, "limit": limit, "workflow": workflow})
        return _synthetic_report()

    monkeypatch.setattr(flake_report, "collect_report", fake_collect)

    assert (
        flake_report.main(
            ["--repo", "owner/repo", "--runs", "3", "--workflow", "nightly.yml", "--json"]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    assert seen == {"repo": "owner/repo", "limit": 3, "workflow": "nightly.yml"}
    payload = json.loads(captured.out)
    assert payload == report_payload(_synthetic_report())


def test_main_default_human_output(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_collect(
        repo: str,
        *,
        limit: int = flake_report.RUN_LIMIT,
        workflow: str = flake_report.WORKFLOW_FILE,
    ) -> flake_report.FlakeReport:
        return _synthetic_report()

    monkeypatch.setattr(flake_report, "collect_report", fake_collect)

    assert flake_report.main(["--repo", "owner/repo"]) == 0
    output = capsys.readouterr()
    assert output.err == ""
    assert "First-attempt failure rate" in output.out
    assert "Recovered rate" in output.out
    assert "| **total** | 2 | 1 | 1 | 0 | 1 | 50.00% | 50.00% |" in output.out


def test_main_rejects_invalid_runs_and_workflow(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert flake_report.main(["--repo", "owner/repo", "--runs", "0"]) == 2
    assert "--runs must be at least 1" in capsys.readouterr().err

    assert flake_report.main(["--repo", "owner/repo", "--workflow", " "]) == 2
    assert "--workflow must not be empty" in capsys.readouterr().err


def test_main_exits_nonzero_when_all_selected_runs_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint.endswith("/workflows/ci.yml/runs?per_page=100&page=1"):
            return {
                "workflow_runs": [
                    {"id": 1, "status": "completed", "conclusion": "success"},
                    {"id": 2, "status": "completed", "conclusion": "success"},
                ]
            }
        raise flake_report.ReportError("gh api run failed: HTTP 500")

    monkeypatch.setattr(flake_report, "_gh_api", fake_api)

    assert flake_report.main(["--repo", "owner/repo", "--runs", "2"]) == 1
    output = capsys.readouterr()
    assert output.err == ""
    assert (
        "Runs: 0 analyzed (requested 2); 0 cancelled excluded; 0 incomplete skipped; 2 errored"
        in output.out
    )
    assert "Fetch errors (2):" in output.out


def test_main_exits_nonzero_when_history_is_empty(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_api(endpoint: str) -> object:
        return {"workflow_runs": []}

    monkeypatch.setattr(flake_report, "_gh_api", fake_api)

    assert flake_report.main(["--repo", "owner/repo", "--runs", "1"]) == 1
    output = capsys.readouterr()
    assert output.err == ""
    assert (
        "Runs: 0 analyzed (requested 1); 0 cancelled excluded; 0 incomplete skipped; 0 errored"
        in output.out
    )
    assert "No jobs classified." in output.out


def test_main_exits_nonzero_when_all_runs_excluded(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_api(endpoint: str) -> object:
        if endpoint.endswith("/workflows/ci.yml/runs?per_page=100&page=1"):
            return {
                "workflow_runs": [
                    {"id": 1, "status": "completed", "conclusion": "cancelled"},
                    {"id": 2, "status": "in_progress", "conclusion": None},
                ]
            }
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    monkeypatch.setattr(flake_report, "_gh_api", fake_api)

    assert flake_report.main(["--repo", "owner/repo", "--runs", "2"]) == 1
    output = capsys.readouterr()
    assert output.err == ""
    assert (
        "Runs: 0 analyzed (requested 2); 1 cancelled excluded; 1 incomplete skipped; 0 errored"
        in output.out
    )
    assert "Excluded jobs: 0 cancelled, 0 skipped" in output.out


def test_main_without_repo_passes_empty_slug_for_resolution(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen: dict[str, object] = {}

    def fake_collect(
        repo: str,
        *,
        limit: int = flake_report.RUN_LIMIT,
        workflow: str = flake_report.WORKFLOW_FILE,
    ) -> flake_report.FlakeReport:
        seen["repo"] = repo
        return _synthetic_report()

    monkeypatch.delenv("GH_REPO", raising=False)
    monkeypatch.setattr(flake_report, "collect_report", fake_collect)

    assert flake_report.main(["--runs", "1"]) == 0
    assert seen["repo"] == ""
    assert capsys.readouterr().err == ""


def test_main_repo_precedence_keeps_env_then_explicit(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen: list[str] = []

    def fake_collect(
        repo: str,
        *,
        limit: int = flake_report.RUN_LIMIT,
        workflow: str = flake_report.WORKFLOW_FILE,
    ) -> flake_report.FlakeReport:
        seen.append(repo)
        return _synthetic_report()

    monkeypatch.setenv("GH_REPO", "env/repo")
    monkeypatch.setattr(flake_report, "collect_report", fake_collect)

    assert flake_report.main(["--runs", "1"]) == 0
    assert flake_report.main(["--repo", "explicit/repo", "--runs", "1"]) == 0
    assert seen == ["env/repo", "explicit/repo"]
    capsys.readouterr()


def test_main_reports_repo_resolution_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def failing_resolver() -> str:
        raise flake_report.ReportError(
            "could not resolve repository with gh repo view: not a git repository"
        )

    monkeypatch.delenv("GH_REPO", raising=False)
    monkeypatch.setattr(flake_report, "_gh_repo_slug", failing_resolver)

    assert flake_report.main(["--runs", "1"]) == 2
    assert (
        "could not resolve repository with gh repo view: not a git repository"
        in capsys.readouterr().err
    )


def test_resolve_repo_prefers_explicit_and_wraps_empty_resolution() -> None:
    def unexpected() -> str:
        raise AssertionError("resolver should not run for an explicit repo")

    assert flake_report.resolve_repo("explicit/repo", resolver=unexpected) == "explicit/repo"
    assert flake_report.resolve_repo("  owner/repo  ", resolver=unexpected) == "owner/repo"

    with pytest.raises(flake_report.ReportError, match="returned an empty name"):
        flake_report.resolve_repo("", resolver=lambda: "   ")


def test_collect_report_resolves_repo_once_when_unset() -> None:
    resolver_calls = 0

    def resolver() -> str:
        nonlocal resolver_calls
        resolver_calls += 1
        return "owner/repo"

    def fake_api(endpoint: str) -> object:
        if endpoint == "repos/owner/repo/actions/workflows/ci.yml/runs?per_page=100&page=1":
            return {
                "workflow_runs": [
                    {"id": 10, "status": "completed", "conclusion": "success"},
                ]
            }
        if endpoint == "repos/owner/repo/actions/runs/10":
            return _response_run_detail(1)
        if endpoint.endswith("/runs/10/attempts/1/jobs?per_page=100&page=1"):
            return {"jobs": [_response_job("build", "success")]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    report = collect_report("", limit=1, api=fake_api, resolver=resolver)

    assert resolver_calls == 1
    assert report.repo == "owner/repo"
    assert report.runs_analyzed == 1
    assert [(job.name, job.attempts) for job in report.jobs] == [("build", 1)]
