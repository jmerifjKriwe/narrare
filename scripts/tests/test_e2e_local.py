"""Bounded local E2E entry (P-04 successor): a five-minute wall clock over named proofs.

scripts.e2e_local.run_local gives the guarded local browser run a hard
wall-clock budget that covers validation, guard setup, collection, the run
itself and cleanup. These tests pin the contract: exact collected node ids
are the only accepted proof, outcomes come from the child's per-node report
file (never from argv membership or a bare exit code), a deadline
interruption is truthfully 4 and keeps the guard until verified release,
and attach mode is refused. Injection follows test_e2e_run.py: fakes for
clock, child and group signals; real short-lived subprocesses where the spawn
boundary itself is the behavior under test.
"""

from __future__ import annotations

import os
import signal
import subprocess  # nosec B404 - fixed argv helpers under test, no shell
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from app.kernel.testing.e2e_guard import RUN_ID_ENV, ProcessRecord, lock_is_held, run_lock
from scripts import e2e_local

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

NODE = (
    "app/capabilities/notes/e2e/test_notes_e2e.py"
    "::test_capture_edit_delete_round_trip_through_the_rail_door[chromium]"
)
NODE2 = (
    "app/capabilities/prompts/e2e/test_prompts_e2e.py"
    "::test_the_catalog_marks_the_states_and_the_novel_filter_composes[chromium]"
)

DEVNULL = subprocess.DEVNULL


@pytest.fixture(autouse=True)
def _isolated_guard_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the guard at a throwaway dir; no host lock, ports or attach."""
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path / "guard"))
    monkeypatch.delenv("NARRE_E2E_ATTACH", raising=False)
    monkeypatch.delenv("NARRE_E2E_API_PORT", raising=False)
    monkeypatch.delenv("NARRE_E2E_WEB_PORT", raising=False)
    monkeypatch.delenv("NARRE_E2E_TRACE", raising=False)
    monkeypatch.delenv("NARRE_E2E_SHUTDOWN_TIMEOUT", raising=False)
    monkeypatch.delenv(e2e_local.REPORT_ENV, raising=False)


class FakeClock:
    """Injectable monotonic clock whose sleeps advance logical time."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeChild:
    """A runner that never exits; wait pretends the kill worked."""

    def __init__(self) -> None:
        self.pid = 4711
        self.waited = False

    def poll(self) -> int | None:
        return None

    def wait(self, timeout: float | None = None) -> int:
        self.waited = True
        return 0


def _recording_factory(
    child: FakeChild,
) -> Callable[[Sequence[str], Mapping[str, str], int | None], FakeChild]:
    calls: list[Sequence[str]] = []

    def factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        calls.append(cmd)
        return child

    factory.calls = calls  # type: ignore[attr-defined]
    return factory  # type: ignore[return-value]


def _sleeper_factory(term_resistant: bool) -> Callable[..., subprocess.Popen[bytes]]:
    ignore = "signal.signal(signal.SIGTERM, signal.SIG_IGN); " if term_resistant else ""
    code = f"import signal, time; {ignore}time.sleep(30)"

    def factory(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603 - fixed argv test helper
            [sys.executable, "-c", code],
            env=dict(env),
            start_new_session=True,
            pass_fds=(lock_fd,) if lock_fd is not None else (),
            stdout=DEVNULL,
            stderr=DEVNULL,
        )

    return factory


def _write_probe(body: str) -> str:
    """A throwaway e2e probe under the repo's git-ignored scratch dir.

    pytest names node ids relative to the rootdir, and only in-tree files
    get a stable name, so the probe lives inside the repository.
    """
    probes = Path.cwd() / ".superpowers" / "sdd" / "probes"
    probes.mkdir(parents=True, exist_ok=True)
    path = probes / "test_local_probe.py"
    path.write_text(
        "import pytest\n\npytestmark = [pytest.mark.e2e]\n\n\ndef test_probe() -> None:\n"
        f"    {body}\n",
        encoding="utf-8",
    )
    return ".superpowers/sdd/probes/test_local_probe.py::test_probe"


