"""The local E2E machine guard: one run at a time, its own ports, reaping.

Most tests run against fakes or a throwaway ``NARRE_E2E_GUARD_DIR``. The
real-subprocess tests exist and signal only process groups they spawned
themselves; no test reads the developer's real environment or binds a
stack port beyond an ephemeral probe.
"""

import contextlib
import errno
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from app.kernel.testing import e2e_guard
from app.kernel.testing.e2e_guard import (
    E2eRunBusyError,
    ProcessRecord,
    allocate_port_pair,
    forget_process,
    guard_dir,
    lock_is_held,
    new_run_id,
    port_is_free,
    read_records,
    reap_orphaned_stacks,
    record_process,
    run_lock,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return {"NARRE_E2E_GUARD_DIR": str(tmp_path)}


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


def _members(run_id: str, *cmdlines: str) -> list[tuple[str, str]]:
    """Group members whose environ carries run_id (the reap identity)."""
    environ = f"NARRE_E2E_RUN_ID={run_id}\x00PATH=/usr/bin\x00"
    return [(cmdline, environ) for cmdline in cmdlines]


class ReapFakes:
    """Injectable seams for reap_orphaned_stacks; nothing real is signalled."""

    def __init__(
        self,
        *,
        live_owners: set[int] | None = None,
        group_members: dict[int, list[tuple[str, str]]] | None = None,
        alive_groups: set[int] | None = None,
        dies_on_term: bool = True,
        polls_before_death_after_term: int | None = None,
        ignores_sigkill: bool = False,
        members_after_term: dict[int, list[tuple[str, str]]] | None = None,
    ) -> None:
        self.live_owners = live_owners or set()
        self.group_members = group_members or {}
        self.alive_groups = alive_groups or set()
        self.dies_on_term = dies_on_term
        self.signals: list[tuple[int, signal.Signals]] = []
        self.clock = FakeClock()
        self._polls_before_death_after_term = polls_before_death_after_term
        self._term_poll_budget: int | None = None
        # A group in uninterruptible sleep survives SIGKILL.
        self.ignores_sigkill = ignores_sigkill
        # What a scan sees once TERM was sent: a reassigned pgid, or a group
        # whose members can no longer be read during the grace window.
        self.members_after_term = members_after_term
        self._signalled = False

    def pid_alive(self, pid: int) -> bool:
        return pid in self.live_owners

    def read_group_members(self, pgid: int) -> list[tuple[str, str]]:
        if self._signalled and self.members_after_term is not None:
            table = self.members_after_term
            return list(table.get(pgid, self.group_members.get(pgid, [])))
        return list(self.group_members.get(pgid, []))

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
        self._signalled = True
        if sig == signal.SIGKILL:
            if not self.ignores_sigkill:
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
            read_group_members=self.read_group_members,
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


def test_guard_dir_under_explicit_env(env: dict[str, str], tmp_path: Path) -> None:
    assert guard_dir(environ=env) == tmp_path
    assert guard_dir(environ=env).is_dir()


def test_guard_dir_falls_back_to_default_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = tmp_path / "narrare-e2e"
    monkeypatch.setattr(e2e_guard, "_default_guard_dir", lambda: expected)
    assert guard_dir(environ={}) == expected
    assert guard_dir(environ={"XDG_RUNTIME_DIR": "   "}) == expected
    assert guard_dir(environ={"NARRE_E2E_GUARD_DIR": "  "}) == expected


def test_guard_dir_ignores_xdg_runtime_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    expected = tmp_path / "shared-default"
    monkeypatch.setattr(e2e_guard, "_default_guard_dir", lambda: expected)
    first = guard_dir(environ={"XDG_RUNTIME_DIR": str(tmp_path / "one")})
    second = guard_dir(environ={"XDG_RUNTIME_DIR": str(tmp_path / "two")})
    assert first == second == expected


def test_guard_dir_ignores_tmpdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    expected = tmp_path / "shared-default"
    monkeypatch.setattr(e2e_guard, "_default_guard_dir", lambda: expected)
    first = guard_dir(environ={"TMPDIR": str(tmp_path / "one")})
    second = guard_dir(environ={"TMPDIR": str(tmp_path / "two")})
    assert first == second == guard_dir(environ={}) == expected


def test_guard_dir_strips_explicit_env(tmp_path: Path) -> None:
    assert guard_dir(environ={"NARRE_E2E_GUARD_DIR": f"  {tmp_path}  "}) == tmp_path


def test_guard_dir_created_with_mode_0700(tmp_path: Path) -> None:
    fresh = tmp_path / "fresh-guard"
    assert guard_dir(environ={"NARRE_E2E_GUARD_DIR": str(fresh)}) == fresh
    assert stat.S_IMODE(fresh.stat().st_mode) == 0o700


def test_guard_dir_symlink_raises(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(RuntimeError, match="symlink"):
        guard_dir(environ={"NARRE_E2E_GUARD_DIR": str(link)})


def test_guard_dir_wrong_uid_raises(env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    guard_dir(environ=env)
    monkeypatch.setattr(e2e_guard, "_current_uid", lambda: (os.getuid() or 0) + 1)
    with pytest.raises(RuntimeError, match="another user"):
        guard_dir(environ=env)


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


def test_lock_is_held_reports_missing_held_and_free(env: dict[str, str]) -> None:
    assert lock_is_held(environ=env) is False
    assert not (guard_dir(environ=env) / "e2e.lock").exists()
    with run_lock(environ=env):
        assert lock_is_held(environ=env) is True
    assert lock_is_held(environ=env) is False


def test_run_lock_symlink_lock_file_raises(env: dict[str, str], tmp_path: Path) -> None:
    guard = guard_dir(environ=env)
    target = tmp_path / "elsewhere.lock"
    target.write_text("", encoding="utf-8")
    (guard / "e2e.lock").symlink_to(target)
    with pytest.raises(RuntimeError, match="not a regular file"), run_lock(environ=env):
        pass


def test_lock_fd_inherited_by_child_survives_parent_release(env: dict[str, str]) -> None:
    """The flock lives on the open file description the child inherits."""
    child: subprocess.Popen[bytes] | None = None
    try:
        with run_lock(environ=env) as lock_fd:
            assert isinstance(lock_fd, int)
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(60)"],
                pass_fds=(lock_fd,),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        with pytest.raises(E2eRunBusyError), run_lock(environ=env):
            pass
        assert lock_is_held(environ=env) is True
    finally:
        if child is not None:
            child.kill()
            child.wait(timeout=10)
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


def test_read_records_skips_symlink_entry(env: dict[str, str], tmp_path: Path) -> None:
    record = _record()
    record_process(record, environ=env)
    target = tmp_path / "linked-target.json"
    target.write_text(
        json.dumps(
            {
                "run_id": "555-1",
                "owner_pid": 555,
                "pid": 555001,
                "pgid": 555001,
                "port": 8500,
                "kind": "web",
                "marker": "vite",
            }
        ),
        encoding="utf-8",
    )
    records_dir = guard_dir(environ=env) / "records"
    (records_dir / "linked-555001.json").symlink_to(target)
    assert read_records(environ=env) == [record]


def test_read_records_skips_foreign_uid_entries(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = guard_dir(environ=env)
    record_process(_record(), environ=env)

    # Bypass the root trust check (its own test pins the raise) to reach
    # the records-level skip: a foreign-owned records dir reads as empty.
    def _guard(environ: Mapping[str, str] | None = None) -> Path:
        return root

    monkeypatch.setattr(e2e_guard, "guard_dir", _guard)
    monkeypatch.setattr(e2e_guard, "_current_uid", lambda: (os.getuid() or 0) + 1)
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
        group_members={
            987001: _members(
                "111-1",
                "node /web/node_modules/.bin/pnpm dev",
                "uvicorn app.main:app --port 8100",
            ),
            987002: _members("222-1", "uvicorn app.main:app --port 8200"),
            987003: _members("333-1", "/usr/bin/python unrelated"),
            987004: _members("999-1", "uvicorn app.main:app --port 3100"),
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
        group_members={record.pgid: _members(record.run_id, "uvicorn app.main:app --port 8100")},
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
    fakes = ReapFakes(
        group_members={record.pgid: _members(record.run_id, "uvicorn app.main:app --port 8100")}
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_forgets_api_record_when_port_not_in_cmdline(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        group_members={record.pgid: _members(record.run_id, "uvicorn app.main:app --port 1234")},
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
        group_members={
            record.pgid: _members(
                record.run_id,
                "node /usr/bin/pnpm dev",
                "node /web/node_modules/.bin/vite --host 127.0.0.1",
            )
        },
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 1
    assert fakes.signals == [(record.pgid, signal.SIGTERM)]
    assert read_records(environ=env) == []


def test_reap_keeps_markerless_record_without_signalling(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    record = _record(kind="web", marker="", port=3200)

    def _read_records(environ: dict[str, str] | None = None) -> list[ProcessRecord]:
        return [record]

    forgotten: list[tuple[str, int]] = []

    def _forget(run_id: str, pid: int, *, environ: dict[str, str] | None = None) -> None:
        forgotten.append((run_id, pid))

    monkeypatch.setattr(e2e_guard, "read_records", _read_records)
    monkeypatch.setattr(e2e_guard, "forget_process", _forget)
    fakes = ReapFakes(
        group_members={record.pgid: _members(record.run_id, "node vite")},
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    # Without a marker the group cannot be told apart from a foreign one: keep the record.
    assert forgotten == []

    # Once the group is gone the record needs no identity: it is forgotten.
    fakes.alive_groups.discard(record.pgid)
    assert fakes.reap("999-1", env) == 0
    assert forgotten == [(record.run_id, record.pid)]


def test_reap_forgets_record_when_no_group_member_matches(
    env: dict[str, str],
) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        # A matching cmdline in some other group is never scanned for this pgid.
        group_members={
            record.pgid: _members(record.run_id, "node /usr/bin/pnpm dev"),
            record.pgid + 1: _members(record.run_id, "uvicorn app.main:app --port 8100"),
        },
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_keeps_record_when_scan_is_unreadable(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(group_members={record.pgid: []}, alive_groups={record.pgid})

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    # An empty scan proves nothing: the record outlives this run.
    assert read_records(environ=env) == [record]


def test_reap_graceful_poll_exit_after_term_without_sigkill(env: dict[str, str]) -> None:
    record = _record(kind="web", marker="vite", port=3200)
    record_process(record, environ=env)
    fakes = ReapFakes(
        group_members={record.pgid: _members(record.run_id, "node /web/node_modules/.bin/vite")},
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
        group_members={
            record.pgid: _members(
                record.run_id,
                "uvicorn other --port 9999",
                "uvicorn app.main:app --port 8100",
            )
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
        group_members={
            record.pgid: _members(record.run_id, "uvicorn app.main:app", "node --port 8100")
        },
        alive_groups={record.pgid},
    )
    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_web_startup_shape_reaps_on_env_run_id_alone(env: dict[str, str]) -> None:
    # pnpm startup window: no member cmdline carries the vite marker yet,
    # but a member's environ carries the run id, and for web that suffices.
    record = _record(kind="web", marker="vite", port=3200)
    record_process(record, environ=env)
    fakes = ReapFakes(
        group_members={record.pgid: _members(record.run_id, "node /usr/bin/pnpm dev")},
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 1
    assert fakes.signals == [(record.pgid, signal.SIGTERM)]
    assert read_records(environ=env) == []


def test_reap_forgets_when_member_env_carries_wrong_run_id(env: dict[str, str]) -> None:
    # Cmdline marker and port both match, but the environ names another run.
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        group_members={record.pgid: _members("777-7", "uvicorn app.main:app --port 8100")},
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_rechecks_identity_before_sigkill(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        group_members={record.pgid: _members(record.run_id, "uvicorn app.main:app --port 8100")},
        alive_groups={record.pgid},
        dies_on_term=False,
        # The pgid is reassigned to another run during the grace window.
        members_after_term={record.pgid: _members("777-7", "uvicorn app.main:app --port 8100")},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == [(record.pgid, signal.SIGTERM)]
    assert read_records(environ=env) == []


def test_reap_keeps_record_when_identity_unreadable_before_sigkill(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        group_members={record.pgid: _members(record.run_id, "uvicorn app.main:app --port 8100")},
        alive_groups={record.pgid},
        dies_on_term=False,
        members_after_term={record.pgid: []},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == [(record.pgid, signal.SIGTERM)]
    assert read_records(environ=env) == [record]


def test_reap_keeps_record_when_group_survives_sigkill(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        group_members={record.pgid: _members(record.run_id, "uvicorn app.main:app --port 8100")},
        alive_groups={record.pgid},
        dies_on_term=False,
        ignores_sigkill=True,
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == [(record.pgid, signal.SIGTERM), (record.pgid, signal.SIGKILL)]
    assert read_records(environ=env) == [record]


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


def _spawn_wrapper(
    *, leader_stays: bool, run_id: str | None = None
) -> tuple[subprocess.Popen[bytes], int]:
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
    leader_env = {**os.environ, "NARRE_E2E_RUN_ID": run_id} if run_id is not None else None
    leader = subprocess.Popen(  # noqa: S603 fixed argument list, this interpreter
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        start_new_session=True,
        env=leader_env,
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
    leader, child_pid = _spawn_wrapper(leader_stays=True, run_id="111-1")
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
    leader, child_pid = _spawn_wrapper(leader_stays=False, run_id="111-1")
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


def test_forget_process_never_unlinks_through_symlinked_records(
    env: dict[str, str], tmp_path: Path
) -> None:
    guard = guard_dir(environ=env)
    victim = tmp_path / "victim"
    victim.mkdir()
    planted = victim / "111-1-987001.json"
    planted.write_text("keep me", encoding="utf-8")
    (guard / "records").symlink_to(victim, target_is_directory=True)

    forget_process("111-1", 987001, environ=env)

    assert planted.read_text(encoding="utf-8") == "keep me"


def test_guard_dir_writable_by_others_rejected(tmp_path: Path) -> None:
    loose = tmp_path / "loose-guard"
    loose.mkdir()
    loose.chmod(0o775)
    with pytest.raises(RuntimeError, match="group/other-writable"):
        guard_dir(environ={"NARRE_E2E_GUARD_DIR": str(loose)})


def test_records_dir_writable_by_others_rejected(env: dict[str, str]) -> None:
    guard_dir(environ=env)
    root = guard_dir(environ=env)
    records = root / "records"
    records.mkdir(exist_ok=True)
    records.chmod(0o775)
    with pytest.raises(RuntimeError, match="group/other-writable"):
        record_process(_record(), environ=env)


def test_default_guard_dir_is_per_uid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(e2e_guard, "_current_uid", lambda: 4242)
    tmp_root = Path("/") / "tmp"
    assert e2e_guard._default_guard_dir() == tmp_root / "narrare-e2e-4242"  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(e2e_guard, "_current_uid", lambda: 7777)
    assert e2e_guard._default_guard_dir() == tmp_root / "narrare-e2e-7777"  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(e2e_guard, "_current_uid", lambda: None)
    assert e2e_guard._default_guard_dir() == tmp_root / "narrare-e2e"  # pyright: ignore[reportPrivateUsage]


def test_record_process_refuses_symlink_destination(env: dict[str, str], tmp_path: Path) -> None:
    root = guard_dir(environ=env)
    records = root / "records"
    records.mkdir(exist_ok=True)
    records.chmod(0o700)
    victim = tmp_path / "victim.json"
    victim.write_text("keep me", encoding="utf-8")
    (records / "111-1-987001.json").symlink_to(victim)

    with pytest.raises(OSError) as caught:
        record_process(_record(), environ=env)

    assert caught.value.errno == errno.ELOOP
    assert victim.read_text(encoding="utf-8") == "keep me"


def test_lock_is_held_unavailable_guard_counts_held(tmp_path: Path) -> None:
    guard_file = tmp_path / "guard-file"
    guard_file.write_text("not a dir", encoding="utf-8")
    assert lock_is_held(environ={"NARRE_E2E_GUARD_DIR": str(guard_file)}) is True


# --- record ownership --------------------------------------------------------


def test_record_owns_group_requires_env_and_api_markers(env: dict[str, str]) -> None:
    api = _record(run_id="run-1", kind="api", marker="uvicorn", port=8100, pid=10, pgid=10)
    env_hit = "\x00" + e2e_guard.RUN_ID_ENV + "=run-1\x00"

    def owns(members: list[tuple[str, str]]) -> bool:
        return e2e_guard.record_owns_group(api, read_group_members=lambda _pgid: members)

    assert owns([("uvicorn app.api.main:app --port 8100", env_hit)]) is True
    assert owns([("uvicorn app.api.main:app --port 8100", "\x00OTHER=1\x00")]) is False
    # an api record additionally needs its marker and port on the cmdline
    assert owns([("uvicorn app.api.main:app --port 9999", env_hit)]) is False
    assert owns([]) is False
    web = _record(run_id="run-1", kind="web", marker="vite", port=3100, pid=11, pgid=11)
    assert (
        e2e_guard.record_owns_group(web, read_group_members=lambda _pgid: [("vite", env_hit)])
        is True
    )


def test_record_ownership_api_run_id_without_markers_is_not_owned() -> None:
    """Naming the run without the API marker and port is not ownership.

    The run id is per run and every child inherits it, so another group of the
    same run can reuse the pgid: only the recorded marker and port identify
    this group. False lets callers forget the record, so they must never
    signal the group on it.
    """
    api = _record(run_id="run-1", kind="api", marker="uvicorn", port=8100, pid=10, pgid=10)
    env_hit = "\x00" + e2e_guard.RUN_ID_ENV + "=run-1\x00"

    def ownership(members: list[tuple[str, str]]) -> bool | None:
        return e2e_guard.record_ownership(api, read_group_members=lambda _pgid: members)

    # the marker-bearing member is gone; a sibling still names the run
    assert ownership([("node /usr/bin/pnpm dev", env_hit)]) is False
    # marker present, but the port is not the recorded one
    assert ownership([("uvicorn app.api.main:app --port 9999", env_hit)]) is False


# --- run-group scan ----------------------------------------------------------


def test_scan_run_groups_finds_only_the_named_run(tmp_path: Path) -> None:
    """A real /proc scan: only groups whose member carries the run id match."""
    clean_env = {k: v for k, v in os.environ.items() if k != e2e_guard.RUN_ID_ENV}
    ours = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        env={**clean_env, e2e_guard.RUN_ID_ENV: "scan-run-1"},
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    other = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        env=clean_env,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        found = e2e_guard.scan_run_groups("scan-run-1", exclude=(os.getpgid(0),))
        assert found is not None
        assert ours.pid in found
        assert other.pid not in found
        assert e2e_guard.scan_run_groups("scan-run-absent", exclude=(os.getpgid(0),)) == []
    finally:
        for proc in (ours, other):
            proc.kill()
            proc.wait(timeout=10)


def test_scan_run_groups_excludes_named_groups(tmp_path: Path) -> None:
    clean_env = {k: v for k, v in os.environ.items() if k != e2e_guard.RUN_ID_ENV}
    ours = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        env={**clean_env, e2e_guard.RUN_ID_ENV: "scan-run-2"},
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        assert e2e_guard.scan_run_groups("scan-run-2", exclude=(ours.pid,)) == []
    finally:
        ours.kill()
        ours.wait(timeout=10)


def test_record_ownership_zombie_member_is_unknown() -> None:
    """A member whose environ is unreadable (a zombie) is unknown, not foreign.

    The old boolean read an empty environ as confirmed-foreign, which let a
    record be forgotten while a group member could not be identified at all.
    """
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    proc.kill()  # dead, deliberately not reaped: a zombie until we wait()
    try:
        # the SIGKILL must have taken effect before the ownership read: wait
        # for the zombie state (or the reaped path) to be observable, never
        # an unconditional sleep
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                state = (
                    Path(f"/proc/{proc.pid}/stat")
                    .read_text(encoding="utf-8")
                    .rsplit(")", 1)[1]
                    .split()[0]
                )
            except OSError, IndexError:
                break  # already reaped: the member is gone, which also reads unknown
            if state == "Z":
                break
            time.sleep(0.05)
        record = _record(
            run_id="run-zombie",
            kind="web",
            marker="vite",
            port=3100,
            pid=proc.pid,
            pgid=proc.pid,
        )
        assert e2e_guard.record_ownership(record) is None  # unknown: fail closed
        assert e2e_guard.record_owns_group(record) is False  # the bool stays bool
    finally:
        proc.wait(timeout=10)


def test_group_matches_run_id_tri_state(tmp_path: Path) -> None:
    """True / False / None per member readability: None never reads foreign."""
    clean_env = {k: v for k, v in os.environ.items() if k != e2e_guard.RUN_ID_ENV}
    ours = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        env={**clean_env, e2e_guard.RUN_ID_ENV: "tri-run"},
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    foreign = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        env=clean_env,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    zombie = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        env={**clean_env, e2e_guard.RUN_ID_ENV: "tri-run"},
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    zombie.kill()  # SIGKILL, deliberately not reaped: zombie-only group
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            state = (
                Path(f"/proc/{zombie.pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1]
            ).split()[0]
        except OSError, IndexError:
            break  # reaped early: the None case still holds via no readable member
        if state == "Z":
            break
        time.sleep(0.05)
    try:
        assert e2e_guard.group_matches_run_id(ours.pid, "tri-run") is True
        assert e2e_guard.group_matches_run_id(foreign.pid, "tri-run") is False
        assert e2e_guard.group_matches_run_id(zombie.pid, "tri-run") is None
        assert e2e_guard.group_matches_run_id(ours.pid, "other-run") is False
    finally:
        for proc in (ours, foreign, zombie):
            with contextlib.suppress(Exception):
                proc.kill()
            with contextlib.suppress(Exception):
                proc.wait(timeout=10)
