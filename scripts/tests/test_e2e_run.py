"""E2E entry logic (P-04): rename-aside, trace flags, worker passthrough.

``scripts.e2e_run`` replaces the two bash preambles the ``test-e2e`` and
``test-e2e-file`` recipes used to duplicate, including their
``rm -rf test-results`` — a second run must no longer destroy the first
failure's traces, so the previous directory is renamed aside to a
``test-results.prev-<timestamp>`` sibling instead. These tests pin the
command construction for both entry forms (full entry vs single-file
passthrough, caller args first and intact), the ``NARRE_E2E_TRACE``
handling, the empty-scope early exit, and worker resolution through
``scripts.worker_count``'s public API, with subprocess stubbed by
injection rather than by patching privates.
"""

from __future__ import annotations

import os
import subprocess
from datetime import datetime
from typing import TYPE_CHECKING, cast

import pytest

from app.kernel.testing.e2e_guard import E2eRunBusyError, run_lock
from scripts import e2e_run, worker_count
from scripts.worker_count import WorkerDecision

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

FIXED_NOW = datetime(2026, 12, 13, 10, 15, 30)
MB = 1024 * 1024


class FakeRunner:
    """Records every command and answers like subprocess.run would."""

    def __init__(self, returncode: int = 0, stdout: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.calls: list[tuple[list[str], dict[str, object]]] = []
        self.env: dict[str, str] | None = None

    def __call__(self, cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(cmd), kwargs))
        env = kwargs.get("env")
        self.env = dict(cast("dict[str, str]", env)) if isinstance(env, dict) else None
        return subprocess.CompletedProcess(
            list(cmd), self.returncode, stdout=self.stdout, stderr=""
        )

    @property
    def commands(self) -> list[list[str]]:
        return [cmd for cmd, _ in self.calls]


def _seed_results(results_dir: Path, name: str = "sentinel.txt") -> None:
    results_dir.mkdir(parents=True)
    (results_dir / name).write_text("first run traces", encoding="utf-8")


def _explicit(workers: int) -> Callable[[str], WorkerDecision]:
    def decide(_arg: str) -> WorkerDecision:
        return WorkerDecision(workers=workers, available_mb=None, attached_value="", explicit=True)

    return decide


