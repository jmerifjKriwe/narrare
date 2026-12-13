"""The local E2E machine guard: one run at a time, its own ports, reaping.

Most tests run against fakes or a throwaway ``XDG_RUNTIME_DIR``. The
real-subprocess tests exist and signal only process groups they spawned
themselves; no test reads the developer's real environment or binds a
stack port beyond an ephemeral probe.
"""

import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from typing import TYPE_CHECKING

import pytest

from app.kernel.testing import e2e_guard
from app.kernel.testing.e2e_guard import (
    E2eRunBusyError,
    ProcessRecord,
    allocate_port_pair,
    forget_process,
    guard_dir,
    new_run_id,
    port_is_free,
    read_records,
    reap_orphaned_stacks,
    record_process,
    run_lock,
)

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return {"XDG_RUNTIME_DIR": str(tmp_path)}


class FakeClock:
    """monotonic/sleep over a counter the test advances by sleeping."""

    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class ReapFakes:
    """Injectable seams for reap_orphaned_stacks; nothing real is signalled."""

    def __init__(
        self,
        *,
        live_owners: set[int] | None = None,
        group_cmdlines: dict[int, list[str]] | None = None,
        alive_groups: set[int] | None = None,
        dies_on_term: bool = True,
        polls_before_death_after_term: int | None = None,
    ) -> None:
        self.live_owners = live_owners or set()
        self.group_cmdlines = group_cmdlines or {}
        self.alive_groups = alive_groups or set()
        self.dies_on_term = dies_on_term
        self.signals: list[tuple[int, signal.Signals]] = []
        self.clock = FakeClock()
        self._polls_before_death_after_term = polls_before_death_after_term
        self._term_poll_budget: int | None = None

    def pid_alive(self, pid: int) -> bool:
        return pid in self.live_owners

    def read_group_cmdlines(self, pgid: int) -> list[str]:
        return list(self.group_cmdlines.get(pgid, []))

    def group_alive(self, pgid: int) -> bool:
        if pgid not in self.alive_groups:
            return False
        if self._term_poll_budget is not None:
            if self._term_poll_budget <= 0:
                self.alive_groups.discard(pgid)
                self._term_poll_budget = None
                return False
            self._term_poll_budget -= 1
        return True

    def kill_group(self, pgid: int, sig: signal.Signals) -> None:
        self.signals.append((pgid, sig))
        if sig == signal.SIGKILL:
            self.alive_groups.discard(pgid)
            self._term_poll_budget = None
        elif sig == signal.SIGTERM:
            if self._polls_before_death_after_term is not None:
                self._term_poll_budget = self._polls_before_death_after_term
            elif self.dies_on_term:
                self.alive_groups.discard(pgid)

    def reap(self, current_run_id: str, env: dict[str, str]) -> int:
        return reap_orphaned_stacks(
            current_run_id,
            environ=env,
            shutdown_timeout=0.2,
            pid_alive=self.pid_alive,
            read_group_cmdlines=self.read_group_cmdlines,
            kill_group=self.kill_group,
            group_alive=self.group_alive,
            monotonic=self.clock.monotonic,
            sleep=self.clock.sleep,
        )


def _record(**overrides: object) -> ProcessRecord:
    fields: dict[str, object] = {
        "run_id": "111-1",
        "owner_pid": 111,
        "pid": 987001,
        "pgid": 987001,
        "port": 8100,
        "kind": "api",
        "marker": "uvicorn",
    }
    fields.update(overrides)
    return ProcessRecord(**fields)  # type: ignore[arg-type]


def test_guard_dir_under_xdg_runtime_dir(env: dict[str, str], tmp_path: Path) -> None:
    assert guard_dir(environ=env) == tmp_path / "narrare-e2e"
    assert guard_dir(environ=env).is_dir()


def test_guard_dir_falls_back_to_tempdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_temp = tmp_path / "fake-temp"
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(fake_temp))
    expected = fake_temp / "narrare-e2e"
    assert guard_dir(environ={}) == expected
    assert guard_dir(environ={"XDG_RUNTIME_DIR": "   "}) == expected


def test_guard_dir_strips_xdg_runtime_dir(tmp_path: Path) -> None:
    assert guard_dir(environ={"XDG_RUNTIME_DIR": f"  {tmp_path}  "}) == tmp_path / "narrare-e2e"


def test_new_run_id_is_owner_prefixed() -> None:
    assert new_run_id(4242, now_ns=123) == "4242-123"
    assert new_run_id(4242, now_ns=0) == "4242-0"
    run_id = new_run_id(4242)
    owner, _, stamp = run_id.partition("-")
    assert owner == "4242"
    assert stamp.isdigit()


