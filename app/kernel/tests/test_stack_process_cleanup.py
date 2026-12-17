"""The stack's teardown owns exactly the process group it spawned.

``start_new_session=True`` puts every spawned server — and everything it
forks — into its own process group. Teardown must signal that group, and only
that group. ``pnpm`` exits as soon as Vite takes over, so waiting for the
leader is not enough: the group is what keeps the port (#449). The second
test is the other half of "only its own": a neighbouring group must survive.
"""

import signal
import subprocess
import sys
import time
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest

from app.kernel.testing import stack
from app.kernel.testing.e2e_guard import read_records

if TYPE_CHECKING:
    from pathlib import Path

_CHILD = "import time; time.sleep(60)"

# A child that ignores the graceful signal, so teardown must reach SIGKILL. It
# writes a readiness file only after the handler is installed: sending SIGTERM
# to a not-yet-started interpreter would kill it on the default disposition and
# never exercise the escalation.
_STUBBORN_CHILD = (
    "import pathlib, signal, time\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "pathlib.Path({ready!r}).write_text('ready')\n"
    "time.sleep(60)\n"
)


def _spawn_with_child(child_script: str = _CHILD) -> tuple[subprocess.Popen[bytes], int]:
    """A leader that forks one child into its group and exits at once.

    Self-cleaning: if the leader never reports its child, teardown ends the
    leader's group here instead of leaving the test's own process behind.
    """
    script = (
        "import subprocess, sys\n"
        f"child = subprocess.Popen([sys.executable, '-c', {child_script!r}],"
        " stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "print(child.pid, flush=True)\n"
    )
    leader = subprocess.Popen(  # noqa: S603  fixed argument list, this interpreter
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        assert leader.stdout is not None
        child_pid = int(leader.stdout.readline())
        leader.wait(timeout=10)
    except BaseException:
        stack._stop(leader)  # pyright: ignore[reportPrivateUsage]
        if leader.stdout is not None:
            leader.stdout.close()
        raise
    leader.stdout.close()
    return leader, child_pid


def _spawn_ignoring_term(tmp_path: Path) -> tuple[subprocess.Popen[bytes], int]:
    """A leader whose child ignores SIGTERM; return once the handler is live.

    The readiness file only appears after the handler is installed; until then
    a SIGTERM would kill the child on the default disposition and hide the
    escalation. Self-cleaning: a child that never signals readiness has its
    leader's group ended here, so a broken run leaves nothing behind.
    """
    ready = tmp_path / "stubborn-ready"
    leader, child_pid = _spawn_with_child(_STUBBORN_CHILD.format(ready=str(ready)))
    deadline = time.monotonic() + 10
    try:
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready.exists(), "the stubborn child never installed its SIGTERM handler"
    except BaseException:
        stack._stop(leader)  # pyright: ignore[reportPrivateUsage]
        raise
    return leader, child_pid


def _alive(pid: int) -> bool:
    """Whether ``pid`` is a live (non-zombie) process."""
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii") as stat:
            state = stat.read().split(") ", 1)[1].split(" ", 1)[0]
    except FileNotFoundError:
        return False
    return state != "Z"


def _wait_dead(pid: int, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


class _FakeProcess:
    """A spawned-server stand-in: only the attributes ``stack`` touches."""

    def __init__(self, pid: int) -> None:
        self.pid = pid

    def poll(self) -> int:
        return 0

    def wait(self, timeout: float | None = None) -> int:
        return 0


def _install_fake_popen(monkeypatch: pytest.MonkeyPatch, pid: int) -> None:
    """Replace ``subprocess.Popen`` in ``stack`` with a fake returning ``pid``."""

    def _popen(*args: Any, **kwargs: Any) -> _FakeProcess:
        return _FakeProcess(pid)

    monkeypatch.setattr(stack.subprocess, "Popen", _popen)


def _close_log_file(proc: Any) -> None:
    log_file = getattr(proc, "_log_file", None)
    if log_file is not None:
        log_file.close()


def test_stop_ends_the_group_after_its_leader_exited() -> None:
    leader, child_pid = _spawn_with_child()
    try:
        assert leader.poll() is not None, "the test's leader did not exit"
        assert _alive(child_pid), "the test's child did not start"
        stack._stop(leader)  # pyright: ignore[reportPrivateUsage]
        assert _wait_dead(child_pid), "teardown left the exited leader's child running"
    finally:
        stack._stop(leader)  # pyright: ignore[reportPrivateUsage]


def test_stop_escalates_to_sigkill_for_a_group_that_ignores_sigterm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The grace is a wait, not a promise: SIGKILL still ends the owned group.

    The leader exits at once, so the surviving child is orphaned and reaped by
    PID 1 / the container's subreaper; ``_group_exists`` goes false only once
    that reap happens. ``SHUTDOWN_TIMEOUT`` is the SIGTERM grace, pinned to 1 s
    so the escalation does not spend the 15 s default; the second, post-SIGKILL
    poll gets the same 1 s deadline, which is ample for the reap.
    """
    monkeypatch.setattr(stack, "SHUTDOWN_TIMEOUT", 1.0)
    leader, child_pid = _spawn_ignoring_term(tmp_path)
    try:
        assert leader.poll() is not None, "the test's leader did not exit"
        assert _alive(child_pid), "the test's stubborn child did not start"
        stack._stop(leader)  # pyright: ignore[reportPrivateUsage]
        assert _wait_dead(child_pid), "SIGKILL did not end a group that ignored SIGTERM"
        assert not stack._group_exists(leader.pid)  # pyright: ignore[reportPrivateUsage]
    finally:
        stack._stop(leader)  # pyright: ignore[reportPrivateUsage]


def test_stop_leaves_a_foreign_group_running() -> None:
    ours, our_child = _spawn_with_child()
    foreign = subprocess.Popen(  # noqa: S603  fixed argument list, this interpreter
        [sys.executable, "-c", _CHILD],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        stack._stop(ours)  # pyright: ignore[reportPrivateUsage]
        assert _wait_dead(our_child), "teardown left our own child running"
        assert _alive(foreign.pid), "teardown signalled a process group it did not spawn"
    finally:
        stack._stop(ours)  # pyright: ignore[reportPrivateUsage]
        stack._stop(foreign)  # pyright: ignore[reportPrivateUsage]


def test_a_web_server_that_fails_its_health_wait_is_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The spawn site owns the process until the shared slot owns it.

    A Vite that never answers used to be spawned, fail its health wait and be
    dropped on the floor: it was not yet in ``_shared_web``, so nothing alive
    knew it existed and the port stayed bound into the next run (#449).
    """
    spawned = mock.MagicMock()
    stopped: list[Any] = []

    def _fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("the web server never answered")

    def _free(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(stack, "_shared_web", None)
    monkeypatch.setattr(stack, "_wait_for_free_port", _free)
    monkeypatch.setattr(stack, "_spawn_web", lambda: spawned)
    monkeypatch.setattr(stack, "_wait_for", _fail)
    monkeypatch.setattr(stack, "_stop", stopped.append)

    with pytest.raises(RuntimeError, match="never answered"):
        stack._shared_web_process()  # pyright: ignore[reportPrivateUsage]

    assert stopped == [spawned], "a web server that failed startup was not stopped"


def test_spawn_api_records_process_when_run_identity_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[Any] = []
    monkeypatch.setattr(stack, "record_process", recorded.append)
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    _install_fake_popen(monkeypatch, 31337)
    proc = stack._spawn_api({})  # pyright: ignore[reportPrivateUsage]
    try:
        assert len(recorded) == 1
        assert recorded[0].run_id == "4242-1"
        assert recorded[0].owner_pid == 4242
        assert recorded[0].kind == "api" and recorded[0].port == stack.API_PORT
        assert recorded[0].marker == "uvicorn" and recorded[0].pgid == proc.pid
        assert recorded[0].pid == proc.pid == 31337
    finally:
        _close_log_file(proc)


def test_spawn_api_without_identity_records_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[Any] = []
    monkeypatch.setattr(stack, "record_process", recorded.append)
    monkeypatch.delenv("NARRE_E2E_RUN_ID", raising=False)
    monkeypatch.delenv("NARRE_E2E_RUN_OWNER_PID", raising=False)
    _install_fake_popen(monkeypatch, 31338)
    proc = stack._spawn_api({})  # pyright: ignore[reportPrivateUsage]
    try:
        assert recorded == []
    finally:
        _close_log_file(proc)


def test_spawn_api_with_non_int_owner_records_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[Any] = []
    monkeypatch.setattr(stack, "record_process", recorded.append)
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "not-a-pid")
    _install_fake_popen(monkeypatch, 31339)
    proc = stack._spawn_api({})  # pyright: ignore[reportPrivateUsage]
    try:
        assert recorded == []
    finally:
        _close_log_file(proc)


def test_spawn_web_records_process_when_run_identity_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[Any] = []
    monkeypatch.setattr(stack, "record_process", recorded.append)
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")

    def _which(_name: str) -> str:
        return "/fake/pnpm"

    monkeypatch.setattr(stack.shutil, "which", _which)
    _install_fake_popen(monkeypatch, 31340)
    proc = stack._spawn_web()  # pyright: ignore[reportPrivateUsage]
    try:
        assert len(recorded) == 1
        assert recorded[0].run_id == "4242-1"
        assert recorded[0].owner_pid == 4242
        assert recorded[0].kind == "web" and recorded[0].port == stack.WEB_PORT
        assert recorded[0].marker == "vite" and recorded[0].pgid == proc.pid
        assert recorded[0].pid == proc.pid == 31340
    finally:
        _close_log_file(proc)


def test_stop_forgets_record(monkeypatch: pytest.MonkeyPatch) -> None:
    forgotten: list[tuple[str, int]] = []

    def _forget(run_id: str, pid: int) -> None:
        forgotten.append((run_id, pid))

    monkeypatch.setattr(stack, "forget_process", _forget)
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    leader, child_pid = _spawn_with_child()
    try:
        stack._stop(leader)  # pyright: ignore[reportPrivateUsage]
        assert forgotten == [("4242-1", leader.pid)]
        assert _wait_dead(child_pid), "teardown left the exited leader's child running"
    finally:
        stack._stop(leader)  # pyright: ignore[reportPrivateUsage]


def test_run_identity_strips_run_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "  4242-1  ")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    assert stack._run_identity() == ("4242-1", 4242)  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(
    ("run_id", "owner_pid"),
    [("   ", "4242"), ("4242-1", "0"), ("4242-1", "-5"), ("", "4242")],
)
def test_run_identity_rejects_blank_run_id_and_nonpositive_owner(
    monkeypatch: pytest.MonkeyPatch, run_id: str, owner_pid: str
) -> None:
    monkeypatch.setenv("NARRE_E2E_RUN_ID", run_id)
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", owner_pid)
    assert stack._run_identity() is None  # pyright: ignore[reportPrivateUsage]


def test_spawn_records_real_records_and_stop_removes_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unmocked seam: spawn writes real registry files; _stop removes them.

    Only group signalling is stubbed: the fake pids (31401/31402) name no
    process this test spawned, so a real ``killpg`` could signal a stranger's
    group (or hang) on the host. Records stay unmocked — that seam is the point.
    """
    signals: list[tuple[int, signal.Signals]] = []

    def _signal_group(pgid: int, sig: signal.Signals) -> None:
        signals.append((pgid, sig))

    def _group_gone(_pgid: int) -> bool:
        return False

    monkeypatch.setattr(stack, "_signal_group", _signal_group)
    monkeypatch.setattr(stack, "_group_exists", _group_gone)
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path / "guard"))
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    env = {"NARRE_E2E_GUARD_DIR": str(tmp_path / "guard")}
    _install_fake_popen(monkeypatch, 31401)
    proc_api = stack._spawn_api({})  # pyright: ignore[reportPrivateUsage]
    proc_web: Any = None
    try:
        records = read_records(environ=env)
        assert len(records) == 1
        api_record = records[0]
        assert api_record.run_id == "4242-1"
        assert api_record.owner_pid == 4242
        assert api_record.pid == proc_api.pid == 31401
        assert api_record.pgid == 31401
        assert api_record.port == stack.API_PORT
        assert api_record.kind == "api"
        assert api_record.marker == "uvicorn"

        def _which(_name: str) -> str:
            return "/fake/pnpm"

        monkeypatch.setattr(stack.shutil, "which", _which)
        _install_fake_popen(monkeypatch, 31402)
        proc_web = stack._spawn_web()  # pyright: ignore[reportPrivateUsage]
        records = read_records(environ=env)
        assert len(records) == 2
        web_record = next(record for record in records if record.kind == "web")
        assert web_record.run_id == "4242-1"
        assert web_record.owner_pid == 4242
        assert web_record.pid == proc_web.pid == 31402
        assert web_record.pgid == 31402
        assert web_record.port == stack.WEB_PORT
        assert web_record.marker == "vite"

        stack._stop(proc_api)  # pyright: ignore[reportPrivateUsage]
        assert (31401, signal.SIGTERM) in signals
        assert [record.kind for record in read_records(environ=env)] == ["web"]
        stack._stop(proc_web)  # pyright: ignore[reportPrivateUsage]
        assert (31402, signal.SIGTERM) in signals
        assert read_records(environ=env) == []
    finally:
        _close_log_file(proc_api)
        if proc_web is not None:
            _close_log_file(proc_web)


def test_stop_without_identity_creates_and_forgets_no_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unmocked seam: without a run identity nothing is recorded or forgotten.

    Only group signalling is stubbed (fake pid 31403 names no spawned group);
    records stay unmocked — that seam is the point.
    """
    signals: list[tuple[int, signal.Signals]] = []

    def _signal_group(pgid: int, sig: signal.Signals) -> None:
        signals.append((pgid, sig))

    def _group_gone(_pgid: int) -> bool:
        return False

    monkeypatch.setattr(stack, "_signal_group", _signal_group)
    monkeypatch.setattr(stack, "_group_exists", _group_gone)
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path / "guard"))
    monkeypatch.delenv("NARRE_E2E_RUN_ID", raising=False)
    monkeypatch.delenv("NARRE_E2E_RUN_OWNER_PID", raising=False)
    env = {"NARRE_E2E_GUARD_DIR": str(tmp_path / "guard")}
    records_dir = tmp_path / "guard" / "records"
    _install_fake_popen(monkeypatch, 31403)
    proc = stack._spawn_api({})  # pyright: ignore[reportPrivateUsage]
    try:
        assert read_records(environ=env) == []
        assert not records_dir.exists() or list(records_dir.iterdir()) == []
        stack._stop(proc)  # pyright: ignore[reportPrivateUsage]
        assert (31403, signal.SIGTERM) in signals
        assert read_records(environ=env) == []
        assert not records_dir.exists() or list(records_dir.iterdir()) == []
    finally:
        _close_log_file(proc)


