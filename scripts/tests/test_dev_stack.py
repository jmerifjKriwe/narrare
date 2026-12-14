"""Dev-stack supervision (P-05): terminate-on-exit for the ``dev`` stack.

``scripts.dev_stack`` replaces the bash body of ``just dev`` — background
jobs, an EXIT trap kill, and a bare ``wait`` — with stdlib subprocess
supervision: ``just dev-services`` runs to completion, ``just dev-api``
and ``just dev-web`` run as children, and SIGINT/SIGTERM or either child
exiting terminates both children. These tests pin that logic with dummy
processes spawned in-test (a sleeper that records its pid, a short-lived
process exiting with a chosen code, a SIGTERM-ignoring stubborn child)
through the injectable command seams — never the real uvicorn or vite —
plus fake children for the terminate-then-kill escalation and for the
cwd anchoring every child gets (A-02: no ``--no-cd``; paths anchor at
the justfile directory, the repo root).
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from scripts import dev_stack

if TYPE_CHECKING:
    from collections.abc import Sequence

_OK: list[str] = [sys.executable, "-c", "pass"]
_SLEEPER = "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(30)"
_STUBBORN = (
    "import os, signal, sys, time; "
    "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
    "open(sys.argv[1], 'w').write(str(os.getpid())); "
    "time.sleep(30)"
)


_SIGKILL = getattr(signal, "SIGKILL", 9)
_posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX signal/process semantics")


def _exits(code: int) -> list[str]:
    return [sys.executable, "-c", f"import sys; sys.exit({code})"]


def _exits_after(code: int, ready_file: Path) -> list[str]:
    """Exit with ``code`` only once ``ready_file`` holds a pid.

    Synchronizes the fast-exiting sibling with the sleeper's startup:
    without it the sleeper may not have written its pid (or, for the
    stubborn sleeper, installed its SIG_IGN) when termination lands,
    which passes idle and flakes under load.
    """
    snippet = (
        "import sys, time\n"
        "deadline = time.monotonic() + 10\n"
        "while time.monotonic() < deadline:\n"
        f"    try:\n        if open({str(ready_file)!r}).read().strip(): break\n"
        "    except OSError: pass\n"
        "    time.sleep(0.02)\n"
        f"sys.exit({code})\n"
    )
    return [sys.executable, "-c", snippet]


def _pid_ready(pid_file: Path) -> bool:
    try:
        return bool(pid_file.read_text(encoding="utf-8").strip())
    except OSError:
        return False


def _spawner_command(
    grandchild_code: str, grandchild_pid_file: Path, exit_code: int
) -> tuple[list[str], Path]:
    """A direct child that spawns a grandchild, waits for its pid file
    to be written, then exits with ``exit_code`` (the exited-child-
    with-live-group shape). Returns the command and the file holding
    the grandchild pid the spawner itself wrote."""
    expected_file = grandchild_pid_file.with_name(grandchild_pid_file.name + ".expected")
    lines = [
        "import subprocess, sys, time",
        f"gc = subprocess.Popen([sys.executable, '-c', {grandchild_code!r}, "
        f"{str(grandchild_pid_file)!r}])",
        f"open({str(expected_file)!r}, 'w').write(str(gc.pid))",
        "deadline = time.monotonic() + 10",
        "while time.monotonic() < deadline:",
        "    try:",
        f"        if open({str(grandchild_pid_file)!r}).read().strip(): break",
        "    except OSError: pass",
        "    time.sleep(0.02)",
        f"sys.exit({exit_code})",
    ]
    return [sys.executable, "-c", "\n".join(lines)], expected_file


def _sleeper(tmp_path: Path, name: str, code: str = _SLEEPER) -> tuple[list[str], Path]:
    pid_file = tmp_path / name
    return [sys.executable, "-c", code, str(pid_file)], pid_file


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _read_pid(pid_file: Path, timeout: float = 10.0) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pid_file.exists():
            text = pid_file.read_text(encoding="utf-8").strip()
            if text:
                return int(text)
        time.sleep(0.02)
    raise AssertionError(f"sleeper never wrote {pid_file}")


class FakeChild:
    """A child-process stand-in: records termination, dies on command."""

    def __init__(self, returncode: int | None = None, *, stubborn: bool = False) -> None:
        self.returncode = returncode
        self.stubborn = stubborn
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        if self.returncode is None and not self.stubborn:
            self.returncode = -signal.SIGTERM

    def kill(self) -> None:
        self.killed = True
        self.returncode = -_SIGKILL

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is None:
            raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout or 0)
        return self.returncode


# --- command construction -----------------------------------------------------


def test_build_commands_names_the_three_just_recipes() -> None:
    assert dev_stack.build_commands("just") == (
        ["just", "dev-services"],
        ["just", "dev-api"],
        ["just", "dev-web"],
    )


def test_build_commands_defaults_to_the_just_on_path() -> None:
    services, api, web = dev_stack.build_commands()
    assert services[1:] == ["dev-services"]
    assert api[1:] == ["dev-api"]
    assert web[1:] == ["dev-web"]
    assert Path(services[0]).stem.lower() == "just"


# --- services phase -----------------------------------------------------------


def test_services_failure_returns_its_code_and_starts_no_children() -> None:
    spawned: list[object] = []

    def fake_run(cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(list(cmd), 4, stdout="", stderr="")

    def fake_spawn(cmd: Sequence[str], **kwargs: object) -> FakeChild:
        spawned.append(cmd)
        raise AssertionError("children must not start when services fail")

    code = dev_stack.run_stack(
        services_command=_exits(4),
        api_command=_exits(0),
        web_command=_exits(0),
        run=fake_run,
        spawn=fake_spawn,
    )
    assert code == 4
    assert spawned == []


# --- cwd anchoring (A-02) -------------------------------------------------------


def test_every_child_runs_with_cwd_at_the_repo_root(tmp_path: Path) -> None:
    services_cwds: list[object] = []
    child_cwds: list[object] = []
    child_stdins: list[object] = []

    def fake_run(cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        services_cwds.append(kwargs.get("cwd"))
        return subprocess.CompletedProcess(list(cmd), 0, stdout="", stderr="")

    def fake_spawn(cmd: Sequence[str], **kwargs: object) -> FakeChild:
        child_cwds.append(kwargs.get("cwd"))
        child_stdins.append(kwargs.get("stdin"))
        return FakeChild(returncode=9)

    code = dev_stack.run_stack(
        services_command=_OK,
        api_command=_exits(0),
        web_command=_exits(0),
        repo_root=tmp_path,
        run=fake_run,
        spawn=fake_spawn,
    )
    assert code == 9
    assert services_cwds == [tmp_path]
    assert child_cwds == [tmp_path, tmp_path]
    assert child_stdins == [subprocess.DEVNULL, subprocess.DEVNULL]


# --- terminate-on-exit ----------------------------------------------------------


@_posix_only
def test_api_exit_terminates_web_and_returns_the_api_code(tmp_path: Path) -> None:
    web_cmd, web_pid_file = _sleeper(tmp_path, "web.pid")
    code = dev_stack.run_stack(
        services_command=_OK,
        api_command=_exits_after(7, web_pid_file),
        web_command=web_cmd,
        repo_root=tmp_path,
    )
    assert code == 7
    assert not _pid_alive(_read_pid(web_pid_file))


@_posix_only
def test_web_exit_terminates_api_and_returns_the_web_code(tmp_path: Path) -> None:
    api_cmd, api_pid_file = _sleeper(tmp_path, "api.pid")
    code = dev_stack.run_stack(
        services_command=_OK,
        api_command=api_cmd,
        web_command=_exits_after(3, api_pid_file),
        repo_root=tmp_path,
    )
    assert code == 3
    assert not _pid_alive(_read_pid(api_pid_file))


@_posix_only
def test_a_clean_first_exit_still_terminates_the_sibling(tmp_path: Path) -> None:
    web_cmd, web_pid_file = _sleeper(tmp_path, "web.pid")
    code = dev_stack.run_stack(
        services_command=_OK,
        api_command=_exits_after(0, web_pid_file),
        web_command=web_cmd,
        repo_root=tmp_path,
    )
    assert code == 0
    assert not _pid_alive(_read_pid(web_pid_file))


@_posix_only
@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_signal_terminates_both_children(tmp_path: Path, signum: int) -> None:
    """Signal path: SIGINT/SIGTERM to the supervisor terminates both
    children and reports ``128 + signum`` (130/143), like the pre-spawn
    signal path — not a terminated child's own code."""
    api_cmd, api_pid_file = _sleeper(tmp_path, "api.pid")
    web_cmd, web_pid_file = _sleeper(tmp_path, "web.pid")
    done = threading.Event()

    def send_signal_once_children_exist() -> None:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not done.is_set():
            if _pid_ready(api_pid_file) and _pid_ready(web_pid_file):
                break
            time.sleep(0.02)
        if not done.is_set():
            os.kill(os.getpid(), signum)

    watcher = threading.Thread(target=send_signal_once_children_exist, daemon=True)
    watcher.start()
    try:
        code = dev_stack.run_stack(
            services_command=_OK,
            api_command=api_cmd,
            web_command=web_cmd,
            repo_root=tmp_path,
        )
    finally:
        done.set()
        watcher.join(timeout=5)
    assert code == 128 + signum
    assert not _pid_alive(_read_pid(api_pid_file))
    assert not _pid_alive(_read_pid(web_pid_file))


