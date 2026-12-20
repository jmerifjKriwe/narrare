"""Machine guard for local E2E runs: one run, its own ports, no orphans.

Stdlib only, so both the test stack and the e2e runner script can import
it. A run holds a non-blocking flock for its whole lifetime, allocates a
free API/web port pair (explicit env ports win per pair), records every
process it spawns, and reaps stale records before it allocates: a record
whose owner is dead is terminated only when a member of its recorded
process group carries the recorded run id in its environment (and, for
the API, the marker and port in its cmdline). Signalling ever goes to a
recorded pid/pgid alone.
"""

from __future__ import annotations

import errno
import fcntl
import json
import os
import signal
import socket
import stat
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


GUARD_DIR_ENV = "NARRE_E2E_GUARD_DIR"


def _current_uid() -> int | None:
    """This process's uid, or None where the platform has no getuid."""
    getuid = getattr(os, "getuid", None)
    return getuid() if getuid is not None else None


def _check_trusted_dir(path: Path) -> None:
    """Reject a guard path that is a symlink, not a directory, or not ours."""
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise RuntimeError(f"E2E guard directory is a symlink: {path}")
    if not stat.S_ISDIR(info.st_mode):
        raise RuntimeError(f"E2E guard path is not a directory: {path}")
    uid = _current_uid()
    if uid is not None and info.st_uid != uid:
        raise RuntimeError(f"E2E guard directory is owned by another user: {path}")
    if info.st_mode & 0o022:
        raise RuntimeError(f"E2E guard directory is group/other-writable: {path}")


def _ensure_trusted_dir(path: Path) -> Path:
    """Create path (0o700) when absent; refuse an untrusted existing one."""
    if os.path.lexists(path):
        _check_trusted_dir(path)
        return path
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError:
        _check_trusted_dir(path)
    return path


def _is_trusted_dir(path: Path) -> bool:
    try:
        _check_trusted_dir(path)
    except OSError, RuntimeError:
        return False
    return True


def _default_guard_dir() -> Path:
    """The fixed default guard root (a seam so tests never touch the real one).

    On POSIX this is `/tmp/narrare-e2e-<uid>` — deliberately NOT derived
    from TMPDIR (session plans set per-run TMPDIRs) or XDG_RUNTIME_DIR, so
    every session of the same account on the machine resolves the identical
    directory and one lock; different accounts get separate dirs and their
    stacks are uncoordinated (accepted residual: the supported shape is a
    single-account dev/CI machine, and cross-account reaping would be
    unsafe anyway). A uid-less platform keeps plain `narrare-e2e`.
    Non-POSIX keeps the tempfile-derived default.
    """
    if os.name == "posix":
        # Fixed per-account root by design (not TMPDIR/XDG-derived); every
        # use goes through _ensure_trusted_dir (real dir, current owner,
        # created 0o700, not group/other-writable).
        uid = _current_uid()
        name = f"narrare-e2e-{uid}" if uid is not None else "narrare-e2e"
        return Path("/tmp") / name  # noqa: S108
    return Path(tempfile.gettempdir()) / "narrare-e2e"


def guard_dir(environ: Mapping[str, str] | None = None) -> Path:
    """Create and return the one machine-wide guard directory.

    NARRE_E2E_GUARD_DIR when set (non-empty after stripping) is the guard
    directory itself; otherwise the fixed default root (see
    `_default_guard_dir`). Every session of the same account on the machine
    resolves the same directory, so they share one lock and one record set.
    """
    raw = _env(environ).get(GUARD_DIR_ENV)
    explicit = raw.strip() if raw is not None else ""
    directory = Path(explicit) if explicit else _default_guard_dir()
    return _ensure_trusted_dir(directory)


class E2eRunBusyError(RuntimeError):
    """Another local E2E run already holds the machine lock."""

    def __init__(
        self,
        holder_pid: int | None = None,
        holder_started_at: str | None = None,
    ) -> None:
        self.holder_pid = holder_pid
        self.holder_started_at = holder_started_at
        # The recorded pid started the run; after a launcher death the suite
        # may be held by its pytest child, so never claim this pid is live.
        if holder_pid is not None and holder_started_at:
            detail = f" (started by pid {holder_pid}, since {holder_started_at})"
        elif holder_pid is not None:
            detail = f" (started by pid {holder_pid})"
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
def run_lock(environ: Mapping[str, str] | None = None) -> Generator[int]:
    """Hold the machine-wide E2E lock, failing fast when it is busy.

    Yields the lock file's fd, marked inheritable while held: the holder
    passes it to its pytest child (pass_fds), so the flock survives the
    holder's own death for the suite's lifetime.
    """
    lock_path = guard_dir(environ) / "e2e.lock"
    if os.path.lexists(lock_path):
        info = os.lstat(lock_path)
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise RuntimeError(f"E2E lock path is not a regular file: {lock_path}")
        uid = _current_uid()
        if uid is not None and info.st_uid != uid:
            raise RuntimeError(f"E2E lock file is owned by another user: {lock_path}")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(lock_path, flags, 0o600)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise RuntimeError(f"E2E lock path is a symlink: {lock_path}") from exc
        raise
    os.set_inheritable(fd, True)
    handle = os.fdopen(fd, "r+", encoding="utf-8")
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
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
        yield handle.fileno()
    finally:
        # Close only, never LOCK_UN: closing releases the flock when the
        # last fd on this open file description goes away, so a pytest
        # child inheriting the fd keeps the lock after the holder exits.
        handle.close()