@pytest.fixture(autouse=True)
def _isolated_guard_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate every test from the host machine guard.

    This fixture points ``NARRE_E2E_GUARD_DIR`` at a throwaway directory and
    clears ``NARRE_E2E_ATTACH``, ``NARRE_E2E_API_PORT`` and
    ``NARRE_E2E_WEB_PORT``, so tests do not acquire the host's real
    ``$NARRE_E2E_GUARD_DIR/e2e.lock`` or reap against live records
    — racing under xdist and failing while a real E2E suite holds the lock.
    Live bind probes still run against the historical candidate ports
    unless a test stubs ``allocate_port_pair``; this isolates the guard
    directory, not the host port space. Tests that need attach or their
    own guard dir override both locally, after this fixture.
    """
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path / "guard"))
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    monkeypatch.delenv("NARRE_E2E_API_PORT", raising=False)
    monkeypatch.delenv("NARRE_E2E_WEB_PORT", raising=False)


# --- trace flags -----------------------------------------------------------


def test_no_trace_flags_when_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NARRE_E2E_TRACE", raising=False)
    assert e2e_run.trace_flags() == []


@pytest.mark.parametrize("value", ["", "0", "yes", "true"])
def test_no_trace_flags_unless_exactly_one(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("NARRE_E2E_TRACE", value)
    assert e2e_run.trace_flags() == []


def test_trace_flags_when_env_is_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_E2E_TRACE", "1")
    assert e2e_run.trace_flags() == [
        "--tracing=retain-on-failure",
        "--screenshot=only-on-failure",
    ]


# --- rename-aside ----------------------------------------------------------


def test_rename_aside_without_results_dir_is_a_noop(tmp_path: Path) -> None:
    results = tmp_path / "test-results"
    assert e2e_run.rename_aside(results, now=FIXED_NOW) is None
    assert not results.exists()
    assert list(tmp_path.iterdir()) == []


def test_rename_aside_preserves_previous_contents(tmp_path: Path) -> None:
    results = tmp_path / "test-results"
    _seed_results(results)
    moved = e2e_run.rename_aside(results, now=FIXED_NOW)
    assert moved is not None
    assert moved.parent == tmp_path
    assert moved.name.startswith("test-results.prev-")
    assert (moved / "sentinel.txt").read_text(encoding="utf-8") == "first run traces"
    assert not results.exists()


def test_rename_aside_same_timestamp_never_clobbers(tmp_path: Path) -> None:
    """Two runs in the same second get distinct siblings; neither loses traces."""
    results = tmp_path / "test-results"
    _seed_results(results, "first.txt")
    first = e2e_run.rename_aside(results, now=FIXED_NOW)
    _seed_results(results, "second.txt")
    second = e2e_run.rename_aside(results, now=FIXED_NOW)
    assert first is not None and second is not None
    assert first != second
    assert (first / "first.txt").exists()
    assert (second / "second.txt").exists()


# --- command construction ----------------------------------------------------


def test_full_command_pins_paths_flags_durations_and_workers() -> None:
    cmd = e2e_run.build_full_command(
        ["app/capabilities/settings/e2e", "e2e/shell"],
        workers=2,
        flags=["--tracing=retain-on-failure"],
    )
    assert cmd == [
        "uv",
        "run",
        "pytest",
        "app/capabilities/settings/e2e",
        "e2e/shell",
        "-v",
        "-m",
        "e2e",
        "--timeout=240",
        "--durations=0",
        "--durations-min=0",
        "--tracing=retain-on-failure",
        "-n",
        "2",
    ]


def test_passthrough_command_keeps_caller_args_first_and_intact() -> None:
    """An argument carrying a space stays one argv entry, ahead of the flags,
    and the file form carries no ``-n`` (the caller sizes nothing)."""
    cmd = e2e_run.build_passthrough_command(
        ["app/x/e2e/test_x.py::test a node", "--lf"],
        flags=["--screenshot=only-on-failure"],
    )
    assert cmd == [
        "uv",
        "run",
        "pytest",
        "app/x/e2e/test_x.py::test a node",
        "--lf",
        "-v",
        "-m",
        "e2e",
        "--timeout=240",
        "--screenshot=only-on-failure",
    ]
    assert "-n" not in cmd


# --- affected resolution ------------------------------------------------------


def test_affected_invocation_is_preserved_verbatim() -> None:
    runner = FakeRunner(stdout="app/capabilities/settings/e2e  e2e/shell\n")
    paths = e2e_run.resolve_affected("settings", runner=runner)
    assert paths == ["app/capabilities/settings/e2e", "e2e/shell"]
    assert runner.commands == [
        [
            "uv",
            "run",
            "python",
            "-m",
            "scripts.affected",
            "--paths",
            "settings",
            "--worktree",
        ]
    ]
    # Only stdout is piped: the resolver's reasons and errors stream to the
    # inherited stderr, exactly as they did under the recipes' $(...).
    kwargs = runner.calls[0][1]
    assert kwargs.get("stdout") is subprocess.PIPE
    assert kwargs.get("text") is True
    assert "capture_output" not in kwargs
    assert kwargs.get("stderr") is None


def test_affected_failure_raises_with_its_exit_code() -> None:
    runner = FakeRunner(returncode=2)
    with pytest.raises(e2e_run.AffectedError) as excinfo:
        e2e_run.resolve_affected("nope", runner=runner)
    assert excinfo.value.returncode == 2


# --- full entry ---------------------------------------------------------------


def test_run_full_renames_aside_then_runs_pytest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    results = tmp_path / "test-results"
    _seed_results(results)
    monkeypatch.setenv("NARRE_E2E_TRACE", "1")
    runner = FakeRunner()
    seen: dict[str, bool] = {}

    def run_and_observe(cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen["prev_exists"] = any(tmp_path.glob("test-results.prev-*"))
        seen["results_absent"] = not results.exists()
        return runner(cmd, **kwargs)

    code = e2e_run.run_full(
        "settings",
        "2",
        results_dir=results,
        runner=run_and_observe,
        path_resolver=lambda scope: ["app/capabilities/settings/e2e"],
        worker_resolver=_explicit(2),
        now=FIXED_NOW,
    )
    assert code == 0
    assert seen == {"prev_exists": True, "results_absent": True}
    assert runner.commands == [
        [
            "uv",
            "run",
            "pytest",
            "app/capabilities/settings/e2e",
            "-v",
            "-m",
            "e2e",
            "--timeout=240",
            "--durations=0",
            "--durations-min=0",
            "--tracing=retain-on-failure",
            "--screenshot=only-on-failure",
            "-n",
            "2",
        ]
    ]
    assert "E2E on 2 worker(s)" in capsys.readouterr().out


def test_run_full_shard_selects_spec_files_with_same_pytest_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_a_e2e.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (suite / "test_b_e2e.py").write_text("def test_b():\n    pass\n", encoding="utf-8")
    results = tmp_path / "results"
    monkeypatch.setenv("NARRE_E2E_TRACE", "1")

    first = FakeRunner()
    assert (
        e2e_run.run_full(
            "settings",
            "2",
            "1/2",
            results_dir=results,
            runner=first,
            path_resolver=lambda scope: [str(suite)],
            worker_resolver=_explicit(2),
            now=FIXED_NOW,
        )
        == 0
    )
    assert first.commands == [
        [
            "uv",
            "run",
            "pytest",
            str(suite / "test_a_e2e.py"),
            "-v",
            "-m",
            "e2e",
            "--timeout=240",
            "--durations=0",
            "--durations-min=0",
            "--tracing=retain-on-failure",
            "--screenshot=only-on-failure",
            "-n",
            "2",
        ]
    ]
    capsys.readouterr()

    second = FakeRunner()
    assert (
        e2e_run.run_full(
            "settings",
            "2",
            "2/2",
            results_dir=results,
            runner=second,
            path_resolver=lambda scope: [str(suite)],
            worker_resolver=_explicit(2),
            now=FIXED_NOW,
        )
        == 0
    )
    assert second.commands[0][3] == str(suite / "test_b_e2e.py")
    assert str(suite) not in second.commands[0]
    assert "-n" in second.commands[0] and second.commands[0][-1] == "2"
    assert "shard 2/2: 1 spec file(s)\n" in capsys.readouterr().out


def test_run_full_normalizes_the_shard_log_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--shard 01/02` behaves and logs like `1/2` — the raw string never leaks."""
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_a_e2e.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (suite / "test_b_e2e.py").write_text("def test_b():\n    pass\n", encoding="utf-8")

    runner = FakeRunner()
    code = e2e_run.run_full(
        "settings",
        "2",
        "01/02",
        results_dir=tmp_path / "results",
        runner=runner,
        path_resolver=lambda scope: [str(suite)],
        worker_resolver=_explicit(2),
        now=FIXED_NOW,
    )
    assert code == 0
    assert runner.commands[0][3] == str(suite / "test_a_e2e.py")
    assert "shard 1/2: 1 spec file(s)\n" in capsys.readouterr().out

    padded_single = FakeRunner()
    assert (
        e2e_run.run_full(
            "settings",
            "2",
            "01/01",
            results_dir=tmp_path / "results",
            runner=padded_single,
            path_resolver=lambda scope: ["app/capabilities/settings/e2e"],
            worker_resolver=_explicit(2),
            now=FIXED_NOW,
        )
        == 0
    )
    assert padded_single.commands[0][3] == "app/capabilities/settings/e2e"
    assert "shard " not in capsys.readouterr().out