@_posix_only
def test_a_child_ignoring_sigterm_is_killed_after_the_timeout(tmp_path: Path) -> None:
    web_cmd, web_pid_file = _sleeper(tmp_path, "web.pid", code=_STUBBORN)
    started = time.monotonic()
    code = dev_stack.run_stack(
        services_command=_OK,
        api_command=_exits_after(5, web_pid_file),
        web_command=web_cmd,
        repo_root=tmp_path,
        terminate_timeout=1.0,
    )
    elapsed = time.monotonic() - started
    assert code == 5
    assert not _pid_alive(_read_pid(web_pid_file))
    # Synchronized on the stubborn child's pid file (written after it
    # installs SIG_IGN): the full terminate timeout must elapse before
    # the kill, proving escalation rather than an early SIGTERM death.
    assert elapsed >= 0.8
    assert elapsed < 10


def test_terminate_children_escalates_from_terminate_to_kill() -> None:
    stubborn = FakeChild(stubborn=True)
    cooperative = FakeChild()
    dev_stack.terminate_children([stubborn, cooperative], timeout=0.2)
    assert cooperative.terminated is True
    assert cooperative.killed is False
    assert cooperative.returncode == -signal.SIGTERM
    assert stubborn.terminated is True
    assert stubborn.killed is True
    assert stubborn.returncode == -_SIGKILL


