"""Bounded local E2E entry: a hard wall-clock budget over named proof nodes.

scripts.e2e_run --local (recipe just test-e2e-local) runs explicitly named,
exactly collected E2E nodes under the same machine guard as the other
entries. A lock-owning supervisor process performs every blocking step —
guard probe/reap/reserve, exact collection with validation, the runner
launch, the per-node report and the cleanup — and answers through a reply
file on its own clock; the calling process returns independently once the
reply arrives or its response deadline expires. The pytest child reports
per-node outcomes to a JSONL file written by this module's own plugin
(loaded in the child via -p scripts.e2e_local), so classification never
rests on argv membership or the child's bare exit code.

Exit codes: 0 every named proof passed — a local subset, never the lane's
full proof; 1 a named proof failed; 2 invalid selection or runner error; 3
the machine guard is busy; 4 the budget expired and proofs are missing, or
cleanup could not be verified in time. A proof counts only when the report
names setup, call and teardown passed; a skip or a run cut by the deadline
is pending, never green, and a runner that died by signal or internal error
is 2 even when its report stream claims passes.

Ownership is fail-closed. Cleanup signals only groups whose identity is
positively readable: recorded stacks through their run-id/marker scan, the
runner's group and any unrecorded group through a /proc scan for the run id
(the registry records a stack only after it spawned, so the scan closes the
publication gap). An alive group with an unreadable scan is unknown — it is
never signalled, never forgotten, and keeps the run unverified. A readable
scan that names no member of this run confirms a group foreign: forgotten
without a signal. A record is forgotten only once its group is positively
gone, and every escalation from TERM to KILL re-checks identity first, so a
pid reassigned in the grace window is never signalled. When the budget
cannot verify cleanup, the supervisor keeps the guard and finishes the
kills after the caller has already received its answer — and the same
holds when the supervisor itself fails mid-run: the exception is handled
inside the held guard, so cleanup never runs unguarded. There is no
janitor spawned at the last second and no lock handoff that could fail —
the supervisor acquired the lock itself, before any launch. If the
supervisor cannot establish ownership or lock status at all, it fails
closed and holds the guard rather than releasing it blind.

All output paths of a local run live in a per-run workspace under the guard
directory (report, reply, the runner's own Playwright --output), routed
through per-run naming: the repository's real test-results directory and
any shared probe file are never renamed, read or written.

The full, passthrough and attached entries keep their exact behavior; this
module is reached only through --local. Stdlib plus the guard module plus
the measured-map library (scripts.e2e_map, read-only); the child-side
plugin section imports pytest itself, exactly where it runs.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess  # nosec B404 - fixed argv invocations built here, no shell
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from app.kernel.testing.e2e_guard import (
    RUN_ID_ENV,
    E2eRunBusyError,
    ProcessRecord,
    forget_process,
    guard_dir,
    read_records,
    record_ownership,
)
from app.kernel.testing.e2e_guard import (
    group_matches_run_id as _guard_group_matches_run_id,
)
from app.kernel.testing.e2e_guard import scan_run_groups as _guard_scan_run_groups
from scripts import e2e_run as entry
from scripts.e2e_map import (
    DEFAULT_MAP_PATH,
    WRONG_SOURCE_REASON,
    FileChange,
    load_map,
    rank_nodes,
)
from scripts.e2e_map import (
    changed_files as e2e_map_changed_files,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence
    from contextlib import AbstractContextManager

    import pytest

    class _Child(Protocol):
        pid: int

        def poll(self) -> int | None: ...

        def wait(self, timeout: float | None = None) -> int: ...

    class SupervisorHandle(Protocol):
        """The parent's view of the supervisor process (poll only)."""

        def poll(self) -> int | None: ...

    LocalSpawn = Callable[[Sequence[str], Mapping[str, str], int | None], _Child]
    GuardFactory = Callable[..., AbstractContextManager[tuple[dict[str, str], int | None]]]
    ScanFn = Callable[[str], Sequence[int] | None]

REPORT_ENV = "NARRE_E2E_LOCAL_REPORT"
COLLECT_STDERR_FILE = "collect-stderr.log"
LOCAL_BUDGET_S = 300.0
# Optional candidates from the measured map (task 2): strictly opt-in, read
# only from a previously imported, verified copy - never the network.
MAP_OPTIN_ENV = "NARRE_E2E_LOCAL_MAP"
MAP_PATH_ENV = "NARRE_E2E_LOCAL_MAP_PATH"
# The child sorts its session with the named proofs first (execution order,
# not just argv order) whenever candidates joined the line.
NAMED_ORDER_ENV = "NARRE_E2E_LOCAL_NAMED"
CANDIDATE_SETUP_S = 10.0
UNKNOWN_DURATION_S = 10.0
_LAUNCH_SLACK_S = 0.5  # poll granularity behind the reserve-aware launch check
_LOCAL_POLL_S = 0.1
_TERM_POLL_S = 0.05
_FORK_SLACK_S = 6.0  # the caller waits this much past the budget for the reply
# (covers the supervisor's interpreter boot and its own deadline overshoot)
_CONTINUATION_PAUSE_S = 2.0  # between unverified-cleanup retry rounds
ROOT = Path(__file__).resolve().parents[1]
GIT = shutil.which("git") or "git"
REPLY_FILE = "reply.json"
RUN_REPORT_FILE = "report.jsonl"
COLLECT_REPORT_FILE = "collect.jsonl"
RUNNER_STDOUT_FILE = "runner-stdout.log"
SUPERVISOR_STDERR_FILE = "supervisor-stderr.log"
CANDIDATE_REPORT_FILE = "candidates.jsonl"
PLAN_FILE = "plan.json"
COLLECT_STDERR_KEEP = 400
RESULTS_SUBDIR = "results"


class LocalUsageError(Exception):
    """The requested selection cannot be a named proof."""


class LocalCollectionError(Exception):
    """The exact-collection child failed; carries its own excerpt."""


class LocalPendingCleanupError(LocalCollectionError):
    """The candidate collector could not be confirmed dead.

    The named runner must never overlap its live group: the supervisor
    answers 4 and the guarded continuation finishes the kill.
    """

    def __init__(self, pgid: int, message: str) -> None:
        super().__init__(message)
        self.pgid = pgid


@dataclass(frozen=True)
class LocalResult:
    """Outcome classification of the named proofs, in caller order.

    The optional map candidates are reported beside the named proofs; only
    their failures gate the exit code, their omission never does.
    """

    exit_code: int
    passed: list[str] = field(default_factory=list[str])
    failed: list[str] = field(default_factory=list[str])
    pending: list[str] = field(default_factory=list[str])
    optional_passed: list[str] = field(default_factory=list[str])
    optional_failed: list[str] = field(default_factory=list[str])
    optional_pending: list[str] = field(default_factory=list[str])


@dataclass(frozen=True)
class SupervisionSpec:
    """What one supervised run does; the process boundary carries it."""

    nodes: tuple[str, ...]
    budget_s: float
    env: Mapping[str, str]
    workspace: Path


@dataclass(frozen=True)
class Reply:
    """The supervisor's answer: the classification plus the cleanup truth.

    note carries why no map candidates ran, when the run was opted in.
    """

    result: LocalResult
    verified: bool
    detail: str = ""
    note: str = ""