def test_run_full_single_shard_keeps_resolved_directory_paths(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = FakeRunner()
    assert (
        e2e_run.run_full(
            "settings",
            "2",
            "1/1",
            results_dir=tmp_path / "results",
            runner=runner,
            path_resolver=lambda scope: ["app/capabilities/settings/e2e"],
            worker_resolver=_explicit(2),
            now=FIXED_NOW,
        )
        == 0
    )
    assert runner.commands[0][3] == "app/capabilities/settings/e2e"


@pytest.mark.parametrize("spec", ["0/1", "1/2"])
def test_run_full_invalid_shard_raises_before_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spec: str
) -> None:
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_only_e2e.py").write_text("def test_only():\n    pass\n", encoding="utf-8")

    def fail_guard(*args: object, **kwargs: object) -> object:
        raise AssertionError("guard reached: bad shard must fail first")

    monkeypatch.setattr(e2e_run, "_run_guard", fail_guard)
    with pytest.raises(ValueError):
        e2e_run.run_full(
            "settings",
            "2",
            spec,
            results_dir=tmp_path / "results",
            runner=FakeRunner(),
            path_resolver=lambda scope: [str(suite)],
            worker_resolver=_explicit(2),
            now=FIXED_NOW,
        )


def test_run_full_validates_the_shard_spec_before_the_empty_scope_return(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An invalid shard spec exits 2 even when nothing is affected.

    A typo like `12/4` on a worktree that owes no suite must not pass
    silently as a reproduced shard; only syntax and bounds are checked
    before the early return — discovery and partitioning stay behind it.
    """

    def fail_resolver(scope: str, runner: e2e_run.Runner | None = None) -> list[str]:
        raise AssertionError("resolver reached: invalid shard must fail first")

    monkeypatch.setattr(e2e_run, "resolve_affected", fail_resolver)
    # run_full raises the ValueError; main turns it into exit 2 with the
    # e2e_run: stderr line, pinned by test_main_invalid_shard_exits_two.
    with pytest.raises(ValueError):
        e2e_run.run_full(
            "affected",
            "",
            "0/1",
            results_dir=tmp_path / "results",
            runner=FakeRunner(),
            now=FIXED_NOW,
        )
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("shard", ["1/1", "1/2"])
def test_run_full_empty_scope_exits_zero_without_pytest_and_without_renaming(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], shard: str
) -> None:
    """Empty scope returns before the guard, so the deferred rename never runs.

    Spec discovery and partitioning still come after this early return: a
    valid shard spec on an empty scope exits 0 instead of failing on
    discovery. Only the spec's syntax and bounds are validated earlier.
    """
    results = tmp_path / "test-results"
    _seed_results(results)
    runner = FakeRunner()
    code = e2e_run.run_full(
        "affected",
        "",
        shard,
        results_dir=results,
        runner=runner,
        path_resolver=lambda scope: [],
        worker_resolver=_explicit(1),
        now=FIXED_NOW,
    )
    assert code == 0
    assert runner.calls == []
    assert (results / "sentinel.txt").read_text(encoding="utf-8") == "first run traces"
    assert list(tmp_path.glob("test-results.prev-*")) == []
    assert "no capability touched — no browser suite owed" in capsys.readouterr().out


def test_run_full_attached_is_serial_through_the_real_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No worker_resolver injected: the public worker_count API decides, and
    NARRE_E2E_ATTACH beats even an explicit count, as the recipes did."""
    monkeypatch.setenv("NARRE_E2E_ATTACH", "http://127.0.0.1:9999")
    runner = FakeRunner()
    code = e2e_run.run_full(
        "settings",
        "2",
        results_dir=tmp_path / "test-results",
        runner=runner,
        path_resolver=lambda scope: ["app/capabilities/settings/e2e"],
    )
    assert code == 0
    cmd = runner.commands[0]
    assert cmd[-3:-1] == ["-n", "0"]
    assert cmd[-1].startswith("--output=test-results-attached-")
    assert "E2E attached at http://127.0.0.1:9999 on -n 0" in capsys.readouterr().out


def test_run_full_explicit_workers_through_the_real_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    runner = FakeRunner()
    code = e2e_run.run_full(
        "settings",
        "3",
        results_dir=tmp_path / "test-results",
        runner=runner,
        path_resolver=lambda scope: ["app/capabilities/settings/e2e"],
    )
    assert code == 0
    assert runner.commands[0][-2:] == ["-n", "3"]


def test_run_full_auto_sizes_with_e2e_thresholds_not_test_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """5000 MB available: e2e mode sizes 1 (its threshold is 6000 MB); the
    test mode would size 2 there, so this pins run_full to mode ``e2e``
    through the real ``worker_count`` API with only the probe stubbed."""
    monkeypatch.setattr(worker_count, "available_memory_bytes", lambda: 5000 * MB)
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    runner = FakeRunner()
    code = e2e_run.run_full(
        "settings",
        "",
        results_dir=tmp_path / "test-results",
        runner=runner,
        path_resolver=lambda scope: ["app/capabilities/settings/e2e"],
    )
    assert code == 0
    assert runner.commands[0][-2:] == ["-n", "1"]


def test_run_full_propagates_affected_failure_without_running_pytest(tmp_path: Path) -> None:
    runner = FakeRunner(returncode=2)
    code = e2e_run.run_full(
        "nope",
        "",
        results_dir=tmp_path / "test-results",
        runner=runner,
        worker_resolver=_explicit(1),
    )
    assert code == 2
    assert len(runner.calls) == 1  # the affected call only


def test_run_full_propagates_pytest_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NARRE_E2E_TRACE", raising=False)
    runner = FakeRunner(returncode=1)
    code = e2e_run.run_full(
        "settings",
        "",
        results_dir=tmp_path / "test-results",
        runner=runner,
        path_resolver=lambda scope: ["app/capabilities/settings/e2e"],
        worker_resolver=_explicit(1),
    )
    assert code == 1
    assert "--tracing=retain-on-failure" not in runner.commands[0]


# --- passthrough entry ---------------------------------------------------------


def test_run_passthrough_renames_aside_and_propagates_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = tmp_path / "test-results"
    _seed_results(results)
    monkeypatch.delenv("NARRE_E2E_TRACE", raising=False)
    runner = FakeRunner(returncode=5)
    code = e2e_run.run_passthrough(
        ["app/x/e2e/test_x.py::test a node", "-k", "a b"],
        results_dir=results,
        runner=runner,
        now=FIXED_NOW,
    )
    assert code == 5
    assert runner.commands == [
        [
            "uv",
            "run",
            "pytest",
            "app/x/e2e/test_x.py::test a node",
            "-k",
            "a b",
            "-v",
            "-m",
            "e2e",
            "--timeout=240",
        ]
    ]
    prev = list(tmp_path.glob("test-results.prev-*"))
    assert len(prev) == 1
    assert (prev[0] / "sentinel.txt").exists()


# --- machine guard wiring -------------------------------------------------------


def test_full_run_exports_guard_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path))
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)

    def _allocate(workers: int, environ: object = None) -> tuple[int, int]:
        return (8100, 3200)

    monkeypatch.setattr(e2e_run, "allocate_port_pair", _allocate)
    runner = FakeRunner()
    code = e2e_run.run_full(
        "all",
        "1",
        results_dir=tmp_path / "test-results",
        runner=runner,
        path_resolver=lambda scope: ["e2e/shell"],
        worker_resolver=_explicit(1),
    )
    assert code == 0
    assert runner.env is not None
    assert runner.env["NARRE_E2E_API_PORT"] == "8100"
    assert runner.env["NARRE_E2E_WEB_PORT"] == "3200"
    assert runner.env["NARRE_E2E_RUN_OWNER_PID"] == str(os.getpid())
    assert runner.env["NARRE_E2E_RUN_ID"].startswith(str(os.getpid()) + "-")
    pass_fds = runner.calls[0][1].get("pass_fds")
    assert isinstance(pass_fds, tuple)
    typed_fds = cast("tuple[object, ...]", pass_fds)
    assert len(typed_fds) == 1 and isinstance(typed_fds[0], int)
    assert not any(arg.startswith("--output=") for arg in runner.commands[0])


