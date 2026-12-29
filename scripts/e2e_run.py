"""E2E entry point shared by the ``test-e2e``, ``test-e2e-file`` and
``test-e2e-local`` recipes.

Both recipes used to carry the same bash preamble — trace-flag assembly and
``rm -rf test-results`` — so a second run destroyed the first failure's
traces before producing new ones. This module is the one tested home for
that logic:

- trace flags come from ``NARRE_E2E_TRACE`` exactly as the recipes read it
  (only the exact value ``1`` arms them: retain-on-failure tracing plus
  only-on-failure screenshots);
- the results directory is renamed aside to ``test-results.prev-<timestamp>``
  in the same parent instead of being deleted, so the previous run's traces
  survive every later run (the sibling name is gitignored beside
  ``test-results/``);
- the full entry keeps the affected-scope resolution and the pytest line
  ``-v -m e2e --timeout=240 --durations=0 --durations-min=0`` plus trace
  flags plus ``-n workers``, with the worker count decided by
  ``scripts.worker_count``'s public API (attached serial included), and an
  empty scope still exits 0 with the recipes' message. An optional
  ``--shard K/N`` (default `1/1`) slices whole spec
  files of the resolved suites after that early return — `1/1` leaves the
  resolved paths untouched, a real shard logs one `shard K/N: M spec
  file(s)` line;
- the passthrough entry puts the caller's arguments first — each one argv
  entry, spaces included — then the same flags with no ``-n``, and propagates
  pytest's exit code;
- both entries run under the machine guard in
  ``app.kernel.testing.e2e_guard`` (one local run at a time, its own port
  pair, orphaned stacks reaped first), exporting the run identity and ports
  to the pytest child; an attached run bypasses the guard, and a busy
  machine exits 3 with one stderr line naming the holder. The lock fd is
  passed to the pytest child (pass_fds, inheritable while held) so the
  flock survives the parent's death for the suite's lifetime; an attached
  run that finds the machine busy still runs, but leaves the active run's
  results directory untouched, and every attached run gets its own
  Playwright `--output` dir so the plugin's startup cleanup can never
  delete the active suite's artifacts.

Relative paths resolve against the working directory: just runs recipes
from the justfile's directory (the repo root), as it did for the bash
bodies this replaces, so no anchoring happens here.

CLI: ``uv run python -m scripts.e2e_run --scope SCOPE --workers N [--shard K/N]`` for the
full entry, ``uv run python -m scripts.e2e_run --passthrough "$@"`` for the
single-file form, and ``uv run python -m scripts.e2e_run --local NODE...``
for the bounded named-proof run supervised by ``scripts.e2e_local``. The
guarded runs differ in lock inheritance: full and passthrough pass the lock
fd to their pytest child, while the local entry's supervisor process owns
the lock for the whole supervised lifetime; the fd itself travels to both
of its pytest children (pass_fds), so the exclusion survives a supervisor
crash - ownership stays with the supervisor either way. Stdlib only.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess  # nosec B404 - fixed argv pytest/affected invocations, no shell
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from app.kernel.testing.e2e_guard import (
    RUN_ID_ENV,
    RUN_OWNER_ENV,
    E2eRunBusyError,
    allocate_port_pair,
    lock_is_held,
    new_run_id,
    reap_orphaned_stacks,
    run_lock,
)
from scripts.e2e_matrix import parse_shard_spec, shard_paths
from scripts.worker_count import WorkerDecision, echo_text, resolve_workers

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

Runner = Callable[..., subprocess.CompletedProcess[str]]

SKIP_RESULTS_RENAME_ENV = "NARRE_E2E_SKIP_RESULTS_RENAME"

RESULTS_DIR = Path("test-results")
EMPTY_SCOPE_MESSAGE = "no capability touched — no browser suite owed"

_TRACE_FLAGS: tuple[str, ...] = ("--tracing=retain-on-failure", "--screenshot=only-on-failure")


class AffectedError(Exception):
    """Scope resolution failed; carries the resolver's exit code."""

    def __init__(self, returncode: int) -> None:
        super().__init__(f"scripts.affected exited {returncode}")
        self.returncode = returncode


