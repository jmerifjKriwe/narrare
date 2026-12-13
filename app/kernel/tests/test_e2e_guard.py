"""The local E2E machine guard: one run at a time, its own ports, reaping.

Everything here runs against fakes or a throwaway ``XDG_RUNTIME_DIR``: no
test signals a real process, binds a stack port beyond an ephemeral probe,
or reads the developer's real environment.
"""

import json
import os
import signal
import socket
import tempfile
from pathlib import Path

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


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return {"XDG_RUNTIME_DIR": str(tmp_path)}


def _own_pgid(pid: int) -> int:
    return pid


@pytest.fixture(autouse=True)
def _isolated_getpgid(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reap tests exercise fakes, never a live host pid's real process group.

    Spawned stacks are session leaders (pgid == pid), so the honest fake is
    the identity; the pgid-mismatch and unreadable-pgid tests override it.
    """
    monkeypatch.setattr(os, "getpgid", _own_pgid)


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
        cmdlines: dict[int, str] | None = None,
        alive_groups: set[int] | None = None,
        dies_on_term: bool = True,
    ) -> None:
        self.live_owners = live_owners or set()
        self.cmdlines = cmdlines or {}
        self.alive_groups = alive_groups or set()
        self.dies_on_term = dies_on_term
        self.signals: list[tuple[int, signal.Signals]] = []
        self.clock = FakeClock()

    def pid_alive(self, pid: int) -> bool:
        return pid in self.live_owners

    def read_cmdline(self, pid: int) -> str:
        return self.cmdlines.get(pid, "")

    def group_alive(self, pgid: int) -> bool:
        return pgid in self.alive_groups

    def kill_group(self, pgid: int, sig: signal.Signals) -> None:
        self.signals.append((pgid, sig))
        if sig == signal.SIGKILL or (sig == signal.SIGTERM and self.dies_on_term):
            self.alive_groups.discard(pgid)

    def reap(self, current_run_id: str, env: dict[str, str]) -> int:
        return reap_orphaned_stacks(
            current_run_id,
            environ=env,
            shutdown_timeout=0.2,
            pid_alive=self.pid_alive,
            read_cmdline=self.read_cmdline,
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


def test_guard_dir_falls_back_to_tempdir() -> None:
    expected = Path(tempfile.gettempdir()) / "narrare-e2e"
    assert guard_dir(environ={}) == expected


def test_new_run_id_is_owner_prefixed() -> None:
    assert new_run_id(4242, now_ns=123) == "4242-123"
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
        cmdlines={
            987001: "uvicorn app.main:app --port 8100",
            987002: "uvicorn app.main:app --port 8200",
            987003: "/usr/bin/python unrelated",
            987004: "uvicorn app.main:app --port 3100",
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
        cmdlines={record.pid: "uvicorn app.main:app --port 8100"},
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
    fakes = ReapFakes(cmdlines={record.pid: "uvicorn app.main:app --port 8100"})

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_forgets_api_record_when_port_not_in_cmdline(env: dict[str, str]) -> None:
    record = _record()
    record_process(record, environ=env)
    fakes = ReapFakes(
        cmdlines={record.pid: "uvicorn app.main:app --port 1234"},
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_web_record_needs_marker_only_not_port(env: dict[str, str]) -> None:
    record = _record(kind="web", marker="vite", port=3200)
    record_process(record, environ=env)
    fakes = ReapFakes(
        cmdlines={record.pid: "node /web/node_modules/.bin/vite --host 127.0.0.1"},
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
        cmdlines={record.pid: "node vite"},
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []


def test_reap_forgets_record_when_readable_pgid_differs(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    record = _record()
    record_process(record, environ=env)

    def _other_pgid(pid: int) -> int:
        return record.pgid + 1

    monkeypatch.setattr(os, "getpgid", _other_pgid)
    fakes = ReapFakes(
        cmdlines={record.pid: "uvicorn app.main:app --port 8100"},
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 0
    assert fakes.signals == []
    assert read_records(environ=env) == []


def test_reap_kills_when_pgid_is_unreadable_but_cmdline_matches(
    env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    record = _record()
    record_process(record, environ=env)

    def _missing(pid: int) -> int:
        raise ProcessLookupError(pid)

    monkeypatch.setattr(os, "getpgid", _missing)
    fakes = ReapFakes(
        cmdlines={record.pid: "uvicorn app.main:app --port 8100"},
        alive_groups={record.pgid},
    )

    assert fakes.reap("999-1", env) == 1
    assert fakes.signals == [(record.pgid, signal.SIGTERM)]
    assert read_records(environ=env) == []
