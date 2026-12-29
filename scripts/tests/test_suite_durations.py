from __future__ import annotations

import os
import subprocess  # nosec B404 - fixed argv invocation of the repo's own script
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from scripts import pytest_durations, suite_durations

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


def _job(
    name: object,
    conclusion: object = "success",
    *,
    job_id: object = 1,
) -> dict[str, object]:
    return {"id": job_id, "name": name, "conclusion": conclusion}


def test_successful_test_job_filter_accepts_unsharded_and_sharded_tests_jobs() -> None:
    for name in (
        "tests / tests",
        "tests / tests (1)",
        "tests / tests (2)",
    ):
        assert suite_durations.is_successful_test_job(_job(name)), name


@pytest.mark.parametrize(
    "job",
    [
        _job("tests / tests (1)", "failure"),
        _job("tests / tests (2)", "skipped"),
        _job("tests / merge-coverage"),
        _job("tests"),
        _job("lint-types / lint-types"),
        _job("tests / tests-extra"),
        _job(None),
    ],
)
def test_successful_test_job_filter_rejects_failed_skipped_and_other_jobs(
    job: dict[str, object],
) -> None:
    assert not suite_durations.is_successful_test_job(job)


def test_select_job_ids_keeps_only_successful_test_jobs_in_order() -> None:
    jobs = [
        _job("tests / tests (1)", "success", job_id=11),
        _job("tests / tests (2)", "failure", job_id=12),
        _job("tests / merge-coverage", "success", job_id=13),
        _job("tests / tests", "success", job_id=14),
    ]

    assert suite_durations.select_job_ids(jobs) == [11, 14]


def test_select_job_ids_rejects_a_test_job_without_an_integer_id() -> None:
    with pytest.raises(
        suite_durations.DurationError, match=r"successful test job .* has no integer id"
    ):
        suite_durations.select_job_ids([_job("tests / tests (1)", job_id=None)])


def test_merge_max_durations_keeps_the_slowest_observation_per_file_sorted() -> None:
    merged = suite_durations.merge_max_durations(
        [
            {"b.py": 2.0, "a.py": 1.0},
            {"a.py": 3.5, "c.py": 0.5},
        ]
    )

    assert list(merged) == ["a.py", "b.py", "c.py"]
    assert merged == {"a.py": 3.5, "b.py": 2.0, "c.py": 0.5}


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0.0, 1), (0.4, 1), (1.4, 1), (1.6, 2), (2.0, 2), (59.7, 60)],
)
def test_round_seconds_rounds_and_never_drops_below_one(seconds: float, expected: int) -> None:
    assert suite_durations.round_seconds(seconds) == expected


def test_round_durations_returns_sorted_integer_seconds() -> None:
    assert list(suite_durations.round_durations({"b.py": 0.2, "a.py": 12.6})) == ["a.py", "b.py"]
    assert suite_durations.round_durations({"b.py": 0.2, "a.py": 12.6}) == {"a.py": 13, "b.py": 1}


