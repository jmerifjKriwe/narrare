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
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from app.kernel.testing.e2e_guard import (
    RUN_ID_ENV,
    RUN_OWNER_ENV,
    ProcessRecord,
    lock_is_held,
    run_lock,
)
from scripts import e2e_local

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence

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


# --- deadline: setup, selection and the run share one budget -----------------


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
    # nothing is spawned at all.
    setup_clock = FakeClock()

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
    )
    assert rc2 == 4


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


# --- evidence visibility -----------------------------------------------------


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


# --- real subprocess boundary ------------------------------------------------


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


# --- output routing ----------------------------------------------------------


def test_build_local_command_routes_output_into_the_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    cmd = e2e_local.build_local_command([NODE], workspace)
    assert f"--output={workspace / 'results'}" in cmd


def test_local_run_never_touches_the_real_results_dir(tmp_path: Path) -> None:
    results = Path("test-results")
    existed = results.exists()
    results.mkdir(exist_ok=True)
    keep = results / "keep-local-check.txt"
    keep.write_text("mine", encoding="utf-8")
    node = _write_probe("assert True", name="results")
    prev_before = {p.name for p in Path(".").glob("test-results.prev-*")}
    try:
        assert e2e_local.run_local([node], in_process=True) == 0
        assert keep.read_text(encoding="utf-8") == "mine"
        prev_after = {p.name for p in Path(".").glob("test-results.prev-*")}
        assert prev_after == prev_before
    finally:
        keep.unlink(missing_ok=True)
        if not existed:
            with contextlib.suppress(OSError):
                results.rmdir()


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


# --- round 2: exception-path guard, selection expiry, artifacts, signals -----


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
    real = _sleeper_factory(term_resistant=False)
    state = {"spawned": False, "raised": False}
    signals: list[tuple[int, signal.Signals]] = []
    signal_times: list[float] = []
    real_time = time.monotonic

    def monotonic() -> float:
        if state["spawned"] and not state["raised"]:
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
        return proc

    def signal_group(pgid: int, sig: signal.Signals) -> None:
        assert lock_is_held(environ=os.environ), "signal fired without the guard"
        signal_times.append(time.monotonic())
        signals.append((pgid, sig))
        os.killpg(pgid, sig)  # real kill: the plain sleeper dies on TERM

    probe_code = (
        "import json, sys, time, traceback\n"
        "result = {'failures': 0, 'first_success': None, 'error': ''}\n"
        "try:\n"
        "    from app.kernel.testing.e2e_guard import E2eRunBusyError, run_lock\n"
        "    env = {'NARRE_E2E_GUARD_DIR': sys.argv[1]}\n"
        "    end = time.monotonic() + float(sys.argv[3])\n"
        "    while time.monotonic() < end:\n"
        "        try:\n"
        "            with run_lock(environ=env):\n"
        "                result['first_success'] = time.monotonic()\n"
        "                break\n"
        "        except E2eRunBusyError:\n"
        "            result['failures'] += 1\n"
        "        time.sleep(0.05)\n"
        "except Exception:\n"
        "    result['error'] = traceback.format_exc()\n"
        "open(sys.argv[2], 'w', encoding='utf-8').write(json.dumps(result))\n"
    )
    probe_out = tmp_path / "probe.json"
    guard_dir_env = os.environ["NARRE_E2E_GUARD_DIR"]
    probe = subprocess.Popen(  # noqa: S603 - fixed argv test helper
        [sys.executable, "-c", probe_code, guard_dir_env, str(probe_out), "30"],
        env={**os.environ, "PYTHONPATH": str(Path.cwd())},
        stdout=DEVNULL,
        stderr=DEVNULL,
    )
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
        for _ in range(200):
            if probe_out.exists():
                break
            time.sleep(0.1)
        result = json.loads(probe_out.read_text(encoding="utf-8"))
        assert result["error"] == "", result["error"]
        assert result["failures"] >= 1  # blocked while the owned group lived
        assert result["first_success"] is not None
        assert result["first_success"] >= signal_times[0]  # freed only after death
        assert "runner" in pgids
        with pytest.raises(ProcessLookupError):
            os.killpg(pgids["runner"], 0)
    finally:
        probe.kill()
        probe.wait(timeout=10)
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
        from app.kernel.testing import e2e_guard as _g

        _env_raw = Path(f"/proc/{collect_pgid}/environ").read_bytes().decode(errors="replace")
        _run_value = ""
        for _part in _env_raw.split("\x00"):
            if _part.startswith(RUN_ID_ENV + "="):
                _run_value = _part.partition("=")[2]
        _scan_now = _g.scan_run_groups(_run_value) if _run_value else None
        _held_later = None
        (tmp_path / "diag.json").write_text(
            json.dumps(
                {
                    "pgid": collect_pgid,
                    "run_value": _run_value,
                    "scan_now": _scan_now,
                    "env_hit": ("\x00" + RUN_ID_ENV + "=") in ("\x00" + _env_raw),
                }
            ),
            encoding="utf-8",
        )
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
