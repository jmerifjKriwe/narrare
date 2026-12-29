from __future__ import annotations

import subprocess  # nosec B404 - fixed argv invocations in the tests
import sys
from typing import TYPE_CHECKING

import pytest

from scripts import suite_run
from scripts.worker_count import WorkerDecision

if TYPE_CHECKING:
    from collections.abc import Sequence


class FakeRunner:
    """Records commands and answers with a fixed return code."""

    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(cmd), kwargs))
        return subprocess.CompletedProcess(list(cmd), self.returncode, stdout="", stderr="")

    @property
    def commands(self) -> list[list[str]]:
        return [cmd for cmd, _ in self.calls]


def test_build_command_runs_selected_files_with_workers_and_no_coverage() -> None:
    command = suite_run.build_command(
        ["app/kernel/tests/test_a.py", "scripts/tests/test_b.py"], 4, coverage=False
    )

    assert command == [
        sys.executable,
        "-m",
        "pytest",
        "app/kernel/tests/test_a.py",
        "scripts/tests/test_b.py",
        "-v",
        "-n",
        "4",
    ]
    assert not any(part.startswith("--cov") for part in command)


def test_build_command_adds_branch_coverage_without_xml_or_ratchet() -> None:
    command = suite_run.build_command(["scripts/tests/test_a.py"], 2, coverage=True)

    assert command == [
        sys.executable,
        "-m",
        "pytest",
        "scripts/tests/test_a.py",
        "-v",
        "-n",
        "2",
        "--cov",
        "--cov-branch",
    ]
    assert not any("--cov-report" in part or "--cov-fail-under" in part for part in command)


def test_run_test_shard_uses_injected_selector_and_worker_resolver(
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[tuple[str, str]] = []

    def selector(shard: str) -> Sequence[str]:
        calls.append(("select", shard))
        return ["app/kernel/tests/test_a.py"]

    def resolver(workers: str) -> WorkerDecision:
        calls.append(("resolve", workers))
        return WorkerDecision(workers=3, available_mb=None, attached_value="", explicit=True)

    runner = FakeRunner(returncode=7)

    code = suite_run.run_test_shard(
        "1/2",
        coverage=True,
        workers="3",
        runner=runner,
        worker_resolver=resolver,
        file_selector=selector,
    )

    assert code == 7
    assert calls == [("select", "1/2"), ("resolve", "3")]
    assert runner.commands == [
        [
            sys.executable,
            "-m",
            "pytest",
            "app/kernel/tests/test_a.py",
            "-v",
            "-n",
            "3",
            "--cov",
            "--cov-branch",
        ]
    ]
    assert capsys.readouterr().out == "tests on 3 worker(s)\n"


def test_run_test_shard_resolves_workers_through_worker_count_mode_test(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[tuple[str, str]] = []

    def fake_resolve(mode: str, workers: str) -> WorkerDecision:
        seen.append((mode, workers))
        return WorkerDecision(workers=2, available_mb=4096, attached_value="", explicit=False)

    monkeypatch.setattr(suite_run, "resolve_workers", fake_resolve)
    runner = FakeRunner()

    code = suite_run.run_test_shard(
        "2/2",
        workers="",
        runner=runner,
        file_selector=lambda shard: ["scripts/tests/test_b.py"],
    )

    assert code == 0
    assert seen == [("test", "")]
    assert runner.commands == [
        [
            sys.executable,
            "-m",
            "pytest",
            "scripts/tests/test_b.py",
            "-v",
            "-n",
            "2",
        ]
    ]
    assert capsys.readouterr().out == "tests on 2 worker(s); 4096 MB available\n"


def test_run_test_shard_rejects_an_invalid_shard_before_running_pytest() -> None:
    runner = FakeRunner()

    with pytest.raises(ValueError, match="invalid shard spec"):
        suite_run.run_test_shard("3/2", runner=runner)

    assert runner.commands == []


def test_main_reports_invalid_shard_to_stderr_and_returns_2(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert suite_run.main(["--shard", "3/2"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "suite_run: invalid shard spec" in captured.err


def test_main_wires_flags_to_run_test_shard(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[tuple[str, bool, str]] = []

    def fake_run(shard: str, coverage: bool, workers: str) -> int:
        recorded.append((shard, coverage, workers))
        return 5

    monkeypatch.setattr(suite_run, "run_test_shard", fake_run)

    assert suite_run.main(["--shard", "1/2", "--coverage", "--workers", "4"]) == 5
    assert recorded == [("1/2", True, "4")]
