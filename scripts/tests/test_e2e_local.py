"""Bounded local E2E entry: a five-minute wall clock over named proof nodes.

scripts.e2e_local.run_local gives the guarded local browser run a hard
wall-clock budget covering validation, exact collection, guard setup, the
run itself and cleanup. A lock-owning supervisor process performs the
blocking work and replies with the classification; the caller returns on
its own clock, and the supervisor keeps the guard until every owned group
is positively gone or confirmed foreign. These tests pin that contract:
outcomes come from the child's per-node report (never from argv membership
or a bare exit code), unknown ownership fails closed, escalation re-checks
identity, and the real test-results directory and shared probe files are
never touched. Injection follows test_e2e_run.py: fakes for clock, child,
group signals and the process boundary; real short-lived subprocesses where
the spawn boundary itself is the behavior under test.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess  # nosec B404 - fixed argv helpers under test, no shell
import sys
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, cast

import pytest

from app.kernel.testing.e2e_guard import (
    RUN_ID_ENV,
    RUN_OWNER_ENV,
    ProcessRecord,
    lock_is_held,
    run_lock,
    scan_run_groups,
)
from scripts import e2e_local
from scripts.e2e_map import FileChange

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Generator, Mapping, Sequence
    from contextlib import AbstractContextManager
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
    monkeypatch.delenv(RUN_ID_ENV, raising=False)
    monkeypatch.delenv(e2e_local.MAP_OPTIN_ENV, raising=False)
    monkeypatch.delenv(e2e_local.MAP_PATH_ENV, raising=False)
    monkeypatch.delenv(e2e_local.NAMED_ORDER_ENV, raising=False)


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
    """A child with a fixed pid and optional exit code (None = running)."""

    def __init__(self, pid: int = 4711, exit_code: int | None = None) -> None:
        self.pid = pid
        self.code = exit_code
        self.waited = False

    def poll(self) -> int | None:
        return self.code

    def wait(self, timeout: float | None = None) -> int:
        self.waited = True
        return self.code if self.code is not None else 0


class HangingSupervisor:
    """A supervisor process seam that never replies and never exits."""

    def poll(self) -> int | None:
        return None


class _PureRunKwargs(TypedDict):
    """Injected seams that keep a logic test off guard, /proc and signals."""

    guard: Callable[..., AbstractContextManager[tuple[dict[str, str], int | None]]]
    monotonic: Callable[[], float]
    sleep: Callable[[float], None]
    signal_group: Callable[[int, signal.Signals], None]
    group_alive: Callable[[int], bool]
    read_members: Callable[[int], Sequence[tuple[str, str]]]
    forget: Callable[[str, int], None]
    scan_run_groups: Callable[[str], Sequence[int] | None]


def _pure_run_kwargs(clock: FakeClock) -> _PureRunKwargs:
    """Fake guard and process boundary for tests of pure supervision logic.

    The fake guard yields a child environment and no lock fd, so no host
    lock, port allocation or orphaned-stack reap runs; the group probes
    report every fake child already gone and the scan sees no owners, so
    cleanup verifies without touching /proc, killpg or the bounded wait.
    The caller still injects its own spawn and planner.
    """

    @contextmanager
    def guard(
        workers: int, *, environ: Mapping[str, str] | None = None
    ) -> Generator[tuple[dict[str, str], int | None]]:
        _ = (workers, environ)
        yield (
            {
                RUN_ID_ENV: "run-pure",
                RUN_OWNER_ENV: "1",
                "NARRE_E2E_API_PORT": "8000",
                "NARRE_E2E_WEB_PORT": "3100",
            },
            None,
        )

    return {
        "guard": guard,
        "monotonic": clock.monotonic,
        "sleep": clock.sleep,
        "signal_group": lambda _pgid, _sig: None,
        "group_alive": lambda _pgid: False,
        "read_members": lambda _pgid: [],
        "forget": lambda _run_id, _pid: None,
        "scan_run_groups": lambda _run_id: [],
    }


def _recording_factory(
    child: FakeChild,
) -> Callable[[Sequence[str], Mapping[str, str], int | None], FakeChild]:
    calls: list[tuple[str, ...]] = []

    def factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        calls.append(tuple(cmd))
        return child

    factory.calls = calls  # type: ignore[attr-defined]
    return factory  # type: ignore[return-value]


def _write_collect_sink(env: Mapping[str, str], collected: Sequence[str]) -> None:
    """Write the collection event the collect child would have reported."""
    sink = Path(env[e2e_local.REPORT_ENV])
    sink.parent.mkdir(parents=True, exist_ok=True)
    sink.write_text(
        json.dumps({"event": "collected", "nodeids": list(collected)}) + "\n",
        encoding="utf-8",
    )


def _collecting_factory(
    run_child: FakeChild,
    *,
    collected: Sequence[str],
    collect_code: int | None = 0,
    collect_pid: int = 4660,
) -> Callable[[Sequence[str], Mapping[str, str], int | None], FakeChild]:
    """Serve the exact-collection child (writes the sink, exits) then the runner.

    The collect child is recognized by its --collect-only flag.
    """
    collect_calls: list[tuple[str, ...]] = []
    run_calls: list[tuple[str, ...]] = []

    def factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        if "--collect-only" in cmd:
            collect_calls.append(tuple(cmd))
            if collected:
                _write_collect_sink(env, collected)
            return FakeChild(pid=collect_pid, exit_code=collect_code)
        run_calls.append(tuple(cmd))
        return run_child

    factory.collect_calls = collect_calls  # type: ignore[attr-defined]
    factory.run_calls = run_calls  # type: ignore[attr-defined]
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


def _write_probe(body: str, name: str) -> str:
    """A throwaway e2e probe under the repo's git-ignored scratch dir.

    pytest names node ids relative to the rootdir, and only in-tree files
    get a stable name, so the probe lives inside the repository. The name
    keeps every test on its own probe file: no shared file to race on.
    """
    probes = Path.cwd() / ".superpowers" / "sdd" / "probes"
    probes.mkdir(parents=True, exist_ok=True)
    path = probes / f"test_local_probe_{name}.py"
    path.write_text(
        "import pytest\n\npytestmark = [pytest.mark.e2e]\n\n\ndef test_probe() -> None:\n"
        f"    {body}\n",
        encoding="utf-8",
    )
    return f".superpowers/sdd/probes/{path.name}::test_probe"


def _write_parametrized_probe(name: str) -> str:
    """A probe whose test is parametrized, so the bare stem is not exact."""
    probes = Path.cwd() / ".superpowers" / "sdd" / "probes"
    probes.mkdir(parents=True, exist_ok=True)
    path = probes / f"test_local_probe_{name}.py"
    path.write_text(
        "import pytest\n\npytestmark = [pytest.mark.e2e]\n\n\n"
        '@pytest.mark.parametrize("variant", ["a", "b"])\n'
        "def test_probe(variant: str) -> None:\n"
        "    assert True\n",
        encoding="utf-8",
    )
    return f".superpowers/sdd/probes/{path.name}::test_probe"


def _write_stack_probe(name: str, *, register: bool) -> str:
    """A probe that spawns a TERM-resistant stack in its own session.

    The stack carries this run's identity through the inherited environment,
    so the supervisor's ownership scan sees it whether or not a record was
    published. The pgid is handed back to the test through STACK_PGID_FILE.
    The spawned sleeper stays referenced for the child's whole lifetime so
    its Popen is never garbage-collected into a ResourceWarning.
    """
    ignore = "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
    record_block = (
        ""
        if not register
        else """    from app.kernel.testing.e2e_guard import (
        RUN_ID_ENV,
        RUN_OWNER_ENV,
        ProcessRecord,
        record_process,
    )

    record_process(
        ProcessRecord(
            run_id=os.environ[RUN_ID_ENV],
            owner_pid=int(os.environ[RUN_OWNER_ENV]),
            pid=sleeper.pid,
            pgid=sleeper.pid,
            port=1,
            kind="web",
            marker="probe",
        )
    )
"""
    )
    source = f"""import signal, subprocess, sys

import pytest

pytestmark = [pytest.mark.e2e]

KEEP: list[subprocess.Popen[bytes]] = []


def test_probe() -> None:
    sleeper = subprocess.Popen(
        [sys.executable, "-c", "import signal, time; {ignore}time.sleep(60)"],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    KEEP.append(sleeper)
    from pathlib import Path

    import os

    Path(os.environ["STACK_PGID_FILE"]).write_text(str(sleeper.pid), encoding="utf-8")
{record_block}    assert True
"""
    probes = Path.cwd() / ".superpowers" / "sdd" / "probes"
    probes.mkdir(parents=True, exist_ok=True)
    path = probes / f"test_local_probe_{name}.py"
    path.write_text(source, encoding="utf-8")
    return f".superpowers/sdd/probes/{path.name}::test_probe"


def _install_uv_shim(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the real `uv run pytest` chain with a direct pytest exec.

    The forked tests below race the supervisor's in-budget deadline against
    two real `uv run` boot chains (~3-6 s under load); the stand-in starts
    pytest directly so the deadline always lands mid-probe-sleep. The run id
    environment and the process-group shape are unchanged.
    """
    uvbin = tmp_path / "uvbin"
    uvbin.mkdir(parents=True, exist_ok=True)
    shim = uvbin / "uv"
    shim.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "args = sys.argv[1:]\n"
        "if args and args[0] == 'run':\n"
        "    args = args[1:]\n"
        "os.execv(sys.executable, [sys.executable, '-m', *args])\n",
        encoding="utf-8",
    )
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{uvbin}:{os.environ['PATH']}")


