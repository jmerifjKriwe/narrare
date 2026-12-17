"""Bounded local E2E entry: a hard wall-clock budget over named proof nodes.

scripts.e2e_run --local (recipe just test-e2e-local) runs explicitly named,
exactly collected E2E nodes under the same machine guard as the other
entries, supervised by this module: the budget covers selection, guard
setup, the run itself and cleanup. The pytest child reports per-node
outcomes to a JSONL file written by this module's own plugin (loaded in the
child via -p scripts.e2e_local); the supervisor classifies the named proofs
from those outcomes, never from argv membership or the child's bare exit
code.

Exit codes: 0 every named proof passed — a local subset, never the lane's
full proof; 1 a named proof failed; 2 invalid selection or runner error;
3 the machine guard is busy; 4 the budget expired and proofs are missing,
or cleanup could not be verified in time. Cleanup signals only this run's
own process groups — the pytest child's group and the stack groups recorded
under this run id, each re-checked for run-id ownership before a signal.
When cleanup cannot be verified inside the budget, a detached janitor
finishes it and holds the guard's lock (through a duplicated fd) until the
last owned group is gone, so a follow-up run stays excluded meanwhile.

The full, passthrough and attached entries keep their exact behavior; this
module is reached only through --local. Stdlib plus the guard module only.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess  # nosec B404 - fixed argv invocations built here, no shell
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from app.kernel.testing.e2e_guard import (
    RUN_ID_ENV,
    E2eRunBusyError,
    ProcessRecord,
    forget_process,
    guard_dir,
    read_records,
    record_owns_group,
)
from scripts import e2e_run as entry

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    import pytest

    class _Child(Protocol):
        pid: int

        def poll(self) -> int | None: ...

        def wait(self, timeout: float | None = None) -> int: ...

    LocalSpawn = Callable[[Sequence[str], Mapping[str, str], int | None], _Child]

REPORT_ENV = "NARRE_E2E_LOCAL_REPORT"
LOCAL_BUDGET_S = 300.0
_LOCAL_POLL_S = 0.1
ROOT = Path(__file__).resolve().parents[1]


class LocalUsageError(Exception):
    """The requested selection cannot be a named proof."""


@dataclass(frozen=True)
class LocalResult:
    """Outcome classification of the named proofs, in caller order."""

    exit_code: int
    passed: list[str] = field(default_factory=list[str])
    failed: list[str] = field(default_factory=list[str])
    pending: list[str] = field(default_factory=list[str])


@dataclass(frozen=True)
class _Bounds:
    """Everything the supervisor touches at the process boundary."""

    monotonic: Callable[[], float]
    sleep: Callable[[float], None]
    spawn: LocalSpawn
    signal_group: Callable[[int, signal.Signals], None]
    group_alive: Callable[[int], bool]
    read_members: Callable[[int], list[tuple[str, str]]] | None
    forget: Callable[[str, int], None]


def _default_signal_group(pgid: int, sig: signal.Signals) -> None:
    if pgid <= 0:
        return
    try:
        os.killpg(pgid, sig)
    except OSError:
        return


def _default_group_alive(pgid: int) -> bool:
    if pgid <= 0:
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError, ValueError:
        return False
    return True


def _default_spawn(
    cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # noqa: S603 - argv built here from validated node ids
        [*cmd],
        cwd=ROOT,
        env={**env, "PYTHONPATH": str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")},
        pass_fds=(lock_fd,) if lock_fd is not None else (),
        start_new_session=True,
    )


def _bounds(
    *,
    monotonic: Callable[[], float] | None,
    sleep: Callable[[float], None] | None,
    spawn: LocalSpawn | None,
    signal_group: Callable[[int, signal.Signals], None] | None,
    group_alive: Callable[[int], bool] | None,
    read_members: Callable[[int], list[tuple[str, str]]] | None,
    forget: Callable[[str, int], None] | None,
) -> _Bounds:
    return _Bounds(
        monotonic=monotonic or time.monotonic,
        sleep=sleep or time.sleep,
        spawn=spawn or _default_spawn,
        signal_group=signal_group or _default_signal_group,
        group_alive=group_alive or _default_group_alive,
        read_members=read_members,
        forget=forget or forget_process,
    )


def _validate_nodes(nodes: Sequence[str]) -> list[str]:
    if not nodes:
        raise LocalUsageError("no proof nodes given")
    seen: dict[str, None] = {}
    for node in nodes:
        if node.startswith("-"):
            raise LocalUsageError(f"not a node id, looks like an option: {node!r}")
        path, sep, _rest = node.partition("::")
        if not sep:
            raise LocalUsageError(f"not an exact node id (missing ::): {node!r}")
        given = Path(path)
        if not given.is_file():
            raise LocalUsageError(f"no such test file: {path}")
        resolved = given.resolve()
        if not resolved.is_relative_to(ROOT):
            raise LocalUsageError(f"outside the repository: {path}")
        seen.setdefault(node, None)
    return list(seen)


def build_local_command(nodes: Sequence[str]) -> list[str]:
    """The pytest line for the named proofs: no worker fan-out, no extra args.

    The repository config is named explicitly: named nodes may live outside
    the tree, and pytest would otherwise settle on a configless rootdir
    beside them and drop the repo's markers and paths.
    """
    return [
        "uv",
        "run",
        "pytest",
        *nodes,
        "-v",
        "-m",
        "e2e",
        "--timeout=240",
        *entry.trace_flags(),
        "-c",
        "pyproject.toml",
        "-p",
        "scripts.e2e_local",
    ]


def _cleanup_reserve(budget_s: float) -> float:
    """The tail of the budget held back for verification and teardown."""
    return max(1.0, min(30.0, budget_s * 0.1))


def _cleanup_grace() -> float:
    raw = os.environ.get("NARRE_E2E_SHUTDOWN_TIMEOUT", "").strip()
    try:
        return max(0.5, float(raw)) if raw else 15.0
    except ValueError:
        return 15.0


def _read_report(path: Path) -> tuple[set[str], dict[str, dict[str, str]]]:
    collected: set[str] = set()
    reports: dict[str, dict[str, str]] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return collected, reports
    for line in lines:
        try:
            parsed = json.loads(line)
        except ValueError:
            continue
        if not isinstance(parsed, dict):
            continue
        event = cast("dict[str, object]", parsed)
        if event.get("event") == "collected":
            nodeids = event.get("nodeids")
            if isinstance(nodeids, list):
                items = cast("list[object]", nodeids)
                collected.update(str(nodeid) for nodeid in items if isinstance(nodeid, str))
        elif event.get("event") == "report":
            nodeid = event.get("nodeid")
            when = event.get("when")
            outcome = event.get("outcome")
            if isinstance(nodeid, str) and isinstance(when, str) and isinstance(outcome, str):
                reports.setdefault(nodeid, {})[when] = outcome
    return collected, reports


def _node_variants(node: str) -> list[str]:
    """The spellings pytest may use for one caller node id.

    The child's rootdir is the repository, so an in-tree node is collected
    relative to it; the caller may have spelled it absolute. Out-of-tree
    nodes never reach here — validation refuses them, because pytest's
    nodeids for them are not reliable match targets.
    """
    path, sep, rest = node.partition("::")
    if not sep:
        return [node]
    given = Path(path)
    absolute = given if given.is_absolute() else (ROOT / given)
    variants = [node, str(absolute) + "::" + rest]
    with contextlib.suppress(ValueError):
        variants.append(str(absolute.relative_to(ROOT)) + "::" + rest)
    return variants


def _match_named(
    named: Sequence[str], collected: set[str], reports: Mapping[str, Mapping[str, str]]
) -> tuple[set[str], dict[str, dict[str, str]]]:
    """Re-key the child's node ids onto the caller's spellings."""
    eff_collected = set(collected)
    eff_reports: dict[str, dict[str, str]] = {}
    for node in named:
        for variant in _node_variants(node):
            if variant in collected:
                eff_collected.add(node)
            node_reports = reports.get(variant)
            if node_reports is not None:
                eff_reports[node] = dict(node_reports)
                eff_collected.add(node)
    return eff_collected, eff_reports


def summarize(
    named: Sequence[str],
    collected: set[str],
    reports: Mapping[str, Mapping[str, str]],
    *,
    child_rc: int | None,
    cleanup_pending: bool,
) -> LocalResult:
    """Classify the named proofs from reported phases, not from argv.

    A proof passed only when setup, call and teardown all reported passed;
    a skip or a run cut short by the deadline is pending, never green. A
    clean child exit that never collected a named proof is invalid, not a
    pass. Pending cleanup makes the whole run incomplete.
    """
    passed: list[str] = []
    failed: list[str] = []
    pending: list[str] = []
    invalid = False
    for node in named:
        outcomes = reports.get(node) or {}
        if node not in collected or not outcomes:
            if child_rc == 0 and node not in collected:
                invalid = True
            pending.append(node)
            continue
        if "failed" in outcomes.values():
            failed.append(node)
        elif (
            outcomes.get("setup") == "passed"
            and outcomes.get("call") == "passed"
            and outcomes.get("teardown") == "passed"
        ):
            passed.append(node)
        else:
            pending.append(node)
    if cleanup_pending:
        exit_code = 4
    elif invalid:
        exit_code = 2
    elif failed:
        exit_code = 1
    elif pending:
        exit_code = 4
    else:
        exit_code = 0
    return LocalResult(exit_code=exit_code, passed=passed, failed=failed, pending=pending)


def cleanup_owned(
    run_id: str,
    child_pgid: int,
    *,
    grace: float,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    signal_group: Callable[[int, signal.Signals], None] = _default_signal_group,
    group_alive: Callable[[int], bool] = _default_group_alive,
    records: Sequence[ProcessRecord] | None = None,
    environ: Mapping[str, str] | None = None,
    forget: Callable[[str, int], None] = forget_process,
    read_members: Callable[[int], list[tuple[str, str]]] | None = None,
) -> bool:
    """Terminate this run's own groups; True when none is alive afterwards.

    Every recorded group is re-checked for run-id ownership before a signal;
    a group that no longer carries the run id (or never did) is forgotten,
    never signalled. The child's own group is terminated last, so a stack
    recorded under the run id is gone before the runner that spawned it.
    """
    own = [
        record
        for record in (records if records is not None else read_records(environ=environ))
        if record.run_id == run_id
    ]
    signalled: list[int] = []
    for record in own:
        if not group_alive(record.pgid):
            forget(record.run_id, record.pid)
            continue
        if read_members is None:
            owns = record_owns_group(record)
        else:
            owns = record_owns_group(record, read_group_members=read_members)
        if not owns:
            forget(record.run_id, record.pid)
            continue
        signalled.append(record.pgid)
        signal_group(record.pgid, signal.SIGTERM)
        deadline = monotonic() + grace
        while group_alive(record.pgid) and monotonic() < deadline:
            sleep(0.05)
        if group_alive(record.pgid):
            signal_group(record.pgid, signal.SIGKILL)
        forget(record.run_id, record.pid)
    if child_pgid > 0 and group_alive(child_pgid):
        signal_group(child_pgid, signal.SIGTERM)
        deadline = monotonic() + grace
        while group_alive(child_pgid) and monotonic() < deadline:
            sleep(0.05)
        if group_alive(child_pgid):
            signal_group(child_pgid, signal.SIGKILL)
    # Verification covers only the groups this run signalled; a record whose
    # ownership check failed was forgotten precisely because it is not ours.
    still_ours = any(group_alive(pgid) for pgid in signalled)
    child_gone = child_pgid <= 0 or not group_alive(child_pgid)
    return not still_ours and child_gone


_JANITOR_CODE = (
    "import sys\n"
    "from scripts.e2e_local import janitor_main\n"
    "janitor_main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))\n"
)

# Keep detached janitors referenced so their Popen objects never garbage-
# collect into a ResourceWarning mid-run; finished entries are reaped here.
_DETACHED: list[subprocess.Popen[bytes]] = []


def janitor_main(run_id: str, child_pgid: int, lock_fd: int) -> None:
    """The detached cleanup tail: finish the kills, then release the lock."""
    cleanup_owned(run_id, child_pgid, grace=_cleanup_grace())
    os.close(lock_fd)


def _spawn_janitor(
    run_id: str, child_pgid: int, lock_fd: int, *, environ: Mapping[str, str]
) -> subprocess.Popen[bytes]:
    for stale in list(_DETACHED):
        if stale.poll() is not None:
            _DETACHED.remove(stale)
    proc = subprocess.Popen(  # noqa: S603 - fixed argv janitor entry
        [sys.executable, "-c", _JANITOR_CODE, run_id, str(child_pgid), str(lock_fd)],
        cwd=ROOT,
        env=dict(environ),
        start_new_session=True,
        pass_fds=(lock_fd,),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _DETACHED.append(proc)
    return proc


def _print_result(result: LocalResult, named: Sequence[str]) -> None:
    for node in named:
        if node in result.passed:
            print(f"PASS {node}")
        elif node in result.failed:
            print(f"FAIL {node}")
        else:
            print(f"PENDING {node}")
    if result.exit_code == 0:
        print("e2e-local: named proofs passed (local subset, not the lane's full proof)")
    elif result.exit_code == 1:
        print("e2e-local: a named proof failed")
    else:
        print("e2e-local: incomplete - proofs are pending or cleanup did not verify")


def run_local(
    nodes: Sequence[str],
    *,
    budget_s: float = LOCAL_BUDGET_S,
    environ: Mapping[str, str] | None = None,
    monotonic: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
    spawn: LocalSpawn | None = None,
    signal_group: Callable[[int, signal.Signals], None] | None = None,
    group_alive: Callable[[int], bool] | None = None,
    read_members: Callable[[int], list[tuple[str, str]]] | None = None,
    forget: Callable[[str, int], None] | None = None,
) -> int:
    """Run the named proofs under the machine guard inside one wall clock.

    The clock starts before validation and covers guard setup, the pytest
    child and cleanup; the last slice of the budget is held back so a normal
    finish can verify that every owned group is gone before the lock is
    released. When verification cannot happen in time, the return value is
    4 and a detached janitor keeps the guard until the kills are done.
    """
    bounds = _bounds(
        monotonic=monotonic,
        sleep=sleep,
        spawn=spawn,
        signal_group=signal_group,
        group_alive=group_alive,
        read_members=read_members,
        forget=forget,
    )
    env = os.environ if environ is None else environ
    start = bounds.monotonic()
    test_deadline = start + budget_s - _cleanup_reserve(budget_s)
    hard = start + budget_s
    try:
        named = _validate_nodes(nodes)
    except LocalUsageError as exc:
        print(f"e2e-local: {exc}", file=sys.stderr)
        return 2
    if entry._attached(env):  # pyright: ignore[reportPrivateUsage]
        print("e2e-local: attach mode has no local budget; use test-e2e-file", file=sys.stderr)
        return 2
    grace = _cleanup_grace()
    try:
        with entry._run_guard(1, environ=env) as (child_env, lock_fd):  # pyright: ignore[reportPrivateUsage]
            assert lock_fd is not None  # guarded mode: attach was refused above
            run_id = child_env[RUN_ID_ENV]
            report_path = guard_dir(environ=env) / f"local-report-{run_id}.jsonl"
            child_env = {**child_env, REPORT_ENV: str(report_path)}
            if bounds.monotonic() >= test_deadline:
                print("e2e-local: budget expired during guard setup", file=sys.stderr)
                return 4
            entry.rename_aside(entry.RESULTS_DIR)
            child = bounds.spawn(build_local_command(named), child_env, lock_fd)
            killed = False
            rc: int | None = None
            while True:
                rc = child.poll()
                if rc is not None:
                    break
                if bounds.monotonic() >= test_deadline:
                    bounds.signal_group(child.pid, signal.SIGTERM)
                    killed = True
                    break
                bounds.sleep(min(_LOCAL_POLL_S, max(0.01, test_deadline - bounds.monotonic())))
            if killed:
                grace_end = min(hard, bounds.monotonic() + grace)
                while bounds.group_alive(child.pid) and bounds.monotonic() < grace_end:
                    bounds.sleep(0.05)
                if bounds.group_alive(child.pid):
                    bounds.signal_group(child.pid, signal.SIGKILL)
            with contextlib.suppress(subprocess.TimeoutExpired):
                child.wait(timeout=max(0.05, hard - bounds.monotonic()))
            collected, reports = _read_report(report_path)
            report_path.unlink(missing_ok=True)
            collected, reports = _match_named(named, collected, reports)
            verified = cleanup_owned(
                run_id,
                child.pid,
                grace=grace,
                monotonic=bounds.monotonic,
                sleep=bounds.sleep,
                signal_group=bounds.signal_group,
                group_alive=bounds.group_alive,
                environ=env,
                forget=bounds.forget,
                read_members=bounds.read_members,
            )
            if not verified:
                janitor_fd = os.dup(lock_fd)
                _spawn_janitor(run_id, child.pid, janitor_fd, environ=child_env)
                print(
                    "e2e-local: cleanup still running; the guard stays held until it finishes",
                    file=sys.stderr,
                )
                return 4
        result = summarize(
            named, collected, reports, child_rc=None if killed else rc, cleanup_pending=False
        )
        _print_result(result, named)
        return result.exit_code
    except E2eRunBusyError as exc:
        print(entry._busy_message(exc), file=sys.stderr)  # pyright: ignore[reportPrivateUsage]
        return 3


# --- pytest plugin (child side; loaded via -p scripts.e2e_local) --------------


def _report_sink() -> str:
    return os.environ.get(REPORT_ENV, "")


def _append_event(path_str: str, event: dict[str, object]) -> None:
    try:
        with open(path_str, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(event) + "\n")
    except OSError:
        return


def pytest_collection_finish(session: pytest.Session) -> None:
    sink = _report_sink()
    if sink:
        _append_event(
            sink, {"event": "collected", "nodeids": [item.nodeid for item in session.items]}
        )


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    sink = _report_sink()
    if sink:
        _append_event(
            sink,
            {
                "event": "report",
                "nodeid": report.nodeid,
                "when": report.when,
                "outcome": report.outcome,
            },
        )