def test_busy_run_returns_3_without_invoking_runner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path))
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    results = tmp_path / "test-results"
    _seed_results(results)
    runner = FakeRunner()
    with run_lock(environ={"NARRE_E2E_GUARD_DIR": str(tmp_path)}):
        code = e2e_run.run_full(
            "all",
            "1",
            results_dir=results,
            runner=runner,
            path_resolver=lambda scope: ["e2e/shell"],
            worker_resolver=_explicit(1),
        )
    assert code == 3
    assert runner.calls == []
    # Busy under the lock: the deferred rename must not have run.
    assert (results / "sentinel.txt").read_text(encoding="utf-8") == "first run traces"
    assert list(tmp_path.glob("test-results.prev-*")) == []
    err = capsys.readouterr().err
    assert "another local E2E run is active" in err
    assert len(err.strip().splitlines()) == 1


def test_attach_mode_bypasses_guard(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Attached: no lock (succeeds while held), no reap, no allocate, no identity.

    While the machine lock is held by another run, the attached run still
    runs but must not rename that run's results aside: it carries the
    skip-rename marker and passes no lock fd.
    """
    guard_keys = (
        "NARRE_E2E_RUN_ID",
        "NARRE_E2E_RUN_OWNER_PID",
        "NARRE_E2E_API_PORT",
        "NARRE_E2E_WEB_PORT",
    )
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path))
    monkeypatch.setenv("NARRE_E2E_ATTACH", "http://127.0.0.1:8080")
    for key in guard_keys:
        monkeypatch.delenv(key, raising=False)

    def _refuse_allocate(*args: object, **kwargs: object) -> tuple[int, int]:
        raise AssertionError("allocate_port_pair reached in attach mode")

    def _refuse_reap(*args: object, **kwargs: object) -> int:
        raise AssertionError("reap_orphaned_stacks reached in attach mode")

    monkeypatch.setattr(e2e_run, "allocate_port_pair", _refuse_allocate)
    monkeypatch.setattr(e2e_run, "reap_orphaned_stacks", _refuse_reap)
    results = tmp_path / "test-results"
    _seed_results(results)
    runner = FakeRunner()
    with run_lock(environ={"NARRE_E2E_GUARD_DIR": str(tmp_path)}):
        code = e2e_run.run_full(
            "all",
            "1",
            results_dir=results,
            runner=runner,
            path_resolver=lambda scope: ["e2e/shell"],
            worker_resolver=_explicit(1),
        )
    assert code == 0
    assert runner.calls != []
    assert runner.env is not None
    for key in guard_keys:
        assert key not in runner.env
    assert runner.env["NARRE_E2E_ATTACH"] == "http://127.0.0.1:8080"
    assert runner.env[e2e_run.SKIP_RESULTS_RENAME_ENV] == "1"
    assert "pass_fds" not in runner.calls[0][1]
    assert any(arg.startswith("--output=test-results-attached-") for arg in runner.commands[0])
    assert (results / "sentinel.txt").read_text(encoding="utf-8") == "first run traces"
    assert list(tmp_path.glob("test-results.prev-*")) == []


def test_attach_with_free_lock_renames_as_before(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Attached with the lock free: results rename aside exactly as before."""
    monkeypatch.setenv("NARRE_E2E_ATTACH", "http://127.0.0.1:8080")
    results = tmp_path / "test-results"
    _seed_results(results)
    runner = FakeRunner()
    code = e2e_run.run_passthrough(
        ["some_test.py"],
        results_dir=results,
        runner=runner,
        now=FIXED_NOW,
    )
    assert code == 0
    prev = list(tmp_path.glob("test-results.prev-*"))
    assert len(prev) == 1
    assert (prev[0] / "sentinel.txt").exists()
    assert not results.exists()
    assert runner.env is not None
    assert e2e_run.SKIP_RESULTS_RENAME_ENV not in runner.env
    assert "pass_fds" not in runner.calls[0][1]
    assert any(arg.startswith("--output=test-results-attached-") for arg in runner.commands[0])


def test_attach_drops_stale_skip_rename_flag_when_lock_free(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A preset skip flag must not survive into an attached run that probes free."""
    monkeypatch.setenv("NARRE_E2E_ATTACH", "http://127.0.0.1:8080")
    monkeypatch.setenv(e2e_run.SKIP_RESULTS_RENAME_ENV, "1")
    runner = FakeRunner()
    code = e2e_run.run_passthrough(
        ["some_test.py"],
        results_dir=tmp_path / "test-results",
        runner=runner,
    )
    assert code == 0
    assert runner.env is not None
    assert e2e_run.SKIP_RESULTS_RENAME_ENV not in runner.env


def test_attach_with_unavailable_guard_still_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Guard root is a regular file: probe counts held, suite still runs."""
    guard_file = tmp_path / "guard-file"
    guard_file.write_text("not a dir", encoding="utf-8")
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(guard_file))
    monkeypatch.setenv("NARRE_E2E_ATTACH", "http://127.0.0.1:8080")
    runner = FakeRunner()
    code = e2e_run.run_passthrough(
        ["some_test.py"],
        results_dir=tmp_path / "test-results",
        runner=runner,
    )
    assert code == 0
    assert runner.calls != []
    assert runner.env is not None
    assert runner.env[e2e_run.SKIP_RESULTS_RENAME_ENV] == "1"


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["-n", "3"], 3),
        (["-n3"], 3),
        (["--numprocesses=2"], 2),
        (["--numprocesses", "4"], 4),
        ([], 1),
        (["-k", "x"], 1),
        (["-n", "bad"], 1),
        (["-n"], 1),
        (["-n", "2", "some_test.py"], 2),
        (["-n", "2", "-n", "3"], 3),
        (["--numprocesses=2", "-n", "4"], 4),
    ],
)
def test_passthrough_workers(args: list[str], expected: int) -> None:
    result = e2e_run._passthrough_workers(args, environ={})  # pyright: ignore[reportPrivateUsage]
    assert result == expected


