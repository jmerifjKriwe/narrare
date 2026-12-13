"""Machine guard for local E2E runs: one run, its own ports, no orphans.

Stdlib only, so both the test stack and the e2e runner script can import
it. A run holds a non-blocking flock for its whole lifetime, allocates a
free API/web port pair (explicit env ports win per pair), records every
process it spawns, and reaps stale records before it allocates: a record
whose owner is dead is terminated only when its recorded process group
still matches its marker (and, for the API, its port). Signalling ever
goes to a recorded pid/pgid alone.
"""

from __future__ import annotations

import fcntl
import json
import os
import signal
import socket
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from typing import IO

RUN_ID_ENV = "NARRE_E2E_RUN_ID"
RUN_OWNER_ENV = "NARRE_E2E_RUN_OWNER_PID"


def _env(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if environ is None else environ


def guard_dir(environ: Mapping[str, str] | None = None) -> Path:
    """Create and return the machine-wide guard directory."""
    runtime_raw = _env(environ).get("XDG_RUNTIME_DIR")
    runtime_dir = runtime_raw.strip() if runtime_raw is not None else ""
    base = Path(runtime_dir) if runtime_dir else Path(tempfile.gettempdir())
    directory = base / "narrare-e2e"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


class E2eRunBusyError(RuntimeError):
    """Another local E2E run already holds the machine lock."""

    def __init__(
        self,
        holder_pid: int | None = None,
        holder_started_at: str | None = None,
    ) -> None:
        self.holder_pid = holder_pid
        self.holder_started_at = holder_started_at
        if holder_pid is not None and holder_started_at:
            detail = f" (pid {holder_pid}, since {holder_started_at})"
        elif holder_pid is not None:
            detail = f" (pid {holder_pid})"
        elif holder_started_at:
            detail = f" (since {holder_started_at})"
        else:
            detail = ""
        super().__init__(f"another local E2E run is active{detail}")


def new_run_id(owner_pid: int, *, now_ns: int | None = None) -> str:
    return f"{owner_pid}-{time.time_ns() if now_ns is None else now_ns}"


def _read_holder(handle: IO[str]) -> tuple[int | None, str | None]:
    """Best-effort holder pid/start from a busy lock file's JSON line."""
    try:
        handle.seek(0)
        raw = handle.readline().strip()
        if not raw:
            return None, None
        data = json.loads(raw)
    except OSError, ValueError:
        return None, None
    if not isinstance(data, dict):
        return None, None
    values = cast("dict[str, object]", data)
    pid = values.get("pid")
    started_at = values.get("started_at")
    holder_pid = pid if isinstance(pid, int) and not isinstance(pid, bool) else None
    holder_started_at = started_at if isinstance(started_at, str) else None
    return holder_pid, holder_started_at


@contextmanager
def run_lock(environ: Mapping[str, str] | None = None) -> Generator[None]:
    """Hold the machine-wide E2E lock, failing fast when it is busy."""
    lock_path = guard_dir(environ) / "e2e.lock"
    handle = open(lock_path, "a+", encoding="utf-8")  # noqa: SIM115 - explicit close below
    acquired = False
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except BlockingIOError:
            holder_pid, holder_started_at = _read_holder(handle)
            raise E2eRunBusyError(
                holder_pid=holder_pid,
                holder_started_at=holder_started_at,
            ) from None
        handle.seek(0)
        handle.truncate()
        handle.write(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "started_at": datetime.now(UTC).isoformat(),
                }
            )
        )
        handle.flush()
        yield
    finally:
        if acquired:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def port_is_free(port: int, *, host: str = "127.0.0.1") -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((host, port))
    except OSError:
        return False
    return True


def _explicit_port(env: Mapping[str, str], name: str) -> int | None:
    raw = env.get(name)
    if raw is None or raw == "":
        return None
    return int(raw)


def _reserved_ports(base: int, offsets: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(base + offset * 10 for offset in offsets)


def allocate_port_pair(
    worker_count: int,
    *,
    environ: Mapping[str, str] | None = None,
    is_free: Callable[[int], bool] | None = None,
) -> tuple[int, int]:
    """Return the (api, web) bases for a run, stepping candidates by 100."""
    env = _env(environ)
    probe = port_is_free if is_free is None else is_free
    offsets = tuple(range(max(1, worker_count)))
    explicit_api = _explicit_port(env, "NARRE_E2E_API_PORT")
    explicit_web = _explicit_port(env, "NARRE_E2E_WEB_PORT")
    if explicit_api is not None and explicit_web is not None:
        return explicit_api, explicit_web
    explicit_reserved: set[int] = set()
    if explicit_api is not None:
        explicit_reserved.update(_reserved_ports(explicit_api, offsets))
    if explicit_web is not None:
        explicit_reserved.update(_reserved_ports(explicit_web, offsets))
    for index in range(20):
        api_base = explicit_api if explicit_api is not None else 8000 + index * 100
        web_base = explicit_web if explicit_web is not None else 3100 + index * 100
        candidate_ports: list[int] = []
        if explicit_api is None:
            candidate_ports.extend(_reserved_ports(api_base, offsets))
        if explicit_web is None:
            candidate_ports.extend(_reserved_ports(web_base, offsets))
        if any(port in explicit_reserved for port in candidate_ports):
            continue
        if all(probe(port) for port in candidate_ports):
            return api_base, web_base
    raise RuntimeError("no free E2E port pair")


@dataclass(frozen=True)
class ProcessRecord:
    run_id: str
    owner_pid: int
    pid: int
    pgid: int
    port: int
    kind: str
    marker: str


def _record_path(
    run_id: str,
    pid: int,
    environ: Mapping[str, str] | None = None,
) -> Path:
    return guard_dir(environ) / "records" / f"{run_id}-{pid}.json"


def record_process(
    record: ProcessRecord,
    *,
    environ: Mapping[str, str] | None = None,
) -> Path | None:
    path = _record_path(record.run_id, record.pid, environ)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(record)), encoding="utf-8")
    return path