def test_spawn_api_record_failure_stops_server_and_reraises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed record must not leak the just-spawned server."""
    signals: list[tuple[int, signal.Signals]] = []

    def _signal_group(pgid: int, sig: signal.Signals) -> None:
        signals.append((pgid, sig))

    def _gone(_pgid: int) -> bool:
        return False

    def _boom(_record: stack.ProcessRecord) -> None:
        raise RuntimeError("record boom")

    monkeypatch.setattr(stack, "_signal_group", _signal_group)
    monkeypatch.setattr(stack, "_group_exists", _gone)

    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path / "guard"))
    monkeypatch.setattr(stack, "record_process", _boom)
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    _install_fake_popen(monkeypatch, 31341)

    with pytest.raises(RuntimeError, match="record boom"):
        stack._spawn_api({})  # pyright: ignore[reportPrivateUsage]

    assert signals == [(31341, signal.SIGTERM)]


def test_spawn_web_record_failure_stops_server_and_reraises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed record must not leak the just-spawned dev server."""
    signals: list[tuple[int, signal.Signals]] = []

    def _signal_group(pgid: int, sig: signal.Signals) -> None:
        signals.append((pgid, sig))

    def _gone(_pgid: int) -> bool:
        return False

    def _boom(_record: stack.ProcessRecord) -> None:
        raise RuntimeError("record boom")

    def _which(_name: str) -> str:
        return "/fake/pnpm"

    monkeypatch.setattr(stack, "_signal_group", _signal_group)
    monkeypatch.setattr(stack, "_group_exists", _gone)

    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path / "guard"))
    monkeypatch.setattr(stack, "record_process", _boom)
    monkeypatch.setattr(stack.shutil, "which", _which)
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    _install_fake_popen(monkeypatch, 31342)

    with pytest.raises(RuntimeError, match="record boom"):
        stack._spawn_web()  # pyright: ignore[reportPrivateUsage]

    assert signals == [(31342, signal.SIGTERM)]