@dataclass(frozen=True)
class _Bounds:
    """Everything the supervisor touches at the process boundary."""

    monotonic: Callable[[], float]
    sleep: Callable[[float], None]
    spawn: LocalSpawn
    signal_group: Callable[[int, signal.Signals], None]
    group_alive: Callable[[int], bool]
    read_members: Callable[[int], Sequence[tuple[str, str]]] | None
    forget: Callable[[str, int], None]
    scan: ScanFn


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
    collect = "--collect-only" in cmd
    stderr_fd: int | None = None
    stdout_fd: int | None = None
    if collect:
        sink = env.get(REPORT_ENV, "")
        if sink:
            # the collect child's own stderr lands in the run's workspace, so
            # a failed collection can quote it instead of a generic message
            stderr_fd = os.open(
                Path(sink).parent / COLLECT_STDERR_FILE,
                os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                0o600,
            )
    else:
        sink = env.get(REPORT_ENV, "")
        if sink:
            # the runner's stdout goes to the run's workspace: the supervisor's
            # own stdout is discarded, and a failed run keeps the output
            stdout_fd = os.open(
                Path(sink).parent / RUNNER_STDOUT_FILE,
                os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                0o600,
            )
    try:
        return subprocess.Popen(  # noqa: S603 - argv built here from validated node ids
            [*cmd],
            cwd=ROOT,
            env={**env, "PYTHONPATH": str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")},
            pass_fds=(lock_fd,) if lock_fd is not None else (),
            stdout=stdout_fd if stdout_fd is not None else None,
            stderr=stderr_fd,
            start_new_session=True,
        )
    finally:
        if stderr_fd is not None:
            os.close(stderr_fd)
        if stdout_fd is not None:
            os.close(stdout_fd)


def _default_scan(run_id: str, *, excluded: Sequence[int]) -> Sequence[int] | None:
    return _guard_scan_run_groups(run_id, exclude=excluded)


def _bounds(
    *,
    monotonic: Callable[[], float] | None,
    sleep: Callable[[float], None] | None,
    spawn: LocalSpawn | None,
    signal_group: Callable[[int, signal.Signals], None] | None,
    group_alive: Callable[[int], bool] | None,
    read_members: Callable[[int], Sequence[tuple[str, str]]] | None,
    forget: Callable[[str, int], None] | None,
    scan: ScanFn | None,
) -> _Bounds:
    own_pgid = os.getpgid(0)
    return _Bounds(
        monotonic=monotonic or time.monotonic,
        sleep=sleep or time.sleep,
        spawn=spawn or _default_spawn,
        signal_group=signal_group or _default_signal_group,
        group_alive=group_alive or _default_group_alive,
        read_members=read_members,
        forget=forget or forget_process,
        scan=scan or (lambda run_id: _default_scan(run_id, excluded=(own_pgid,))),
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


def build_collect_command(nodes: Sequence[str]) -> list[str]:
    """The exact-collection line: same config and marker filter as the run.

    The child reports the collected node ids through the same plugin the run
    uses, so selection validation sees exactly the set a run would execute.
    """
    return [
        "uv",
        "run",
        "pytest",
        *nodes,
        "--collect-only",
        "-q",
        "-m",
        "e2e",
        "-c",
        "pyproject.toml",
        "-p",
        "scripts.e2e_local",
    ]


def build_local_command(nodes: Sequence[str], workspace: Path) -> list[str]:
    """The pytest line for the named proofs: no worker fan-out, no extra args.

    The repository config is named explicitly: pytest would otherwise settle
    on a configless rootdir and drop the repo's markers and paths. The
    Playwright output goes to the run's own workspace directory, so the
    repository's real test-results directory is never created, read or
    renamed by a local run.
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
        f"--output={workspace / RESULTS_SUBDIR}",
        "-c",
        "pyproject.toml",
        "-p",
        "scripts.e2e_local",
    ]


def build_candidate_collect_command(files: Sequence[str]) -> list[str]:
    """The supervised exact-collection line over the candidate files.

    The same plugin reports the collected node ids the run would execute,
    so eligibility is decided against real collection, never argv hope.
    """
    return [
        "uv",
        "run",
        "pytest",
        *files,
        "--collect-only",
        "-q",
        "-m",
        "e2e",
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


# --- the optional measured-map planner (task 2) -------------------------------


@dataclass(frozen=True)
class _Planner:
    """The seams the optional planning reads; typed for injection."""

    now: Callable[[], datetime]
    merge_base: Callable[[], str]
    changes: Callable[[str], Sequence[FileChange]]
    # the allowlist may carry None-suite entries so probe-shaped nodes stay
    # schedulable in the fakes; production resolvers answer real suites only
    owed_suites: Callable[[float], Collection[str | None] | None]
    collect: Callable[[Sequence[str], float], set[str]]


def _suite_of(node_or_path: str) -> str | None:
    """The E2E suite a node or suite path belongs to."""
    path = node_or_path.partition("::")[0]
    parts = Path(path).parts
    if len(parts) >= 3 and parts[0] == "app" and parts[1] == "capabilities":
        return parts[2]
    if parts and parts[0] == "e2e":
        return "shell"
    return None


def _owed_suites(deadline: float) -> set[str | None] | None:
    """The suites the resolver owes for the current change, or None.

    None means the resolver could not answer; the candidates are then
    dropped entirely (named proofs only) - a resolver failure must never
    turn into an unfiltered candidate set. Suite-less nodes never survive:
    production answers carry real suites, so a node the resolver cannot
    attribute to an owed suite is not a candidate.

    The resolver subprocess is bounded by the optional-planning deadline:
    a stalled resolver is killed at the timeout (subprocess.run does that)
    and the run falls back to the named proofs instead of holding the guard.
    """
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        print("e2e-local: affected resolver skipped: no budget left", file=sys.stderr)
        return None

    def bounded(cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
            cmd,
            timeout=max(1.0, remaining),
            **kwargs,  # type: ignore[arg-type]
        )

    try:
        paths = entry.resolve_affected("affected", runner=bounded)
    except (entry.AffectedError, OSError, subprocess.TimeoutExpired) as exc:
        # the expected failure family: a fallback, named proofs only, and
        # the reason printed. Anything else is a defect and surfaces.
        print(f"e2e-local: affected resolver failed ({exc})", file=sys.stderr)
        return None
    suites = {_suite_of(path) for path in paths}
    suites.discard(None)
    return suites


def _collect_candidates(
    spec: SupervisionSpec,
    child_env: Mapping[str, str],
    run_id: str,
    lock_fd: int | None,
    bounds: _Bounds,
    test_deadline: float,
    hard: float,
    grace: float,
) -> Callable[[Sequence[str], float], set[str]]:
    """Supervised exact collection over the candidate files, nothing more.

    The deadline arrives from the planner: the remaining wall clock minus
    the named proofs' reserve, so optional collection can never eat the
    time the proofs are owed.
    """

    def collect(files: Sequence[str], deadline: float) -> set[str]:
        if not files:
            return set()
        if bounds.monotonic() >= deadline:
            # a budget reason, not a misleading no-match: the planner
            # surfaces it and the run stays named-only
            raise LocalCollectionError("candidate collection ran out of budget")
        collected, _pgid = _collect_exact(
            spec,
            child_env,
            run_id,
            lock_fd,
            bounds,
            deadline,
            deadline,  # the halt may not outlive the allowance either
            grace,
            sink_name=CANDIDATE_REPORT_FILE,
            command=build_candidate_collect_command(files),
        )
        if collected is None:
            # the halt may have run out of time (a TERM-resistant collector):
            # confirm its death inside the budget, or fail closed instead of
            # letting the named runner start over the live group
            cleaned = cleanup_owned(
                run_id,
                _pgid,
                grace=grace,
                until=hard,
                monotonic=bounds.monotonic,
                sleep=bounds.sleep,
                signal_group=bounds.signal_group,
                group_alive=bounds.group_alive,
                environ=spec.env,
                forget=bounds.forget,
                read_members=bounds.read_members,
                scan_run_groups=bounds.scan,
            )
            if not cleaned:
                raise LocalPendingCleanupError(_pgid, "candidate collector cleanup is pending")
            raise LocalCollectionError("candidate collection ran out of budget")
        return collected

    return collect


def _candidate_ids_valid(ids: Collection[str], files: Collection[str]) -> bool:
    """Every collected id must be an exact node spelling of a collected file.

    Text lines, options or ids of files nobody asked for cannot become
    candidates: they are rejected wholesale, and the run stays named-only.
    """
    for node_id in ids:
        path, sep, rest = node_id.partition("::")
        if not sep or not rest or path not in files:
            return False
        if node_id.startswith("-") or " " in node_id:
            return False
    return True


def _discover_base_ref(git: Callable[..., list[str] | None]) -> str | None:
    """The remote default branch, mirroring scripts.affected.default_base.

    ``git`` is one bounded query (None when git cannot answer); the order is
    the resolver's: a remote HEAD, then narrare/main, then origin/main.
    """
    for remote in git("remote") or []:
        head = git("symbolic-ref", "--quiet", f"refs/remotes/{remote}/HEAD")
        if head:
            candidate = head[0].removeprefix("refs/remotes/")
            if git("rev-parse", "--verify", "--quiet", f"refs/remotes/{candidate}"):
                return candidate
    for candidate in ("narrare/main", "origin/main"):
        if git("rev-parse", "--verify", "--quiet", f"refs/remotes/{candidate}"):
            return candidate
    return None


def _calendar_now() -> datetime:
    """The planner's calendar clock (tests freeze it; the TTL applies to it)."""
    return datetime.now(UTC)


def _real_planner(
    spec: SupervisionSpec,
    child_env: Mapping[str, str],
    run_id: str,
    lock_fd: int | None,
    bounds: _Bounds,
    test_deadline: float,
    hard: float,
    grace: float,
) -> _Planner:
    """The production seams: git for the basis, the resolver for the allowlist."""

    def _bounded_git(*args: str) -> list[str] | None:
        """One git query bounded by the optional-planning deadline."""
        remaining = test_deadline - bounds.monotonic()
        if remaining <= 0:
            return None
        try:
            proc = subprocess.run(  # noqa: S603  # nosec  # fixed argv, no shell
                [GIT, *args],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=max(1.0, min(30.0, remaining)),
            )
        except OSError, subprocess.TimeoutExpired:
            return None
        return proc.stdout.splitlines() if proc.returncode == 0 else None

    def _merge_base() -> str:
        # the same remote default-branch discovery as affected.default_base,
        # bounded: a stalled git query falls back to named-only instead of
        # holding the guard past the deadline
        base_ref = _discover_base_ref(_bounded_git)
        if not base_ref:
            return ""
        answered = _bounded_git("merge-base", "HEAD", base_ref)
        return answered[0].strip() if answered else ""

    def _changes(basis: str) -> Sequence[FileChange]:
        return e2e_map_changed_files(basis)

    return _Planner(
        now=_calendar_now,
        merge_base=_merge_base,
        changes=_changes,
        owed_suites=_owed_suites,
        collect=_collect_candidates(
            spec, child_env, run_id, lock_fd, bounds, test_deadline, hard, grace
        ),
    )


def _plan_optional(
    named: Sequence[str],
    bounds: _Bounds,
    env: Mapping[str, str],
    test_deadline: float,
    planner: _Planner,
) -> tuple[list[str], str | None, float]:
    """Choose optional candidates within the budget the proofs leave over.

    The imported, verified map is the only source of candidates. Every
    failure is a reason string and an empty list: the named proofs run
    alone, never an unfiltered or half-validated candidate set. The named
    proofs' measured time is held back FIRST - candidate collection is
    bounded by the deadline minus that reserve, so slow optional work can
    never eat the time the proofs are owed - and the reserve is returned
    so the supervisor can recheck it right before the launch.
    """
    basis = planner.merge_base()
    map_path = Path(str(env.get(MAP_PATH_ENV) or DEFAULT_MAP_PATH))
    moment = planner.now()
    loaded = (
        load_map(map_path, expected_commit=basis, expected_nodes=(), now=moment)
        if basis
        else load_map(map_path, expected_commit="", expected_nodes=(), now=moment)
    )
    exact_lines = bool(basis) and loaded.map is not None and loaded.map.source_commit == basis
    if loaded.map is None and loaded.reason == WRONG_SOURCE_REASON:
        # a trusted artifact from another main state: still usable, but the
        # exact-line tier is off - only validated file evidence may rank
        loaded = load_map(map_path, expected_commit="", expected_nodes=(), now=moment)
        exact_lines = False
    if loaded.map is None or loaded.reason:
        return [], loaded.reason or "unusable map", 0.0
    graph = loaded.map
    # the map speaks root-relative node ids; the caller may spell a proof
    # absolutely. Required-set membership and the duration reserve must see
    # the recorded spelling, or the proof re-enters the candidates and its
    # measured time escapes the reserve.
    recorded_named = [
        next((variant for variant in _node_variants(node) if variant in graph.nodes), node)
        for node in named
    ]
    named_reserve = sum(graph.durations.get(node, UNKNOWN_DURATION_S) for node in recorded_named)
    allowance_deadline = test_deadline - named_reserve
    changes: Sequence[FileChange] = planner.changes(basis) if basis else []
    ranked = rank_nodes(
        changes,
        graph,
        eligible=set(graph.nodes),
        required=recorded_named,
        exact_lines=exact_lines,
    )
    owed = planner.owed_suites(allowance_deadline)
    if owed is None:
        return [], "resolver unavailable; running the named proofs only", named_reserve
    ranked = [node for node in ranked if _suite_of(node) in owed]
    files = sorted({node.partition("::")[0] for node in ranked})
    try:
        collected = planner.collect(files, allowance_deadline)
    except LocalPendingCleanupError:
        raise  # the supervisor must keep the guard and finish the kill
    except LocalCollectionError as exc:
        return [], f"candidate collection failed: {exc}", named_reserve
    if not _candidate_ids_valid(collected, files):
        return (
            [],
            ("candidate collection produced non-node output; running the named proofs only"),
            named_reserve,
        )
    eligible = [node for node in ranked if set(_node_variants(node)) & collected]
    if not eligible:
        return [], "the map suggests no eligible candidate for this branch", named_reserve
    budget_left = allowance_deadline - bounds.monotonic()
    if budget_left <= 0:
        return [], "no budget left after the named proofs", named_reserve
    chosen: list[str] = []
    seen = {_suite_of(node) for node in named}
    for node in eligible:
        suite = _suite_of(node)
        estimate = graph.durations.get(node, UNKNOWN_DURATION_S) + (
            CANDIDATE_SETUP_S if suite not in seen else 0.0
        )
        if estimate > budget_left:
            continue
        chosen.append(node)
        budget_left -= estimate
        if suite:
            seen.add(suite)
    if not chosen:
        return [], "no candidate fits the budget left by the named proofs", named_reserve
    return chosen, None, named_reserve


def _launch_plan(
    optional: Sequence[str], *, now: float, deadline: float, named_reserve: float
) -> tuple[list[str], str | None]:
    """What survives to the launch: candidates only while the reserve holds.

    The reserve protects the NAMED proofs from optional work. Once the
    deadline minus the reserve is spent, the optional plan is dropped with
    a reason - the named proofs themselves are governed by the real
    deadline alone, checked by the caller.
    """
    if optional and now > deadline - named_reserve + _LAUNCH_SLACK_S:
        return [], "candidate plan dropped: the named reserve was needed"
    return list(optional), None


def _named_child_ids(named: Sequence[str], collected: set[str]) -> list[str]:
    """The collected spellings of the named proofs, in the caller's order."""
    ids: list[str] = []
    for node in named:
        hit = next((variant for variant in _node_variants(node) if variant in collected), None)
        ids.append(hit if hit is not None else node)
    return ids


def _named_first_items(items: Sequence[pytest.Item], named: Sequence[str]) -> list[pytest.Item]:
    """The session reordered: named proofs first (in order), the rest after.

    This is the execution-order guarantee: a shuffling plugin or any other
    reorder hook may run first - this one is declared trylast - but the
    session that reaches the runner always starts with the named proofs.
    """
    order = {nodeid: index for index, nodeid in enumerate(named)}
    named_items = [item for item in items if getattr(item, "nodeid", "") in order]
    named_items.sort(key=lambda item: order[getattr(item, "nodeid", "")])
    rest = [item for item in items if getattr(item, "nodeid", "") not in order]
    return [*named_items, *rest]


def _write_plan(workspace: Path, optional: Sequence[str], reason: str | None) -> None:
    payload = json.dumps({"optional": list(optional), "reason": reason})
    with contextlib.suppress(OSError):
        (workspace / PLAN_FILE).write_text(payload, encoding="utf-8")


def _read_plan(workspace: Path) -> tuple[list[str], str | None]:
    try:
        data = json.loads((workspace / PLAN_FILE).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return [], None
    if not isinstance(data, dict):
        return [], None
    values = cast("dict[str, object]", data)
    raw = values.get("optional")
    optional = [str(node) for node in cast("list[object]", raw)] if isinstance(raw, list) else []
    reason = values.get("reason")
    return optional, reason if isinstance(reason, str) else None


def _new_workspace(env: Mapping[str, str]) -> Path:
    """A fresh per-run directory under the guard root (output routing)."""
    base = guard_dir(environ=env)
    workspace = base / f"local-{os.getpid()}-{time.time_ns()}"
    workspace.mkdir(mode=0o700)
    return workspace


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


def _collection_failure_message(rc: int, workspace: Path) -> str:
    """The runner-error message for a failed collection, with an excerpt."""
    excerpt = ""
    try:
        raw = (workspace / COLLECT_STDERR_FILE).read_text(encoding="utf-8", errors="replace")
        excerpt = raw.strip()[-COLLECT_STDERR_KEEP:]
    except OSError:
        return f"the exact-collection run failed (pytest exit {rc})"
    return f"the exact-collection run failed (pytest exit {rc}): {excerpt}"


def _resolve_exact(named: Sequence[str], collected: set[str]) -> list[str]:
    """Caller spellings that each name exactly one collected node.

    A bare file, an option or a parametrized stem never matches: a stem
    would change the collection — it selects every parameter variant — so
    the run refuses it before any test executes.
    """
    resolved: list[str] = []
    seen: set[str] = set()
    for node in named:
        hit = next((variant for variant in _node_variants(node) if variant in collected), None)
        if hit is None:
            raise LocalUsageError(
                "not an exact collected node (a parametrized stem or an unknown id "
                f"cannot be a named proof): {node}"
            )
        if hit not in seen:
            seen.add(hit)
            resolved.append(node)
    return resolved


def summarize(
    named: Sequence[str],
    collected: set[str],
    reports: Mapping[str, Mapping[str, str]],
    *,
    child_rc: int | None,
    cleanup_pending: bool,
    halted: bool = False,
    optional: Sequence[str] = (),
) -> LocalResult:
    """Classify the named proofs from reported phases, not from argv.

    A proof passed only when setup, call and teardown all reported passed;
    a skip or a run cut short by the deadline is pending, never green. A
    runner that exited cleanly but never collected a named proof lied about
    the selection (exit 2), and so did a runner that died by signal or
    internal error — its report stream is not trusted to make the run green.
    Pending cleanup makes the whole run incomplete (exit 4).

    The optional map candidates are classified the same way and reported
    beside the proofs; a candidate failure gates the run red, but a
    candidate that never ran does not - the named proofs alone decide a
    clean exit.
    """
    passed: list[str] = []
    failed: list[str] = []
    pending: list[str] = []
    optional_passed: list[str] = []
    optional_failed: list[str] = []
    optional_pending: list[str] = []
    invalid = False
    runner_error = child_rc is not None and child_rc not in (0, 1)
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
    for node in optional:
        outcomes = reports.get(node) or {}
        if node not in collected or not outcomes:
            optional_pending.append(node)
            continue
        if "failed" in outcomes.values():
            optional_failed.append(node)
        elif (
            outcomes.get("setup") == "passed"
            and outcomes.get("call") == "passed"
            and outcomes.get("teardown") == "passed"
        ):
            optional_passed.append(node)
        else:
            optional_pending.append(node)
    if cleanup_pending:
        exit_code = 4
    elif invalid or runner_error:
        exit_code = 2
    elif failed or optional_failed:
        exit_code = 1
    elif pending:
        exit_code = 4
    elif halted:
        # the deadline interrupted the runner after it reported: the proofs
        # may have passed, but the run never completed, so it is not green
        exit_code = 4
    elif child_rc == 1:
        exit_code = 2  # a failing exit with no failing report is not green either
    else:
        exit_code = 0
    return LocalResult(
        exit_code=exit_code,
        passed=passed,
        failed=failed,
        pending=pending,
        optional_passed=optional_passed,
        optional_failed=optional_failed,
        optional_pending=optional_pending,
    )


def _terminate_group(
    pgid: int,
    *,
    owns_now: Callable[[], bool | None],
    grace: float,
    until: float | None,
    monotonic: Callable[[], float],
    sleep: Callable[[float], None],
    signal_group: Callable[[int, signal.Signals], None],
    group_alive: Callable[[int], bool],
) -> bool:
    """TERM, wait within grace, re-check identity, then KILL; resolved?

    The caller has just confirmed ownership before the TERM; the escalation
    re-checks it fresh, so a pid reassigned during the grace window is never
    signalled. True means the group is positively gone — or the re-check
    left ownership unproved after a readable scan. False means death could
    not be confirmed (or identity became unreadable): the caller must keep
    any record and any guard.
    """
    if not group_alive(pgid):
        return True
    signal_group(pgid, signal.SIGTERM)
    end = monotonic() + grace
    if until is not None:
        end = min(end, until)
    while group_alive(pgid) and monotonic() < end:
        sleep(_TERM_POLL_S)
    if not group_alive(pgid):
        return True
    if until is not None and monotonic() >= until:
        return False  # the budget is spent: the continuation escalates after the reply
    ownership = owns_now()
    if ownership is not True:
        return ownership is False
    signal_group(pgid, signal.SIGKILL)
    end = monotonic() + grace
    if until is not None:
        end = min(end, until)
    while group_alive(pgid) and monotonic() < end:
        sleep(_TERM_POLL_S)
    return not group_alive(pgid)


def cleanup_owned(
    run_id: str,
    child_pgid: int,
    *,
    grace: float,
    until: float | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    signal_group: Callable[[int, signal.Signals], None] = _default_signal_group,
    group_alive: Callable[[int], bool] = _default_group_alive,
    records: Sequence[ProcessRecord] | None = None,
    environ: Mapping[str, str] | None = None,
    forget: Callable[[str, int], None] = forget_process,
    read_members: Callable[[int], Sequence[tuple[str, str]]] | None = None,
    scan_run_groups: Callable[[str], Sequence[int] | None] | None = None,
) -> bool:
    """Terminate this run's own groups; True when every owned group is gone.

    Every signal needs a positively readable identity first: recorded
    stacks through their run-id/marker scan, the runner child and any
    unrecorded group through a /proc scan for the run id. An alive group
    with an unavailable scan is unknown — never signalled, never forgotten,
    and the run stays unverified so the guard is not released. A readable
    scan that names no member of this run confirms a group foreign: it is
    forgotten without a signal. A record whose members are readable but
    none proves the recorded identity is forgotten the same way, without a
    signal: naming the run does not identify the group. A record that was
    signalled is forgotten once its group is positively gone — after the
    escalation's death is confirmed, not when the SIGKILL was merely sent
    — or when the escalation re-check leaves ownership unproved after a
    readable scan: resolved without another signal, though the group may
    still live. Verification is poll-based: a group counts as gone only
    once the OS no longer lists it.
    """
    unresolved = False
    handled: set[int] = set()

    def _scan() -> Sequence[int] | None:
        if scan_run_groups is not None:
            return scan_run_groups(run_id)
        # the child's own group stays in the scan: the scan phase below skips
        # it explicitly, and the child section needs its membership to tell
        # "alive and ours" from "confirmed foreign" — excluding it would read
        # a resistant child as foreign and release the guard with it alive.
        return _guard_scan_run_groups(run_id, exclude=(os.getpgid(0),))

    def _scan_contains(pgid: int) -> bool | None:
        found = _scan()
        if found is None:
            return None  # the scan could not read: unknown, never foreign
        return pgid in found

    def _record_owns_now(record: ProcessRecord) -> bool | None:
        if read_members is not None:
            return record_ownership(record, read_group_members=read_members)
        return record_ownership(record)

    own = [
        record
        for record in (records if records is not None else read_records(environ=environ))
        if record.run_id == run_id
    ]
    for record in own:
        pgid = record.pgid
        if pgid <= 0 or pgid in handled:
            continue
        handled.add(pgid)
        if not group_alive(pgid):
            forget(record.run_id, record.pid)  # positively gone
            continue
        ownership = _record_owns_now(record)
        if ownership is None:
            unresolved = True  # alive but ownership unreadable: retain, signal nothing
            continue
        if ownership is False:
            forget(record.run_id, record.pid)  # readable scan, ownership unproved: never signal
            continue
        if not _terminate_group(
            pgid,
            owns_now=lambda record=record: _record_owns_now(record),
            grace=grace,
            until=until,
            monotonic=monotonic,
            sleep=sleep,
            signal_group=signal_group,
            group_alive=group_alive,
        ):
            unresolved = True  # signalled, death unconfirmed: record retained
        else:
            forget(record.run_id, record.pid)  # death confirmed
    found = _scan()
    if found is None:
        unresolved = True  # unrecorded groups cannot be accounted for
    else:
        for pgid in found:
            if pgid <= 0 or pgid in handled or pgid == child_pgid:
                continue
            if not group_alive(pgid):
                continue
            # the phase scan is a snapshot: re-check ownership right before
            # the signal, so a pgid reused since the scan is never signalled
            if _scan_contains(pgid) is not True:
                continue
            handled.add(pgid)
            if not _terminate_group(
                pgid,
                owns_now=lambda pgid=pgid: _scan_contains(pgid),
                grace=grace,
                until=until,
                monotonic=monotonic,
                sleep=sleep,
                signal_group=signal_group,
                group_alive=group_alive,
            ):
                unresolved = True
    if child_pgid > 0 and child_pgid not in handled and group_alive(child_pgid):
        handled.add(child_pgid)

        def _reap_child() -> None:
            """Reap our direct descendant so its death becomes observable.

            A killed child lingers as a zombie until its parent waits on it;
            the zombie keeps the group listed (killpg succeeds) and its
            members unreadable, which would hold the guard forever on an
            already-dead child.
            """
            with contextlib.suppress(ChildProcessError):
                os.waitpid(-child_pgid, os.WNOHANG)

        # the child is ours by construction (this body spawned it), so a
        # listed group with an unreadable environ (a lingering zombie after
        # the deadline kill) is unresolved and keeps the guard until it is
        # reaped; a readable scan naming another run means the pgid was
        # recycled and is left alone
        def _child_identity() -> bool | None:
            """Ours / foreign / unknown for the runner child (tri-state).

            The child is ours by construction, so a scan that positively
            names its group settles ownership. Scan membership alone cannot
            settle the negative: a zombie-only group - an unreaped member
            exposes no readable environ - is omitted by the scan and would
            read as confirmed foreign while the group is still listed. The
            per-member read makes that case unknown (record and guard stay
            until the member is reaped); a readable member without the run
            id is what confirms the pgid was recycled.
            """
            _reap_child()
            membership = _scan_contains(child_pgid)
            match = _guard_group_matches_run_id(child_pgid, run_id)
            if membership is True or match is True:
                return True
            if membership is False and match is False:
                return False
            return None

        carries = _child_identity()

        def _child_owns() -> bool | None:
            return _child_identity()

        def _child_alive(pgid: int) -> bool:
            _reap_child()
            return group_alive(pgid)

        if carries is None:
            unresolved = True  # identity unreadable: fail closed, signal nothing
        elif carries and not _terminate_group(
            child_pgid,
            owns_now=_child_owns,
            grace=grace,
            until=until,
            monotonic=monotonic,
            sleep=sleep,
            signal_group=signal_group,
            group_alive=_child_alive,
        ):
            unresolved = True
    return not unresolved


def _halt_child(
    child: _Child,
    *,
    bounds: _Bounds,
    run_id: str,
    test_deadline: float,
    hard: float,
    grace: float,
) -> None:
    """TERM the child's group and settle it within the remaining budget.

    Reaps the child while waiting — a zombie keeps its process group listed
    and would read as an unconfirmed death. The escalation to KILL re-checks
    the group's run-id membership each round and runs only while the budget
    lasts; once it is spent the guarded continuation escalates after the
    reply, so an unconfirmed death keeps the guard instead of being released
    blind.
    """
    bounds.signal_group(child.pid, signal.SIGTERM)
    end = min(hard, bounds.monotonic() + grace)
    while bounds.monotonic() < end:
        with contextlib.suppress(Exception):
            child.wait(timeout=_TERM_POLL_S)
        if not bounds.group_alive(child.pid):
            return
        bounds.sleep(_TERM_POLL_S)
    while bounds.monotonic() < hard and bounds.group_alive(child.pid):
        found = bounds.scan(run_id)
        if found is None or child.pid not in found:
            return  # identity unreadable or gone foreign: never signal blind
        bounds.signal_group(child.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            child.wait(timeout=_TERM_POLL_S)
        if not bounds.group_alive(child.pid):
            return
        bounds.sleep(_TERM_POLL_S)


def _watch(
    child: _Child,
    bounds: _Bounds,
    run_id: str,
    test_deadline: float,
    hard: float,
    grace: float,
) -> tuple[bool, int | None]:
    """Wait for the runner within the deadline; on overrun, halt its group.

    Returns (halted_by_supervisor, child_rc). The TERM goes to the group the
    supervisor itself spawned moments ago (identity by construction — the
    pid was alive as of the last poll); the KILL escalation re-checks the
    group's run-id membership so a reassigned pid is never signalled.
    """
    killed = False
    rc: int | None = None
    while True:
        rc = child.poll()
        if rc is not None:
            break
        now = bounds.monotonic()
        if now >= test_deadline:
            bounds.signal_group(child.pid, signal.SIGTERM)
            killed = True
            break
        bounds.sleep(min(_LOCAL_POLL_S, max(0.01, test_deadline - now)))
    if killed:
        _halt_child(
            child,
            bounds=bounds,
            run_id=run_id,
            test_deadline=test_deadline,
            hard=hard,
            grace=grace,
        )
    with contextlib.suppress(Exception):
        child.wait(timeout=max(0.05, hard - bounds.monotonic()))
    return killed, (None if killed else rc)


def _collect_exact(
    spec: SupervisionSpec,
    child_env: Mapping[str, str],
    run_id: str,
    lock_fd: int | None,
    bounds: _Bounds,
    test_deadline: float,
    hard: float,
    grace: float,
    *,
    sink_name: str = COLLECT_REPORT_FILE,
    command: Sequence[str] | None = None,
) -> tuple[set[str] | None, int]:
    """Exact collection under the guard, before any test may launch.

    Returns (collected, collect_pgid). collected is None when the deadline
    stopped selection: the collect child was already halted within hard, so
    no run may launch afterwards. The same supervised shape collects the
    optional candidate files, into their own sink and over their own argv.
    """
    sink = spec.workspace / sink_name
    env = {**child_env, REPORT_ENV: str(sink)}
    env.pop("PYTEST_ADDOPTS", None)  # only the named nodes may run
    child = bounds.spawn(
        command if command is not None else build_collect_command(list(spec.nodes)),
        env,
        lock_fd,
    )
    while True:
        rc = child.poll()
        if rc is not None:
            collected, _reports = _read_report(sink)
            if rc not in (0, 5):
                # an import or conftest error: a runner error with the child's
                # own words, never a misleading unknown-id message
                raise LocalCollectionError(_collection_failure_message(rc, spec.workspace))
            return collected, child.pid
        now = bounds.monotonic()
        if now >= test_deadline:
            _halt_child(
                child,
                bounds=bounds,
                run_id=run_id,
                test_deadline=test_deadline,
                hard=hard,
                grace=grace,
            )
            return None, child.pid
        bounds.sleep(min(_LOCAL_POLL_S, max(0.01, test_deadline - now)))


def _finish_cleanup(
    run_id: str,
    child_pgid: int,
    *,
    bounds: _Bounds,
    grace: float,
    environ: Mapping[str, str],
    read_members: Callable[[int], Sequence[tuple[str, str]]] | None,
) -> None:
    """Keep the guard until every owned group is positively gone.

    Rounds of cleanup_owned with a fresh registry read and a fresh scan; the
    pause between rounds lets dying groups become observable and late
    publications reach the registry. The loop is deliberately unbounded: an
    owned group whose death cannot be confirmed keeps the machine's guard
    rather than releasing it blind. The caller has already received its
    answer by the time this runs.
    """
    while True:
        # reap the halted runner first: a killed child lingers as a zombie
        # until its parent reaps it, and a zombie-only group keeps both the
        # poll-based death check and the per-member identity read unresolved
        # forever - the guard would never free
        with contextlib.suppress(ChildProcessError):
            os.waitpid(-child_pgid, os.WNOHANG)
        # total on purpose: a fault in a round parks the guard (fail closed)
        # instead of escaping and dropping it with owned groups alive
        with contextlib.suppress(Exception):
            if cleanup_owned(
                run_id,
                child_pgid,
                grace=grace,
                monotonic=bounds.monotonic,
                sleep=bounds.sleep,
                signal_group=bounds.signal_group,
                group_alive=bounds.group_alive,
                environ=environ,
                forget=bounds.forget,
                read_members=read_members,
                scan_run_groups=bounds.scan,
            ):
                return
        bounds.sleep(_CONTINUATION_PAUSE_S)


def _write_reply(workspace: Path, reply: Reply) -> None:
    payload = json.dumps(
        {
            "exit_code": reply.result.exit_code,
            "passed": reply.result.passed,
            "failed": reply.result.failed,
            "pending": reply.result.pending,
            "optional_passed": reply.result.optional_passed,
            "optional_failed": reply.result.optional_failed,
            "optional_pending": reply.result.optional_pending,
            "verified": reply.verified,
            "detail": reply.detail,
            "note": reply.note,
        }
    )
    tmp = workspace / (REPLY_FILE + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, workspace / REPLY_FILE)


def _read_reply(workspace: Path) -> Reply | None:
    try:
        data = json.loads((workspace / REPLY_FILE).read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    if not isinstance(data, dict):
        return None
    values = cast("dict[str, object]", data)
    exit_code = values.get("exit_code")
    verified = values.get("verified")
    if not isinstance(exit_code, int) or isinstance(exit_code, bool):
        return None
    if not isinstance(verified, bool):
        return None

    def _names(key: str) -> list[str]:
        raw = values.get(key)
        if not isinstance(raw, list):
            return []
        return [str(item) for item in cast("list[object]", raw)]

    detail = values.get("detail")
    note = values.get("note")
    return Reply(
        result=LocalResult(
            exit_code=exit_code,
            passed=_names("passed"),
            failed=_names("failed"),
            pending=_names("pending"),
            optional_passed=_names("optional_passed"),
            optional_failed=_names("optional_failed"),
            optional_pending=_names("optional_pending"),
        ),
        verified=verified,
        detail=detail if isinstance(detail, str) else "",
        note=note if isinstance(note, str) else "",
    )


def _sweep_workspace(workspace: Path, *, keep: Sequence[str] = ()) -> None:
    """Remove the run's workspace; entries named in keep survive."""
    try:
        for path_item in workspace.iterdir():
            if path_item.name in keep:
                continue
            if path_item.is_dir():
                shutil.rmtree(path_item, ignore_errors=True)
            else:
                path_item.unlink(missing_ok=True)
    except OSError:
        return


def _discard_when_only_reply(workspace: Path) -> None:
    """Remove the workspace once the reply was consumed and nothing remains.

    The reply file is the caller's answer: the caller deletes it after
    reading, and only then may the per-run directory go away — a workspace
    with the reply still in it is never discarded here. A directory with no
    reply file and no non-empty content held no artifacts, so removing it
    keeps the guard root free of litter.
    """
    try:
        if (workspace / REPLY_FILE).exists():
            return
        retaining = [path_item for path_item in workspace.iterdir() if path_item.stat().st_size > 0]
    except OSError:
        return
    if retaining:
        return
    shutil.rmtree(workspace, ignore_errors=True)


def _pending_result(named: Sequence[str]) -> LocalResult:
    return LocalResult(exit_code=4, pending=list(named))


def _supervise(
    spec: SupervisionSpec,
    *,
    bounds: _Bounds,
    guard: GuardFactory | None = None,
    planner: _Planner | None = None,
) -> Reply:
    """One supervised run: the lock-owning supervisor's whole body.

    Owns the machine guard from probe/reap/reserve through collection,
    launch, reporting and cleanup, and writes the reply file on every path
    before returning. Everything after the guard acquisition runs inside the
    held guard: exceptions are handled there, where owned groups can still be
    cleaned and verified — cleanup never runs unguarded. When the bounded
    cleanup cannot verify, the reply is written first and the unbounded
    continuation runs before the with-block releases the lock, so the caller
    reads its answer while this process keeps the guard.
    """
    clock = bounds.monotonic
    start = clock()
    test_deadline = start + spec.budget_s - _cleanup_reserve(spec.budget_s)
    hard = start + spec.budget_s
    grace = _cleanup_grace()
    try:
        run_guard = guard if guard is not None else entry._run_guard  # pyright: ignore[reportPrivateUsage]
        with run_guard(1, environ=spec.env) as guard_pair:
            child_env, lock_fd = guard_pair
            return _supervised_in_guard(
                spec, child_env, lock_fd, bounds, test_deadline, hard, grace, planner=planner
            )
    except E2eRunBusyError as exc:
        reply = Reply(
            LocalResult(exit_code=3, pending=list(spec.nodes)),
            True,
            entry._busy_message(exc),  # pyright: ignore[reportPrivateUsage]
        )
        _write_reply(spec.workspace, reply)
        return reply
    except Exception as exc:  # the guard was never acquired: nothing is owned
        reply = Reply(
            LocalResult(exit_code=2, pending=list(spec.nodes)),
            True,
            f"runner error: {type(exc).__name__}: {exc}",
        )
        _write_reply(spec.workspace, reply)
        return reply


def _reply_now(spec: SupervisionSpec, reply: Reply) -> Reply:
    """Write the reply and hand it back (paths with no owned groups left)."""
    _write_reply(spec.workspace, reply)
    return reply


def _supervised_in_guard(
    spec: SupervisionSpec,
    child_env: Mapping[str, str],
    lock_fd: int | None,
    bounds: _Bounds,
    test_deadline: float,
    hard: float,
    grace: float,
    planner: _Planner | None = None,
) -> Reply:
    """The supervised body, running with the guard held by the caller's with.

    Every return path resolves the owned groups first — bounded cleanup and,
    when death cannot be confirmed, the unbounded continuation — so the
    guard is never released with an owned group alive. Exceptions are caught
    here, inside the guard. A supervisor failure never reads green, whatever
    the report claimed. The runner and collection children inherit the guard
    fd: if the supervisor is killed mid-run, exclusion survives until they
    are gone instead of freeing the machine under them.
    """
    clock = bounds.monotonic
    child_pgid = 0
    run_id = child_env[RUN_ID_ENV]
    try:
        if clock() >= test_deadline:
            return _reply_now(
                spec,
                Reply(_pending_result(spec.nodes), True, "budget expired during guard setup"),
            )
        collected, collect_pgid = _collect_exact(
            spec, child_env, run_id, lock_fd, bounds, test_deadline, hard, grace
        )
        child_pgid = collect_pgid
        if collected is None:
            # Selection expiry: the collect child may still be alive, so this
            # resolves it exactly like a launch expiry — bounded cleanup and,
            # when death cannot be confirmed, the guarded continuation — with
            # the reply written first, so the caller reads its answer while
            # this process keeps the guard and finishes the kills.
            verified = cleanup_owned(
                run_id,
                collect_pgid,
                grace=grace,
                until=hard,
                monotonic=bounds.monotonic,
                sleep=bounds.sleep,
                signal_group=bounds.signal_group,
                group_alive=bounds.group_alive,
                environ=spec.env,
                forget=bounds.forget,
                read_members=bounds.read_members,
                scan_run_groups=bounds.scan,
            )
            reply = Reply(_pending_result(spec.nodes), verified, "budget expired during selection")
            _write_reply(spec.workspace, reply)
            if not verified:
                _finish_cleanup(
                    run_id,
                    collect_pgid,
                    bounds=bounds,
                    grace=grace,
                    environ=spec.env,
                    read_members=bounds.read_members,
                )
            return reply

        def _prelaunch_reply(reply: Reply) -> Reply:
            """Resolve owned groups before a pre-launch answer.

            Nothing should be owned at these exits (the collect child has
            already exited and no stack runs before launch), but the guarded
            scan/cleanup runs anyway, so a verified reply cannot leave an
            owned group behind.
            """
            verified = cleanup_owned(
                run_id,
                collect_pgid,
                grace=grace,
                until=hard,
                monotonic=bounds.monotonic,
                sleep=bounds.sleep,
                signal_group=bounds.signal_group,
                group_alive=bounds.group_alive,
                environ=spec.env,
                forget=bounds.forget,
                read_members=bounds.read_members,
                scan_run_groups=bounds.scan,
            )
            if not verified:
                _finish_cleanup(
                    run_id,
                    collect_pgid,
                    bounds=bounds,
                    grace=grace,
                    environ=spec.env,
                    read_members=bounds.read_members,
                )
            return _reply_now(spec, replace(reply, verified=verified))

        try:
            exact = _resolve_exact(spec.nodes, collected)
        except LocalUsageError as exc:
            return _prelaunch_reply(
                Reply(LocalResult(exit_code=2, pending=list(spec.nodes)), True, str(exc))
            )
        if clock() >= test_deadline:
            return _prelaunch_reply(
                Reply(_pending_result(spec.nodes), True, "budget expired before the run")
            )
        optional: list[str] = []
        map_reason: str | None = None
        if spec.env.get(MAP_OPTIN_ENV) == "1":
            # Opt-in measured candidates: the map is planned inside the
            # supervised body, after the named proofs are validated and with
            # their time held back (the pre-launch deadline check above
            # guarantees budget remains here; collection honors it too).
            # Every failure is a reason, never a partial or unfiltered set.
            named_reserve = 0.0
            try:
                seams = (
                    planner
                    if planner is not None
                    else _real_planner(
                        spec, child_env, run_id, lock_fd, bounds, test_deadline, hard, grace
                    )
                )
                optional, map_reason, named_reserve = _plan_optional(
                    exact, bounds, spec.env, test_deadline, seams
                )
            except LocalPendingCleanupError as exc:
                # the candidate collector may still be alive: answer 4, keep
                # the guard, finish the kill - never launch the proofs over it
                _write_plan(spec.workspace, [], str(exc))
                print(f"e2e-local: map candidates unavailable ({exc})", file=sys.stderr)
                reply = Reply(_pending_result(spec.nodes), False, detail=str(exc))
                _write_reply(spec.workspace, reply)
                _finish_cleanup(
                    run_id,
                    exc.pgid,
                    bounds=bounds,
                    grace=grace,
                    environ=spec.env,
                    read_members=bounds.read_members,
                )
                return reply
            except Exception as exc:
                optional, map_reason = [], f"planner failed: {type(exc).__name__}: {exc}"
            _write_plan(spec.workspace, optional, map_reason)
            if map_reason:
                print(f"e2e-local: map candidates unavailable ({map_reason})", file=sys.stderr)
            optional, drop_reason = _launch_plan(
                optional,
                now=bounds.monotonic(),
                deadline=test_deadline,
                named_reserve=named_reserve,
            )
            if drop_reason:
                _write_plan(spec.workspace, optional, drop_reason)
                print(f"e2e-local: map candidates unavailable ({drop_reason})", file=sys.stderr)
            if bounds.monotonic() >= test_deadline:
                # only the REAL deadline refuses - never the map's estimates,
                # which could otherwise starve the required proofs
                return _prelaunch_reply(
                    Reply(_pending_result(spec.nodes), True, "budget expired before the run")
                )
        run_env = {**child_env, REPORT_ENV: str(spec.workspace / RUN_REPORT_FILE)}
        run_env.pop("PYTEST_ADDOPTS", None)  # only the named nodes may run
        if optional:
            # execution-order guarantee, not just argv order: the child's
            # collection hook (trylast) restores the named proofs first
            run_env[NAMED_ORDER_ENV] = json.dumps(_named_child_ids(exact, collected))
        child = bounds.spawn(
            build_local_command([*exact, *optional], spec.workspace), run_env, lock_fd
        )
        child_pgid = child.pid
        killed, child_rc = _watch(child, bounds, run_id, test_deadline, hard, grace)
        collected_run, reports = _read_report(spec.workspace / RUN_REPORT_FILE)
        collected_run, reports = _match_named([*spec.nodes, *optional], collected_run, reports)
        verified = cleanup_owned(
            run_id,
            child.pid,
            grace=grace,
            until=hard,
            monotonic=bounds.monotonic,
            sleep=bounds.sleep,
            signal_group=bounds.signal_group,
            group_alive=bounds.group_alive,
            environ=spec.env,
            forget=bounds.forget,
            read_members=bounds.read_members,
            scan_run_groups=bounds.scan,
        )
        result = summarize(
            list(spec.nodes),
            collected_run,
            reports,
            child_rc=None if killed else child_rc,
            cleanup_pending=not verified,
            halted=killed,
            optional=optional,
        )
        reply = Reply(
            result=result,
            verified=verified,
            detail="" if verified else "cleanup did not verify inside the budget",
            note=map_reason or "",
        )
        _write_reply(spec.workspace, reply)
        if not verified:
            _finish_cleanup(
                run_id,
                child.pid,
                bounds=bounds,
                grace=grace,
                environ=spec.env,
                read_members=bounds.read_members,
            )
        if reply.result.exit_code == 0:
            # Sweep only a clean success: a failed or incomplete run keeps
            # its failure artifacts (traces, screenshots, per-node report).
            _sweep_workspace(spec.workspace, keep=(REPLY_FILE,))
        return reply
    except Exception as exc:  # still inside the guard: owned groups may exist
        failure = f"{type(exc).__name__}: {exc}"
        verified = False
        reply: Reply
        try:
            verified = cleanup_owned(
                run_id,
                child_pgid,
                grace=grace,
                until=hard,
                monotonic=bounds.monotonic,
                sleep=bounds.sleep,
                signal_group=bounds.signal_group,
                group_alive=bounds.group_alive,
                environ=spec.env,
                forget=bounds.forget,
                read_members=bounds.read_members,
                scan_run_groups=bounds.scan,
            )
            collected_run, reports = _read_report(spec.workspace / RUN_REPORT_FILE)
            plan_optional, _plan_reason = _read_plan(spec.workspace)
            collected_run, reports = _match_named(
                [*spec.nodes, *plan_optional], collected_run, reports
            )
            partial = summarize(
                list(spec.nodes),
                collected_run,
                reports,
                child_rc=None,
                cleanup_pending=not verified,
                optional=plan_optional,
            )
            result = replace(partial, exit_code=4 if not verified else 2)
            reply = Reply(result=result, verified=verified, detail=f"runner error: {failure}")
        except Exception as second:  # fail closed: answer from what is known
            reply = Reply(
                result=LocalResult(exit_code=4, pending=list(spec.nodes)),
                verified=False,
                detail=(
                    f"runner error: {failure}; cleanup fault: {type(second).__name__}: {second}"
                ),
            )
        # reply first, continuation after: the caller reads its answer while
        # the unbounded cleanup keeps the guard
        with contextlib.suppress(OSError):
            _write_reply(spec.workspace, reply)
        if not reply.verified:
            _finish_cleanup(
                run_id,
                child_pgid,
                bounds=bounds,
                grace=grace,
                environ=spec.env,
                read_members=bounds.read_members,
            )
        return reply


_LIVE_SUPERVISORS: list[subprocess.Popen[bytes]] = []

_CAUGHT_SIGNALS: list[int] = []


def _supervisor_signal(signum: int, _frame: object) -> None:
    """Record a terminal signal; the supervisor stays alive on purpose.

    Only the supervisor can verify the cleanup and release the guard, so a
    TERM or INT must not end it. A caught disposition (a handler function)
    resets to the default on exec, so every child starts with default
    handlers and stays killable through the normal TERM path — an ignored
    disposition would survive exec and swallow the deadline TERM.
    """
    _CAUGHT_SIGNALS.append(signum)


_SUPERVISOR_CODE = (
    "import sys\nfrom scripts.e2e_local import supervisor_main\nsupervisor_main(sys.argv[1])\n"
)


def _install_supervisor_signal_handlers() -> None:
    """Record terminal signals in the supervisor instead of ignoring them.

    Only the supervisor can verify the cleanup and release the guard, so a
    TERM or INT must not end it. A caught disposition (a handler function)
    resets to the default on exec, so every child starts with default
    handlers and stays killable through the normal TERM path; an ignored
    disposition would survive exec and swallow the deadline TERM.
    """
    signal.signal(signal.SIGINT, _supervisor_signal)
    signal.signal(signal.SIGTERM, _supervisor_signal)


def supervisor_main(payload: str) -> None:
    """Entry of the supervisor process (spawned before any launch).

    The supervisor acquires the machine guard itself — there is no lock
    handoff to fail — and answers through the reply file. Terminal signals
    are recorded by a handler instead of being ignored, and the supervisor
    stays alive: only it can verify the cleanup and release the guard. A
    caught disposition resets to the default on exec, so the runner child
    and its stacks keep their default TERM handlers; an ignored disposition
    would survive exec and make every deadline overrun wait out the grace
    before the KILL. The spawner's pid travels in the payload, so orphaning
    is detected even when the caller died before this process started; the
    unread reply and an empty workspace are then discarded.
    """
    _install_supervisor_signal_handlers()
    data = json.loads(payload)
    # the spawner's pid travels in the payload: a caller that died before
    # this process started would otherwise make a getppid() comparison name
    # the reaper twice, and the orphan cleanup would never fire
    parent_pid = int(cast("int", data["parent_pid"]))
    spec = SupervisionSpec(
        nodes=tuple(str(node) for node in cast("list[object]", data["nodes"])),
        budget_s=float(data["budget_s"]),
        env=dict(os.environ),
        workspace=Path(cast("str", data["workspace"])),
    )
    _supervise(
        spec,
        bounds=_bounds(
            monotonic=None,
            sleep=None,
            spawn=None,
            signal_group=None,
            group_alive=None,
            read_members=None,
            forget=None,
            scan=None,
        ),
    )
    if os.getppid() != parent_pid:
        # the caller is gone; its reply will never be read
        with contextlib.suppress(OSError):
            (spec.workspace / REPLY_FILE).unlink(missing_ok=True)
        _discard_when_only_reply(spec.workspace)


def _spec_to_json(spec: SupervisionSpec) -> str:
    """The supervisor's payload; deliberately without the environment.

    The environment travels through the forked process's own environment
    (`_spawn_supervisor` passes `spec.env` to Popen): one argv entry with
    the whole environment would break past E2BIG and sit readable in
    /proc/<pid>/cmdline for the supervisor's lifetime.
    """
    return json.dumps(
        {
            "nodes": list(spec.nodes),
            "budget_s": spec.budget_s,
            "parent_pid": os.getpid(),
            "workspace": str(spec.workspace),
        }
    )


def _supervisor_argv(spec: SupervisionSpec) -> list[str]:
    return [sys.executable, "-c", _SUPERVISOR_CODE, _spec_to_json(spec)]


def _spawn_supervisor(spec: SupervisionSpec) -> subprocess.Popen[bytes]:
    # the supervisor detaches into its own session, but it must not hold the
    # caller's stderr pipe: fds survive start_new_session, so a caller that
    # captures stderr (subprocess.run(capture_output=True)) would wait for EOF
    # past its own answer while the guarded continuation cleans up. The
    # supervisor's stderr lands in the per-run workspace next to the runner's
    # stdout - retained on non-clean exits by the size-based discard, swept on
    # a clean one.
    stderr_fd = os.open(
        spec.workspace / SUPERVISOR_STDERR_FILE,
        os.O_WRONLY | os.O_CREAT | os.O_APPEND,
        0o600,
    )
    env = {**spec.env, "PYTHONPATH": str(ROOT) + os.pathsep + spec.env.get("PYTHONPATH", "")}
    try:
        return subprocess.Popen(  # noqa: S603 - fixed argv supervisor entry
            _supervisor_argv(spec),
            cwd=ROOT,
            env=env,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=stderr_fd,
        )
    finally:
        os.close(stderr_fd)


def _evidence_result(spec: SupervisionSpec) -> LocalResult:
    """The accumulated classification from the report stream, capped at 4.

    Evidence stays visible, but an answer without the supervisor's reply is
    unconfirmed: never green, never a bare red. The planned map candidates
    are part of the evidence, read from the plan the supervisor wrote.
    """
    collected, reports = _read_report(spec.workspace / RUN_REPORT_FILE)
    plan_optional, _plan_reason = _read_plan(spec.workspace)
    collected, reports = _match_named([*spec.nodes, *plan_optional], collected, reports)
    partial = summarize(
        list(spec.nodes),
        collected,
        reports,
        child_rc=None,
        cleanup_pending=False,
        optional=plan_optional,
    )
    return LocalResult(
        exit_code=4,
        passed=partial.passed,
        failed=partial.failed,
        pending=partial.pending,
        optional_passed=partial.optional_passed,
        optional_failed=partial.optional_failed,
        optional_pending=partial.optional_pending,
    )


def _print_result(result: LocalResult, named: Sequence[str], *, note: str = "") -> None:
    for node in named:
        if node in result.passed:
            print(f"PASS {node}")
        elif node in result.failed:
            print(f"FAIL {node}")
        else:
            print(f"PENDING {node}")
    for node in result.optional_passed:
        print(f"OPTIONAL PASS {node}")
    for node in result.optional_failed:
        print(f"OPTIONAL FAIL {node}")
    for node in result.optional_pending:
        print(f"OPTIONAL PENDING {node}")
    if result.exit_code == 0:
        print("e2e-local: named proofs passed (local subset, not the lane's full proof)")
    elif result.exit_code == 1:
        if result.optional_failed and not result.failed:
            print("e2e-local: an optional candidate failed")
        else:
            print("e2e-local: a named proof failed")
    elif result.exit_code == 2:
        print("e2e-local: invalid selection or runner error")
    elif result.exit_code == 3:
        print("e2e-local: the machine guard is busy")
    else:
        print("e2e-local: incomplete - proofs are pending, unconfirmed or cleanup unverified")
    if note:
        print(note, file=sys.stderr)


def _note_artifacts(result: LocalResult, workspace: Path) -> None:
    """Point at the retained workspace on every exit but a clean success."""
    if result.exit_code != 0 and workspace.exists():
        print(f"e2e-local: failure artifacts kept in {workspace}")


def _print_reply(reply: Reply, named: Sequence[str]) -> None:
    note = reply.detail
    if not reply.verified:
        pending = "cleanup is still running; the guard stays held until it finishes"
        note = f"{note}; {pending}" if note else pending
    if reply.note:
        note = f"{note}; {reply.note}" if note else reply.note
    _print_result(reply.result, named, note=note)


def _run_supervised(
    spec: SupervisionSpec,
    *,
    response_deadline: float,
    monotonic: Callable[[], float],
    sleep: Callable[[float], None],
    supervisor: Callable[[SupervisionSpec], SupervisorHandle] | None = None,
) -> int:
    """Wait for the supervisor's reply; answer on our own clock.

    Past the response deadline the caller answers from the accumulated
    evidence (exit 4, never green) while the supervisor keeps the guard and
    finishes its work; a supervisor that exits without any reply is a runner
    error (exit 2).
    """
    for stale in [proc for proc in _LIVE_SUPERVISORS if proc.poll() is not None]:
        _LIVE_SUPERVISORS.remove(stale)
    if supervisor is not None:
        handle = supervisor(spec)
        poll = handle.poll
    else:
        try:
            proc = _spawn_supervisor(spec)
        except OSError as exc:
            print(f"e2e-local: the supervisor failed to start: {exc}", file=sys.stderr)
            return 2
        _LIVE_SUPERVISORS.append(proc)
        poll = proc.poll
    reply: Reply | None = None
    exited = False
    while True:
        reply = _read_reply(spec.workspace)
        if reply is not None:
            break
        if poll() is not None:
            exited = True
            break
        now = monotonic()
        if now >= response_deadline:
            break
        sleep(min(_LOCAL_POLL_S, max(0.01, response_deadline - now)))
    if exited:
        # the supervisor publishes the reply right before it exits: the loop
        # can observe the exit one beat before the read, so look once more
        # and report a dead supervisor only when that final read finds nothing
        reply = _read_reply(spec.workspace)
    if reply is not None:
        _print_reply(reply, list(spec.nodes))
        with contextlib.suppress(OSError):
            (spec.workspace / REPLY_FILE).unlink(missing_ok=True)
        _discard_when_only_reply(spec.workspace)
        _note_artifacts(reply.result, spec.workspace)
        if reply.result.exit_code == 0:
            shutil.rmtree(spec.workspace, ignore_errors=True)
        return reply.result.exit_code
    result = _evidence_result(spec)
    if exited:
        _print_result(
            result,
            list(spec.nodes),
            note="the supervisor process died without reporting",
        )
        _note_artifacts(result, spec.workspace)
        return 2
    _print_result(
        result,
        list(spec.nodes),
        note="the supervisor did not confirm in time; the proofs above are unconfirmed",
    )
    _note_artifacts(result, spec.workspace)
    return 4


def run_local(
    nodes: Sequence[str],
    *,
    budget_s: float = LOCAL_BUDGET_S,
    environ: Mapping[str, str] | None = None,
    in_process: bool = False,
    guard: GuardFactory | None = None,
    supervisor: Callable[[SupervisionSpec], SupervisorHandle] | None = None,
    monotonic: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
    spawn: LocalSpawn | None = None,
    signal_group: Callable[[int, signal.Signals], None] | None = None,
    group_alive: Callable[[int], bool] | None = None,
    read_members: Callable[[int], Sequence[tuple[str, str]]] | None = None,
    forget: Callable[[str, int], None] | None = None,
    scan_run_groups: Callable[[str], Sequence[int] | None] | None = None,
    planner: _Planner | None = None,
) -> int:
    """Run the named proofs under the machine guard inside one wall clock.

    The clock starts before validation and covers guard setup, exact
    collection, the pytest child and the bounded cleanup attempt; the last
    slice of the budget is held back so a normal finish can verify that
    every owned group is gone before the lock is released. By default the
    supervisor runs in its own process and the caller answers when the
    reply arrives or the budget expires — whichever comes first; the
    supervisor keeps the guard until its cleanup verifies. `in_process`
    runs the supervisor body in this process (the tests' injection seam:
    clock, spawn, group-signal, scan, guard and map-planner fakes apply); the
    forked path always runs the real process boundary and ignores those seams.
    """
    env = os.environ if environ is None else environ
    clock = monotonic or time.monotonic
    start = clock()
    try:
        named = _validate_nodes(nodes)
    except LocalUsageError as exc:
        print(f"e2e-local: {exc}", file=sys.stderr)
        return 2
    if entry._attached(env):  # pyright: ignore[reportPrivateUsage]
        print("e2e-local: attach mode has no local budget; use test-e2e-file", file=sys.stderr)
        return 2
    try:
        workspace = _new_workspace(env)
    except (OSError, RuntimeError) as exc:
        print(f"e2e-local: cannot prepare the run workspace: {exc}", file=sys.stderr)
        return 2
    spec = SupervisionSpec(nodes=tuple(named), budget_s=budget_s, env=env, workspace=workspace)
    if in_process:
        bounds = _bounds(
            monotonic=monotonic,
            sleep=sleep,
            spawn=spawn,
            signal_group=signal_group,
            group_alive=group_alive,
            read_members=read_members,
            forget=forget,
            scan=scan_run_groups,
        )
        reply = _supervise(spec, bounds=bounds, guard=guard, planner=planner)
        _print_reply(reply, named)
        with contextlib.suppress(OSError):
            (spec.workspace / REPLY_FILE).unlink(missing_ok=True)
        _discard_when_only_reply(spec.workspace)
        _note_artifacts(reply.result, spec.workspace)
        return reply.result.exit_code
    return _run_supervised(
        spec,
        response_deadline=start + budget_s + _FORK_SLACK_S,
        monotonic=clock,
        sleep=sleep or time.sleep,
        supervisor=supervisor,
    )


# --- pytest plugin (child side; loaded via -p scripts.e2e_local) --------------

import pytest  # noqa: E402  # the plugin section only ever runs under pytest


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


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Run the named proofs before any optional candidate, in execution.

    trylast so every other reorder hook - randomization included - has had
    its say first: whatever order reaches this hook, the session it leaves
    starts with the named proofs, in their order. Without the environment
    (plain collection, the collect children) it is a no-op.
    """
    _ = config
    raw = os.environ.get(NAMED_ORDER_ENV, "")
    if not raw:
        return
    try:
        parsed = json.loads(raw)
    except ValueError:
        return
    if not isinstance(parsed, list):
        return
    named = [str(node) for node in cast("list[object]", parsed)]
    items[:] = _named_first_items(items, named)