def test_terminate_leaves_already_exited_children_alone() -> None:
    exited = FakeChild(returncode=2)
    dev_stack.terminate_children([exited], timeout=0.2)
    assert exited.terminated is False
    assert exited.returncode == 2


@_posix_only
def test_a_stubborn_grandchild_is_killed_before_the_supervisor_returns(
    tmp_path: Path,
) -> None:
    """The direct child exits while its child ignores SIGTERM.

    ``just dev-api`` can exit before the uvicorn reloader finishes
    shutting down; the supervisor must not return while the child's
    process group still lives — the group is SIGKILLed at the
    terminate deadline.
    """
    grandchild_pid_file = tmp_path / "grandchild.pid"
    api_cmd, _expected_file = _spawner_command(_STUBBORN, grandchild_pid_file, 7)
    web_cmd, _web_pid_file = _sleeper(tmp_path, "web.pid")
    started = time.monotonic()
    try:
        code = dev_stack.run_stack(
            services_command=_OK,
            api_command=api_cmd,
            web_command=web_cmd,
            repo_root=tmp_path,
            terminate_timeout=1.0,
        )
        assert code == 7
        grandchild_pid = _read_pid(grandchild_pid_file)
        assert not _pid_alive(grandchild_pid)
        assert time.monotonic() - started < 10
    finally:
        expected = tmp_path / "grandchild.pid.expected"
        if expected.exists():
            with contextlib.suppress(OSError, ValueError):
                pid = int(expected.read_text(encoding="utf-8").strip())
                os.kill(pid, _SIGKILL)