def test_passthrough_workers_reads_pytest_addopts() -> None:
    assert e2e_run._passthrough_workers([], environ={"PYTEST_ADDOPTS": "-n 2"}) == 2  # pyright: ignore[reportPrivateUsage]


def test_passthrough_workers_args_override_addopts() -> None:
    assert e2e_run._passthrough_workers(["-n", "3"], environ={"PYTEST_ADDOPTS": "-n2"}) == 3  # pyright: ignore[reportPrivateUsage]


def test_passthrough_workers_concatenated_and_equals_forms() -> None:
    assert e2e_run._passthrough_workers(["-n3"], environ={}) == 3  # pyright: ignore[reportPrivateUsage]
    assert e2e_run._passthrough_workers(["-n=3"], environ={}) == 3  # pyright: ignore[reportPrivateUsage]
    assert e2e_run._passthrough_workers([], environ={"PYTEST_ADDOPTS": "-n3"}) == 3  # pyright: ignore[reportPrivateUsage]


def test_passthrough_workers_auto_uses_affinity_and_env_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _affinity(_pid: int) -> set[int]:
        return {0, 1, 2}

    monkeypatch.setattr("os.sched_getaffinity", _affinity)
    monkeypatch.setattr("os.cpu_count", lambda: 99)
    assert e2e_run._passthrough_workers([], environ={"PYTEST_ADDOPTS": "-n auto"}) == 3  # pyright: ignore[reportPrivateUsage]
    assert e2e_run._passthrough_workers(["-n", "logical"], environ={}) == 3  # pyright: ignore[reportPrivateUsage]
    assert (
        e2e_run._passthrough_workers(["-n", "auto"], environ={"PYTEST_XDIST_AUTO_NUM_WORKERS": "5"})  # pyright: ignore[reportPrivateUsage]
        == 5
    )
    assert (
        e2e_run._passthrough_workers(  # pyright: ignore[reportPrivateUsage]
            ["-n", "auto"], environ={"PYTEST_XDIST_AUTO_NUM_WORKERS": "junk"}
        )
        == 3
    )