def test_run_lock_second_acquire_raises_busy_with_holder(env: dict[str, str]) -> None:
    with run_lock(environ=env), pytest.raises(E2eRunBusyError) as caught, run_lock(environ=env):
        pass
    assert caught.value.holder_pid == os.getpid()
    assert caught.value.holder_started_at


def test_run_lock_can_be_reacquired_after_release(env: dict[str, str]) -> None:
    with run_lock(environ=env):
        pass
    with run_lock(environ=env):
        pass


def test_port_is_free_reports_bound_and_released_ports() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        assert port_is_free(port) is False
    assert port_is_free(port) is True


def test_pid_and_group_helpers_reject_nonpositive_ids() -> None:
    assert e2e_guard._pid_alive(0) is False  # pyright: ignore[reportPrivateUsage]
    assert e2e_guard._pid_alive(-1) is False  # pyright: ignore[reportPrivateUsage]
    assert e2e_guard._group_alive(0) is False  # pyright: ignore[reportPrivateUsage]
    assert e2e_guard._group_alive(-1) is False  # pyright: ignore[reportPrivateUsage]


def test_kill_group_never_signals_nonpositive_pgid(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int]] = []

    def _spy_killpg(pgid: int, sig: int) -> None:
        calls.append((pgid, sig))

    monkeypatch.setattr(os, "killpg", _spy_killpg)
    e2e_guard._kill_group(0, signal.SIGTERM)  # pyright: ignore[reportPrivateUsage]
    e2e_guard._kill_group(-987001, signal.SIGKILL)  # pyright: ignore[reportPrivateUsage]
    assert calls == []


def test_allocate_first_candidate_when_free(env: dict[str, str]) -> None:
    assert allocate_port_pair(2, environ=env, is_free=lambda p: True) == (8000, 3100)


def test_allocate_skips_occupied_candidate(env: dict[str, str]) -> None:
    occupied = {8000, 8010}
    assert allocate_port_pair(2, environ=env, is_free=lambda p: p not in occupied) == (8100, 3200)


def test_allocate_checks_every_reserved_worker_port(env: dict[str, str]) -> None:
    assert allocate_port_pair(2, environ=env, is_free=lambda p: p != 3110) == (8100, 3200)


def test_allocate_worker_count_zero_reserves_only_the_base(env: dict[str, str]) -> None:
    assert allocate_port_pair(0, environ=env, is_free=lambda p: p != 8010) == (8000, 3100)


def test_allocate_explicit_api_wins_and_web_avoids_it(env: dict[str, str]) -> None:
    env2 = {**env, "NARRE_E2E_API_PORT": "3100"}
    assert allocate_port_pair(2, environ=env2, is_free=lambda p: True) == (3100, 3200)


def test_allocate_explicit_web_wins_and_api_avoids_it(env: dict[str, str]) -> None:
    env2 = {**env, "NARRE_E2E_WEB_PORT": "8000"}
    assert allocate_port_pair(2, environ=env2, is_free=lambda p: True) == (8100, 8000)


def test_allocate_both_explicit_pairs_returned_verbatim(env: dict[str, str]) -> None:
    env2 = {**env, "NARRE_E2E_API_PORT": "9100", "NARRE_E2E_WEB_PORT": "4100"}
    assert allocate_port_pair(2, environ=env2, is_free=lambda p: False) == (9100, 4100)


def test_allocate_raises_when_no_candidate_is_free(env: dict[str, str]) -> None:
    with pytest.raises(RuntimeError, match="no free E2E port pair"):
        allocate_port_pair(1, environ=env, is_free=lambda p: False)


def test_record_round_trip_and_forget(env: dict[str, str]) -> None:
    record = _record()
    path = record_process(record, environ=env)
    assert path is not None
    assert path.parent.name == "records"
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "run_id": "111-1",
        "owner_pid": 111,
        "pid": 987001,
        "pgid": 987001,
        "port": 8100,
        "kind": "api",
        "marker": "uvicorn",
    }
    assert read_records(environ=env) == [record]
    forget_process(record.run_id, record.pid, environ=env)
    assert read_records(environ=env) == []
    forget_process(record.run_id, record.pid, environ=env)