@_posix_only
def test_a_cooperative_grandchild_of_an_exited_child_dies_promptly_on_sigterm(
    tmp_path: Path,
) -> None:
    """An exited child's surviving group gets SIGTERM up front.

    The grandchild is cooperative, so it dies on that SIGTERM: the
    supervisor returns well before the terminate deadline instead of
    spinning to it and SIGKILLing a group nobody had signalled.
    """
    grandchild_pid_file = tmp_path / "grandchild.pid"
    api_cmd, expected_file = _spawner_command(_SLEEPER, grandchild_pid_file, 7)
    web_cmd, _web_pid_file = _sleeper(tmp_path, "web.pid")
    started = time.monotonic()
    try:
        code = dev_stack.run_stack(
            services_command=_OK,
            api_command=api_cmd,
            web_command=web_cmd,
            repo_root=tmp_path,
            terminate_timeout=5.0,
        )
        elapsed = time.monotonic() - started
        assert code == 7
        assert not _pid_alive(_read_pid(grandchild_pid_file))
        assert elapsed < 3.0
    finally:
        if expected_file.exists():
            with contextlib.suppress(OSError, ValueError):
                pid = int(expected_file.read_text(encoding="utf-8").strip())
                os.kill(pid, _SIGKILL)


def test_spawn_failure_logs_to_stderr_and_returns_127(capsys: pytest.CaptureFixture[str]) -> None:
    def fake_run(cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(list(cmd), 0, stdout="", stderr="")

    def fake_spawn(cmd: Sequence[str], **kwargs: object) -> FakeChild:
        raise OSError("boom-start")

    code = dev_stack.run_stack(
        services_command=_OK, api_command=_OK, web_command=_OK, run=fake_run, spawn=fake_spawn
    )
    assert code == 127
    assert "boom-start" in capsys.readouterr().err


def test_services_oserror_logs_to_stderr_and_returns_127(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_run(cmd: Sequence[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise OSError("boom-run")

    def fake_spawn(cmd: Sequence[str], **kwargs: object) -> FakeChild:
        raise AssertionError("children must not start when services cannot run")

    code = dev_stack.run_stack(
        services_command=_OK, api_command=_OK, web_command=_OK, run=fake_run, spawn=fake_spawn
    )
    assert code == 127
    assert "boom-run" in capsys.readouterr().err


class ExplodingChild(FakeChild):
    """Fails its first poll, then behaves: the supervisor's exception
    path terminates both children through the second poll."""

    def __init__(self) -> None:
        super().__init__()
        self.failures = 1

    def poll(self) -> int | None:
        if self.failures:
            self.failures -= 1
            raise RuntimeError("poll boom")
        return super().poll()


def test_supervise_terminates_both_children_when_polling_raises() -> None:
    boom = ExplodingChild()
    sibling = FakeChild()
    with pytest.raises(RuntimeError, match="poll boom"):
        dev_stack.supervise(boom, sibling)
    assert sibling.terminated is True
    assert boom.terminated is True


# --- CLI ------------------------------------------------------------------------


def test_main_delegates_to_run_stack(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run_stack(**kwargs: object) -> int:
        return 6

    monkeypatch.setattr(dev_stack, "run_stack", fake_run_stack)
    assert dev_stack.main([]) == 6


def test_main_rejects_unknown_arguments() -> None:
    with pytest.raises(SystemExit) as excinfo:
        dev_stack.main(["--bogus"])
    assert excinfo.value.code == 2