def test_spawn_environments_carry_run_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spawn envs name the run explicitly, even over a caller extra."""
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-9")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")

    api_env = stack._environment("db", {"NARRE_E2E_RUN_ID": "bogus"})  # pyright: ignore[reportPrivateUsage]
    assert api_env["NARRE_E2E_RUN_ID"] == "4242-9"
    assert api_env["NARRE_E2E_RUN_OWNER_PID"] == "4242"

    web_env = stack._web_environment()  # pyright: ignore[reportPrivateUsage]
    assert web_env["NARRE_E2E_RUN_ID"] == "4242-9"
    assert web_env["NARRE_E2E_RUN_OWNER_PID"] == "4242"


def test_spawn_api_records_path_is_a_file_reraises_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real record/forget: a records file masks nothing; cleanup still signals."""
    guard = tmp_path / "guard"
    guard.mkdir()
    guard.chmod(0o700)
    (guard / "records").write_text("not a dir", encoding="utf-8")
    signals: list[tuple[int, signal.Signals]] = []

    def _signal_group(pgid: int, sig: signal.Signals) -> None:
        signals.append((pgid, sig))

    def _gone(_pgid: int) -> bool:
        return False

    monkeypatch.setattr(stack, "_signal_group", _signal_group)
    monkeypatch.setattr(stack, "_group_exists", _gone)
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(guard))
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    _install_fake_popen(monkeypatch, 31343)

    with pytest.raises(RuntimeError, match="not a directory"):
        stack._spawn_api({})  # pyright: ignore[reportPrivateUsage]

    assert signals == [(31343, signal.SIGTERM)]