def test_read_records_skips_corrupt_and_misshapen_files(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    records_dir = guard_dir(environ=env) / "records"
    (records_dir / "broken-1.json").write_text("{not json", encoding="utf-8")
    (records_dir / "shape-2.json").write_text(json.dumps({"run_id": "2-1"}), encoding="utf-8")
    (records_dir / "list-3.json").write_text(json.dumps(["nope"]), encoding="utf-8")
    (records_dir / "types-4.json").write_text(
        json.dumps(
            {
                "run_id": "4-1",
                "owner_pid": "not-an-int",
                "pid": 4,
                "pgid": 4,
                "port": 8100,
                "kind": "api",
                "marker": "uvicorn",
            }
        ),
        encoding="utf-8",
    )
    assert read_records(environ=env) == [record]


def test_read_records_skips_nonpositive_and_empty_fields(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    base: dict[str, object] = {
        "run_id": "111-1",
        "owner_pid": 111,
        "pid": 987001,
        "pgid": 987001,
        "port": 8100,
        "kind": "api",
        "marker": "uvicorn",
    }
    variants: list[dict[str, object]] = [
        {"owner_pid": 0},
        {"pid": -1},
        {"pgid": 0},
        {"port": 0},
        {"port": -8100},
        {"run_id": ""},
        {"kind": ""},
        {"marker": ""},
    ]
    records_dir = guard_dir(environ=env) / "records"
    for index, override in enumerate(variants):
        (records_dir / f"bad-{index}.json").write_text(
            json.dumps({**base, **override}), encoding="utf-8"
        )
    assert read_records(environ=env) == [record]


def test_read_records_without_records_dir_is_empty(env: dict[str, str]) -> None:
    assert read_records(environ=env) == []


def test_reap_kills_only_dead_owner_matching_records(env: dict[str, str]) -> None:
    orphan = _record()
    live = _record(run_id="222-1", owner_pid=222, pid=987002, pgid=987002, port=8200)
    unrelated = _record(run_id="333-1", owner_pid=333, pid=987003, pgid=987003, port=8300)
    current = _record(run_id="999-1", owner_pid=999, pid=987004, pgid=987004, port=3100)
    for record in (orphan, live, unrelated, current):
        record_process(record, environ=env)
    fakes = ReapFakes(
        live_owners={222},
        group_cmdlines={
            987001: ["node /web/node_modules/.bin/pnpm dev", "uvicorn app.main:app --port 8100"],
            987002: ["uvicorn app.main:app --port 8200"],
            987003: ["/usr/bin/python unrelated"],
            987004: ["uvicorn app.main:app --port 3100"],
        },
        alive_groups={987001, 987002, 987003, 987004},
    )

    terminated = fakes.reap("999-1", env)

    assert terminated == 1
    assert fakes.signals == [(987001, signal.SIGTERM)]
    assert read_records(environ=env) == [live, current]


def test_reap_escalates_to_sigkill_when_group_survives_term(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        group_cmdlines={record.pgid: ["uvicorn app.main:app --port 8100"]},
        alive_groups={record.pgid},
        dies_on_term=False,
    )

    terminated = fakes.reap("999-1", env)

    assert terminated == 1
    assert fakes.signals == [(record.pgid, signal.SIGTERM), (record.pgid, signal.SIGKILL)]
    assert fakes.clock.sleeps
    assert set(fakes.clock.sleeps) == {0.05}
    assert read_records(environ=env) == []


def test_reap_forgets_dead_owner_records_whose_group_is_gone(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(group_cmdlines={record.pgid: ["uvicorn app.main:app --port 8100"]})

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_forgets_api_record_when_port_not_in_cmdline(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        group_cmdlines={record.pgid: ["uvicorn app.main:app --port 1234"]},
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_web_record_needs_marker_only_not_port(env: dict[str, str]) -> None:
    record = _record(kind="web", marker="vite", port=3200)
    record_process(record, environ=env)
    fakes = ReapFakes(
        # Leader cmdline (pnpm) carries no marker; a group member does.
        group_cmdlines={
            record.pgid: [
                "node /usr/bin/pnpm dev",
                "node /web/node_modules/.bin/vite --host 127.0.0.1",
            ]
        },
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 1
    assert fakes.signals == [(record.pgid, signal.SIGTERM)]
    assert read_records(environ=env) == []


def test_reap_empty_marker_record_kills_nothing(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    record = _record(kind="web", marker="", port=3200)

    def _read_records(environ: dict[str, str] | None = None) -> list[ProcessRecord]:
        return [record]

    monkeypatch.setattr(e2e_guard, "read_records", _read_records)
    fakes = ReapFakes(
        group_cmdlines={record.pgid: ["node vite"]},
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []


def test_reap_forgets_record_when_no_group_member_matches(
    env: dict[str, str],
) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        # A matching cmdline in some other group is never scanned for this pgid.
        group_cmdlines={
            record.pgid: ["node /usr/bin/pnpm dev"],
            record.pgid + 1: ["uvicorn app.main:app --port 8100"],
        },
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_forgets_record_when_group_scan_is_empty(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(group_cmdlines={record.pgid: []}, alive_groups={record.pgid})

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_graceful_poll_exit_after_term_without_sigkill(env: dict[str, str]) -> None:
    record = _record(kind="web", marker="vite", port=3200)
    record_process(record, environ=env)
    fakes = ReapFakes(
        group_cmdlines={record.pgid: ["node /web/node_modules/.bin/vite"]},
        alive_groups={record.pgid},
        dies_on_term=False,
        polls_before_death_after_term=2,
    )

    assert fakes.reap("999-1", env) == 1
    assert fakes.signals == [(record.pgid, signal.SIGTERM)]
    assert fakes.clock.sleeps
    assert read_records(environ=env) == []


def test_reap_matches_api_port_on_member_cmdline_not_leader(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        # Marker without the port on one member, both on the same member here.
        group_cmdlines={
            record.pgid: ["uvicorn other --port 9999", "uvicorn app.main:app --port 8100"]
        },
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 1
    assert fakes.signals == [(record.pgid, signal.SIGTERM)]
    assert read_records(environ=env) == []


def test_reap_api_needs_marker_and_port_on_the_same_cmdline(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        # Marker on one member, port on another: neither cmdline matches alone.
        group_cmdlines={record.pgid: ["uvicorn app.main:app", "node --port 8100"]},
        alive_groups={record.pgid},
    )
    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def _proc_alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii") as stat:
            state = stat.read().split(") ", 1)[1].split(" ", 1)[0]
    except FileNotFoundError:
        return False
    return state != "Z"


def _wait_proc_dead(pid: int, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _proc_alive(pid):
            return True
        time.sleep(0.05)
    return False


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=10)
    return proc.pid


def _spawn_wrapper(*, leader_stays: bool) -> tuple[subprocess.Popen[bytes], int]:
    """Session leader spawning a sleep child whose argv carries the marker.

    The marker is built by concatenation, so the leader's own cmdline never
    contains "vite" (the pnpm leader) while the child's does (Vite).
    """
    tail_script = "time.sleep(60)\n" if leader_stays else ""
    script = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)',"
        " 'vi' + 'te'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "print(child.pid, flush=True)\n"
        f"{tail_script}"
    )
    leader = subprocess.Popen(  # noqa: S603 fixed argument list, this interpreter
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        start_new_session=True,
    )
    assert leader.stdout is not None
    child_pid = int(leader.stdout.readline())
    if not leader_stays:
        leader.wait(timeout=10)
    return leader, child_pid


def _kill_recorded_group(pgid: int) -> None:
    with contextlib.suppress(OSError):
        os.killpg(pgid, signal.SIGKILL)


def test_reap_real_group_when_leader_alive_but_child_carries_marker(env: dict[str, str]) -> None:
    leader, child_pid = _spawn_wrapper(leader_stays=True)
    pgid = leader.pid
    try:
        assert _proc_alive(child_pid)
        record = _record(
            owner_pid=_dead_pid(), pid=leader.pid, pgid=pgid, port=3200, kind="web", marker="vite"
        )
        record_process(record, environ=env)
        # Reap the leader promptly when it dies: an unwaited zombie keeps
        # ``killpg(pgid, 0)`` succeeding, so reap would burn its full grace
        # timeout and escalate to SIGKILL instead of exiting gracefully.
        reaper = threading.Thread(target=leader.wait, daemon=True)
        reaper.start()
        terminated = reap_orphaned_stacks("999-1", environ=env, shutdown_timeout=5.0)
        assert terminated == 1
        assert _wait_proc_dead(child_pid)
        assert _wait_proc_dead(leader.pid)
        assert read_records(environ=env) == []
    finally:
        _kill_recorded_group(pgid)
        with contextlib.suppress(subprocess.TimeoutExpired):
            leader.wait(timeout=10)
        if leader.stdout is not None:
            leader.stdout.close()


def test_reap_real_group_when_leader_exited_but_child_remains(env: dict[str, str]) -> None:
    leader, child_pid = _spawn_wrapper(leader_stays=False)
    pgid = leader.pid
    try:
        assert leader.poll() is not None
        assert _proc_alive(child_pid)
        record = _record(
            owner_pid=_dead_pid(), pid=leader.pid, pgid=pgid, port=3200, kind="web", marker="vite"
        )
        record_process(record, environ=env)
        terminated = reap_orphaned_stacks("999-1", environ=env, shutdown_timeout=5.0)
        assert terminated == 1
        assert _wait_proc_dead(child_pid)
        assert read_records(environ=env) == []
    finally:
        _kill_recorded_group(pgid)
        if leader.stdout is not None:
            leader.stdout.close()