def _wait_guard_free(timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while lock_is_held(environ=os.environ) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not lock_is_held(environ=os.environ)


# --- selection validation ---------------------------------------------------


def test_empty_or_unknown_proof_is_not_green(tmp_path: Path) -> None:
    outside = tmp_path / "test_outside.py"
    outside.write_text("def test_anything() -> None:\n    assert True\n", encoding="utf-8")
    child = FakeChild()
    factory = _recording_factory(child)
    nodes_cases: list[list[str]] = [
        [],
        ["scripts/e2e_local.py"],
        ["app/kein_pfad.py::test_x"],
        ["-k"],
        [f"{outside}::test_anything"],
    ]
    for nodes in nodes_cases:
        assert e2e_local.run_local(nodes, spawn=factory) == 2, nodes
    assert factory.calls == []  # type: ignore[attr-defined]


def test_attach_is_rejected_by_local_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_E2E_ATTACH", "1")
    child = FakeChild()
    factory = _recording_factory(child)
    assert e2e_local.run_local([NODE], spawn=factory) == 2
    assert factory.calls == []  # type: ignore[attr-defined]


def test_local_busy_does_not_start_a_stack() -> None:
    child = FakeChild()
    factory = _recording_factory(child)
    with run_lock():
        assert e2e_local.run_local([NODE], spawn=factory) == 3
    assert factory.calls == []  # type: ignore[attr-defined]


# --- deadline ----------------------------------------------------------------


def test_local_deadline_includes_selection_and_setup() -> None:
    clock = FakeClock()
    child = FakeChild()
    factory = _recording_factory(child)

    def spawn(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        clock.advance(4.0)  # blocked selection/setup inside the child burns budget
        return factory(cmd, env, lock_fd)

    sigs: list[signal.Signals] = []
    alive = {"child": True}

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        sigs.append(sig)
        if sig == signal.SIGKILL:
            alive["child"] = False

    rc = e2e_local.run_local(
        [NODE],
        budget_s=10.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        spawn=spawn,
        signal_group=signal_group,
        group_alive=lambda _pgid: alive["child"],
    )
    assert rc == 4
    assert sigs == [signal.SIGTERM, signal.SIGKILL]
    assert child.waited
    # t0=1000, budget 10, reserve 1: the kill happens at the test deadline,
    # not 4 s later - setup and selection were inside the same budget.
    assert clock.now == pytest.approx(1010.0, abs=0.5)


# --- outcome sourcing --------------------------------------------------------


def test_failed_named_proof_beats_pending() -> None:
    result = e2e_local.summarize(
        named=[NODE, NODE2],
        collected={NODE, NODE2},
        reports={NODE: {"setup": "passed", "call": "failed"}},
        child_rc=1,
        cleanup_pending=False,
    )
    assert result.exit_code == 1
    assert result.failed == [NODE]
    assert result.pending == [NODE2]


def test_cleanup_pending_is_incomplete_even_when_all_passed() -> None:
    result = e2e_local.summarize(
        named=[NODE],
        collected={NODE},
        reports={NODE: {"setup": "passed", "call": "passed", "teardown": "passed"}},
        child_rc=0,
        cleanup_pending=True,
    )
    assert result.exit_code == 4


def test_zero_budget_exit_without_child_is_four() -> None:
    clock = FakeClock()
    factory = _recording_factory(FakeChild())

    def spawn(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        clock.advance(99.0)
        return factory(cmd, env, lock_fd)

    assert (
        e2e_local.run_local(
            [NODE],
            budget_s=10.0,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            spawn=spawn,
            signal_group=lambda _pgid, _sig: None,
            group_alive=lambda _pgid: True,
        )
        == 4
    )


def test_skipped_named_proof_is_pending_not_passed() -> None:
    result = e2e_local.summarize(
        named=[NODE],
        collected={NODE},
        reports={NODE: {"setup": "passed", "call": "skipped"}},
        child_rc=0,
        cleanup_pending=False,
    )
    assert result.exit_code == 4


def test_missing_named_node_in_a_clean_run_is_not_green() -> None:
    result = e2e_local.summarize(
        named=[NODE],
        collected=set(),
        reports={},
        child_rc=0,
        cleanup_pending=False,
    )
    assert result.exit_code == 2


# --- real subprocess boundary ------------------------------------------------


def test_named_proof_passes_via_report_not_exit_code() -> None:
    node = _write_probe("assert True")
    try:
        assert e2e_local.run_local([node]) == 0
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_named_proof_failure_is_red() -> None:
    node = _write_probe("assert False")
    try:
        assert e2e_local.run_local([node]) == 1
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_deadline_kill_releases_guard_after_verified_cleanup(tmp_path: Path) -> None:
    sentinel = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(40)"],
        start_new_session=True,
        stdout=DEVNULL,
        stderr=DEVNULL,
    )
    pgids: dict[str, int] = {}

    def factory(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> subprocess.Popen[bytes]:
        proc = _sleeper_factory(term_resistant=False)(cmd, env, lock_fd)
        pgids["child"] = proc.pid
        return proc

    try:
        assert e2e_local.run_local([NODE], budget_s=6.0, spawn=factory) == 4
        assert not lock_is_held(environ=os.environ)
        with pytest.raises(ProcessLookupError):
            os.killpg(pgids["child"], 0)
        assert sentinel.poll() is None  # the unrelated group was never signalled
        with run_lock():  # a subsequent run acquires the guard
            pass
    finally:
        sentinel.terminate()
        sentinel.wait(timeout=10)


def test_cleanup_past_deadline_returns_4_and_keeps_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NARRE_E2E_SHUTDOWN_TIMEOUT", "1")
    sentinel = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(40)"],
        start_new_session=True,
        stdout=DEVNULL,
        stderr=DEVNULL,
    )
    pgids: dict[str, int] = {}

    def factory(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> subprocess.Popen[bytes]:
        proc = _sleeper_factory(term_resistant=True)(cmd, env, lock_fd)
        pgids["child"] = proc.pid
        return proc

    try:
        assert e2e_local.run_local([NODE], budget_s=2.0, spawn=factory) == 4
        # The guard stays held while the detached janitor finishes the kill.
        _wait_guard_free()
        with pytest.raises(ProcessLookupError):
            os.killpg(pgids["child"], 0)
        assert sentinel.poll() is None
        with run_lock():
            pass
    finally:
        sentinel.kill()
        sentinel.wait(timeout=10)


# --- owned cleanup -----------------------------------------------------------


def test_owned_cleanup_does_not_signal_unrelated_group() -> None:
    ours = ProcessRecord(
        run_id="run-ours", owner_pid=1, pid=101, pgid=101, port=8100, kind="web", marker="vite"
    )
    other = ProcessRecord(
        run_id="run-other", owner_pid=1, pid=102, pgid=102, port=8101, kind="web", marker="vite"
    )
    stale = ProcessRecord(
        run_id="run-ours", owner_pid=1, pid=103, pgid=103, port=8102, kind="web", marker="vite"
    )
    killed: list[tuple[int, signal.Signals]] = []
    alive = {101, 102, 103, 999}

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        killed.append((pgid, sig))
        if sig == signal.SIGKILL:
            alive.discard(pgid)

    def read_members(pgid: int) -> list[tuple[str, str]]:
        if pgid == 101:
            return [("vite", "\x00" + RUN_ID_ENV + "=run-ours\x00")]
        if pgid == 103:
            return [("vite", "\x00" + RUN_ID_ENV + "=run-ancient\x00")]
        return [("mystery", "\x00OTHER=1\x00")]

    clock = FakeClock()
    verified = e2e_local.cleanup_owned(
        "run-ours",
        child_pgid=555,  # already dead: never signalled
        grace=1.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        signal_group=signal_group,
        group_alive=lambda pgid: pgid in alive,
        records=[ours, other, stale],
        forget=lambda _run_id, _pid: None,
        read_members=read_members,
    )
    assert verified is True
    assert killed == [(101, signal.SIGTERM), (101, signal.SIGKILL)]
    assert 102 in alive and 103 in alive and 999 in alive