def test_spawn_api_symlinked_records_leaves_victim_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real record/forget: a symlinked records dir is refused end to end."""
    guard = tmp_path / "guard"
    guard.mkdir()
    guard.chmod(0o700)
    victim = tmp_path / "victim"
    victim.mkdir()
    planted = victim / "4242-1-31344.json"
    planted.write_text("keep me", encoding="utf-8")
    (guard / "records").symlink_to(victim, target_is_directory=True)
    signals: list[tuple[int, signal.Signals]] = []

    def _signal_group(pgid: int, sig: signal.Signals) -> None:
        signals.append((pgid, sig))

    def _gone(_pgid: int) -> bool:
        return False

    monkeypatch.setattr(stack, "_signal_group", _signal_group)
    monkeypatch.setattr(stack, "_group_exists", _gone)
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(guard))
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    _install_fake_popen(monkeypatch, 31344)

    with pytest.raises(RuntimeError, match="symlink"):
        stack._spawn_api({})  # pyright: ignore[reportPrivateUsage]

    assert signals == [(31344, signal.SIGTERM)]
    assert planted.read_text(encoding="utf-8") == "keep me"


def test_spawn_api_symlinked_record_destination_leaves_victim_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A planted symlink at the record destination is refused, never written."""
    guard = tmp_path / "guard"
    records = guard / "records"
    records.mkdir(parents=True)
    guard.chmod(0o700)
    records.chmod(0o700)
    victim = tmp_path / "victim.json"
    victim.write_text("keep me", encoding="utf-8")
    (records / "4242-1-31345.json").symlink_to(victim)
    signals: list[tuple[int, signal.Signals]] = []

    def _signal_group(pgid: int, sig: signal.Signals) -> None:
        signals.append((pgid, sig))

    def _gone(_pgid: int) -> bool:
        return False

    monkeypatch.setattr(stack, "_signal_group", _signal_group)
    monkeypatch.setattr(stack, "_group_exists", _gone)
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(guard))
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    _install_fake_popen(monkeypatch, 31345)

    with pytest.raises(OSError):
        stack._spawn_api({})  # pyright: ignore[reportPrivateUsage]

    assert signals == [(31345, signal.SIGTERM)]
    assert victim.read_text(encoding="utf-8") == "keep me"