def trace_flags() -> list[str]:
    """The recipes' trace flags, armed only by ``NARRE_E2E_TRACE=1`` exactly.

    ``${NARRE_E2E_TRACE:-0}`` in the recipes: unset and empty both read as
    not-``1``, and any value other than the exact ``1`` arms nothing.
    """
    if os.environ.get("NARRE_E2E_TRACE", "0") == "1":
        return list(_TRACE_FLAGS)
    return []


def rename_aside(results_dir: Path = RESULTS_DIR, *, now: datetime | None = None) -> Path | None:
    """Move ``results_dir`` to a ``<name>.prev-<timestamp>`` sibling, intact.

    Returns the new path, or ``None`` when there is nothing to preserve. The
    timestamp carries microseconds and a taken name is never reused, so two
    runs started within the same second keep two distinct previous results
    directories instead of one nesting inside the other.
    """
    if not results_dir.exists():
        return None
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S-%f")
    destination = results_dir.with_name(f"{results_dir.name}.prev-{stamp}")
    counter = 2
    while destination.exists():
        destination = results_dir.with_name(f"{results_dir.name}.prev-{stamp}-{counter}")
        counter += 1
    shutil.move(str(results_dir), str(destination))
    return destination


def build_full_command(paths: Sequence[str], workers: int, flags: Sequence[str]) -> list[str]:
    """The full E2E pytest line: paths, durations, trace flags, then ``-n``."""
    return [
        "uv",
        "run",
        "pytest",
        *paths,
        "-v",
        "-m",
        "e2e",
        "--timeout=240",
        "--durations=0",
        "--durations-min=0",
        *flags,
        "-n",
        str(workers),
    ]


def build_passthrough_command(args: Sequence[str], flags: Sequence[str]) -> list[str]:
    """The old ``test-e2e-file`` pytest line: caller args first, no ``-n``."""
    return [
        "uv",
        "run",
        "pytest",
        *args,
        "-v",
        "-m",
        "e2e",
        "--timeout=240",
        *flags,
    ]


def resolve_affected(scope: str, *, runner: Runner | None = None) -> list[str]:
    """The capability paths ``scope`` owes, via the recipes' exact invocation.

    Streams the resolver's own stderr through (only stdout is captured, where
    the space-separated paths arrive) and raises :class:`AffectedError`
    with its exit code, as ``set -e`` stopped the recipes on a bad scope.
    """
    run: Runner = runner if runner is not None else subprocess.run
    completed = run(
        ["uv", "run", "python", "-m", "scripts.affected", "--paths", scope, "--worktree"],
        stdout=subprocess.PIPE,
        text=True,
    )
    if completed.returncode != 0:
        raise AffectedError(completed.returncode)
    return (completed.stdout or "").split()


def _attached(environ: Mapping[str, str]) -> bool:
    return bool(environ.get("NARRE_E2E_ATTACH", "").strip())


def _busy_message(exc: E2eRunBusyError) -> str:
    return f"e2e_run: {exc}; wait for it or stop it first"


def _affinity_workers() -> int:
    try:
        affinity = os.sched_getaffinity(0)
    except AttributeError, OSError:
        affinity = ()
    return len(affinity) if affinity else (os.cpu_count() or 1)


def _auto_workers(environ: Mapping[str, str]) -> int:
    # Installed xdist (no psutil in the venv) resolves both "auto" and
    # "logical" through its sched_getaffinity fallback, honoring an
    # integer PYTEST_XDIST_AUTO_NUM_WORKERS override first. Reserving only
    # 1 for them would under-reserve ports, so mirror that sizing.
    raw = environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS", "")
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return _affinity_workers()


def _parse_numprocesses(value: str, environ: Mapping[str, str]) -> int | None:
    if value in ("auto", "logical"):
        return _auto_workers(environ)
    try:
        return int(value)
    except ValueError:
        return None