def forget_process(
    run_id: str,
    pid: int,
    *,
    environ: Mapping[str, str] | None = None,
) -> None:
    _record_path(run_id, pid, environ).unlink(missing_ok=True)


def _parse_record(data: object) -> ProcessRecord | None:
    if not isinstance(data, dict):
        return None
    values = cast("dict[str, object]", data)
    run_id = values.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        return None
    owner_pid = values.get("owner_pid")
    if not isinstance(owner_pid, int) or isinstance(owner_pid, bool) or owner_pid <= 0:
        return None
    pid = values.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    pgid = values.get("pgid")
    if not isinstance(pgid, int) or isinstance(pgid, bool) or pgid <= 0:
        return None
    port = values.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or port <= 0:
        return None
    kind = values.get("kind")
    if not isinstance(kind, str) or not kind:
        return None
    marker = values.get("marker")
    if not isinstance(marker, str) or not marker:
        return None
    return ProcessRecord(
        run_id=run_id,
        owner_pid=owner_pid,
        pid=pid,
        pgid=pgid,
        port=port,
        kind=kind,
        marker=marker,
    )


def read_records(
    *,
    environ: Mapping[str, str] | None = None,
) -> list[ProcessRecord]:
    records_dir = guard_dir(environ) / "records"
    if not records_dir.is_dir():
        return []
    records: list[ProcessRecord] = []
    for path in sorted(records_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            continue
        record = _parse_record(data)
        if record is not None:
            records.append(record)
    return records


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OverflowError, ValueError, OSError:
        return False
    return True


def _group_alive(pgid: int) -> bool:
    if pgid <= 0:
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OverflowError, ValueError, OSError:
        return False
    return True


def _kill_group(pgid: int, sig: signal.Signals) -> None:
    if pgid <= 0:
        return
    try:
        os.killpg(pgid, sig)
    except OSError:
        return


def _read_cmdline(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    return raw.decode(errors="replace").replace("\x00", " ").strip()


def _read_group_cmdlines(pgid: int) -> Sequence[str]:
    """Cmdlines of every live process in ``pgid``, scanned from /proc.

    The recorded leader may be pnpm, which exits once Vite takes over in the
    same group, so the leader's own cmdline is the wrong place to look.
    """
    if pgid <= 0:
        return []
    cmdlines: list[str] = []
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return []
    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            if os.getpgid(pid) != pgid:
                continue
        except OSError:
            continue
        cmdlines.append(_read_cmdline(pid))
    return cmdlines


def reap_orphaned_stacks(
    current_run_id: str,
    *,
    environ: Mapping[str, str] | None = None,
    shutdown_timeout: float = 15.0,
    pid_alive: Callable[[int], bool] = _pid_alive,
    read_group_cmdlines: Callable[[int], Sequence[str]] = _read_group_cmdlines,
    kill_group: Callable[[int, signal.Signals], None] = _kill_group,
    group_alive: Callable[[int], bool] = _group_alive,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Terminate orphaned stacks from dead owners; return groups terminated."""
    terminated = 0
    for record in read_records(environ=environ):
        if record.run_id == current_run_id:
            continue
        if pid_alive(record.owner_pid):
            continue
        if not group_alive(record.pgid):
            forget_process(record.run_id, record.pid, environ=environ)
            continue
        cmdlines = read_group_cmdlines(record.pgid)
        if not cmdlines or not record.marker:
            forget_process(record.run_id, record.pid, environ=environ)
            continue

        matched = any(
            record.marker in cmdline and (record.kind != "api" or str(record.port) in cmdline)
            for cmdline in cmdlines
        )
        if not matched:
            forget_process(record.run_id, record.pid, environ=environ)
            continue
        kill_group(record.pgid, signal.SIGTERM)
        deadline = monotonic() + shutdown_timeout
        while group_alive(record.pgid) and monotonic() < deadline:
            sleep(0.05)
        if group_alive(record.pgid):
            kill_group(record.pgid, signal.SIGKILL)
        forget_process(record.run_id, record.pid, environ=environ)
        terminated += 1
    return terminated