@pytest.mark.parametrize("leader_alive", [True, False], ids=["leader", "descendant"])
def test_failed_stop_keeps_registry_and_log_until_the_group_is_gone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, leader_alive: bool
) -> None:
    spawned = mock.Mock(spec=subprocess.Popen, pid=31299)
    spawned.poll.return_value = None if leader_alive else 0
    spawned.wait.return_value = 0  # Old code must fail the assertion without hanging.
    spawned._log_file = mock.Mock()
    signal_group = mock.Mock()
    monkeypatch.setattr(stack, "_signal_group", signal_group)
    monkeypatch.setattr(stack, "_group_exists", mock.Mock(return_value=True))
    monkeypatch.setattr(stack, "SHUTDOWN_TIMEOUT", 0.0)
    monkeypatch.setenv("NARRE_E2E_GUARD_DIR", str(tmp_path / "guard"))
    monkeypatch.setenv("NARRE_E2E_RUN_ID", "4242-1")
    monkeypatch.setenv("NARRE_E2E_RUN_OWNER_PID", "4242")
    stack.record_process(stack.ProcessRecord("4242-1", 4242, 31299, 31299, 8000, "api", "uvicorn"))

    with pytest.raises(RuntimeError, match="still running"):
        stack._stop(spawned)  # pyright: ignore[reportPrivateUsage]
    assert signal_group.call_args_list == [
        mock.call(31299, signal.SIGTERM),
        mock.call(31299, signal.SIGKILL),
    ]
    spawned.wait.assert_not_called()
    spawned._log_file.close.assert_not_called()
    assert [record.pid for record in read_records()] == [31299]

    spawned.poll.return_value = 0
    monkeypatch.setattr(stack, "_group_exists", mock.Mock(return_value=False))
    stack._stop(spawned)  # pyright: ignore[reportPrivateUsage]
    spawned._log_file.close.assert_called_once()
    assert read_records() == []


@pytest.mark.parametrize("web_fails", [False, True], ids=["api-only", "api-and-web"])
def test_failed_api_teardown_still_attempts_web_cleanup(
    monkeypatch: pytest.MonkeyPatch, web_fails: bool
) -> None:
    import app.conftest as root_conftest

    api_failure = RuntimeError("API group still running")
    web_failure = RuntimeError("Vite group still running") if web_fails else None
    stop_api = mock.Mock(side_effect=api_failure)
    stop_web = mock.Mock(side_effect=web_failure)
    monkeypatch.setattr(stack, "stop_capability_stacks", stop_api)
    monkeypatch.setattr(stack, "stop_shared_web", stop_web)

    fixture = root_conftest._stop_the_shared_web  # pyright: ignore[reportPrivateUsage]
    teardown = fixture._fixture_function()  # pyright: ignore[reportPrivateUsage]
    next(teardown)
    with pytest.raises(RuntimeError) as excinfo:
        next(teardown)

    stop_api.assert_called_once_with()
    stop_web.assert_called_once_with()
    if web_failure is None:
        assert excinfo.value is api_failure
    else:
        assert excinfo.value is web_failure
        assert excinfo.value.__context__ is api_failure
