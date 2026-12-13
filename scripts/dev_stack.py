"""Dev-stack supervision for ``just dev`` (P-05).

Replaces the bash body the ``dev`` recipe used to carry — ``just dev-api &``,
``just dev-web &``, a trap killing both pids on EXIT, and a bare ``wait`` —
which presupposed bash and so could not start at all on a host without one.
This module is the one tested home for that job control, stdlib
``subprocess`` only:

- ``just dev-services`` runs to completion first; its failure is the
  supervisor's exit code and no child starts (``set -e`` semantics);
- ``just dev-api`` and ``just dev-web`` then start as children;
- SIGINT or SIGTERM to the supervisor, or either child exiting for any
  reason, terminates both children and waits for them; the supervisor
  exits with the first exiting child's code
  (on the signal path, 128 + signum for the first received signal);
- termination escalates: SIGTERM (to the child's process group where
  POSIX sessions make one — see below), a bounded wait, then SIGKILL.
  On POSIX a child therefore cannot outlive the supervisor on a port;
  process-group draining is POSIX-only, and elsewhere only the direct
  child is terminated.

Exit codes normalise negative (signal) deaths to the shell convention
``128 + signum``, matching what the trapped bash script reported.

A-02 anchoring: recipes run with cwd at the justfile's directory, and so
does every process here. ``REPO_ROOT`` is this file's grandparent (the
justfile directory), passed as ``cwd`` to services and both children, so
``just`` finds the same justfile the recipes ran from wherever the
supervisor was launched. No ``--no-cd`` anywhere: anchoring is by
construction, not by flag.

Children start in a new session on POSIX (``start_new_session``) so the
supervisor also owns the grandchildren a recipe spawns (the ``uvicorn``
reloader's worker, vite's node children): terminal Ctrl+C reaches the
supervisor's group only, and terminating a child signals its whole
group, leaving no listener orphaned on the API or web port.

CLI: ``uv run python -m scripts.dev_stack`` — the ``dev`` recipe. The
port knobs are untouched: ``dev-api`` still derives
``NARRE_ALLOWED_ORIGINS`` from ``NARRE_E2E_WEB_PORT`` (default 3100) and
binds ``NARRE_E2E_API_PORT`` (default 8000); ``dev-web``'s vite reads the
web port itself.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import signal
import subprocess  # nosec B404 - fixed argv `just` invocations, no shell
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent


class ChildProcess(Protocol):
    """The slice of ``subprocess.Popen`` the supervisor drives."""

    returncode: int | None

    def poll(self) -> int | None: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...

    def wait(self, timeout: float | None = ...) -> int: ...


Spawn = Callable[..., ChildProcess]
RunToCompletion = Callable[..., subprocess.CompletedProcess[str]]


def build_commands(just: str | None = None) -> tuple[list[str], list[str], list[str]]:
    """The services command and the two child commands, by recipe name."""
    binary = just or shutil.which("just") or "just"
    return (
        [binary, "dev-services"],
        [binary, "dev-api"],
        [binary, "dev-web"],
    )


def _exit_code(returncode: int) -> int:
    """Shell-convention exit code: signal deaths read as ``128 + signum``."""
    return 128 - returncode if returncode < 0 else returncode


def _group_exists(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _group_leader_pid(child: ChildProcess) -> int | None:
    """The child's pid when a process group bears that id, else ``None``.

    A session leader's pgid is its own pid, and ``getpgid`` cannot answer
    once the leader has exited — but ``killpg(pid, 0)`` still finds the
    group while any grandchild lives in it, which is how the group of a
    child that exited first is still drained. A child that leads no
    group has no group numbered by its pid, so this stays ``None``.
    """
    pid = getattr(child, "pid", None)
    if pid is None or os.name != "posix":
        return None
    return pid if _group_exists(pid) else None


def _signal_child(child: ChildProcess, *, force: bool) -> None:
    """SIGTERM/SIGKILL the child's process group when it leads one (POSIX).

    ``just dev-api`` is a shell-and-``uv`` chain above the real server, so
    signalling only the direct child can leave the server holding its
    port. Children started by :func:`run_stack` lead their own session,
    and the group gets the signal; anything else (a foreign child, a
    platform without sessions, a fake in tests) falls back to the
    child's own ``terminate()``/``kill()``.
    """
    pgid = _group_leader_pid(child)
    if pgid is not None:
        with contextlib.suppress(OSError):
            os.killpg(pgid, signal.SIGKILL if force else signal.SIGTERM)
            return
    try:
        if force:
            child.kill()
        else:
            child.terminate()
    except OSError:
        pass


def terminate_children(children: Sequence[ChildProcess], *, timeout: float = 5.0) -> None:
    """Terminate every still-running child, wait, then kill survivors.

    Already-exited children are left alone (their codes are evidence),
    but their surviving groups still receive SIGTERM up front. The
    process groups are collected from every child up front: a
    direct child can exit while a grandchild still runs in its group
    (``just`` exits before the uvicorn reloader finishes), and the call
    does not return until each group has drained or been SIGKILLed at
    the deadline — no listener outlives the supervisor. After the kill
    escalation each child is waited on unconditionally, so no zombie —
    and no SIGKILL-surviving process short of an uninterruptible sleep —
    outlives the call.
    """
    leaders: list[tuple[ChildProcess, int]] = [
        (child, pgid) for child in children if (pgid := _group_leader_pid(child)) is not None
    ]
    groups = [pgid for _child, pgid in leaders]
    live = [child for child in children if child.poll() is None]
    for child in live:
        _signal_child(child, force=False)
    # An already-exited child's surviving group gets SIGTERM too, up
    # front: the wait-then-SIGKILL escalation below is for members that
    # ignore it, not a first signal deferred to the deadline.
    for child, pgid in leaders:
        if child.poll() is not None:
            with contextlib.suppress(OSError):
                os.killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + timeout
    for child in live:
        remaining = max(deadline - time.monotonic(), 0.0)
        try:
            child.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            _signal_child(child, force=True)
    for child in live:
        with contextlib.suppress(OSError):
            child.wait()
    for pgid in groups:
        while time.monotonic() < deadline and _group_exists(pgid):
            time.sleep(0.02)
    survivors = [pgid for pgid in groups if _group_exists(pgid)]
    for pgid in survivors:
        with contextlib.suppress(OSError):
            os.killpg(pgid, signal.SIGKILL)
    if survivors:
        kill_deadline = time.monotonic() + 1.0
        while time.monotonic() < kill_deadline and any(_group_exists(pgid) for pgid in survivors):
            time.sleep(0.02)


def supervise(
    api: ChildProcess,
    web: ChildProcess,
    *,
    stop_event: threading.Event | None = None,
    received_signals: Sequence[int] | None = None,
    poll_interval: float = 0.05,
    terminate_timeout: float = 5.0,
) -> int:
    """Watch both children; the first exit (or the stop event) ends both.

    Returns the first exiting child's normalised exit code. On a signal
    stop (``received_signals`` given, as :func:`run_stack` passes)
    returns ``128 + signum`` for the first received signal, matching the
    pre-spawn signal path; an exception out of the loop terminates both
    children before propagating, so no child outlives a blown supervisor.
    """
    stop = stop_event if stop_event is not None else threading.Event()
    children: tuple[ChildProcess, ChildProcess] = (api, web)
    try:
        while True:
            if stop.is_set():
                terminate_children(children, timeout=terminate_timeout)
                if received_signals:
                    return 128 + received_signals[0]
                return _exit_code(api.returncode if api.returncode is not None else 0)
            for child in children:
                returncode = child.poll()
                if returncode is not None:
                    terminate_children(children, timeout=terminate_timeout)
                    return _exit_code(returncode)
            stop.wait(poll_interval)
    except BaseException:
        terminate_children(children, timeout=terminate_timeout)
        raise


def run_stack(
    *,
    services_command: Sequence[str] | None = None,
    api_command: Sequence[str] | None = None,
    web_command: Sequence[str] | None = None,
    repo_root: Path = REPO_ROOT,
    spawn: Spawn | None = None,
    run: RunToCompletion | None = None,
    poll_interval: float = 0.05,
    terminate_timeout: float = 5.0,
) -> int:
    """Services to completion, both children supervised, exit on first end.

    The command, ``spawn`` and ``run`` seams are what the unit tests
    inject dummy processes through; by default the real ``just`` recipes
    run. Every subprocess gets ``cwd=repo_root`` (A-02). Signals are only
    trapped from the main thread (``signal.signal`` refuses elsewhere);
    a signal arriving before the children start returns ``128 + signum``
    without starting anything.
    """
    services_cmd, default_api, default_web = build_commands()
    run_fn: RunToCompletion = run if run is not None else subprocess.run
    spawn_fn = cast("Spawn", spawn if spawn is not None else subprocess.Popen)
    stop_event = threading.Event()
    received: list[int] = []

    def _on_signal(signum: int, _frame: object) -> None:
        received.append(signum)
        stop_event.set()

    installed: dict[int, object] = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(OSError, ValueError):
                installed[signum] = signal.signal(signum, _on_signal)
    try:
        services = list(services_command) if services_command is not None else services_cmd
        try:
            completed = run_fn(services, cwd=repo_root)
        except OSError as exc:
            print(f"dev_stack: failed to run {services}: {exc}", file=sys.stderr)
            return 127
        if completed.returncode != 0:
            return _exit_code(completed.returncode)
        if received:
            return 128 + received[0]

        def _spawn_child(command: Sequence[str]) -> ChildProcess:
            argv = list(command)
            if os.name == "posix":
                return spawn_fn(
                    argv, cwd=repo_root, stdin=subprocess.DEVNULL, start_new_session=True
                )
            return spawn_fn(argv, cwd=repo_root, stdin=subprocess.DEVNULL)

        api_cmd = list(api_command) if api_command is not None else default_api
        web_cmd = list(web_command) if web_command is not None else default_web
        try:
            api = _spawn_child(api_cmd)
        except OSError as exc:
            print(f"dev_stack: failed to start {api_cmd}: {exc}", file=sys.stderr)
            return 127
        try:
            web = _spawn_child(web_cmd)
        except OSError as exc:
            print(f"dev_stack: failed to start {web_cmd}: {exc}", file=sys.stderr)
            terminate_children([api], timeout=terminate_timeout)
            return 127
        return supervise(
            api,
            web,
            stop_event=stop_event,
            received_signals=received,
            poll_interval=poll_interval,
            terminate_timeout=terminate_timeout,
        )
    finally:
        for signum, previous in installed.items():
            with contextlib.suppress(OSError, ValueError):
                signal.signal(signum, previous)  # type: ignore[arg-type]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="scripts.dev_stack",
        description=(
            "Run dev-services, then supervise dev-api and dev-web until Ctrl+C or a child exits."
        ),
    )
    parser.parse_args(argv)
    return run_stack()


if __name__ == "__main__":
    raise SystemExit(main())