def _passthrough_workers(args: Sequence[str], environ: Mapping[str, str] | None = None) -> int:
    """Workers the passthrough line will use: PYTEST_ADDOPTS, then args.

    The combined token sequence is scanned in order and the last valid
    ``-n``/``--numprocesses`` wins, matching pytest's own precedence (the
    command line overrides addopts). Unparseable addopts and invalid
    values are ignored, never fatal.
    """
    env: Mapping[str, str] = os.environ if environ is None else environ
    tokens: list[str] = []
    addopts = env.get("PYTEST_ADDOPTS", "")
    if addopts:
        with suppress(ValueError):
            tokens.extend(shlex.split(addopts))
    tokens.extend(args)
    workers = 1
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in ("-n", "--numprocesses"):
            if index + 1 < len(tokens):
                parsed = _parse_numprocesses(tokens[index + 1], env)
                if parsed is not None:
                    workers = parsed
                index += 2
            else:
                index += 1
            continue
        value: str | None = None
        if token.startswith("--numprocesses="):
            value = token.partition("=")[2]
        elif token.startswith("-n") and len(token) > 2:
            value = token[2:].lstrip("=")
        if value is not None:
            parsed = _parse_numprocesses(value, env)
            if parsed is not None:
                workers = parsed
        index += 1
    return workers


@contextmanager
def _run_guard(
    workers: int, *, environ: Mapping[str, str] | None = None
) -> Generator[tuple[dict[str, str], int | None]]:
    """Yield (child env, lock fd) for one run; the fd is None when attached.

    The guarded branch yields the inheritable lock fd so the caller can
    pass it to the pytest child. The attached branch stays exempt from
    the lock and allocation, but probes occupancy: while another run
    holds the machine, the attached run must not rename that run's
    results aside, so it yields the skip-rename marker instead.
    """
    env: Mapping[str, str] = os.environ if environ is None else environ
    if _attached(env):
        attached_env = dict(env)
        if lock_is_held(environ=env):
            attached_env[SKIP_RESULTS_RENAME_ENV] = "1"
        else:
            attached_env.pop(SKIP_RESULTS_RENAME_ENV, None)
        yield attached_env, None
        return
    with run_lock(environ=env) as lock_fd:
        run_id = new_run_id(os.getpid())
        reap_orphaned_stacks(run_id, environ=env)
        api, web = allocate_port_pair(workers, environ=env)
        guarded_env = {
            **env,
            RUN_ID_ENV: run_id,
            RUN_OWNER_ENV: str(os.getpid()),
            "NARRE_E2E_API_PORT": str(api),
            "NARRE_E2E_WEB_PORT": str(web),
        }
        guarded_env.pop(SKIP_RESULTS_RENAME_ENV, None)
        yield guarded_env, lock_fd


def _attached_output_option() -> str:
    # pytest-playwright's autouse session fixture rmtree()s its --output dir
    # (default: test-results) at startup. An attached run shares the checkout
    # with a possibly active guarded suite, so it always gets a fresh dir of
    # its own — lock free or held — and can only ever delete that one.
    return f"--output=test-results-attached-{os.getpid()}-{time.time_ns()}"


def _invoke_runner(
    run: Runner, cmd: Sequence[str], env: Mapping[str, str], lock_fd: int | None
) -> int:
    """Run the pytest child, inheriting the lock fd when one is held.

    Attached runs (no lock fd) additionally get their own Playwright
    `--output` dir; guarded runs pass no such option and keep the default.
    """
    if lock_fd is None:
        return run([*cmd, _attached_output_option()], env=env).returncode
    return run(cmd, env=env, pass_fds=(lock_fd,)).returncode