def test_passthrough_workers_invalid_values_are_ignored_not_fatal() -> None:
    assert e2e_run._passthrough_workers(["-n", "bad"], environ={"PYTEST_ADDOPTS": "-n 2"}) == 2  # pyright: ignore[reportPrivateUsage]
    assert e2e_run._passthrough_workers(["-n", "2"], environ={"PYTEST_ADDOPTS": '"unclosed'}) == 2  # pyright: ignore[reportPrivateUsage]


def test_passthrough_run_reads_pytest_addopts_workers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PYTEST_ADDOPTS", "-n 2")
    seen: dict[str, object] = {}

    def _allocate(workers: int, environ: object = None) -> tuple[int, int]:
        seen["workers"] = workers
        return (8100, 3200)

    monkeypatch.setattr(e2e_run, "allocate_port_pair", _allocate)
    runner = FakeRunner()
    code = e2e_run.run_passthrough(
        ["some_test.py"],
        results_dir=tmp_path / "test-results",
        runner=runner,
    )
    assert code == 0
    assert seen["workers"] == 2


def test_passthrough_run_exports_guard_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path))
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    seen: dict[str, object] = {}

    def _allocate(workers: int, environ: object = None) -> tuple[int, int]:
        seen["workers"] = workers
        return (8100, 3200)

    monkeypatch.setattr(e2e_run, "allocate_port_pair", _allocate)
    runner = FakeRunner()
    code = e2e_run.run_passthrough(
        ["some_test.py"],
        results_dir=tmp_path / "test-results",
        runner=runner,
    )
    assert code == 0
    assert seen["workers"] == 1
    assert runner.env is not None
    assert runner.env["NARRE_E2E_API_PORT"] == "8100"
    assert runner.env["NARRE_E2E_WEB_PORT"] == "3200"
    assert runner.env["NARRE_E2E_RUN_OWNER_PID"] == str(os.getpid())
    assert runner.env["NARRE_E2E_RUN_ID"].startswith(str(os.getpid()) + "-")
    pass_fds = runner.calls[0][1].get("pass_fds")
    assert isinstance(pass_fds, tuple)
    typed_fds = cast("tuple[object, ...]", pass_fds)
    assert len(typed_fds) == 1 and isinstance(typed_fds[0], int)
    assert not any(arg.startswith("--output=") for arg in runner.commands[0])