def lock_is_held(environ: Mapping[str, str] | None = None) -> bool:
    """Whether the machine lock is currently held, without taking it.

    Opens the existing lock file only (never creates it) and tries a
    non-blocking flock: acquired means free, busy means held, a missing
    file means free, and an unavailable guard (untrusted root, symlink or
    unopenable lock file) counts as held so callers stay conservative.
    Never raises for guard-path problems: attached callers probe with this
    and must still run their suite.
    """
    try:
        lock_path = guard_dir(environ) / "e2e.lock"
        if not os.path.lexists(lock_path):
            return False
        flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(lock_path, flags)
    except FileNotFoundError:
        return False
    except OSError, RuntimeError:
        return True
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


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
    _ensure_trusted_dir(path.parent)
    dest_flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    dest_fd = os.open(path, dest_flags, 0o600)
    with os.fdopen(dest_fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(asdict(record)))
    return path


def forget_process(
    run_id: str,
    pid: int,
    *,
    environ: Mapping[str, str] | None = None,
) -> None:
    """Best-effort forget: never raises, never unlinks through an untrusted dir.

    Every caller is cleanup, so a missing or untrusted records path (or an
    unresolvable guard root) is a silent return, exactly as `read_records`
    skips such entries. The symlink check is what stops a planted `records`
    link from aiming the unlink at a victim directory.
    """
    try:
        path = _record_path(run_id, pid, environ)
        if not _is_trusted_dir(path.parent):
            return
        path.unlink(missing_ok=True)
    except OSError, RuntimeError:
        return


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
    if not _is_trusted_dir(records_dir):
        return []
    records: list[ProcessRecord] = []
    for path in sorted(records_dir.glob("*.json")):
        try:
            info = os.lstat(path)
        except OSError:
            continue
        uid = _current_uid()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            continue
        if uid is not None and info.st_uid != uid:
            continue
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