def run_full(
    scope: str,
    workers: str = "",
    shard: str = "1/1",
    *,
    results_dir: Path = RESULTS_DIR,
    runner: Runner | None = None,
    path_resolver: Callable[[str], Sequence[str]] | None = None,
    worker_resolver: Callable[[str], WorkerDecision] | None = None,
    now: datetime | None = None,
) -> int:
    """Resolve the scope, size by ``worker_count``, run pytest under the guard.

    The previous results are renamed aside inside the guard, after the
    machine lock is held and where the recipes' ``rm`` stood, so a busy run
    (exit 3) never touches the active run's results and a run that owes no
    suite (empty scope, exit 0 before the guard) renames nothing.
    ``runner``/``path_resolver``/``worker_resolver`` are the injection seams
    the unit tests stub; by default the real subprocess and the public
    ``scripts.worker_count`` API decide.
    """
    run: Runner = runner if runner is not None else subprocess.run
    # Usage errors fail before any work: an invalid shard spec exits 2 even
    # on an empty scope instead of passing as a silently successful no-op.
    # Discovery and partitioning stay behind the empty-scope return below.
    shard_number, shard_total = parse_shard_spec(shard)
    try:
        paths = (
            list(path_resolver(scope))
            if path_resolver is not None
            else resolve_affected(scope, runner=run)
        )
    except AffectedError as exc:
        return exc.returncode
    if not paths:
        print(EMPTY_SCOPE_MESSAGE, flush=True)
        return 0
    paths = shard_paths(paths, shard)
    if shard_total != 1:
        print(f"shard {shard_number}/{shard_total}: {len(paths)} spec file(s)", flush=True)
    decision = (
        worker_resolver(workers) if worker_resolver is not None else resolve_workers("e2e", workers)
    )
    print(echo_text("e2e", decision), flush=True)
    try:
        with _run_guard(decision.workers) as (env, lock_fd):
            if env.get(SKIP_RESULTS_RENAME_ENV) != "1":
                rename_aside(results_dir, now=now)
            return _invoke_runner(
                run, build_full_command(paths, decision.workers, trace_flags()), env, lock_fd
            )
    except E2eRunBusyError as exc:
        print(_busy_message(exc), file=sys.stderr)
        return 3


def run_passthrough(
    args: Sequence[str],
    *,
    results_dir: Path = RESULTS_DIR,
    runner: Runner | None = None,
    now: datetime | None = None,
) -> int:
    """Rename aside under the guard, then run pytest with caller's args first."""
    run: Runner = runner if runner is not None else subprocess.run
    try:
        with _run_guard(_passthrough_workers(args)) as (env, lock_fd):
            if env.get(SKIP_RESULTS_RENAME_ENV) != "1":
                rename_aside(results_dir, now=now)
            return _invoke_runner(run, build_passthrough_command(args, trace_flags()), env, lock_fd)
    except E2eRunBusyError as exc:
        print(_busy_message(exc), file=sys.stderr)
        return 3


def main(argv: Sequence[str] | None = None) -> int:
    # The passthrough form is recognised by its first token only, before
    # argparse sees the line: everything after it — a leading ``--``, flags,
    # spaces inside one argv entry — goes to pytest verbatim, exactly as the
    # recipes' ``"$@"`` did. argparse's REMAINDER rejects a leading ``--``
    # and would swallow mixed full-entry flags instead; a ``--passthrough``
    # anywhere but first token is therefore an unrecognised-argument error
    # from the full-entry parser below, never a silent ignore.
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw and raw[0] == "--local":
        from scripts import e2e_local

        return e2e_local.run_local(raw[1:])
    if raw and raw[0] == "--passthrough":
        return run_passthrough(raw[1:])
    parser = argparse.ArgumentParser(
        prog="scripts.e2e_run",
        description=(
            "Run the capability E2E suites (full), one file/node (passthrough),"
            " or named proof nodes under a wall-clock budget (--local)."
        ),
        epilog="Single-file form: --passthrough must be the first argument; "
        "everything after it goes to pytest verbatim.",
    )
    parser.add_argument("--scope", default="affected", help="capability, all, or affected")
    parser.add_argument("--workers", default="", help="explicit xdist count; empty auto-sizes")
    parser.add_argument(
        "--shard",
        default="1/1",
        help="1-based shard slice K/N of the suite's spec files; default 1/1",
    )
    args = parser.parse_args(raw)
    try:
        return run_full(args.scope, args.workers, args.shard)
    except ValueError as exc:
        print(f"e2e_run: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