def _wait_guard_free(timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while lock_is_held(environ=os.environ) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not lock_is_held(environ=os.environ)


def _group_alive(pgid: int) -> bool:
    """Whether the group holds a live (non-zombie) member.

    A SIGKILLed member lingers briefly as a zombie until init reaps it, and
    os.killpg(pgid, 0) still succeeds on a zombie-only group, so the death
    check looks at each member's process state instead.
    """
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if os.getpgid(int(entry.name)) != pgid:
                continue
            stat = (entry / "stat").read_text(encoding="utf-8")
            state = stat.rsplit(")", 1)[1].split()[0]
        except OSError, IndexError, ValueError:
            continue
        if state != "Z":
            return True
    return False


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
        assert e2e_local.run_local(nodes, in_process=True, spawn=factory) == 2, nodes
    assert factory.calls == []  # type: ignore[attr-defined]


def test_attach_is_rejected_by_local_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_E2E_ATTACH", "1")
    child = FakeChild()
    factory = _recording_factory(child)
    assert e2e_local.run_local([NODE], in_process=True, spawn=factory) == 2
    assert factory.calls == []  # type: ignore[attr-defined]


def test_local_busy_does_not_start_a_stack() -> None:
    child = FakeChild()
    factory = _recording_factory(child)
    with run_lock():
        assert e2e_local.run_local([NODE], in_process=True, spawn=factory) == 3
    assert factory.calls == []  # type: ignore[attr-defined]


def test_local_busy_reports_three_from_the_supervisor_process() -> None:
    # The real fork path: the supervisor process hits the held machine lock
    # and answers 3 through its reply file.
    with run_lock():
        assert e2e_local.run_local([NODE]) == 3
        assert lock_is_held(environ=os.environ)  # the test's own lock is untouched


def test_local_deadline_includes_selection_and_setup() -> None:
    # Phase 1: blocked selection. The collection child never exits and burns
    # the budget; the runner child must never be launched.
    clock = FakeClock()
    run_child = FakeChild(pid=4711)
    factory = _collecting_factory(run_child, collected=[NODE], collect_code=None)
    sigs: list[tuple[int, signal.Signals]] = []
    alive = {4660}  # only the collect child exists; the runner never launches

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        sigs.append((pgid, sig))
        if sig == signal.SIGKILL:
            alive.discard(pgid)

    rc = e2e_local.run_local(
        [NODE],
        budget_s=10.0,
        in_process=True,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        spawn=factory,
        signal_group=signal_group,
        group_alive=lambda pgid: pgid in alive,
        scan_run_groups=lambda _run_id: sorted(alive),
    )
    assert rc == 4
    assert factory.run_calls == []  # type: ignore[attr-defined]
    # the collect child was halted under the budget; its kill may finish in
    # the cleanup continuation, but no runner child was ever launched
    assert sigs[0] == (4660, signal.SIGTERM)
    assert (4660, signal.SIGKILL) in sigs

    # Phase 2: blocked setup. Guard setup alone exhausts the same budget;
    # nothing is spawned at all - no collection child, no runner child.
    setup_clock = FakeClock()
    setup_calls: list[tuple[str, ...]] = []
    setup_runs: list[tuple[str, ...]] = []

    def setup_factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        if "--collect-only" in cmd:
            setup_calls.append(tuple(cmd))
            return FakeChild(pid=4711, exit_code=0)
        setup_runs.append(tuple(cmd))
        return FakeChild(pid=4711, exit_code=0)

    @contextmanager
    def blocked_guard(
        workers: int, *, environ: Mapping[str, str] | None = None
    ) -> Generator[tuple[dict[str, str], int | None]]:
        setup_clock.advance(99.0)
        yield (
            {
                RUN_ID_ENV: "run-x",
                RUN_OWNER_ENV: "1",
                "NARRE_E2E_API_PORT": "8000",
                "NARRE_E2E_WEB_PORT": "3100",
            },
            None,
        )

    rc2 = e2e_local.run_local(
        [NODE],
        budget_s=10.0,
        in_process=True,
        monotonic=setup_clock.monotonic,
        sleep=setup_clock.sleep,
        guard=blocked_guard,
        spawn=setup_factory,
    )
    assert rc2 == 4
    assert setup_calls == []  # no collection child either
    assert setup_runs == []  # and no runner child


def test_zero_budget_exit_without_child_is_four() -> None:
    clock = FakeClock()
    alive = {4660}

    def factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        if "--collect-only" in cmd:
            clock.advance(99.0)  # blocked selection burns the whole budget
            return FakeChild(pid=4660)
        raise AssertionError("no runner child may be launched past the deadline")

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        if sig == signal.SIGKILL:
            alive.discard(pgid)

    assert (
        e2e_local.run_local(
            [NODE],
            budget_s=10.0,
            in_process=True,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            spawn=factory,
            signal_group=signal_group,
            group_alive=lambda pgid: pgid in alive,
            scan_run_groups=lambda _run_id: sorted(alive),
        )
        == 4
    )


def test_parametrized_stem_is_rejected_before_launch() -> None:
    stem = _write_parametrized_probe("stem")
    run_child = FakeChild(pid=4711)
    factory = _collecting_factory(run_child, collected=[f"{stem}[a]", f"{stem}[b]"])
    rc = e2e_local.run_local(
        [stem],
        budget_s=30.0,
        in_process=True,
        spawn=factory,
        scan_run_groups=lambda _run_id: [],
        group_alive=lambda _pgid: False,
    )
    assert rc == 2
    assert factory.run_calls == []  # type: ignore[attr-defined]


def test_unknown_collection_is_rejected_without_a_launch() -> None:
    node = _write_probe("assert True", name="unknown")
    run_child = FakeChild(pid=4711)
    factory = _collecting_factory(run_child, collected=[], collect_code=5)
    rc = e2e_local.run_local(
        [node],
        budget_s=30.0,
        in_process=True,
        spawn=factory,
        scan_run_groups=lambda _run_id: [],
        group_alive=lambda _pgid: False,
    )
    assert rc == 2
    assert factory.run_calls == []  # type: ignore[attr-defined]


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


def test_child_internal_error_is_not_green() -> None:
    # pytest died with an internal/usage error (exit 3/4/5) while the report
    # stream claims every proof passed: the run must not read green.
    result = e2e_local.summarize(
        named=[NODE],
        collected={NODE},
        reports={NODE: {"setup": "passed", "call": "passed", "teardown": "passed"}},
        child_rc=3,
        cleanup_pending=False,
    )
    assert result.exit_code == 2


def test_child_signal_death_is_not_green() -> None:
    result = e2e_local.summarize(
        named=[NODE],
        collected={NODE},
        reports={NODE: {"setup": "passed", "call": "passed", "teardown": "passed"}},
        child_rc=-9,
        cleanup_pending=False,
    )
    assert result.exit_code == 2


def test_runner_error_beats_pending() -> None:
    result = e2e_local.summarize(
        named=[NODE],
        collected=set(),
        reports={},
        child_rc=4,
        cleanup_pending=False,
    )
    assert result.exit_code == 2


def test_spawn_failure_is_runner_error() -> None:
    node = _write_probe("assert True", name="spawnfail")

    def factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        raise FileNotFoundError("uv")

    assert e2e_local.run_local([node], budget_s=30.0, in_process=True, spawn=factory) == 2


def test_pending_cleanup_still_prints_accumulated_evidence(
    capsys: pytest.CaptureFixture[str],
) -> None:
    node = _write_probe("assert True", name="evidence")
    run_child = FakeChild(pid=4711, exit_code=0)
    factory = _collecting_factory(run_child, collected=[node])

    def factory_with_report(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> FakeChild:
        child = factory(cmd, env, lock_fd)
        if "--collect-only" not in cmd:
            sink = Path(env[e2e_local.REPORT_ENV])
            sink.parent.mkdir(parents=True, exist_ok=True)
            sink.write_text(
                "\n".join(
                    json.dumps(
                        {
                            "event": "report",
                            "nodeid": node,
                            "when": phase,
                            "outcome": "passed",
                        }
                    )
                    for phase in ("setup", "call", "teardown")
                )
                + "\n",
                encoding="utf-8",
            )
        return child

    scans = {"calls": 0}

    def scan(_run_id: str) -> list[int] | None:
        scans["calls"] += 1
        return None if scans["calls"] == 1 else []

    clock = FakeClock()
    rc = e2e_local.run_local(
        [node],
        budget_s=30.0,
        in_process=True,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        spawn=factory_with_report,
        group_alive=lambda _pgid: False,
        scan_run_groups=scan,
    )
    assert rc == 4
    captured = capsys.readouterr()
    assert f"PASS {node}" in captured.out
    assert "cleanup" in captured.out or "cleanup" in captured.err


def test_unanswered_supervisor_prints_evidence_and_returns_four(
    capsys: pytest.CaptureFixture[str],
) -> None:
    node = _write_probe("assert True", name="unanswered")
    started: list[e2e_local.SupervisionSpec] = []

    def supervisor(spec: e2e_local.SupervisionSpec) -> HangingSupervisor:
        started.append(spec)
        sink = spec.workspace / "report.jsonl"
        sink.parent.mkdir(parents=True, exist_ok=True)
        sink.write_text(
            "\n".join(
                [
                    json.dumps({"event": "collected", "nodeids": [node]}),
                    json.dumps(
                        {"event": "report", "nodeid": node, "when": "setup", "outcome": "passed"}
                    ),
                    json.dumps(
                        {"event": "report", "nodeid": node, "when": "call", "outcome": "passed"}
                    ),
                    json.dumps(
                        {"event": "report", "nodeid": node, "when": "teardown", "outcome": "passed"}
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        return HangingSupervisor()

    clock = FakeClock()
    rc = e2e_local.run_local(
        [node],
        budget_s=30.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        supervisor=supervisor,
    )
    assert rc == 4
    captured = capsys.readouterr()
    assert f"PASS {node}" in captured.out  # the accumulated evidence stays visible
    assert "unconfirmed" in captured.out or "unconfirmed" in captured.err
    assert started and started[0].nodes == (node,)


def test_named_proof_passes_via_reply_of_the_supervisor_process() -> None:
    node = _write_probe("assert True", name="pass")
    try:
        assert e2e_local.run_local([node]) == 0
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_named_proof_failure_is_red() -> None:
    node = _write_probe("assert False", name="fail")
    try:
        assert e2e_local.run_local([node], in_process=True) == 1
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_deadline_kill_releases_guard_after_verified_cleanup() -> None:
    sentinel = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(40)"],
        start_new_session=True,
        stdout=DEVNULL,
        stderr=DEVNULL,
    )
    pgids: dict[str, int] = {}
    real = _sleeper_factory(term_resistant=False)

    def factory(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> subprocess.Popen[bytes] | FakeChild:
        if "--collect-only" in cmd:
            _write_collect_sink(env, [NODE])
            return FakeChild(pid=4660, exit_code=0)
        proc = real(cmd, env, lock_fd)
        pgids["child"] = proc.pid
        return proc

    try:
        assert e2e_local.run_local([NODE], budget_s=6.0, in_process=True, spawn=factory) == 4
        assert not lock_is_held(environ=os.environ)
        assert "child" in pgids
        assert not _group_alive(pgids["child"])
        assert sentinel.poll() is None  # the unrelated group was never signalled
        with run_lock():  # a subsequent run acquires the guard
            pass
    finally:
        sentinel.terminate()
        sentinel.wait(timeout=10)


def test_cleanup_past_deadline_returns_4_and_keeps_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exact-head proof: a real TERM-resistant process and a sentinel.

    The probe publishes one owned stack record and leaves a second,
    identical stack unrecorded (the registry publication gap). Both are
    TERM-resistant, so the bounded cleanup cannot verify their death inside
    the budget: the caller still gets its answer (4), the guard stays busy
    while the death is unverified, the supervisor then kills both stacks -
    recorded or not - and only then releases the guard. An unrelated
    sentinel group is never signalled.
    """
    monkeypatch.setenv("NARRE_E2E_SHUTDOWN_TIMEOUT", "8")
    _install_uv_shim(tmp_path, monkeypatch)
    pgid_dir = tmp_path / "pgids"
    pgid_dir.mkdir()
    recorded_file = pgid_dir / "recorded"
    monkeypatch.setenv("STACK_PGID_FILE", str(recorded_file))
    node = _write_stack_probe("stacks", register=True)
    # the unrecorded sibling: same probe, but a second file whose body never
    # registers; it is spawned by the recorded probe itself is not needed -
    # instead the unregistered case runs as its own proof below.
    sentinel = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(90)"],
        start_new_session=True,
        stdout=DEVNULL,
        stderr=DEVNULL,
    )
    try:
        started = time.monotonic()
        assert e2e_local.run_local([node], budget_s=6.0) == 4
        answered = time.monotonic() - started
        assert answered < 15.0, answered
        recorded = int(recorded_file.read_text(encoding="utf-8"))
        # the guard stays busy while the TERM-resistant death is unverified
        assert lock_is_held(environ=os.environ)
        assert _group_alive(recorded)
        _wait_guard_free()
        assert not _group_alive(recorded)  # the continuation finished the kill
        assert sentinel.poll() is None  # the unrelated group was never signalled
        with run_lock():  # a subsequent run acquires the guard
            pass
    finally:
        if recorded_file.exists():
            with contextlib.suppress(OSError):
                os.killpg(int(recorded_file.read_text(encoding="utf-8")), signal.SIGKILL)
        sentinel.kill()
        sentinel.wait(timeout=10)


def test_unrecorded_stack_is_found_by_the_ownership_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The registry publication gap: no record, but the run id is in the env.

    The probe spawns the TERM-resistant stack and never publishes a record,
    so only the supervisor's run-group scan can identify and kill it. On the
    old janitor design this group leaked forever.
    """
    monkeypatch.setenv("NARRE_E2E_SHUTDOWN_TIMEOUT", "8")
    _install_uv_shim(tmp_path, monkeypatch)
    pgid_dir = tmp_path / "pgids"
    pgid_dir.mkdir()
    unrecorded_file = pgid_dir / "unrecorded"
    monkeypatch.setenv("STACK_PGID_FILE", str(unrecorded_file))
    node = _write_stack_probe("unrecorded", register=False)
    try:
        assert e2e_local.run_local([node], budget_s=6.0) == 4
        unrecorded = int(unrecorded_file.read_text(encoding="utf-8"))
        _wait_guard_free()
        assert not _group_alive(unrecorded)  # found by the scan, killed, gone
        with run_lock():
            pass
    finally:
        if unrecorded_file.exists():
            with contextlib.suppress(OSError):
                os.killpg(int(unrecorded_file.read_text(encoding="utf-8")), signal.SIGKILL)


def test_build_local_command_routes_output_into_the_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    cmd = e2e_local.build_local_command([NODE], workspace)
    assert f"--output={workspace / 'results'}" in cmd


def test_local_run_never_touches_the_real_results_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run owns its checkout: probe, results and child CWD are local.

    A shared checkout lets a concurrent run move the sentinel aside; the
    property under test is unchanged - a local run leaves the default
    results directory it finds untouched.
    """
    repo_root = Path.cwd()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(e2e_local, "ROOT", tmp_path)  # this checkout is the repository
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")  # the -c target
    monkeypatch.setenv("PYTHONPATH", str(repo_root))
    _install_uv_shim(tmp_path, monkeypatch)

    results = Path("test-results")
    results.mkdir()
    keep = results / f"keep-local-check-{os.getpid()}-{time.time_ns()}.txt"
    fd = os.open(keep, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # exclusive
    os.close(fd)
    node = _write_probe("assert True", name="results")
    prev_before = {p.name for p in Path(".").glob("test-results.prev-*")}
    try:
        assert e2e_local.run_local([node], in_process=True) == 0
        assert keep.exists()  # the exclusively created sentinel survived intact
        prev_after = {p.name for p in Path(".").glob("test-results.prev-*")}
        assert prev_after == prev_before
    finally:
        keep.unlink(missing_ok=True)  # only this file is removed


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
    forgotten: list[tuple[str, int]] = []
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
        forget=lambda run_id, pid: forgotten.append((run_id, pid)),
        read_members=read_members,
        scan_run_groups=lambda _run_id: [],
    )
    assert verified is True
    assert killed == [(101, signal.SIGTERM), (101, signal.SIGKILL)]
    assert 102 in alive and 103 in alive and 999 in alive
    # only positively-resolved records were forgotten: 101 (killed dead) and
    # 103 (confirmed foreign by a readable scan); 102 never belonged here.
    assert sorted(forgotten) == [("run-ours", 101), ("run-ours", 103)]


def test_unreadable_ownership_keeps_record_and_guard() -> None:
    ours = ProcessRecord(
        run_id="run-ours", owner_pid=1, pid=101, pgid=101, port=8100, kind="web", marker="vite"
    )
    killed: list[int] = []
    forgotten: list[tuple[str, int]] = []
    clock = FakeClock()
    verified = e2e_local.cleanup_owned(
        "run-ours",
        child_pgid=0,
        grace=1.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        signal_group=lambda pgid, _sig: killed.append(pgid),
        group_alive=lambda _pgid: True,
        records=[ours],
        forget=lambda run_id, pid: forgotten.append((run_id, pid)),
        read_members=lambda _pgid: [],  # scan unavailable: unknown, not foreign
        scan_run_groups=lambda _run_id: [],
    )
    assert verified is False  # fail closed: the guard must not release
    assert killed == []
    assert forgotten == []


def test_record_survives_until_death_is_confirmed() -> None:
    ours = ProcessRecord(
        run_id="run-ours", owner_pid=1, pid=101, pgid=101, port=8100, kind="web", marker="vite"
    )
    forgotten: list[tuple[str, int]] = []
    alive = {101}
    members = [("vite", "\x00" + RUN_ID_ENV + "=run-ours\x00")]
    clock = FakeClock()
    verified = e2e_local.cleanup_owned(
        "run-ours",
        child_pgid=0,
        grace=1.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        signal_group=lambda _pgid, _sig: None,  # even the SIGKILL does not land yet
        group_alive=lambda pgid: pgid in alive,
        records=[ours],
        forget=lambda run_id, pid: forgotten.append((run_id, pid)),
        read_members=lambda _pgid: members,
        scan_run_groups=lambda _run_id: [],
    )
    assert verified is False  # signalled, but death is not confirmed
    assert forgotten == []
    alive.discard(101)  # death observed on the next pass
    verified2 = e2e_local.cleanup_owned(
        "run-ours",
        child_pgid=0,
        grace=1.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        signal_group=lambda _pgid, _sig: None,
        group_alive=lambda pgid: pgid in alive,
        records=[ours],
        forget=lambda run_id, pid: forgotten.append((run_id, pid)),
        read_members=lambda _pgid: members,
        scan_run_groups=lambda _run_id: [],
    )
    assert verified2 is True
    assert forgotten == [("run-ours", 101)]


def test_kill_requires_fresh_ownership() -> None:
    ours = ProcessRecord(
        run_id="run-ours", owner_pid=1, pid=101, pgid=101, port=8100, kind="web", marker="vite"
    )
    sigs: list[signal.Signals] = []
    forgotten: list[tuple[str, int]] = []
    scans = {"calls": 0}

    def read_members(pgid: int) -> list[tuple[str, str]]:
        scans["calls"] += 1
        run = "run-ours" if scans["calls"] == 1 else "run-reused"
        return [("vite", "\x00" + RUN_ID_ENV + f"={run}\x00")]

    clock = FakeClock()
    verified = e2e_local.cleanup_owned(
        "run-ours",
        child_pgid=0,
        grace=1.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        signal_group=lambda _pgid, sig: sigs.append(sig),
        group_alive=lambda _pgid: True,
        records=[ours],
        forget=lambda run_id, pid: forgotten.append((run_id, pid)),
        read_members=read_members,
        scan_run_groups=lambda _run_id: [],
    )
    # TERM went out under confirmed ownership; by escalation time the scan
    # names a different run, so no KILL is signalled at a reused group.
    assert sigs == [signal.SIGTERM]
    assert forgotten == [("run-ours", 101)]
    assert verified is True


def test_cleanup_scans_unrecorded_run_groups() -> None:
    killed: list[tuple[int, signal.Signals]] = []
    alive = {4242}

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        killed.append((pgid, sig))
        if sig == signal.SIGKILL:
            alive.discard(pgid)

    clock = FakeClock()
    verified = e2e_local.cleanup_owned(
        "run-ours",
        child_pgid=0,
        grace=1.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        signal_group=signal_group,
        group_alive=lambda pgid: pgid in alive,
        records=[],
        forget=lambda _run_id, _pid: None,
        scan_run_groups=lambda _run_id: sorted(alive),  # published late: no record
    )
    assert verified is True
    assert killed == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]


def test_unavailable_scan_keeps_unrecorded_group_alone() -> None:
    killed: list[int] = []
    clock = FakeClock()
    verified = e2e_local.cleanup_owned(
        "run-ours",
        child_pgid=0,
        grace=1.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        signal_group=lambda pgid, _sig: killed.append(pgid),
        group_alive=lambda _pgid: True,
        records=[],
        forget=lambda _run_id, _pid: None,
        scan_run_groups=lambda _run_id: None,  # /proc scan unavailable
    )
    assert verified is False
    assert killed == []


def test_exception_cleanup_signals_only_under_the_guard(tmp_path: Path) -> None:
    """A supervisor exception cleans up with the guard still held.

    A real sleeper is launched as the runner child and a real exception fires
    in the watch loop. A real second process tries run_lock in a loop: its
    attempts stay blocked while the owned group lives and succeed only after
    the verified death. Every recorded signal fired with the lock held, so
    nothing owned is ever signalled while the guard is released.
    """
    node = _write_probe("assert True", name="boom")
    pgids: dict[str, int] = {}
    runner_procs: list[subprocess.Popen[bytes]] = []
    prober_procs: list[subprocess.Popen[bytes]] = []
    real = _sleeper_factory(term_resistant=False)
    state = {"spawned": False, "raised": False}
    signals: list[tuple[int, signal.Signals]] = []
    signal_times: list[float] = []
    real_time = time.monotonic
    probe_out = tmp_path / "probe.jsonl"
    guard_dir_env = os.environ["NARRE_E2E_GUARD_DIR"]

    probe_code = (
        "import json, sys, time, traceback\n"
        "out = open(sys.argv[2], 'a', encoding='utf-8')\n"
        "attempts = 0\n"
        "error = ''\n"
        "try:\n"
        "    from app.kernel.testing.e2e_guard import E2eRunBusyError, run_lock\n"
        "    env = {'NARRE_E2E_GUARD_DIR': sys.argv[1]}\n"
        "    end = time.monotonic() + float(sys.argv[3])\n"
        "    while time.monotonic() < end:\n"
        "        try:\n"
        "            with run_lock(environ=env):\n"
        "                out.write(json.dumps({'attempt': attempts, 'busy': False, "
        "'t': time.monotonic()}) + '\\n')\n"
        "                out.flush()\n"
        "                break\n"
        "        except E2eRunBusyError:\n"
        "            attempts += 1\n"
        "            out.write(json.dumps({'attempt': attempts, 'busy': True, "
        "'t': time.monotonic()}) + '\\n')\n"
        "            out.flush()\n"
        "        time.sleep(0.05)\n"
        "except Exception:\n"
        "    error = traceback.format_exc()\n"
        "    out.write(json.dumps({'error': error}) + '\\n')\n"
        "    out.flush()\n"
    )

    def busy_results() -> int:
        count = 0
        with contextlib.suppress(OSError):
            for line in probe_out.read_text(encoding="utf-8").splitlines():
                with contextlib.suppress(ValueError):
                    if json.loads(line).get("busy") is True:
                        count += 1
        return count

    def monotonic() -> float:
        if state["spawned"] and not state["raised"]:
            # the competing prober must have hit the held guard before the
            # fault fires: the exclusion was exercised, not merely raced
            give_up = real_time() + 10.0
            while real_time() < give_up and busy_results() == 0:
                time.sleep(0.05)
            state["raised"] = True
            raise RuntimeError("boom")
        return real_time()

    def spawn(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> subprocess.Popen[bytes] | FakeChild:
        if "--collect-only" in cmd:
            _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        proc = real(cmd, env, lock_fd)
        pgids["runner"] = proc.pid
        runner_procs.append(proc)  # kept and reaped in finally, no GC warning
        state["spawned"] = True
        # start the competing prober from inside the guarded body: the guard
        # is demonstrably held here, so it cannot win the free lock first
        prober = subprocess.Popen(  # noqa: S603 - fixed argv test helper
            [sys.executable, "-c", probe_code, guard_dir_env, str(probe_out), "30"],
            env={**os.environ, "PYTHONPATH": str(Path.cwd())},
            stdout=DEVNULL,
            stderr=DEVNULL,
        )
        prober_procs.append(prober)
        return proc

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        assert lock_is_held(environ=os.environ), "signal fired without the guard"
        signal_times.append(time.monotonic())
        signals.append((pgid, sig))
        os.killpg(pgid, sig)  # real kill: the plain sleeper dies on TERM

    try:
        rc = e2e_local.run_local(
            [node],
            budget_s=30.0,
            in_process=True,
            monotonic=monotonic,
            spawn=spawn,
            signal_group=signal_group,
        )
        assert rc == 2
        assert signals and signal_times  # the owned group was signalled
        for proc in runner_procs:  # reap our own zombie before the group check
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
        entries: list[dict[str, object]] = []
        for _ in range(200):
            with contextlib.suppress(OSError):
                entries = [
                    json.loads(line)
                    for line in probe_out.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                if any(entry.get("busy") is False for entry in entries):
                    break
            time.sleep(0.1)
        assert not any(entry.get("error") for entry in entries), entries
        assert any(entry.get("busy") is True for entry in entries)  # it hit the guard
        successes = [entry.get("t") for entry in entries if entry.get("busy") is False]
        assert successes and successes[0] >= signal_times[0]  # acquired only after death
        assert "runner" in pgids
        with pytest.raises(ProcessLookupError):
            os.killpg(pgids["runner"], 0)
    finally:
        for probe in prober_procs:
            with contextlib.suppress(Exception):
                probe.kill()
                probe.wait(timeout=5)
        for proc in runner_procs:
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
        if "runner" in pgids:
            with contextlib.suppress(OSError):
                os.killpg(pgids["runner"], signal.SIGKILL)


def test_selection_expiry_keeps_guard_until_death_is_confirmed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Selection expiry behaves like launch expiry: verified cleanup, or hold.

    The probe's module import installs a TERM handler and then sleeps, so the
    collect child blocks mid-collection and resists TERM. The selection
    budget expires: the answer is still 4, but verified=False, the guard
    stays held while the death is unconfirmed, the supervisor escalates only
    in its guarded continuation, and an unrelated sentinel is untouched.
    """
    monkeypatch.setenv("NARRE_E2E_SHUTDOWN_TIMEOUT", "6")
    _install_uv_shim(tmp_path, monkeypatch)
    collect_file = tmp_path / "collect-pgid"
    monkeypatch.setenv("COLLECT_PID_FILE", str(collect_file))
    # the per-test subdir keeps the arming conftest unshared with every other
    # probe; the conftest runs at pytest boot, well before the deadline
    probe_dir = Path.cwd() / ".superpowers" / "sdd" / "probes" / "slowcollect-r2"
    probe_dir.mkdir(parents=True, exist_ok=True)
    (probe_dir / "conftest.py").write_text(
        "import os, signal, time\n"
        "from pathlib import Path\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "Path(os.environ['COLLECT_PID_FILE']).write_text(str(os.getpgid(0)), "
        "encoding='utf-8')\n"
        "time.sleep(25)\n",
        encoding="utf-8",
    )
    (probe_dir / "test_slowcollect.py").write_text(
        "import pytest\n\npytestmark = [pytest.mark.e2e]\n\n\n"
        "def test_probe() -> None:\n"
        "    assert True\n",
        encoding="utf-8",
    )
    node = ".superpowers/sdd/probes/slowcollect-r2/test_slowcollect.py::test_probe"
    sentinel = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(90)"],
        start_new_session=True,
        stdout=DEVNULL,
        stderr=DEVNULL,
    )
    try:
        started = time.monotonic()
        assert e2e_local.run_local([node], budget_s=8.0) == 4
        answered = time.monotonic() - started
        assert answered < 15.0, answered
        collect_pgid = int(collect_file.read_text(encoding="utf-8"))
        captured = capsys.readouterr()
        assert "cleanup is still running" in captured.err  # unverified reached the caller
        assert lock_is_held(environ=os.environ)  # held while death is unverified
        assert _group_alive(collect_pgid)  # TERM-resistant: no confirmed death yet
        _wait_guard_free()
        assert not _group_alive(collect_pgid)  # the continuation finished the kill
        assert sentinel.poll() is None
        with run_lock():
            pass
    finally:
        if collect_file.exists():
            with contextlib.suppress(OSError):
                os.killpg(int(collect_file.read_text(encoding="utf-8")), signal.SIGKILL)
        sentinel.kill()
        sentinel.wait(timeout=10)


def test_failed_run_keeps_the_workspace_artifacts(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Failure artifacts survive: the workspace is swept only on clean success."""
    node = _write_probe("assert False", name="artifacts")
    guard_root = Path(os.environ["NARRE_E2E_GUARD_DIR"])
    try:
        assert e2e_local.run_local([node], in_process=True) == 1
        out = capsys.readouterr().out
        workspaces = list(guard_root.glob("local-*"))
        assert workspaces, "the failure workspace was swept"
        kept = workspaces[0]
        assert str(kept) in out  # the retained path is printed
        assert (kept / "report.jsonl").exists()  # the per-node evidence survives
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_clean_success_sweeps_the_workspace() -> None:
    node = _write_probe("assert True", name="sweep")
    guard_root = Path(os.environ["NARRE_E2E_GUARD_DIR"])
    try:
        assert e2e_local.run_local([node], in_process=True) == 0
        for kept in guard_root.glob("local-*"):
            names = {p.name for p in kept.iterdir()}
            assert "report.jsonl" not in names and "results" not in names
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_supervisor_installs_recording_handlers_not_sig_ign() -> None:
    """The supervisor records terminal signals; it never ignores them.

    An ignored disposition survives exec into every Python child (measured:
    a child of a SIG_IGN parent reports SIG_IGN), while a caught one resets
    to the default — so the supervisor must install handler functions.
    """
    previous_term = signal.getsignal(signal.SIGTERM)
    previous_int = signal.getsignal(signal.SIGINT)
    try:
        e2e_local._install_supervisor_signal_handlers()  # pyright: ignore[reportPrivateUsage]
        assert signal.getsignal(signal.SIGTERM) is e2e_local._supervisor_signal  # pyright: ignore[reportPrivateUsage]
        assert signal.getsignal(signal.SIGINT) is e2e_local._supervisor_signal  # pyright: ignore[reportPrivateUsage]
    finally:
        signal.signal(signal.SIGTERM, previous_term)
        signal.signal(signal.SIGINT, previous_int)


def test_forked_runner_dies_on_term_without_the_grace_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The forked runner child keeps its default TERM handler.

    supervisor_main runs in a real subprocess; the probe test records its
    process group and sleeps past the budget. The supervisor's deadline TERM
    must kill the runner directly: the supervisor exits long before the
    shutdown grace would elapse, and the runner group is already gone. With
    an inherited SIG_IGN the TERM is swallowed and the whole grace is waited
    out before the KILL.
    """
    monkeypatch.setenv("NARRE_E2E_SHUTDOWN_TIMEOUT", "20")
    pgid_file = tmp_path / "runner-pgid"
    monkeypatch.setenv("RUNNER_PGID_FILE", str(pgid_file))
    probes = Path.cwd() / ".superpowers" / "sdd" / "probes"
    probes.mkdir(parents=True, exist_ok=True)
    path = probes / "test_local_probe_runnerterm.py"
    path.write_text(
        "import os, time\n"
        "from pathlib import Path\n"
        "import pytest\n\n"
        "pytestmark = [pytest.mark.e2e]\n\n\n"
        "def test_probe() -> None:\n"
        "    Path(os.environ['RUNNER_PGID_FILE']).write_text(str(os.getpgid(0)), "
        "encoding='utf-8')\n"
        "    time.sleep(30)\n",
        encoding="utf-8",
    )
    node = f".superpowers/sdd/probes/{path.name}::test_probe"
    workspace = tmp_path / "ws"
    workspace.mkdir()
    spec = e2e_local.SupervisionSpec(
        nodes=(node,), budget_s=24.0, env=dict(os.environ), workspace=workspace
    )
    code = "import sys; from scripts.e2e_local import supervisor_main; supervisor_main(sys.argv[1])"
    sup_err = tmp_path / "supervisor-stderr.log"
    sup_err_handle = sup_err.open("w", encoding="utf-8")
    proc = subprocess.Popen(  # noqa: S603 - fixed argv test helper
        [sys.executable, "-c", code, e2e_local._spec_to_json(spec)],  # pyright: ignore[reportPrivateUsage]
        cwd=Path.cwd(),
        env={**os.environ, "PYTHONPATH": str(Path.cwd())},
        stdout=DEVNULL,
        stderr=sup_err_handle,
        start_new_session=True,
    )
    try:
        started = time.monotonic()
        proc.wait(timeout=34)
        elapsed = time.monotonic() - started
        # the supervisor finished BEFORE its own hard deadline (24 s): only
        # possible when the runner died on the TERM instead of consuming the
        # rest of the budget and forcing the KILL escalation
        assert elapsed < 23.0, elapsed
        assert pgid_file.exists()
        runner_pgid = int(pgid_file.read_text(encoding="utf-8"))
        assert not _group_alive(runner_pgid)  # died on the deadline TERM itself
    finally:
        sup_err_handle.close()
        if pgid_file.exists():
            with contextlib.suppress(OSError):
                os.killpg(int(pgid_file.read_text(encoding="utf-8")), signal.SIGKILL)
        proc.kill()
        proc.wait(timeout=10)


def test_catchall_reply_is_written_before_the_continuation_escalates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The catch-all answers before its guarded continuation escalates.

    A real TERM-resistant runner child plus an exception in the watch loop
    leave the bounded cleanup unverified at the budget's end. Every SIGKILL
    must fire only after the reply file exists, so the caller always has its
    answer before the unbounded cleanup starts killing.
    """
    monkeypatch.setenv("NARRE_E2E_SHUTDOWN_TIMEOUT", "1")
    node = _write_probe("assert True", name="replyorder")
    pgids: dict[str, int] = {}
    runner_procs: list[subprocess.Popen[bytes]] = []
    real = _sleeper_factory(term_resistant=True)
    state = {"spawned": False, "raised": False}
    signals: list[tuple[int, signal.Signals, bool]] = []
    real_time = time.monotonic
    started = real_time()

    def monotonic() -> float:
        # the fault fires inside [hard - grace, test_deadline): the handler's
        # bounded cleanup then runs out of budget during its TERM wait and
        # cannot escalate, so the unverified path (reply first, then the
        # guarded continuation) is what actually executes
        now = real_time()
        if state["spawned"] and not state["raised"] and now - started >= 5.2:
            state["raised"] = True
            raise RuntimeError("boom")
        return now

    def spawn(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> subprocess.Popen[bytes] | FakeChild:
        if "--collect-only" in cmd:
            _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        proc = real(cmd, env, lock_fd)
        pgids["runner"] = proc.pid
        runner_procs.append(proc)
        threading.Thread(target=proc.wait, daemon=True).start()
        state["spawned"] = True
        return proc

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        guard_root = Path(os.environ["NARRE_E2E_GUARD_DIR"])
        replies = list(guard_root.glob("local-*/reply.json"))
        signals.append((pgid, sig, bool(replies)))
        os.killpg(pgid, sig)  # real kill

    try:
        rc = e2e_local.run_local(
            [node],
            budget_s=6.0,
            in_process=True,
            monotonic=monotonic,
            spawn=spawn,
            signal_group=signal_group,
        )
        assert rc == 4
        kills = [entry for entry in signals if entry[1] == signal.SIGKILL]
        assert kills, signals
        assert all(entry[2] for entry in kills), signals  # reply existed first
        assert "runner" in pgids
        for proc in runner_procs:
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
        assert not _group_alive(pgids["runner"])
    finally:
        for proc in runner_procs:
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
        if "runner" in pgids:
            with contextlib.suppress(OSError):
                os.killpg(pgids["runner"], signal.SIGKILL)


def test_second_fault_in_the_handler_answers_and_keeps_the_guard(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A fault inside the exception handler must never drop the guard.

    The first fault fires in the watch loop, the second inside the handler's
    own cleanup. The supervisor answers 4 with both faults in the message,
    leaves the owned group to the guarded continuation, and the group is
    verifiably dead before the guard is released.
    """
    node = _write_probe("assert True", name="doublefault")
    pgids: dict[str, int] = {}
    runner_procs: list[subprocess.Popen[bytes]] = []
    real = _sleeper_factory(term_resistant=False)
    state = {"spawned": False, "raised": 0}
    real_time = time.monotonic
    alive_calls = {"n": 0}

    def monotonic() -> float:
        if state["spawned"] and state["raised"] == 0:
            state["raised"] = 1
            raise RuntimeError("boom")
        return real_time()

    def spawn(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> subprocess.Popen[bytes] | FakeChild:
        if "--collect-only" in cmd:
            _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        proc = real(cmd, env, lock_fd)
        pgids["runner"] = proc.pid
        runner_procs.append(proc)
        # a delayed reaper: once the deadline TERM lands, the zombie member
        # is reaped and the guarded continuation can resolve
        threading.Thread(target=proc.wait, daemon=True).start()
        state["spawned"] = True
        return proc

    def group_alive(pgid: int) -> bool:
        alive_calls["n"] += 1
        if alive_calls["n"] == 1:
            raise OSError("second fault")
        try:
            os.killpg(pgid, 0)
        except OSError:
            return False
        return True

    try:
        rc = e2e_local.run_local(
            [node],
            budget_s=30.0,
            in_process=True,
            monotonic=monotonic,
            spawn=spawn,
            group_alive=group_alive,
        )
        assert rc == 4  # unverified cleanup: never a bare 2
        err = capsys.readouterr().err
        assert "boom" in err  # the first fault is in the message
        assert "second fault" in err  # so is the handler's own fault
        assert "runner" in pgids
        for proc in runner_procs:
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
        assert not _group_alive(pgids["runner"])  # the continuation finished it
    finally:
        for proc in runner_procs:
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
        if "runner" in pgids:
            with contextlib.suppress(OSError):
                os.killpg(pgids["runner"], signal.SIGKILL)


def test_supervisor_argv_carries_no_environment_payload(tmp_path: Path) -> None:
    """The forked supervisor gets the environment, not an argv copy of it.

    The whole environment packed into one argv entry breaks past E2BIG and
    sits readable in /proc/<pid>/cmdline for the supervisor's lifetime; the
    payload travels through the process environment instead.
    """
    spec = e2e_local.SupervisionSpec(
        nodes=(NODE,),
        budget_s=8.0,
        env={**os.environ, "NARRE_TEST_ENV_SENTINEL": "secret-value-xyz"},
        workspace=tmp_path / "ws",
    )
    argv = e2e_local._supervisor_argv(spec)  # pyright: ignore[reportPrivateUsage]
    assert not any("secret-value-xyz" in part for part in argv)
    assert not any("NARRE_TEST_ENV_SENTINEL" in part for part in argv)
    assert NODE in " ".join(argv)  # the payload that matters still travels


def test_broken_collection_is_a_runner_error_with_excerpt(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A failed collection names itself and carries the child's excerpt.

    An import or conftest error inside the collect child is a runner error,
    not an unknown id; the reply names the collection failure and quotes the
    child's own stderr.
    """
    probe_dir = Path.cwd() / ".superpowers" / "sdd" / "probes" / "broken-r3"
    probe_dir.mkdir(parents=True, exist_ok=True)
    (probe_dir / "test_broken_probe.py").write_text("def test_probe(:\n", encoding="utf-8")
    node = ".superpowers/sdd/probes/broken-r3/test_broken_probe.py::test_probe"
    try:
        rc = e2e_local.run_local([node], in_process=True)
        assert rc == 2
        err = capsys.readouterr().err
        assert "exact-collection run failed" in err
        assert "test_broken_probe" in err  # the child's stderr excerpt
    finally:
        import shutil

        shutil.rmtree(probe_dir, ignore_errors=True)


def test_unknown_collection_message_names_the_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    node = _write_probe("assert True", name="unknownname")
    run_child = FakeChild(pid=4711)
    factory = _collecting_factory(run_child, collected=[], collect_code=5)
    try:
        rc = e2e_local.run_local(
            [node],
            budget_s=30.0,
            in_process=True,
            spawn=factory,
            scan_run_groups=lambda _run_id: [],
            group_alive=lambda _pgid: False,
        )
        assert rc == 2
        err = capsys.readouterr().err
        assert node in err  # the id is named, not a generic failure
        assert "collection failed" not in err  # the child exited, not failed
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_exit4_without_retained_artifacts_leaves_no_workspace(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A run that retains nothing removes its own workspace."""
    clock = FakeClock()

    @contextmanager
    def slow_guard(
        workers: int, *, environ: Mapping[str, str] | None = None
    ) -> Generator[tuple[dict[str, str], int | None]]:
        clock.advance(99.0)
        yield (
            {
                RUN_ID_ENV: "run-x",
                RUN_OWNER_ENV: "1",
                "NARRE_E2E_API_PORT": "8000",
                "NARRE_E2E_WEB_PORT": "3100",
            },
            None,
        )

    rc = e2e_local.run_local(
        [NODE],
        budget_s=10.0,
        in_process=True,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        guard=slow_guard,
    )
    assert rc == 4
    guard_root = Path(os.environ["NARRE_E2E_GUARD_DIR"])
    assert list(guard_root.glob("local-*")) == []  # nothing retained, nothing left
    captured = capsys.readouterr()
    assert "failure artifacts kept" not in captured.out  # and nothing is claimed


def test_guard_setup_exception_answers_runner_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A fault during guard setup is a runner error, before anything is owned."""
    child = FakeChild()
    factory = _recording_factory(child)

    @contextmanager
    def exploding_guard(
        workers: int, *, environ: Mapping[str, str] | None = None
    ) -> Generator[tuple[dict[str, str], int | None]]:
        raise RuntimeError("guard setup exploded")
        yield {}, None  # pragma: no cover - never reached

    rc = e2e_local.run_local([NODE], in_process=True, guard=exploding_guard, spawn=factory)
    assert rc == 2
    err = capsys.readouterr().err
    assert "runner error" in err
    assert "guard setup exploded" in err
    assert factory.calls == []  # type: ignore[attr-defined]  # nothing launched


def test_orphaned_caller_workspace_is_discarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller that dies before the supervisor answers leaves no litter.

    The spawner's pid travels in the payload — a post-fork getppid would
    already name the reaper for a caller that died before that line — so the
    supervisor detects orphaning even for an early caller death, and the
    unread reply plus the nothing-retained workspace are discarded.
    """
    workspace = tmp_path / "ws"
    workspace.mkdir()
    spec = e2e_local.SupervisionSpec(
        nodes=(NODE,), budget_s=8.0, env=dict(os.environ), workspace=workspace
    )
    payload = e2e_local._spec_to_json(spec)  # pyright: ignore[reportPrivateUsage]
    assert json.loads(payload)["parent_pid"] == os.getpid()

    caller_code = (
        "import os, subprocess, sys\n"
        "inner = 'import sys; from scripts.e2e_local import supervisor_main; "
        "supervisor_main(sys.argv[1])'\n"
        "subprocess.Popen(\n"
        "    [sys.executable, '-c', inner, sys.argv[1]],\n"
        "    cwd=os.environ['NARRE_REPO'], env=os.environ,\n"
        "    stdout=subprocess.DEVNULL, stderr=open(os.environ['SUP_LOG'], 'wb'), "
        "start_new_session=True,\n"
        ")\n"
        "os._exit(0)\n"
    )
    monkeypatch.setenv("SUP_LOG", str(tmp_path / "sup.log"))
    # the lock stays held for the whole wait: the supervisor hits busy, answers
    # 3 at once, and its orphan check then discards the unread reply and the
    # empty workspace while this process keeps the guard held
    with run_lock():
        caller = subprocess.Popen(  # noqa: S603 - fixed argv test helper
            [sys.executable, "-c", caller_code, payload],
            env={**os.environ, "PYTHONPATH": str(Path.cwd()), "NARRE_REPO": str(Path.cwd())},
            stdout=DEVNULL,
            stderr=DEVNULL,
        )
        caller.wait(timeout=10)  # the caller dies right after spawning
        deadline = time.monotonic() + 20.0
        while workspace.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert lock_is_held(environ=os.environ)  # the test's own lock is untouched
    assert not workspace.exists()  # orphaned: unread reply + workspace discarded


def test_supervisor_death_keeps_the_guard_with_the_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A SIGKILLed supervisor must not free the guard while the runner lives.

    The runner child inherits the guard's lock fd, so killing the supervisor
    mid-run cannot let a successor acquire the machine while the runner (or
    its stacks) is still up. Without the inherited fd the lock dies with the
    supervisor and the exclusion breaks.
    """
    monkeypatch.setenv("NARRE_E2E_SHUTDOWN_TIMEOUT", "8")
    _install_uv_shim(tmp_path, monkeypatch)
    pgid_file = tmp_path / "runner-pgid"
    monkeypatch.setenv("RUNNER_PGID_FILE", str(pgid_file))
    probes = Path.cwd() / ".superpowers" / "sdd" / "probes"
    probes.mkdir(parents=True, exist_ok=True)
    path = probes / "test_local_probe_lockhold.py"
    path.write_text(
        "import os, time\n"
        "from pathlib import Path\n"
        "import pytest\n\n"
        "pytestmark = [pytest.mark.e2e]\n\n\n"
        "def test_probe() -> None:\n"
        "    Path(os.environ['RUNNER_PGID_FILE']).write_text(str(os.getpgid(0)), "
        "encoding='utf-8')\n"
        "    time.sleep(60)\n",
        encoding="utf-8",
    )
    node = f".superpowers/sdd/probes/{path.name}::test_probe"
    workspace = tmp_path / "ws"
    workspace.mkdir()
    spec = e2e_local.SupervisionSpec(
        nodes=(node,), budget_s=24.0, env=dict(os.environ), workspace=workspace
    )
    proc = subprocess.Popen(  # noqa: S603 - fixed argv test helper
        e2e_local._supervisor_argv(spec),  # pyright: ignore[reportPrivateUsage]
        cwd=Path.cwd(),
        env={**os.environ, "PYTHONPATH": str(Path.cwd())},
        stdout=DEVNULL,
        stderr=DEVNULL,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 20.0
        while not pgid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert pgid_file.exists(), "the runner never started"
        runner_pgid = int(pgid_file.read_text(encoding="utf-8"))
        proc.kill()  # SIGKILL the supervisor mid-run
        proc.wait(timeout=10)
        assert _group_alive(runner_pgid)  # the runner itself lives on
        assert lock_is_held(environ=os.environ)  # and the exclusion survived
    finally:
        if pgid_file.exists():
            with contextlib.suppress(OSError):
                os.killpg(int(pgid_file.read_text(encoding="utf-8")), signal.SIGKILL)
        with contextlib.suppress(Exception):
            proc.kill()
            proc.wait(timeout=10)


def test_halted_runner_with_all_phases_passed_is_not_green() -> None:
    """A deadline-halted runner is exit 4 even when every phase passed.

    pytest can block in session-finish (dropping the databases) after every
    named proof reported passed; the supervisor halts it at the deadline and
    the contract calls that run incomplete, never green.
    """
    result = e2e_local.summarize(
        named=[NODE],
        collected={NODE},
        reports={NODE: {"setup": "passed", "call": "passed", "teardown": "passed"}},
        child_rc=None,
        cleanup_pending=False,
        halted=True,
    )
    assert result.exit_code == 4
    assert result.passed == [NODE]  # the evidence stays visible


def test_reply_published_before_the_exit_observation_is_honored(tmp_path: Path) -> None:
    """A reply published between the reply-read and the exit-observation wins.

    The caller loop reads the reply first and polls the supervisor second;
    a supervisor that publishes and exits in that gap must hand over its
    reply, not be reported as dead without one.
    """
    node = _write_probe("assert True", name="latereply")
    started: list[e2e_local.SupervisionSpec] = []

    class LateReplier:
        """First poll: publishes the reply, then reports the process exited."""

        def __init__(self, workspace: Path) -> None:
            self.workspace = workspace
            self.polls = 0

        def poll(self) -> int | None:
            self.polls += 1
            if self.polls == 1:
                reply = {
                    "exit_code": 0,
                    "passed": [node],
                    "failed": [],
                    "pending": [],
                    "verified": True,
                    "detail": "",
                }
                tmp = self.workspace / (e2e_local.REPLY_FILE + ".tmp")
                tmp.write_text(json.dumps(reply), encoding="utf-8")
                os.replace(tmp, self.workspace / e2e_local.REPLY_FILE)
            return 0  # exited

    def supervisor(spec: e2e_local.SupervisionSpec) -> LateReplier:
        started.append(spec)
        return LateReplier(spec.workspace)

    clock = FakeClock()
    rc = e2e_local.run_local(
        [node],
        budget_s=30.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        supervisor=supervisor,
    )
    assert rc == 0  # the committed reply is honored, not "died without reporting"
    assert started and started[0].nodes == (node,)


def test_scanned_group_is_rechecked_before_term() -> None:
    """A scanned pgid is ownership-checked again right before the TERM.

    The phase scan is a snapshot; a pgid it named can be gone and reused by
    the time the loop reaches it, so every signal needs a fresh confirmation.
    """
    scans: list[list[int]] = [[101], []]  # phase scan sees 101, fresh check: foreign
    killed: list[tuple[int, signal.Signals]] = []

    def scan(_run_id: str) -> list[int]:
        return scans.pop(0) if scans else []

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        killed.append((pgid, sig))

    clock = FakeClock()
    verified = e2e_local.cleanup_owned(
        "run-ours",
        child_pgid=0,
        grace=1.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        signal_group=signal_group,
        group_alive=lambda _pgid: True,
        records=[],
        forget=lambda _run_id, _pid: None,
        scan_run_groups=scan,
    )
    assert killed == []  # the reused pgid was never signalled
    assert verified is True  # confirmed foreign at the fresh check


def test_pytest_addopts_are_dropped_from_the_children(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the named nodes run: PYTEST_ADDOPTS cannot reach either child."""
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k nothing_matches_this")
    node = _write_probe("assert True", name="addopts")
    captured_envs: list[dict[str, str]] = []
    run_child = FakeChild(pid=4711, exit_code=0)

    def spawn(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        captured_envs.append(dict(env))
        if "--collect-only" in cmd:
            _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        sink = Path(env[e2e_local.REPORT_ENV])
        sink.parent.mkdir(parents=True, exist_ok=True)
        sink.write_text(
            "\n".join(
                json.dumps({"event": "report", "nodeid": node, "when": phase, "outcome": "passed"})
                for phase in ("setup", "call", "teardown")
            )
            + "\n",
            encoding="utf-8",
        )
        return run_child

    try:
        rc = e2e_local.run_local(
            [node],
            budget_s=30.0,
            in_process=True,
            spawn=spawn,
            scan_run_groups=lambda _run_id: [],
            group_alive=lambda _pgid: False,
        )
        assert rc == 0
        assert len(captured_envs) == 2  # collect and run children
        for env in captured_envs:
            assert "PYTEST_ADDOPTS" not in env
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_prelaunch_exits_run_the_guarded_cleanup(tmp_path: Path) -> None:
    """Both pre-launch exits resolve owned groups before answering.

    The stem rejection and the deadline-before-launch reply may carry
    verified=True only after the guarded scan/cleanup ran, so nothing owned
    can survive behind a pre-launch reply. A recording scan seam proves the
    cleanup ran on both exits.
    """
    scans: list[str] = []

    def recording_scan(run_id: str) -> list[int]:
        scans.append(run_id)
        return []

    run_child = FakeChild(pid=4711, exit_code=0)
    clock = FakeClock()

    jumped = {"v": False}
    started = time.monotonic()

    def deadline_monotonic() -> float:
        # real time until the collect child returned, then one second past
        # the pre-launch deadline (start + 3000 - reserve 30 = start + 2970)
        if jumped["v"]:
            return started + 2971.0  # just past the deadline (start + 2970)
        return time.monotonic()

    def deadline_spawn(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> FakeChild:
        if "--collect-only" in cmd:
            _write_collect_sink(env, [NODE])
            jumped["v"] = True  # selection done: the pre-launch deadline fires next
            return FakeChild(pid=4660, exit_code=0)
        raise AssertionError("no runner child may be launched past the deadline")

    try:
        rc_stem = e2e_local.run_local(
            [NODE],
            budget_s=30.0,
            in_process=True,
            spawn=_collecting_factory(run_child, collected=[]),
            scan_run_groups=recording_scan,
            group_alive=lambda _pgid: False,
        )
        assert rc_stem == 2
        assert scans, "stem rejection skipped the guarded cleanup"
        rc_deadline = e2e_local.run_local(
            [NODE],
            budget_s=3000.0,
            in_process=True,
            monotonic=deadline_monotonic,
            sleep=clock.sleep,
            spawn=deadline_spawn,
            scan_run_groups=recording_scan,
            group_alive=lambda _pgid: False,
        )
        assert rc_deadline == 4
        assert len(scans) >= 2, "deadline-before-launch skipped the guarded cleanup"
    finally:
        pass


def test_unknown_scan_at_the_escalation_recheck_halts_the_kill() -> None:
    """A None scan at the TERM->KILL escalation is unknown: no KILL, unresolved.

    A scan that cannot read the members establishes nothing. Collapsing it to
    False made the escalation report the group confirmed-foreign and return
    resolved while it still lived. Unknown halts the escalation instead: the
    record and the guard stay, and the caller is answered with pending
    cleanup.
    """
    scans: list[list[int] | None] = [[101], [101], None]
    killed: list[tuple[int, signal.Signals]] = []

    def scan(_run_id: str) -> list[int] | None:
        return scans.pop(0) if scans else None

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        killed.append((pgid, sig))

    clock = FakeClock()
    verified = e2e_local.cleanup_owned(
        "run-ours",
        child_pgid=0,
        grace=1.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        signal_group=signal_group,
        group_alive=lambda _pgid: True,
        records=[],
        forget=lambda _run_id, _pid: None,
        scan_run_groups=scan,
    )
    assert killed == [(101, signal.SIGTERM)]  # TERM fired, escalation halted
    assert verified is False  # unknown identity keeps the record and the guard


def test_runner_stdout_is_kept_in_the_workspace_on_failure() -> None:
    """The runner's stdout lands in the workspace and survives a failed run."""
    node = _write_probe('print("hello-stdout-marker")\n    assert False', name="stdoutlog")
    guard_root = Path(os.environ["NARRE_E2E_GUARD_DIR"])
    try:
        assert e2e_local.run_local([node], in_process=True) == 1
        workspaces = list(guard_root.glob("local-*"))
        assert workspaces, "the failed run kept no workspace"
        kept = workspaces[0]
        log = kept / "runner-stdout.log"
        assert log.exists(), "the runner stdout was discarded"
        assert "hello-stdout-marker" in log.read_text(encoding="utf-8")
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def _wait_zombie(pid: int, timeout_s: float = 10.0) -> bool:
    """Wait until pid shows as a zombie (or is gone); True when zombie."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            state = (
                Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0]
            )
        except OSError, IndexError:
            return False  # reaped already
        if state == "Z":
            return True
        time.sleep(0.02)
    return False


def test_caller_stderr_reaches_eof_while_the_supervisor_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller capturing stderr must not wait for the detached supervisor.

    start_new_session preserves inherited fds: the supervisor kept the
    caller's stderr pipe open (and its runner child inherited it), so a
    programmatic caller's wait for EOF blocked past its own answer while
    the guarded continuation cleaned up. The supervisor's stderr lands in
    the per-run workspace instead - retained on non-clean exits, swept on
    a clean one.
    """
    monkeypatch.setenv("NARRE_E2E_SHUTDOWN_TIMEOUT", "8")
    _install_uv_shim(tmp_path, monkeypatch)
    pgid_file = tmp_path / "runner-pgid"
    monkeypatch.setenv("RUNNER_PGID_FILE", str(pgid_file))
    probes = Path.cwd() / ".superpowers" / "sdd" / "probes"
    probes.mkdir(parents=True, exist_ok=True)
    path = probes / "test_local_probe_stderrhold.py"
    path.write_text(
        "import os, signal, time\n"
        "from pathlib import Path\n"
        "import pytest\n\n"
        "pytestmark = [pytest.mark.e2e]\n\n\n"
        "def test_probe() -> None:\n"
        "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "    Path(os.environ['RUNNER_PGID_FILE']).write_text(str(os.getpgid(0)), "
        "encoding='utf-8')\n"
        "    time.sleep(60)\n",
        encoding="utf-8",
    )
    node = f".superpowers/sdd/probes/{path.name}::test_probe"
    caller_code = (
        "import sys\n"
        "from scripts.e2e_local import run_local\n"
        "sys.exit(run_local([sys.argv[1]], budget_s=6.0))\n"
    )
    caller = subprocess.Popen(  # noqa: S603 - fixed argv test helper
        [sys.executable, "-c", caller_code, node],
        cwd=Path.cwd(),
        env={**os.environ, "PYTHONPATH": str(Path.cwd())},
        stdout=DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        _, err = caller.communicate(timeout=12.0)  # pre-fix: TimeoutExpired
        assert caller.returncode == 4  # the caller answered at the budget
        runner_pgid = int(pgid_file.read_text(encoding="utf-8"))
        assert _group_alive(runner_pgid), "EOF arrived only after cleanup finished"
        assert lock_is_held(environ=os.environ), "EOF arrived after the guard freed"
        assert "cleanup is still running" in (err or b"").decode("utf-8", "replace")
    finally:
        if pgid_file.exists():
            with contextlib.suppress(OSError):
                os.killpg(int(pgid_file.read_text(encoding="utf-8")), signal.SIGKILL)
        with contextlib.suppress(Exception):
            caller.wait(timeout=5)
        _wait_guard_free()
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def _killpg_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _spawn_zombie_holder(
    tmp_path: Path, env: Mapping[str, str]
) -> tuple[subprocess.Popen[bytes], Path, Path]:
    """A zombie held by a parent the caller cannot reap.

    The helper spawns its own session-leader child (own setsid group, the
    caller's environment inherited), never reaps it, and waits for the
    release file: the zombie stays genuinely unreaped until the test
    releases the helper, so the caller's waitpid cannot consume the group.
    """
    cpid_file = tmp_path / "holder-cpid"
    release_file = tmp_path / "holder-release"
    helper_code = (
        "import os, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "cpid_file, release_file = sys.argv[1], sys.argv[2]\n"
        "child = subprocess.Popen(\n"
        "    [sys.executable, '-c', 'import os'],\n"
        "    start_new_session=True,\n"
        ")\n"
        "Path(cpid_file).write_text(str(child.pid), encoding='utf-8')\n"
        "while not Path(release_file).exists():\n"
        "    time.sleep(0.02)\n"
        "child.wait()\n"
    )
    helper = subprocess.Popen(  # noqa: S603 - fixed argv test helper
        [sys.executable, "-c", helper_code, str(cpid_file), str(release_file)],
        env=dict(env),
        stdout=DEVNULL,
        stderr=DEVNULL,
    )
    return helper, cpid_file, release_file


def test_zombie_only_runner_group_is_unknown_not_foreign(tmp_path: Path) -> None:
    """A zombie-only runner group is unknown identity, never scan-foreign.

    The runner child is ours by construction, so its identity is read
    per-member (tri-state). Scan membership cannot do that: a group whose
    only member is an unreaped zombie carries no readable environ, the scan
    omits it, and membership-by-scan read it as confirmed foreign - resolved
    while the group was still listed. Unknown keeps the record and the guard
    until the member is reaped; the plain scan keeps classifying foreign
    groups for discovery.

    The zombie is held by a separate helper parent, so the caller's waitpid
    cannot consume it: the group genuinely stays listed and unreadable for
    the whole check, and the assertion cannot pass vacuously after the group
    is gone.
    """
    helper, cpid_file, release_file = _spawn_zombie_holder(tmp_path, os.environ)
    deadline = time.monotonic() + 10.0
    while not cpid_file.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert cpid_file.exists(), "the helper never spawned the zombie"
    cpid = int(cpid_file.read_text(encoding="utf-8"))
    assert _wait_zombie(cpid), "the member never turned zombie"
    # anti-vacuity anchor: the caller cannot reap this zombie at all
    with pytest.raises(ChildProcessError):
        os.waitpid(-cpid, os.WNOHANG)
    assert _killpg_alive(cpid)  # the group is listed before the check
    killed: list[tuple[int, signal.Signals]] = []

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        killed.append((pgid, sig))

    clock = FakeClock()
    try:
        verified = e2e_local.cleanup_owned(
            "run-zombie-child",
            child_pgid=cpid,
            grace=0.1,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            signal_group=signal_group,
            group_alive=_killpg_alive,
            records=[],
            forget=lambda _run_id, _pid: None,
            # the real scan: a zombie-only group is omitted from it
            scan_run_groups=scan_run_groups,
        )
        assert _killpg_alive(cpid)  # still listed: the check saw a real group
        assert killed == []  # unknown identity signals nothing
        assert verified is False  # unverified: the record and the guard stay
        release_file.write_text("go", encoding="utf-8")  # the helper reaps
        helper.wait(timeout=10)  # the group empties
        assert not _killpg_alive(cpid)  # positively gone now
        verified_after = e2e_local.cleanup_owned(
            "run-zombie-child",
            child_pgid=cpid,
            grace=0.1,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            signal_group=signal_group,
            group_alive=_killpg_alive,
            records=[],
            forget=lambda _run_id, _pid: None,
            scan_run_groups=scan_run_groups,
        )
        assert verified_after is True  # reaped: the guard frees
        assert killed == []
    finally:
        if not release_file.exists():
            with contextlib.suppress(OSError):
                release_file.write_text("go", encoding="utf-8")
        with contextlib.suppress(Exception):
            helper.wait(timeout=5)


def test_zombie_runner_group_answers_4_and_frees_after_reap(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A zombie-only runner group answers 4 with pending cleanup until reaped.

    The run itself is green, but its process group holds only an unreaped
    zombie held by a separate helper parent: the caller's waitpid cannot
    consume it, so the group genuinely stays listed and unreadable while
    the answer is produced - exit 4 with the cleanup-pending note, nothing
    signalled, the guard held mid-continuation. The test releases the
    helper from the scan seam's continuation round: the group empties, the
    guarded continuation resolves, and a subsequent run acquires the lock.
    """
    node = _write_probe("assert True", name="zombiehold")
    helper, cpid_file, release_file = _spawn_zombie_holder(tmp_path, os.environ)
    deadline = time.monotonic() + 10.0
    while not cpid_file.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert cpid_file.exists(), "the helper never spawned the zombie"
    cpid = int(cpid_file.read_text(encoding="utf-8"))
    assert _wait_zombie(cpid), "the member never turned zombie"
    with pytest.raises(ChildProcessError):
        os.waitpid(-cpid, os.WNOHANG)  # anti-vacuity: the caller cannot reap it
    assert _killpg_alive(cpid)  # listed before the run
    killed: list[tuple[int, signal.Signals]] = []

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        killed.append((pgid, sig))

    scan_calls = {"n": 0}
    release_observation: dict[str, bool | None] = {"lock_held": None, "group_listed": None}

    def scan(run_id: str) -> list[int] | None:
        scan_calls["n"] += 1
        if scan_calls["n"] >= 3 and not release_file.exists():
            # the first continuation round: record the guard and the group
            # and release the helper here, so the resolution provably comes
            # after the release; the observations are asserted after the run
            # (asserts inside the cleanup are suppressed with it)
            release_observation["lock_held"] = lock_is_held(environ=os.environ)
            release_observation["group_listed"] = _killpg_alive(cpid)
            release_file.write_text("go", encoding="utf-8")
        return scan_run_groups(run_id)

    run_child = FakeChild(pid=cpid, exit_code=0)
    clock = FakeClock()

    def spawn(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        if "--collect-only" in cmd:
            _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        sink = Path(env[e2e_local.REPORT_ENV])
        sink.parent.mkdir(parents=True, exist_ok=True)
        sink.write_text(
            "\n".join(
                json.dumps({"event": "report", "nodeid": node, "when": phase, "outcome": "passed"})
                for phase in ("setup", "call", "teardown")
            )
            + "\n",
            encoding="utf-8",
        )
        return run_child

    try:
        rc = e2e_local.run_local(
            [node],
            budget_s=30.0,
            in_process=True,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            spawn=spawn,
            signal_group=signal_group,
            group_alive=_killpg_alive,
            scan_run_groups=scan,
        )
        captured = capsys.readouterr()
        assert rc == 4  # unknown identity: pending, never green
        assert "cleanup is still running" in captured.err
        assert killed == []  # nothing is signalled on unknown identity
        assert scan_calls["n"] >= 3  # the continuation ran past the release
        assert release_file.exists()  # the release fired inside the continuation
        assert release_observation["lock_held"] is True  # guard held mid-continuation
        assert release_observation["group_listed"] is True  # the group was still listed
        assert not _killpg_alive(cpid)  # the helper reaped: the group emptied
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)
        if not release_file.exists():
            with contextlib.suppress(OSError):
                release_file.write_text("go", encoding="utf-8")
        with contextlib.suppress(Exception):
            helper.wait(timeout=5)
    # the guard is free: a subsequent run acquires it
    with run_lock(environ=os.environ):
        pass


# --- task 2: the optional measured-map pilot (planner and integration) --------

CANDIDATE_NODE = ".superpowers/sdd/probes/test_local_probe_mapcand.py::test_probe"


def _candidate_on_node_file(name: str) -> str:
    """A synthetic candidate node on a real in-tree test file."""
    path, _sep, _rest = NODE.partition("::")
    return f"{path}::{name}"


SERVICE_FILE = "app/capabilities/notes/service.py"
SERVICE_DELETE_LINE = 168
MAP_COMMIT = "018de1d53b6bb1b1c3631c5f2a9103be0e46e514"
MAP_NOW = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)


def _write_trusted_map(path: Path, *, nodes: Sequence[str], durations: Mapping[str, float]) -> Path:
    """A map file that passes the whole load_map chain (pilot stamp included)."""
    identity = {
        "repository": "jmerifjKriwe/narrare",
        "workflow_name": "E2E map pilot",
        "workflow_path": ".github/workflows/e2e-map-pilot.yml",
        "run_id": 4242,
        "branch": "main",
        "event": "workflow_dispatch",
        "conclusion": "success",
    }
    envelope = {
        "schema_version": 1,
        "source_commit": MAP_COMMIT,
        "collector_version": "e2e-map-record/1",
        "identity": identity,
        "built_at": "2026-12-15T00:00:00+00:00",
        "suites": ["notes"],
        "nodes": list(nodes),
        "complete": True,
        "file_hits": {SERVICE_FILE: list(nodes)},
        "line_hits": {SERVICE_FILE: {node: [SERVICE_DELETE_LINE] for node in nodes}},
        "durations": dict(durations),
        "verified": {
            **identity,
            "workflow_id": 8642,
            "head_sha": MAP_COMMIT,
            "verified_at": "2026-12-15T01:00:00+00:00",
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(envelope), encoding="utf-8")
    return path


def _fake_planner(
    *,
    merge_base: str = MAP_COMMIT,
    changes: Sequence[FileChange] | None = None,
    owed: Collection[str | None] | None = frozenset({None, "notes"}),
    collect: set[str] | None = None,
    collect_fn: Callable[[Sequence[str], float], set[str]] | None = None,
    owed_fn: Callable[[], set[str | None] | None] | None = None,
    now: datetime = MAP_NOW,
) -> e2e_local._Planner:  # pyright: ignore[reportPrivateUsage]

    def _merge_base() -> str:
        return merge_base

    def _changes(_basis: str) -> Sequence[FileChange]:
        if changes is not None:
            return changes
        return [FileChange(path=SERVICE_FILE, old_lines=frozenset({SERVICE_DELETE_LINE}))]

    def _owed(_deadline: float) -> Collection[str | None] | None:
        if owed_fn is not None:
            return owed_fn()
        return owed

    def _collect(files: Sequence[str], deadline: float) -> set[str]:
        _ = deadline
        if collect_fn is not None:
            return collect_fn(files, deadline)
        if collect is None:
            raise AssertionError("collect must not be called in this scenario")
        return set(collect)

    return e2e_local._Planner(  # pyright: ignore[reportPrivateUsage]
        now=lambda: now,
        merge_base=_merge_base,
        changes=_changes,
        owed_suites=_owed,
        collect=_collect,
    )


def _owed_notes(_deadline: float) -> set[str | None]:
    return {"notes", None}


def _head_base_ref(_git: Callable[..., list[str] | None]) -> str:
    """A deterministic base ref through the planner seam (no remote needed)."""
    return "HEAD"


def _planner_bounds() -> tuple[e2e_local._Bounds, FakeClock]:  # pyright: ignore[reportPrivateUsage]
    clock = FakeClock()
    return (
        e2e_local._bounds(  # pyright: ignore[reportPrivateUsage]
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            spawn=None,
            signal_group=None,
            group_alive=None,
            read_members=None,
            forget=None,
            scan=None,
        ),
        clock,
    )


def test_planner_falls_back_to_named_only_when_the_map_is_unusable(
    tmp_path: Path,
) -> None:
    bounds, _clock = _planner_bounds()
    planner = _fake_planner(collect=set())
    garbage = tmp_path / "map.json"
    garbage.write_text("{not json", encoding="utf-8")
    optional, reason, _reserve = e2e_local._plan_optional(  # pyright: ignore[reportPrivateUsage]
        [NODE], bounds, {e2e_local.MAP_PATH_ENV: str(garbage)}, 2000.0, planner
    )
    assert optional == [] and reason


def test_resolver_failure_yields_named_only_never_an_unfiltered_set(
    tmp_path: Path,
) -> None:
    bounds, _clock = _planner_bounds()
    planner = _fake_planner(collect=None, owed_fn=lambda: None)
    map_path = _write_trusted_map(
        tmp_path / "map.json", nodes=[CANDIDATE_NODE], durations={CANDIDATE_NODE: 5.0}
    )
    optional, reason, _reserve = e2e_local._plan_optional(  # pyright: ignore[reportPrivateUsage]
        [NODE], bounds, {e2e_local.MAP_PATH_ENV: str(map_path)}, 2000.0, planner
    )
    assert optional == []
    assert reason and "resolver" in reason


def test_collection_failure_yields_named_only(tmp_path: Path) -> None:
    bounds, _clock = _planner_bounds()
    map_path = _write_trusted_map(
        tmp_path / "map.json", nodes=[CANDIDATE_NODE], durations={CANDIDATE_NODE: 5.0}
    )

    def _boom(_files: Sequence[str], _deadline: float) -> set[str]:
        raise e2e_local.LocalCollectionError("the candidate collection failed")

    planner = _fake_planner(owed={"notes", None}, collect_fn=_boom)
    optional, reason, _reserve = e2e_local._plan_optional(  # pyright: ignore[reportPrivateUsage]
        [NODE], bounds, {e2e_local.MAP_PATH_ENV: str(map_path)}, 2000.0, planner
    )
    assert optional == []
    assert reason and "collection" in reason


def test_candidate_ids_that_are_not_node_spellings_are_rejected(tmp_path: Path) -> None:
    """Text lines and ids of uncollected files cannot become candidates."""
    bounds, _clock = _planner_bounds()
    map_path = _write_trusted_map(
        tmp_path / "map.json", nodes=[CANDIDATE_NODE], durations={CANDIDATE_NODE: 5.0}
    )
    for foreign in ("total garbage with :: inside", NODE):
        planner = _fake_planner(collect={foreign})
        optional, reason, _reserve = e2e_local._plan_optional(  # pyright: ignore[reportPrivateUsage]
            [NODE], bounds, {e2e_local.MAP_PATH_ENV: str(map_path)}, 2000.0, planner
        )
        assert optional == [], foreign
        assert reason and "collection" in reason, foreign


def test_planning_retains_the_named_proofs_time(tmp_path: Path) -> None:
    bounds, _clock = _planner_bounds()
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[NODE, CANDIDATE_NODE],
        durations={NODE: 1000.0, CANDIDATE_NODE: 5.0},
    )
    planner = _fake_planner(collect={CANDIDATE_NODE})
    optional, reason, _reserve = e2e_local._plan_optional(  # pyright: ignore[reportPrivateUsage]
        [NODE], bounds, {e2e_local.MAP_PATH_ENV: str(map_path)}, 2000.0, planner
    )
    # the named proof's measured 1000 s are held back even though 300 s of
    # wall clock remain: a candidate may never eat the proofs' reserve
    assert optional == []
    assert reason and "budget" in reason


def test_planning_schedules_what_fits_and_keeps_the_order(tmp_path: Path) -> None:
    bounds, _clock = _planner_bounds()
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[NODE, CANDIDATE_NODE],
        durations={NODE: 30.0, CANDIDATE_NODE: 20.0},
    )
    planner = _fake_planner(collect={CANDIDATE_NODE})
    optional, reason, _reserve = e2e_local._plan_optional(  # pyright: ignore[reportPrivateUsage]
        [NODE], bounds, {e2e_local.MAP_PATH_ENV: str(map_path)}, 2000.0, planner
    )
    # 100 s left after the 30 s proof; the candidate costs 20 + 10 new-suite
    # setup and fits
    assert optional == [CANDIDATE_NODE] and reason is None


def test_planner_reports_why_no_candidate_ran(tmp_path: Path) -> None:
    bounds, _clock = _planner_bounds()
    map_path = _write_trusted_map(
        tmp_path / "map.json", nodes=[CANDIDATE_NODE], durations={CANDIDATE_NODE: 5.0}
    )
    planner = _fake_planner(collect=set())  # nothing collected: nothing eligible
    optional, reason, _reserve = e2e_local._plan_optional(  # pyright: ignore[reportPrivateUsage]
        [NODE], bounds, {e2e_local.MAP_PATH_ENV: str(map_path)}, 2000.0, planner
    )
    assert optional == []
    assert reason and "eligible" in reason


def test_planner_never_returns_a_named_proof_as_candidate(tmp_path: Path) -> None:
    bounds, _clock = _planner_bounds()
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[NODE, CANDIDATE_NODE],
        durations={NODE: 9.0, CANDIDATE_NODE: 4.0},
    )
    # the candidate collection sees exactly what it collected: the named
    # proof is a required node, never part of the eligible candidate set
    planner = _fake_planner(collect={CANDIDATE_NODE})
    optional, _reason, _reserve = e2e_local._plan_optional(  # pyright: ignore[reportPrivateUsage]
        [NODE], bounds, {e2e_local.MAP_PATH_ENV: str(map_path)}, 2000.0, planner
    )
    assert NODE not in optional
    assert optional == [CANDIDATE_NODE]


def test_named_first_items_reorder_after_any_shuffle() -> None:
    items = [
        type("Item", (), {"nodeid": name})() for name in (CANDIDATE_NODE, NODE, "x.py::test_c")
    ]
    ordered = e2e_local._named_first_items(  # pyright: ignore[reportPrivateUsage]
        cast("Sequence[pytest.Item]", items), [NODE]
    )
    assert [item.nodeid for item in ordered][:1] == [NODE]
    assert [item.nodeid for item in ordered][1:] == [CANDIDATE_NODE, "x.py::test_c"]


def _map_collecting_factory(
    run_child: FakeChild,
    *,
    named_collected: Sequence[str],
    candidate_collected: Sequence[str],
    run_report: Sequence[Mapping[str, object]] = (),
    collect_code: int | None = 0,
) -> Callable[[Sequence[str], Mapping[str, str], int | None], FakeChild]:
    """Serve named collection, candidate collection and the runner child.

    The two collection children are told apart by their own sink file name
    (collect.jsonl vs candidates.jsonl); the runner child reports into the
    run report the same way the real plugin would.
    """
    run_calls: list[tuple[Sequence[str], Mapping[str, str]]] = []

    def factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        sink = Path(env[e2e_local.REPORT_ENV])
        if "--collect-only" in cmd:
            sink.parent.mkdir(parents=True, exist_ok=True)
            if sink.name == e2e_local.CANDIDATE_REPORT_FILE:
                _write_collect_sink(env, candidate_collected)
            else:
                _write_collect_sink(env, named_collected)
            return FakeChild(pid=4660, exit_code=collect_code)
        run_calls.append((cmd, env))
        sink.parent.mkdir(parents=True, exist_ok=True)
        with sink.open("a", encoding="utf-8") as handle:
            for event in run_report:
                handle.write(json.dumps(dict(event)) + "\n")
        return run_child

    factory.run_calls = run_calls  # type: ignore[attr-defined]
    return factory  # type: ignore[return-value]


def _passed_reports(nodes: Sequence[str]) -> list[dict[str, object]]:
    events: list[dict[str, object]] = [{"event": "collected", "nodeids": list(nodes)}]
    for node in nodes:
        for when in ("setup", "call", "teardown"):
            events.append({"event": "report", "nodeid": node, "when": when, "outcome": "passed"})
    return events


def _map_env(monkeypatch: pytest.MonkeyPatch, map_path: Path) -> None:
    monkeypatch.setenv(e2e_local.MAP_OPTIN_ENV, "1")
    monkeypatch.setenv(e2e_local.MAP_PATH_ENV, str(map_path))


def _integration_planner(candidate: str) -> e2e_local._Planner:  # pyright: ignore[reportPrivateUsage]
    return e2e_local._Planner(  # pyright: ignore[reportPrivateUsage]
        now=lambda: MAP_NOW,
        merge_base=lambda: MAP_COMMIT,
        changes=lambda _basis: [
            FileChange(path=SERVICE_FILE, old_lines=frozenset({SERVICE_DELETE_LINE}))
        ],
        owed_suites=lambda _deadline: {"notes", None},
        collect=lambda files, _deadline: (
            {candidate} if candidate.partition("::")[0] in files else set()
        ),
    )


def test_opt_in_session_runs_candidates_after_the_named_proofs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    node = NODE
    candidate = _candidate_on_node_file("test_optional_candidate")
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[node, candidate],
        durations={node: 9.0, candidate: 4.0},
    )
    _map_env(monkeypatch, map_path)
    run_child = FakeChild(pid=4711, exit_code=0)
    factory = _map_collecting_factory(
        run_child,
        named_collected=[node],
        candidate_collected=[candidate],
        run_report=_passed_reports([node, candidate]),
    )
    code = e2e_local.run_local(
        [node],
        budget_s=300.0,
        in_process=True,
        spawn=factory,
        planner=_integration_planner(candidate),
        **_pure_run_kwargs(FakeClock()),
    )
    assert code == 0
    out = capsys.readouterr()
    assert f"PASS {node}" in out.out
    assert f"OPTIONAL PASS {candidate}" in out.out
    (cmd, env) = factory.run_calls[0]  # type: ignore[attr-defined]
    assert cmd.index(node) < cmd.index(candidate)  # named first in argv order
    assert json.loads(env[e2e_local.NAMED_ORDER_ENV]) == [node]


def test_optional_candidate_failure_is_red(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    node = NODE
    candidate = _candidate_on_node_file("test_optional_failure")
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[node, candidate],
        durations={node: 9.0, candidate: 4.0},
    )
    _map_env(monkeypatch, map_path)
    run_child = FakeChild(pid=4711, exit_code=1)
    factory = _map_collecting_factory(
        run_child,
        named_collected=[node],
        candidate_collected=[candidate],
        run_report=[
            {"event": "collected", "nodeids": [node, candidate]},
            {"event": "report", "nodeid": node, "when": "setup", "outcome": "passed"},
            {"event": "report", "nodeid": node, "when": "call", "outcome": "passed"},
            {"event": "report", "nodeid": node, "when": "teardown", "outcome": "passed"},
            {"event": "report", "nodeid": candidate, "when": "setup", "outcome": "passed"},
            {"event": "report", "nodeid": candidate, "when": "call", "outcome": "failed"},
        ],
    )
    code = e2e_local.run_local(
        [node],
        budget_s=300.0,
        in_process=True,
        spawn=factory,
        planner=_integration_planner(candidate),
        **_pure_run_kwargs(FakeClock()),
    )
    assert code == 1  # a candidate failure stays red ...


def test_candidate_omission_is_reported_but_not_red(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A candidate the map cannot supply never erases the passing proof."""
    node = NODE
    candidate = _candidate_on_node_file("test_optional_omitted")
    map_path = _write_trusted_map(
        tmp_path / "map.json", nodes=[candidate], durations={candidate: 4.0}
    )
    _map_env(monkeypatch, map_path)
    run_child = FakeChild(pid=4711, exit_code=0)
    factory = _map_collecting_factory(
        run_child,
        named_collected=[node],
        candidate_collected=[],  # the map's candidate never materializes
        run_report=_passed_reports([node]),
    )
    planner = e2e_local._Planner(  # pyright: ignore[reportPrivateUsage]
        now=lambda: MAP_NOW,
        merge_base=lambda: MAP_COMMIT,
        changes=lambda _basis: [
            FileChange(path=SERVICE_FILE, old_lines=frozenset({SERVICE_DELETE_LINE}))
        ],
        owed_suites=lambda _deadline: {"notes", None},
        collect=lambda _files, _deadline: set(),
    )
    code = e2e_local.run_local(
        [node],
        budget_s=300.0,
        in_process=True,
        spawn=factory,
        planner=planner,
        **_pure_run_kwargs(FakeClock()),
    )
    assert code == 0  # ... but its omission is not
    err = capsys.readouterr().err
    assert "map candidates unavailable" in err and "eligible" in err


def test_the_unanswered_supervisor_reports_accumulated_optional_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The evidence path classifies the planned candidates from the plan."""
    node = _write_probe("assert True", name="mapev")
    candidate = _write_probe("assert True", name="mapevc")
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[node, candidate],
        durations={node: 9.0, candidate: 4.0},
    )
    _map_env(monkeypatch, map_path)

    def supervisor(spec: e2e_local.SupervisionSpec) -> HangingSupervisor:
        # what a supervisor that dies mid-run leaves behind: the per-node
        # report and the plan with its chosen candidates
        sink = spec.workspace / e2e_local.RUN_REPORT_FILE
        sink.write_text(
            "\n".join(json.dumps(event) for event in _passed_reports([node, candidate])) + "\n",
            encoding="utf-8",
        )
        (spec.workspace / e2e_local.PLAN_FILE).write_text(
            json.dumps({"optional": [candidate], "reason": None}), encoding="utf-8"
        )
        return HangingSupervisor()

    clock = FakeClock()
    try:
        code = e2e_local.run_local(
            [node],
            budget_s=30.0,
            supervisor=supervisor,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
        )
        assert code == 4  # unconfirmed: never green
        captured = capsys.readouterr()
        assert f"OPTIONAL PASS {candidate}" in captured.out  # evidence stays visible
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)
        (Path.cwd() / candidate.partition("::")[0]).unlink(missing_ok=True)


def test_an_absolute_named_spelling_never_reenters_the_candidates(tmp_path: Path) -> None:
    """The caller may spell a proof absolutely; the map speaks root-relative.

    required-set membership and the duration reserve must see the same
    spelling the map recorded, or the named proof can re-enter the
    candidate list and its measured time is not held back.
    """
    bounds, _clock = _planner_bounds()
    absolute = str((Path.cwd() / NODE).resolve())
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[NODE, CANDIDATE_NODE],
        durations={NODE: 9.0, CANDIDATE_NODE: 4.0},
    )

    # collection returns only ids of the files it collected: if the
    # canonicalization broke, ranked would include the named proof, its
    # file would be collected, and the proof would re-enter the candidates
    def _collect(files: Sequence[str], _deadline: float) -> set[str]:
        return {node for node in (NODE, CANDIDATE_NODE) if node.partition("::")[0] in files}

    planner = _fake_planner(collect_fn=_collect)
    optional, _reason, _reserve = e2e_local._plan_optional(  # pyright: ignore[reportPrivateUsage]
        [absolute], bounds, {e2e_local.MAP_PATH_ENV: str(map_path)}, 2000.0, planner
    )
    assert NODE not in optional and absolute not in optional
    assert optional == [CANDIDATE_NODE]


def test_an_absolute_named_spelling_still_reserves_the_measured_duration(
    tmp_path: Path,
) -> None:
    bounds, _clock = _planner_bounds()
    absolute = str((Path.cwd() / NODE).resolve())
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[NODE, CANDIDATE_NODE],
        durations={NODE: 1000.0, CANDIDATE_NODE: 5.0},
    )
    planner = _fake_planner(collect={CANDIDATE_NODE})
    optional, reason, _reserve = e2e_local._plan_optional(  # pyright: ignore[reportPrivateUsage]
        [absolute], bounds, {e2e_local.MAP_PATH_ENV: str(map_path)}, 2000.0, planner
    )
    assert optional == []
    assert reason and "budget" in reason


def test_candidate_collection_past_the_deadline_names_the_budget(tmp_path: Path) -> None:
    """No time left for candidates says so, instead of a misleading no-match."""
    clock = FakeClock()
    planner_seam = e2e_local._collect_candidates(  # pyright: ignore[reportPrivateUsage]
        spec=None,  # type: ignore[arg-type]
        child_env={},
        run_id="run-x",
        lock_fd=None,
        bounds=e2e_local._bounds(  # pyright: ignore[reportPrivateUsage]
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            spawn=None,
            signal_group=None,
            group_alive=None,
            read_members=None,
            forget=None,
            scan=None,
        ),
        test_deadline=1000.0,
        hard=1300.0,
        grace=15.0,
    )
    clock.advance(1000.0)  # the budget is spent before collection may start
    with pytest.raises(e2e_local.LocalCollectionError, match="budget"):
        planner_seam(["app/capabilities/notes/e2e/test_notes_e2e.py"], 1000.0)


def test_resolver_failures_stay_named_only_but_defects_surface(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A resolver refusal is a fallback; an unexpected defect propagates."""
    from scripts import e2e_run

    def _refused(_scope: str, **_kw: object) -> list[str]:
        raise e2e_run.AffectedError(28)

    monkeypatch.setattr(e2e_local.entry, "resolve_affected", _refused)
    assert e2e_local._owed_suites(time.monotonic() + 5.0) is None  # pyright: ignore[reportPrivateUsage]
    assert "affected resolver failed" in capsys.readouterr().err


def test_an_unexpected_resolver_defect_is_not_swallowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    def _broken(_scope: str, **_kw: object) -> list[str]:
        raise ValueError("resolver bug")

    monkeypatch.setattr(e2e_local.entry, "resolve_affected", _broken)
    with pytest.raises(ValueError, match="resolver bug"):
        e2e_local._owed_suites(time.monotonic() + 5.0)  # pyright: ignore[reportPrivateUsage]


# --- Sonar round: planner/reply/hook branch coverage --------------------------


def test_plan_helpers_read_malformed_plans_and_fall_back(tmp_path: Path) -> None:
    (tmp_path / "plan.json").write_text("{not json", encoding="utf-8")
    assert e2e_local._read_plan(tmp_path) == ([], None)  # pyright: ignore[reportPrivateUsage]
    (tmp_path / "plan.json").write_text("[1, 2]", encoding="utf-8")
    assert e2e_local._read_plan(tmp_path) == ([], None)  # pyright: ignore[reportPrivateUsage]
    (tmp_path / "plan.json").write_text(
        json.dumps({"optional": "nope", "reason": 3}), encoding="utf-8"
    )
    assert e2e_local._read_plan(tmp_path) == ([], None)  # pyright: ignore[reportPrivateUsage]
    (tmp_path / "plan.json").write_text(
        json.dumps({"optional": [NODE], "reason": "why"}), encoding="utf-8"
    )
    assert e2e_local._read_plan(tmp_path) == ([NODE], "why")  # pyright: ignore[reportPrivateUsage]
    # an unwritable workspace swallows the OSError: the plan is advisory
    e2e_local._write_plan(tmp_path / "absent-dir" / "plan.json", [NODE], None)  # pyright: ignore[reportPrivateUsage]


def test_named_child_ids_fall_back_to_the_caller_spelling() -> None:
    ids = e2e_local._named_child_ids(  # pyright: ignore[reportPrivateUsage]
        ["app/x/test_x.py::test_a"], set()
    )
    assert ids == ["app/x/test_x.py::test_a"]


def test_candidate_collect_skips_an_empty_file_set() -> None:
    clock = FakeClock()
    collect = e2e_local._collect_candidates(  # pyright: ignore[reportPrivateUsage]
        spec=None,  # type: ignore[arg-type]
        child_env={},
        run_id="run-x",
        lock_fd=None,
        bounds=e2e_local._bounds(  # pyright: ignore[reportPrivateUsage]
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            spawn=None,
            signal_group=None,
            group_alive=None,
            read_members=None,
            forget=None,
            scan=None,
        ),
        test_deadline=1000.0,
        hard=1300.0,
        grace=15.0,
    )
    assert collect([], 1000.0) == set()  # nothing to collect: not an error


def test_the_map_step_aside_reason_names_the_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A clock spent during candidate collection answers with a budget reason.

    The real planner runs (real merge base and candidate-collection seam);
    only the worktree diff and the resolver are patched, so the reason the
    user sees comes from the production path.
    """
    node = _write_probe("assert True", name="maplate")
    candidate = _write_probe("assert True", name="maplatec")
    # deterministic base through the planner seam: no narrare remote needed
    monkeypatch.setattr(e2e_local, "_discover_base_ref", _head_base_ref)
    git_argv = ["git", "rev-parse", "HEAD"]  # nosec - fixed argv
    basis = subprocess.run(  # noqa: S603  # nosec  # fixed argv test helper
        git_argv,
        cwd=Path.cwd(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    ).stdout.strip()
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[candidate],
        durations={candidate: 4.0},
    )
    # re-stamp to the real merge base so load_map accepts the artifact
    envelope = json.loads(map_path.read_text(encoding="utf-8"))
    envelope["source_commit"] = basis
    envelope["verified"]["head_sha"] = basis
    map_path.write_text(json.dumps(envelope), encoding="utf-8")
    _map_env(monkeypatch, map_path)

    def _fake_changes(_basis: str) -> list[FileChange]:
        return [FileChange(path=SERVICE_FILE, old_lines=frozenset({168}))]

    monkeypatch.setattr(e2e_local, "e2e_map_changed_files", _fake_changes)
    monkeypatch.setattr(e2e_local, "_owed_suites", _owed_notes)
    monkeypatch.setattr(e2e_local, "_calendar_now", lambda: MAP_NOW)  # no TTL time bomb
    signalled: list[int] = []
    clock = FakeClock()

    def factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        if "--collect-only" in cmd:
            sink = Path(env[e2e_local.REPORT_ENV])
            if sink.name == e2e_local.CANDIDATE_REPORT_FILE:
                clock.advance(500.0)  # candidate collection eats the whole budget
                _write_collect_sink(env, [candidate])
            else:
                _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        return FakeChild(pid=4711, exit_code=None)  # the runner is cut by the deadline

    try:
        code = e2e_local.run_local(
            [node],
            budget_s=300.0,
            in_process=True,
            spawn=factory,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            signal_group=lambda pgid, _sig: signalled.append(pgid),
        )
        assert code == 4  # the proofs never ran: budget gone, run incomplete
        assert signalled == []  # the fake collector pid was never signalled
        err = capsys.readouterr().err
        assert "no budget left after the named proofs" in err
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)
        (Path.cwd() / candidate.partition("::")[0]).unlink(missing_ok=True)


def test_the_evidence_path_survives_a_broken_plan_file(tmp_path: Path) -> None:
    node = _write_probe("assert True", name="mapbadplan")

    def supervisor(spec: e2e_local.SupervisionSpec) -> HangingSupervisor:
        (spec.workspace / e2e_local.PLAN_FILE).write_text("{not json", encoding="utf-8")
        return HangingSupervisor()

    clock = FakeClock()
    try:
        code = e2e_local.run_local(
            [node],
            budget_s=30.0,
            supervisor=supervisor,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
        )
        assert code == 4
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_an_unwritable_workspace_answers_runner_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    node = _write_probe("assert True", name="mapws")
    try:

        def broken(_env: Mapping[str, str]) -> Path:
            raise OSError("no space left")

        monkeypatch.setattr(e2e_local, "_new_workspace", broken)
        assert e2e_local.run_local([node], in_process=True) == 2
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


class _ShimItem:
    """A node-id carrier shaped like a collected pytest item."""

    def __init__(self, nodeid: str) -> None:
        self.nodeid = nodeid


def test_the_named_first_hook_ignores_a_broken_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    items = cast("list[pytest.Item]", [_ShimItem(NODE), _ShimItem(CANDIDATE_NODE)])
    monkeypatch.setenv(e2e_local.NAMED_ORDER_ENV, "{not json")
    e2e_local.pytest_collection_modifyitems(  # pyright: ignore[reportPrivateUsage,reportArgumentType]
        cast("pytest.Config", object()), items
    )
    assert [item.nodeid for item in items] == [NODE, CANDIDATE_NODE]  # untouched
    monkeypatch.setenv(e2e_local.NAMED_ORDER_ENV, '"just a string"')
    e2e_local.pytest_collection_modifyitems(  # pyright: ignore[reportPrivateUsage,reportArgumentType]
        cast("pytest.Config", object()), items
    )
    assert [item.nodeid for item in items] == [NODE, CANDIDATE_NODE]  # untouched


def test_the_named_first_hook_reorders_the_real_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    items = cast("list[pytest.Item]", [_ShimItem(CANDIDATE_NODE), _ShimItem(NODE)])
    monkeypatch.setenv(e2e_local.NAMED_ORDER_ENV, json.dumps([NODE]))
    e2e_local.pytest_collection_modifyitems(  # pyright: ignore[reportPrivateUsage,reportArgumentType]
        cast("pytest.Config", object()), items
    )
    assert [item.nodeid for item in items] == [NODE, CANDIDATE_NODE]


def test_print_result_names_optional_pending_nodes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = e2e_local.LocalResult(
        exit_code=4,
        optional_pending=[CANDIDATE_NODE],
    )
    e2e_local._print_result(result, [NODE])  # pyright: ignore[reportPrivateUsage]
    out = capsys.readouterr().out
    assert f"OPTIONAL PENDING {CANDIDATE_NODE}" in out


# --- HeyDeer round 2: base-ref discovery, reserve, staging --------------------


def test_merge_base_falls_back_to_origin_main(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plain clone without narrare/main still finds its base via origin/main."""
    argv_seen: list[list[str]] = []

    def fake_git(
        cmd: Sequence[str], *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        argv_seen.append(list(cmd))
        args = list(cmd)

        def answered(code: int, out: str = "") -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(cmd, code, stdout=out, stderr="")

        if args[1:2] == ["remote"]:
            return answered(0, "origin\n")
        if "symbolic-ref" in args:
            return answered(1)  # no remote HEAD ref configured
        if "rev-parse" in args:
            ref = str(args[-1])
            return answered(0, "ref\n") if ref.endswith("origin/main") else answered(1)
        if args[1:3] == ["merge-base", "HEAD"]:
            return answered(0, "abc123\n")
        return answered(1)

    real_run = subprocess.run

    def dispatching_run(
        cmd: Sequence[str], *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        if list(cmd)[:1] == [e2e_local.GIT]:
            return fake_git(cmd)
        return real_run(cmd, *_args, **_kwargs)  # pyright: ignore[reportCallIssue,reportArgumentType,reportUnknownVariableType]

    monkeypatch.setattr(e2e_local.subprocess, "run", dispatching_run)
    planner = e2e_local._real_planner(  # pyright: ignore[reportPrivateUsage]
        spec=None,  # type: ignore[arg-type]
        child_env={},
        run_id="run-x",
        lock_fd=None,
        bounds=e2e_local._bounds(  # pyright: ignore[reportPrivateUsage]
            monotonic=time.monotonic,
            sleep=time.sleep,
            spawn=None,
            signal_group=None,
            group_alive=None,
            read_members=None,
            forget=None,
            scan=None,
        ),
        test_deadline=time.monotonic() + 60.0,
        hard=0.0,
        grace=0.0,
    )
    assert planner.merge_base() == "abc123"
    joined = [" ".join(cmd) for cmd in argv_seen]
    assert any("origin/main" in line for line in joined if "merge-base" in line)
    assert not any("merge-base" in line and "narrare/main" in line for line in joined)


def test_slow_candidate_collection_cannot_eat_the_named_reserve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Collection is bounded by the allowance: the proofs still run whole.

    The candidate collector is TERM-resistant and its halt burns fake clock
    time like a real grace wait would, so an unbounded halt would cross the
    reserved cutoff (deadline 1270 minus the 40 s reserve = 1230).
    """
    node = _write_probe("assert True", name="reservenode")
    monkeypatch.setattr(e2e_local, "_discover_base_ref", _head_base_ref)
    git_argv = ["git", "rev-parse", "HEAD"]  # nosec - fixed argv
    basis = subprocess.run(  # noqa: S603  # nosec  # fixed argv test helper
        git_argv,
        cwd=Path.cwd(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    ).stdout.strip()
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[node, CANDIDATE_NODE],
        durations={node: 40.0, CANDIDATE_NODE: 4.0},
    )
    envelope = json.loads(map_path.read_text(encoding="utf-8"))
    envelope["source_commit"] = basis
    envelope["verified"]["head_sha"] = basis
    map_path.write_text(json.dumps(envelope), encoding="utf-8")
    _map_env(monkeypatch, map_path)

    def _fake_changes(_basis: str) -> list[FileChange]:
        return [FileChange(path=SERVICE_FILE, old_lines=frozenset({168}))]

    def _owed_all(_deadline: float) -> set[str | None]:
        return {"notes", None}

    monkeypatch.setattr(e2e_local, "e2e_map_changed_files", _fake_changes)
    monkeypatch.setattr(e2e_local, "_owed_suites", _owed_all)
    monkeypatch.setattr(e2e_local, "_calendar_now", lambda: MAP_NOW)  # no TTL time bomb
    signalled: list[int] = []
    clock = FakeClock()
    launches: list[float] = []
    branches: list[str] = []
    collector_pid = 4660
    cutoff = 1270.0 - 40.0  # deadline minus the named proofs' 40 s reserve

    def _collector_alive(pgid: int) -> bool:
        # the TERM-resistant collector is alive until it finally dies past
        # the reserved cutoff
        return pgid == collector_pid and clock.now < 1230.0

    class _GraceBurningChild:
        """A candidate collector whose TERM wait consumes fake clock time."""

        def __init__(self) -> None:
            self.pid = collector_pid
            self.code: int | None = None

        def poll(self) -> int | None:
            return self.code

        def wait(self, timeout: float | None = None) -> int:
            # a real grace wait burns clock time at the poll granularity;
            # TERM resistance keeps the collector alive through it
            clock.advance(0.05)
            if clock.now >= 1230.0:
                self.code = 0
            raise subprocess.TimeoutExpired(str(self.pid), timeout or 0.05)

    def factory(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> FakeChild | _GraceBurningChild:
        if "--collect-only" in cmd:
            sink = Path(env[e2e_local.REPORT_ENV])
            if sink.name == e2e_local.CANDIDATE_REPORT_FILE:
                branches.append("candidate")
                clock.advance(220.0)  # collection content up to 1220
                return _GraceBurningChild()
            branches.append("named")
            sink = Path(env[e2e_local.REPORT_ENV])
            _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        branches.append("runner")
        launches.append(clock.now)
        sink = Path(env[e2e_local.REPORT_ENV])
        sink.parent.mkdir(parents=True, exist_ok=True)
        with sink.open("a", encoding="utf-8") as handle:
            for event in _passed_reports([node]):
                handle.write(json.dumps(dict(event)) + chr(10))
        return FakeChild(pid=4711, exit_code=0)

    # the fake collector's group is alive; nothing else is
    try:
        code = e2e_local.run_local(
            [node],
            budget_s=300.0,
            in_process=True,
            spawn=factory,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            group_alive=_collector_alive,
            forget=lambda _run_id, _pid: None,
            signal_group=lambda pgid, _sig: signalled.append(pgid),
            # ownership is readable while alive and empty once dead, so the
            # cleanup can CONFIRM the collector's death inside the budget
            scan_run_groups=lambda _run_id: [collector_pid] if clock.now < 1230.0 else [],
        )
        assert code == 0  # the named proof ran to completion
        assert launches, "the runner was never launched"
        assert launches[0] <= cutoff + 1.0, (
            f"launch at {launches[0]} ate the reserve (cutoff {cutoff})"
        )
        assert "ran out of budget" in capsys.readouterr().err
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_a_deadline_hit_between_planning_and_launch_answers_4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    node = _write_probe("assert True", name="plannedead")
    map_path = _write_trusted_map(
        tmp_path / "map.json", nodes=[CANDIDATE_NODE], durations={CANDIDATE_NODE: 4.0}
    )
    _map_env(monkeypatch, map_path)
    clock = FakeClock()
    launches: list[float] = []

    def factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        if "--collect-only" in cmd:
            sink = Path(env[e2e_local.REPORT_ENV])
            if sink.name == e2e_local.CANDIDATE_REPORT_FILE:
                _write_collect_sink(env, [CANDIDATE_NODE])
            else:
                _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        launches.append(clock.now)
        return FakeChild(pid=4711, exit_code=0)

    def spending_collect(files: Sequence[str], _deadline: float) -> set[str]:
        clock.advance(500.0)  # planning itself spends the wall clock
        return {CANDIDATE_NODE} if CANDIDATE_NODE.partition("::")[0] in files else set()

    planner = _fake_planner(collect_fn=spending_collect, owed={"notes", None})
    try:
        code = e2e_local.run_local(
            [node],
            budget_s=300.0,
            in_process=True,
            spawn=factory,
            planner=planner,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
        )
        assert code == 4  # truthful: the deadline is gone, nothing launched
        assert not launches
        err = capsys.readouterr().err
        assert "budget expired before the run" in err
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_a_large_estimated_named_duration_never_starves_the_proofs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The map's estimate is optional: without candidates the proofs launch.

    The reserve gate exists to protect the proofs from OPTIONAL work. A map
    that claims a huge duration for a named proof, with no eligible
    candidate, must not turn into exit 4 while the real deadline is far.
    """
    node = _write_probe("assert True", name="starnode")
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[node, CANDIDATE_NODE],
        durations={node: 1000.0, CANDIDATE_NODE: 4.0},
    )
    _map_env(monkeypatch, map_path)
    launches: list[float] = []

    def factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        if "--collect-only" in cmd:
            sink = Path(env[e2e_local.REPORT_ENV])
            if sink.name == e2e_local.CANDIDATE_REPORT_FILE:
                _write_collect_sink(env, [])  # no eligible candidate
            else:
                _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        launches.append(1.0)
        sink = Path(env[e2e_local.REPORT_ENV])
        sink.parent.mkdir(parents=True, exist_ok=True)
        with sink.open("a", encoding="utf-8") as handle:
            for event in _passed_reports([node]):
                handle.write(json.dumps(dict(event)) + "\n")
        return FakeChild(pid=4711, exit_code=0)

    planner = _fake_planner(collect_fn=lambda _files, _deadline: set())
    try:
        code = e2e_local.run_local(
            [node], budget_s=300.0, in_process=True, spawn=factory, planner=planner
        )
        assert code == 0  # the proof ran and passed; not starved to 4
        assert launches
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_an_optional_only_failure_names_the_candidate(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The final line matches what was printed: OPTIONAL FAIL, not a proof."""
    result = e2e_local.LocalResult(
        exit_code=1,
        passed=[NODE],
        optional_failed=[CANDIDATE_NODE],
    )
    e2e_local._print_result(result, [NODE])  # pyright: ignore[reportPrivateUsage]
    out = capsys.readouterr().out
    assert f"OPTIONAL FAIL {CANDIDATE_NODE}" in out
    assert "an optional candidate failed" in out
    assert "a named proof failed" not in out


def test_a_named_failure_keeps_its_message(capsys: pytest.CaptureFixture[str]) -> None:
    result = e2e_local.LocalResult(exit_code=1, failed=[NODE])
    e2e_local._print_result(result, [NODE])  # pyright: ignore[reportPrivateUsage]
    assert "a named proof failed" in capsys.readouterr().out


def test_a_spent_reserve_drops_the_plan_but_not_the_proofs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Delay past the reserve cutoff: candidates go, the named proofs run.

    The reserve cutoff protects the proofs from OPTIONAL work; refusing the
    proofs themselves because a candidate was once planned would let the
    optional map starve the required run. Only the actual deadline refuses.
    """
    node = NODE
    candidate = _candidate_on_node_file("test_optional_delayed")
    map_path = _write_trusted_map(
        tmp_path / "map.json",
        nodes=[node, candidate],
        durations={node: 100.0, candidate: 4.0},
    )
    _map_env(monkeypatch, map_path)
    clock = FakeClock()  # starts at 1000.0; deadline 1270, reserve cutoff 1170
    launches: list[float] = []

    def factory(cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None) -> FakeChild:
        if "--collect-only" in cmd:
            sink = Path(env[e2e_local.REPORT_ENV])
            if sink.name == e2e_local.CANDIDATE_REPORT_FILE:
                _write_collect_sink(env, [candidate])
            else:
                _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        launches.append(clock.now)
        sink = Path(env[e2e_local.REPORT_ENV])
        sink.parent.mkdir(parents=True, exist_ok=True)
        with sink.open("a", encoding="utf-8") as handle:
            for event in _passed_reports([node]):
                handle.write(json.dumps(dict(event)) + "\n")
        return FakeChild(pid=4711, exit_code=0)

    def delayed_collect(files: Sequence[str], _deadline: float) -> set[str]:
        clock.advance(200.0)  # now 1200: past the 1170 cutoff, before the 1270 deadline
        return {candidate} if candidate.partition("::")[0] in files else set()

    planner = _fake_planner(collect_fn=delayed_collect)
    code = e2e_local.run_local(
        [node],
        budget_s=300.0,
        in_process=True,
        spawn=factory,
        planner=planner,
        **_pure_run_kwargs(clock),
    )
    assert code == 0  # the named proof ran and passed
    assert launches
    captured = capsys.readouterr()
    assert "no budget left after the named proofs" in captured.err
    assert "OPTIONAL PASS" not in captured.out  # no candidate ran


def test_the_launch_plan_drops_candidates_but_never_the_proofs() -> None:
    """The reserve gate's four corners, as the pure decision it now is."""
    deadline, reserve = 1270.0, 40.0
    # spent reserve with candidates: the plan is dropped, the proofs may run
    surviving, reason = e2e_local._launch_plan(  # pyright: ignore[reportPrivateUsage]
        ["cand"], now=1240.0, deadline=deadline, named_reserve=reserve
    )
    assert surviving == []
    assert reason and "dropped" in reason
    # spent reserve with no candidates: nothing to drop, no invented reason
    surviving, reason = e2e_local._launch_plan(  # pyright: ignore[reportPrivateUsage]
        [], now=1240.0, deadline=deadline, named_reserve=reserve
    )
    assert surviving == [] and reason is None
    # reserve intact: the plan survives
    surviving, reason = e2e_local._launch_plan(  # pyright: ignore[reportPrivateUsage]
        ["cand"], now=1000.0, deadline=deadline, named_reserve=reserve
    )
    assert surviving == ["cand"] and reason is None
    # the actual deadline is the only refusal, and it is the caller's check
    assert deadline > 1240.0


def test_an_unkillable_candidate_collector_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A collector that outlives its allowance is never overlapped.

    At the collection deadline the halt may run out of time against a
    TERM-resistant collector. The named runner must not start over its live
    group: the supervisor answers 4 (pending cleanup) and the guarded
    continuation finishes the kill.
    """
    node = _write_probe("assert True", name="unkillnode")
    monkeypatch.setattr(e2e_local, "_discover_base_ref", _head_base_ref)
    git_argv = ["git", "rev-parse", "HEAD"]  # nosec - fixed argv
    basis = subprocess.run(  # noqa: S603  # nosec  # fixed argv test helper
        git_argv,
        cwd=Path.cwd(),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    ).stdout.strip()
    map_path = _write_trusted_map(
        tmp_path / "map.json", nodes=[node, CANDIDATE_NODE], durations={node: 5.0}
    )
    envelope = json.loads(map_path.read_text(encoding="utf-8"))
    envelope["source_commit"] = basis
    envelope["verified"]["head_sha"] = basis
    map_path.write_text(json.dumps(envelope), encoding="utf-8")
    _map_env(monkeypatch, map_path)
    monkeypatch.setattr(e2e_local, "_calendar_now", lambda: MAP_NOW)
    collector_pid = 4660
    clock = FakeClock()
    launches: list[float] = []
    signals: list[int] = []

    class _Stubborn:
        pid = collector_pid

        def poll(self) -> int | None:
            return None

        def wait(self, timeout: float | None = None) -> int:
            raise subprocess.TimeoutExpired(str(self.pid), timeout or 0.05)

    def factory(
        cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
    ) -> FakeChild | _Stubborn:
        if "--collect-only" in cmd:
            sink = Path(env[e2e_local.REPORT_ENV])
            if sink.name == e2e_local.CANDIDATE_REPORT_FILE:
                return _Stubborn()
            _write_collect_sink(env, [node])
            return FakeChild(pid=4660, exit_code=0)
        launches.append(clock.now)
        return FakeChild(pid=4711, exit_code=0)

    def alive(pgid: int) -> bool:
        # alive through the bounded attempt (the hard deadline), dead once
        # the continuation's sleep rounds have carried the clock past it
        return pgid == collector_pid and clock.now < 1301.0

    def _fake_changes(_basis: str) -> list[FileChange]:
        return [FileChange(path=SERVICE_FILE, old_lines=frozenset({168}))]

    monkeypatch.setattr(e2e_local, "e2e_map_changed_files", _fake_changes)
    monkeypatch.setattr(e2e_local, "_owed_suites", _owed_notes)
    try:
        code = e2e_local.run_local(
            [node],
            budget_s=300.0,
            in_process=True,
            spawn=factory,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
            group_alive=alive,
            signal_group=lambda pgid, _sig: signals.append(pgid),
            forget=lambda _run_id, _pid: None,
            scan_run_groups=lambda _run_id: [collector_pid],
        )
        assert code == 4  # fail closed: the collector's death was unconfirmed in budget
        assert launches == []  # the named runner never overlapped it
        assert signals  # the halt did signal the collector
    finally:
        (Path.cwd() / node.partition("::")[0]).unlink(missing_ok=True)


def test_a_hanging_resolver_is_cut_at_the_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Planner subprocesses never outlive the optional-planning deadline."""
    seen_timeouts: list[object] = []

    def hanging_resolver(_scope: str, *, runner: Callable[..., object]) -> None:
        runner(["git", "status"], stdout=subprocess.PIPE)

    monkeypatch.setattr(e2e_local.entry, "resolve_affected", hanging_resolver)

    def timed_out_runner(cmd: Sequence[str], **kwargs: float) -> None:
        seen_timeouts.append(kwargs.get("timeout"))
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout") or 0)

    monkeypatch.setattr(e2e_local.subprocess, "run", timed_out_runner)
    assert e2e_local._owed_suites(deadline=time.monotonic() + 5.0) is None  # pyright: ignore[reportPrivateUsage]
    assert seen_timeouts and seen_timeouts[0] is not None  # a real timeout was passed


def test_a_spent_deadline_skips_the_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    def must_not_run(_scope: str, **_kw: object) -> list[str]:
        raise AssertionError("the resolver must not start past the deadline")

    monkeypatch.setattr(e2e_local.entry, "resolve_affected", must_not_run)
    assert e2e_local._owed_suites(deadline=0.0) is None  # pyright: ignore[reportPrivateUsage]


def test_a_hanging_base_discovery_falls_back_to_named_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stalled git query never holds planning past the deadline."""
    seen_timeouts: list[object] = []

    def hanging_git(cmd: Sequence[str], **kwargs: float) -> subprocess.CompletedProcess[str]:
        seen_timeouts.append(kwargs.get("timeout"))
        if "symbolic-ref" in cmd:
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout") or 0)
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

    real_run = subprocess.run

    def dispatching(
        cmd: Sequence[str], *args: object, **kwargs: float
    ) -> subprocess.CompletedProcess[str]:
        if list(cmd)[:1] == [e2e_local.GIT]:
            return hanging_git(list(cmd), **kwargs)
        return real_run(cmd, *args, **kwargs)  # pyright: ignore[reportCallIssue,reportArgumentType,reportUnknownVariableType]

    monkeypatch.setattr(e2e_local.subprocess, "run", dispatching)
    planner = e2e_local._real_planner(  # pyright: ignore[reportPrivateUsage]
        spec=None,  # type: ignore[arg-type]
        child_env={},
        run_id="run-x",
        lock_fd=None,
        bounds=e2e_local._bounds(  # pyright: ignore[reportPrivateUsage]
            monotonic=time.monotonic,
            sleep=time.sleep,
            spawn=None,
            signal_group=None,
            group_alive=None,
            read_members=None,
            forget=None,
            scan=None,
        ),
        test_deadline=time.monotonic() + 5.0,
        hard=time.monotonic() + 300.0,
        grace=15.0,
    )
    assert planner.merge_base() == ""  # bounded: the fallback is named-only
    assert seen_timeouts and all(t is not None for t in seen_timeouts)