def test_passthrough_run_allocates_two_workers_for_dash_n_two(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path))
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    seen: dict[str, object] = {}

    def _allocate(workers: int, environ: object = None) -> tuple[int, int]:
        seen["workers"] = workers
        return (8100, 3200)

    monkeypatch.setattr(e2e_run, "allocate_port_pair", _allocate)
    runner = FakeRunner()
    code = e2e_run.run_passthrough(
        ["-n", "2", "some_test.py"],
        results_dir=tmp_path / "test-results",
        runner=runner,
    )
    assert code == 0
    assert seen["workers"] == 2


def test_run_guard_explicit_empty_environ_does_not_leak_host_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    host_guard = tmp_path / "host-guard"
    fallback_default = tmp_path / "fallback-default"
    fallback_default.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(host_guard))
    monkeypatch.setenv("HOST_ONLY_MARKER", "host-value")
    monkeypatch.setattr(
        "app.kernel.testing.e2e_guard._default_guard_dir",
        lambda: fallback_default / "narrare-e2e",
    )

    def _allocate(workers: int, environ: object = None) -> tuple[int, int]:
        return (8100, 3200)

    monkeypatch.setattr(e2e_run, "allocate_port_pair", _allocate)
    with e2e_run._run_guard(1, environ={}) as (env, _lock_fd):  # pyright: ignore[reportPrivateUsage]
        assert "HOST_ONLY_MARKER" not in env
        assert "NARRE_E2E_GUARD_DIR" not in env
        assert env["NARRE_E2E_API_PORT"] == "8100"
    with e2e_run._run_guard(1) as (env, _lock_fd):  # pyright: ignore[reportPrivateUsage]
        assert env["HOST_ONLY_MARKER"] == "host-value"
        assert env["NARRE_E2E_GUARD_DIR"] == str(host_guard)


@pytest.mark.parametrize(
    ("holder_pid", "holder_started_at", "expected"),
    [
        (
            123,
            "2026-12-13T10:00:00+00:00",
            "e2e_run: another local E2E run is active "
            "(started by pid 123, since 2026-12-13T10:00:00+00:00); wait for it or stop it first",
        ),
        (
            123,
            None,
            "e2e_run: another local E2E run is active "
            "(started by pid 123); wait for it or stop it first",
        ),
        (
            None,
            "2026-12-13T10:00:00+00:00",
            "e2e_run: another local E2E run is active "
            "(since 2026-12-13T10:00:00+00:00); wait for it or stop it first",
        ),
        (
            None,
            None,
            "e2e_run: another local E2E run is active; wait for it or stop it first",
        ),
    ],
)
def test_busy_message_drops_missing_parts(
    holder_pid: int | None, holder_started_at: str | None, expected: str
) -> None:
    exc = E2eRunBusyError(holder_pid=holder_pid, holder_started_at=holder_started_at)
    message = e2e_run._busy_message(exc)  # pyright: ignore[reportPrivateUsage]
    assert message == expected


def test_passthrough_busy_run_returns_3_without_invoking_runner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path))
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    results = tmp_path / "test-results"
    _seed_results(results)
    runner = FakeRunner()
    with run_lock(environ={"NARRE_E2E_GUARD_DIR": str(tmp_path)}):
        code = e2e_run.run_passthrough(
            ["some_test.py"],
            results_dir=results,
            runner=runner,
        )
    assert code == 3
    assert runner.calls == []
    # Busy under the lock: the deferred rename must not have run.
    assert (results / "sentinel.txt").read_text(encoding="utf-8") == "first run traces"
    assert list(tmp_path.glob("test-results.prev-*")) == []
    err = capsys.readouterr().err
    assert "another local E2E run is active" in err
    assert len(err.strip().splitlines()) == 1