def _read_environ(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        return ""
    return raw.decode(errors="replace")


def _env_carries_run_id(environ: str, run_id: str) -> bool:
    """Boundary-aware exact match for NAME=value in a NUL-separated environ."""
    needle = f"\x00{RUN_ID_ENV}={run_id}\x00"
    return needle in f"\x00{environ}"


def _read_group_members(pgid: int) -> Sequence[tuple[str, str]]:
    """(cmdline, environ) of every live process in pgid, scanned from /proc.

    The recorded leader may be pnpm, which exits once Vite takes over in the
    same group, so the leader's own cmdline is the wrong place to look; the
    run id in a member's environment identifies the group instead.
    """
    if pgid <= 0:
        return []
    members: list[tuple[str, str]] = []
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
        members.append((_read_cmdline(pid), _read_environ(pid)))
    return members


def record_ownership(
    record: ProcessRecord,
    *,
    read_group_members: Callable[[int], Sequence[tuple[str, str]]] = _read_group_members,
) -> bool | None:
    """Tri-state ownership of a live group: owned, not proved ours, or unknown.

    True means a member carries the record's run id (and, for an API record,
    still names the recorded marker and port on its command line). False
    means at least one member's environment is readable and no member proves
    that identity: the run id is per run and inherited by every child, so a
    member that names the run without the API marker and port does not
    identify this group (another group of the same run may have reused the
    pgid). Callers may forget the record on False but must never signal the
    group. None means ownership cannot be established: the scan found no
    member at all, or every member's environment is unreadable or empty (a
    zombie) — callers must fail closed: retain the record, signal nothing,
    and keep any guard held. A member that cannot be read never counts as
    evidence of foreignness.
    """
    members = read_group_members(record.pgid)
    if not members or not record.marker:
        return None
    readable = False
    for cmdline, member_environ in members:
        if not member_environ:
            # a zombie or an otherwise unreadable member establishes nothing:
            # it must never tip a live group into confirmed-foreign
            continue
        readable = True
        if _env_carries_run_id(member_environ, record.run_id) and (
            record.kind != "api" or (record.marker in cmdline and str(record.port) in cmdline)
        ):
            return True
    return None if not readable else False


def record_owns_group(
    record: ProcessRecord,
    *,
    read_group_members: Callable[[int], Sequence[tuple[str, str]]] = _read_group_members,
) -> bool:
    """Whether a live group still belongs to this record's run.

    A group counts as owned only while one of its members carries the
    record's run id in its environment — and, for an API record, still names
    the recorded marker and port on its command line. An empty scan or a
    missing marker reads as not-owned, so cleanup never signals a group that
    pid reuse or a stale record may have reassigned. Callers that must
    distinguish an unreadable scan from a readable one that proved nothing
    use :func:`record_ownership` instead.
    """
    return record_ownership(record, read_group_members=read_group_members) is True


def group_matches_run_id(pgid: int, run_id: str) -> bool | None:
    """Tri-state identity of ONE live process group for this run id.

    True: a member's environment names the run id. False: at least one
    member's environment is readable and none names the run id — the group
    is confirmed not ours. None: the group has no readable member at all
    (a zombie-only group, or members mid-exec): identity cannot be
    established, and callers must fail closed — never signal, never count
    the group as resolved. Scoped to the members of pgid only, so unrelated
    groups on the machine cannot influence the answer.
    """
    readable = False
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            if os.getpgid(pid) != pgid:
                continue
        except OSError:
            continue
        environ = _read_environ(pid)
        if _env_carries_run_id(environ, run_id):
            return True
        if environ:
            readable = True
    if readable:
        return False
    return None


def scan_run_groups(
    run_id: str,
    *,
    exclude: Sequence[int] = (),
) -> list[int] | None:
    """Live process groups whose members carry this run id, or None unknown.

    The registry records a stack only after it was spawned, so a group that
    died to publish — or a record that was already forgotten — can still be
    alive on the machine. This scan walks /proc once and collects the pgid
    of every live process whose environment names the run id; the run id is
    per-run (pid plus a nanosecond stamp), so a hit identifies the group as
    this run's own. `exclude` removes groups decided elsewhere (the own
    group and groups already handled from their records). A /proc listing
    failure returns None: the caller must treat every group's ownership as
    unknown and fail closed, never as safely foreign. Groups with no env
    match — other users' processes, kernel threads, non-dumpable browsers,
    zombies — read as foreign, which is correct: this runner only ever
    signals groups a member of which carries its own run id, and its own
    children inherit a readable environment. Identity ambiguity at the
    record level is handled by `record_ownership`'s tri-state instead.
    """
    found: set[int] = set()
    excluded = set(exclude)
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            pgid = os.getpgid(pid)
        except OSError:
            continue
        if pgid in excluded or pgid in found:
            continue
        if _env_carries_run_id(_read_environ(pid), run_id):
            found.add(pgid)
    return sorted(found)


def reap_orphaned_stacks(
    current_run_id: str,
    *,
    environ: Mapping[str, str] | None = None,
    shutdown_timeout: float = 15.0,
    pid_alive: Callable[[int], bool] = _pid_alive,
    read_group_members: Callable[[int], Sequence[tuple[str, str]]] = _read_group_members,
    kill_group: Callable[[int, signal.Signals], None] = _kill_group,
    group_alive: Callable[[int], bool] = _group_alive,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Terminate orphaned stacks from dead owners; return groups confirmed gone.

    A record is forgotten only once its group is confirmed gone, or a
    readable scan proves the group foreign. Ownership that cannot be
    established — an empty or unreadable scan, a record without a marker —
    fails closed: the record is kept and nothing is signalled, so the next
    run looks again. The SIGKILL escalation re-checks the identity fresh,
    so a pgid reassigned during the grace window is never killed, and a
    group that survives SIGKILL keeps its record for the next run as well.
    """
    terminated = 0
    for record in read_records(environ=environ):
        if record.run_id == current_run_id:
            continue
        if pid_alive(record.owner_pid):
            continue
        if not group_alive(record.pgid):
            forget_process(record.run_id, record.pid, environ=environ)
            continue
        ownership = record_ownership(record, read_group_members=read_group_members)
        if ownership is not True:
            # False: a readable member matched nothing of this record — no run
            # id, or for an API record no marker and port on one cmdline — so
            # the record is stale.
            # None: nothing readable — keep the record and signal nothing.
            if ownership is False:
                forget_process(record.run_id, record.pid, environ=environ)
            continue
        kill_group(record.pgid, signal.SIGTERM)
        deadline = monotonic() + shutdown_timeout
        while group_alive(record.pgid) and monotonic() < deadline:
            sleep(0.05)
        if group_alive(record.pgid):
            still_owned = record_ownership(record, read_group_members=read_group_members)
            if still_owned is not True:
                # Never escalate against a group that is no longer verifiably ours.
                if still_owned is False:
                    forget_process(record.run_id, record.pid, environ=environ)
                continue
            kill_group(record.pgid, signal.SIGKILL)
            deadline = monotonic() + shutdown_timeout
            while group_alive(record.pgid) and monotonic() < deadline:
                sleep(0.05)
            if group_alive(record.pgid):
                continue  # not gone yet: the record outlives this run
        forget_process(record.run_id, record.pid, environ=environ)
        terminated += 1
    return terminated