def test_fetch_run_ids_skips_runs_without_successful_test_jobs() -> None:
    calls: list[str] = []
    jobs_by_run: Mapping[int, list[dict[str, object]]] = {
        30: [
            _job("gate", job_id=300),
            _job("tests / tests (1)", "skipped", job_id=301),
        ],
        20: [_job("tests / tests (1)", job_id=201)],
        10: [_job("gate", job_id=100)],
        5: [_job("tests / tests (1)", job_id=501)],
        4: [_job("tests / tests (2)", job_id=401)],
    }

    def call_json(endpoint: str) -> object:
        calls.append(endpoint)
        if endpoint == suite_durations.runs_endpoint(1):
            return {"workflow_runs": [{"id": 30}, {"id": 20}, {"id": 10}, {"id": 5}, {"id": 4}]}
        if endpoint.startswith("repos/{owner}/{repo}/actions/runs/"):
            run_id = int(endpoint.split("/actions/runs/", 1)[1].split("/", 1)[0])
            return {"jobs": jobs_by_run[run_id]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    assert suite_durations.fetch_run_ids(call_json) == [20, 5, 4]
    assert calls == [
        suite_durations.runs_endpoint(1),
        suite_durations.jobs_endpoint(30),
        suite_durations.jobs_endpoint(20),
        suite_durations.jobs_endpoint(10),
        suite_durations.jobs_endpoint(5),
        suite_durations.jobs_endpoint(4),
    ]


def test_fetch_run_ids_pages_until_three_measured_runs_are_found() -> None:
    calls: list[str] = []
    first_page = [{"id": 100 - index} for index in range(20)]
    second_page = [{"id": 30}, {"id": 20}, {"id": 10}]

    def call_json(endpoint: str) -> object:
        calls.append(endpoint)
        if endpoint == suite_durations.runs_endpoint(1):
            return {"workflow_runs": first_page}
        if endpoint == suite_durations.runs_endpoint(2):
            return {"workflow_runs": second_page}
        if endpoint.startswith("repos/{owner}/{repo}/actions/runs/"):
            run_id = int(endpoint.split("/actions/runs/", 1)[1].split("/", 1)[0])
            if run_id > 30:
                return {"jobs": [_job("gate", job_id=run_id)]}
            return {"jobs": [_job("tests / tests (1)", job_id=run_id * 10)]}
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    assert suite_durations.fetch_run_ids(call_json) == [30, 20, 10]
    assert suite_durations.runs_endpoint(1) == (
        "repos/{owner}/{repo}/actions/workflows/ci.yml/runs"
        "?branch=main&event=push&status=success&per_page=20&page=1"
    )
    assert [endpoint for endpoint in calls if "/ci.yml/runs?" in endpoint] == [
        suite_durations.runs_endpoint(1),
        suite_durations.runs_endpoint(2),
    ]


def test_fetch_run_ids_rejects_an_empty_or_malformed_runs_answer() -> None:
    with pytest.raises(suite_durations.DurationError, match=r"no successful ci\.yml push runs"):
        suite_durations.fetch_run_ids(lambda endpoint: {"workflow_runs": []})
    with pytest.raises(suite_durations.DurationError, match="workflow_runs"):
        suite_durations.fetch_run_ids(lambda endpoint: {})
    with pytest.raises(suite_durations.DurationError, match="integer id"):
        suite_durations.fetch_run_ids(lambda endpoint: {"workflow_runs": [{"id": "30"}]})


def test_fetch_run_ids_fails_when_no_run_has_a_successful_test_job() -> None:
    def call_json(endpoint: str) -> object:
        if endpoint == suite_durations.runs_endpoint(1):
            return {"workflow_runs": [{"id": 30}]}
        return {"jobs": [_job("gate", job_id=300)]}

    with pytest.raises(suite_durations.DurationError, match=r"no successful ci\.yml push runs"):
        suite_durations.fetch_run_ids(call_json)


def test_fetch_job_ids_paginates_and_selects_successful_test_jobs() -> None:
    endpoints: list[str] = []
    first_page = [_job(f"other-{index}", job_id=index) for index in range(100)]

    def call_json(endpoint: str) -> object:
        endpoints.append(endpoint)
        if endpoint.endswith("&page=1"):
            return {"jobs": first_page}
        return {"jobs": [_job("tests / tests (1)", job_id=999)]}

    assert suite_durations.fetch_job_ids(42, call_json) == [999]
    assert endpoints == [
        "repos/{owner}/{repo}/actions/runs/42/jobs?per_page=100&page=1",
        "repos/{owner}/{repo}/actions/runs/42/jobs?per_page=100&page=2",
    ]


def test_gather_durations_resolves_runs_merges_max_logs_and_rounds() -> None:
    runs_answer = {"workflow_runs": [{"id": 11}, {"id": 12}]}
    jobs_answers: Mapping[int, object] = {
        11: {"jobs": [_job("tests / tests (1)", job_id=101)]},
        12: {
            "jobs": [
                _job("tests / tests (2)", job_id=201),
                _job("tests / merge-coverage", job_id=202),
                _job("gate", job_id=203),
            ]
        },
    }
    logs: Mapping[int, str] = {
        101: "0.4s call     app/kernel/tests/test_a.py::test_a\n"
        "0.6s setup    app/kernel/tests/test_a.py::test_a\n",
        201: "\ufeff2026-12-29T03:40:12.3456789Z "
        "1.6s call     app/kernel/tests/test_a.py::test_a\n"
        "2026-12-29T03:40:13.0000000Z "
        "2.6s call     app/kernel/tests/test_b.py::test_b\n",
    }
    json_calls: list[str] = []
    log_calls: list[str] = []

    def call_json(endpoint: str) -> object:
        json_calls.append(endpoint)
        if endpoint == suite_durations.runs_endpoint(1):
            return runs_answer
        for run_id, answer in jobs_answers.items():
            if f"/actions/runs/{run_id}/jobs" in endpoint:
                return answer
        raise AssertionError(f"unexpected endpoint: {endpoint}")

    def call_text(endpoint: str) -> str:
        log_calls.append(endpoint)
        for job_id, log in logs.items():
            if endpoint == f"repos/{{owner}}/{{repo}}/actions/jobs/{job_id}/logs":
                return log
        raise AssertionError(f"unexpected log endpoint: {endpoint}")

    resolved, files = suite_durations.gather_durations([], call_json=call_json, call_text=call_text)

    assert resolved == [11, 12]
    assert files == {
        "app/kernel/tests/test_a.py": 2,
        "app/kernel/tests/test_b.py": 3,
    }
    assert log_calls == [
        "repos/{owner}/{repo}/actions/jobs/101/logs",
        "repos/{owner}/{repo}/actions/jobs/201/logs",
    ]
    assert not any("/jobs/202/logs" in endpoint for endpoint in log_calls)
    assert json_calls[0] == suite_durations.runs_endpoint(1)


def test_gather_durations_uses_explicit_run_ids_without_querying_history() -> None:
    calls: list[str] = []

    def call_json(endpoint: str) -> object:
        calls.append(endpoint)
        assert "/actions/workflows/ci.yml/runs" not in endpoint
        return {"jobs": [_job("tests / tests (1)", job_id=990)]}

    resolved, files = suite_durations.gather_durations(
        [99],
        call_json=call_json,
        call_text=lambda endpoint: "1.0s call     scripts/tests/test_x.py::test_x\n",
    )

    assert resolved == [99]
    assert files == {"scripts/tests/test_x.py": 1}
    assert calls == [suite_durations.jobs_endpoint(99)]


def test_gather_durations_fails_loudly_without_runs_jobs_or_measurements() -> None:
    def no_runs(endpoint: str) -> object:
        return {"workflow_runs": []}

    with pytest.raises(suite_durations.DurationError, match=r"no successful ci\.yml push runs"):
        suite_durations.gather_durations([], call_json=no_runs, call_text=lambda endpoint: "")

    with pytest.raises(suite_durations.DurationError, match="no successful test jobs"):
        suite_durations.gather_durations(
            [7], call_json=lambda endpoint: {"jobs": []}, call_text=lambda endpoint: ""
        )

    def job_answer(endpoint: str) -> object:
        return {"jobs": [_job("tests / tests (1)", job_id=70)]}

    with pytest.raises(suite_durations.DurationError, match="no pytest durations"):
        suite_durations.gather_durations(
            [7],
            call_json=job_answer,
            call_text=lambda endpoint: "1 passed in 2.00s\n",
        )


def test_main_reports_errors_to_stderr_and_returns_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail_gather(_run_ids: Sequence[int], **_kwargs: object) -> tuple[list[int], dict[str, int]]:
        raise suite_durations.DurationError("no pytest durations found")

    monkeypatch.setattr(suite_durations, "gather_durations", fail_gather)

    assert suite_durations.main([]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "suite_durations: no pytest durations found\n"


def test_main_writes_sorted_summary_with_source_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "test_durations.json"

    def fake_gather(_run_ids: Sequence[int], **_kwargs: object) -> tuple[list[int], dict[str, int]]:
        return [1, 3], {"b.py": 2, "a.py": 5}

    monkeypatch.setattr(suite_durations, "DURATIONS_PATH", output)
    monkeypatch.setattr(suite_durations, "gather_durations", fake_gather)

    assert suite_durations.main(["3", "1"]) == 0
    assert output.read_text(encoding="utf-8") == pytest_durations.summarize(
        suite_durations.source_note([3, 1]), {"a.py": 5, "b.py": 2}
    )
    assert "wrote 2 file duration(s)" in capsys.readouterr().out
    assert [path.name for path in tmp_path.iterdir()] == [output.name]


@pytest.mark.parametrize("failure", ["write", "replace"])
def test_main_leaves_the_existing_file_untouched_and_removes_the_temp_on_failure(
    failure: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = tmp_path / "test_durations.json"
    original = '{\n  "source": "existing",\n  "files": {}\n}\n'
    output.write_text(original, encoding="utf-8")

    def fake_gather(_run_ids: Sequence[int], **_kwargs: object) -> tuple[list[int], dict[str, int]]:
        return [1], {"a.py": 5}

    monkeypatch.setattr(suite_durations, "DURATIONS_PATH", output)
    monkeypatch.setattr(suite_durations, "gather_durations", fake_gather)
    if failure == "write":

        def fail_fsync(_fd: int) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(suite_durations.os, "fsync", fail_fsync)
    else:

        def fail_replace(_source: object, _destination: object) -> None:
            raise OSError("replace failed")

        monkeypatch.setattr(suite_durations.os, "replace", fail_replace)

    assert suite_durations.main(["1"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert (
        f"suite_durations: {'disk full' if failure == 'write' else 'replace failed'}"
        in captured.err
    )
    assert output.read_text(encoding="utf-8") == original
    assert [path.name for path in tmp_path.iterdir()] == [output.name]


def test_the_cli_runs_by_path() -> None:
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    proc = subprocess.run(  # nosec  # fixed argv, own repo script
        [sys.executable, "scripts/suite_durations.py", "--help"],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        env=env,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "scripts.suite_durations" in proc.stdout