def test_full_run_holds_lock_during_runner_execution(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The machine lock stays held while pytest runs: a nested acquire is busy."""
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path))
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)

    def _allocate(workers: int, environ: object = None) -> tuple[int, int]:
        return (8100, 3200)

    monkeypatch.setattr(e2e_run, "allocate_port_pair", _allocate)
    runner = FakeRunner()
    seen: dict[str, str] = {}

    def _run_and_probe(cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        try:
            with run_lock(environ={"NARRE_E2E_GUARD_DIR": str(tmp_path)}):
                seen["nested"] = "acquired"
        except E2eRunBusyError:
            seen["nested"] = "busy"
        return runner(cmd, **kwargs)

    code = e2e_run.run_full(
        "all",
        "1",
        results_dir=tmp_path / "test-results",
        runner=_run_and_probe,
        path_resolver=lambda scope: ["e2e/shell"],
        worker_resolver=_explicit(1),
    )
    assert code == 0
    assert seen == {"nested": "busy"}


def test_reap_runs_inside_lock_before_allocate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Order under the held lock: reap (nested acquire busy) -> allocate -> run."""
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path))
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    events: list[str] = []
    run_ids: list[str] = []
    worker_counts: list[int] = []
    seen: dict[str, str] = {}

    def _reap(run_id: str, environ: object = None) -> int:
        events.append("reap")
        run_ids.append(run_id)
        try:
            with run_lock(environ={"NARRE_E2E_GUARD_DIR": str(tmp_path)}):
                seen["nested"] = "acquired"
        except E2eRunBusyError:
            seen["nested"] = "busy"
        return 0

    def _allocate(workers: int, environ: object = None) -> tuple[int, int]:
        events.append("allocate")
        worker_counts.append(workers)
        return (8100, 3200)

    runner = FakeRunner()

    def _run(cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        events.append("run")
        return runner(cmd, **kwargs)

    monkeypatch.setattr(e2e_run, "reap_orphaned_stacks", _reap)
    monkeypatch.setattr(e2e_run, "allocate_port_pair", _allocate)
    code = e2e_run.run_full(
        "all",
        "1",
        results_dir=tmp_path / "test-results",
        runner=_run,
        path_resolver=lambda scope: ["e2e/shell"],
        worker_resolver=_explicit(1),
    )
    assert code == 0
    assert events == ["reap", "allocate", "run"]
    assert seen == {"nested": "busy"}
    assert worker_counts == [1]
    assert run_ids[0].startswith(str(os.getpid()) + "-")


# --- CLI forms ------------------------------------------------------------------


def test_main_full_form(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_full(scope: str, workers: str = "", shard: str = "1/1") -> int:
        seen["scope"] = scope
        seen["workers"] = workers
        seen["shard"] = shard
        return 0

    monkeypatch.setattr(e2e_run, "run_full", fake_full)
    assert e2e_run.main(["--scope", "settings", "--workers", "2"]) == 0
    assert seen == {"scope": "settings", "workers": "2", "shard": "1/1"}


def test_main_forwards_shard_to_run_full(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_full(scope: str, workers: str = "", shard: str = "1/1") -> int:
        seen["scope"] = scope
        seen["workers"] = workers
        seen["shard"] = shard
        return 0

    monkeypatch.setattr(e2e_run, "run_full", fake_full)
    assert e2e_run.main(["--scope", "settings", "--workers", "2", "--shard", "1/2"]) == 0
    assert seen == {"scope": "settings", "workers": "2", "shard": "1/2"}


def test_main_passthrough_form_keeps_spaces_argv_fidelity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    def fake_passthrough(args: Sequence[str], **kwargs: object) -> int:
        seen["args"] = list(args)
        return 7

    monkeypatch.setattr(e2e_run, "run_passthrough", fake_passthrough)
    assert e2e_run.main(["--passthrough", "a b.py::test x", "--lf"]) == 7
    assert seen["args"] == ["a b.py::test x", "--lf"]


def test_main_passthrough_flag_first(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_passthrough(args: Sequence[str], **kwargs: object) -> int:
        seen["args"] = list(args)
        return 3

    monkeypatch.setattr(e2e_run, "run_passthrough", fake_passthrough)
    assert e2e_run.main(["--passthrough", "-k", "a b"]) == 3
    assert seen["args"] == ["-k", "a b"]


def test_main_passthrough_keeps_leading_double_dash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Everything after a first-token ``--passthrough`` is verbatim, ``--`` included
    (argparse REMAINDER rejected it; the recipes' `"$@"` accepted it)."""
    seen: dict[str, object] = {}

    def fake_passthrough(args: Sequence[str], **kwargs: object) -> int:
        seen["args"] = list(args)
        return 0

    monkeypatch.setattr(e2e_run, "run_passthrough", fake_passthrough)
    assert e2e_run.main(["--passthrough", "--", "-k", "foo"]) == 0
    assert seen["args"] == ["--", "-k", "foo"]


def test_main_mixed_full_and_passthrough_flags_are_an_error() -> None:
    """``--passthrough`` is first-token only; anywhere else the full-entry
    parser rejects it loudly instead of silently ignoring the mix."""
    with pytest.raises(SystemExit) as excinfo:
        e2e_run.main(["--scope", "settings", "--passthrough", "x"])
    assert excinfo.value.code == 2


def test_main_invalid_shard_exits_two(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_resolve(scope: str, runner: e2e_run.Runner | None = None) -> list[str]:
        return [str(tmp_path)]

    def fail_guard(*args: object, **kwargs: object) -> object:
        raise AssertionError("guard reached: bad shard must exit 2 first")

    monkeypatch.setattr(e2e_run, "resolve_affected", fake_resolve)
    monkeypatch.setattr(e2e_run, "_run_guard", fail_guard)
    assert e2e_run.main(["--scope", "settings", "--shard", "0/1"]) == 2
    assert "e2e_run:" in capsys.readouterr().err


def test_main_bad_workers_exits_two(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Through the real worker sizing: an unparseable count is exit 2, named."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)

    def _fail_run(cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise AssertionError("subprocess.run reached: bad workers must exit 2 first")

    monkeypatch.setattr(e2e_run.subprocess, "run", _fail_run)

    def fake_resolve(scope: str, runner: e2e_run.Runner | None = None) -> list[str]:
        return ["app/capabilities/settings/e2e"]

    monkeypatch.setattr(e2e_run, "resolve_affected", fake_resolve)
    assert e2e_run.main(["--scope", "settings", "--workers", "bad"]) == 2
    assert "e2e_run:" in capsys.readouterr().err
