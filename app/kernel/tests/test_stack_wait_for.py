"""A connection reset while a stack starts means not ready yet, not failure.

``urllib`` wraps connection errors from sending the request in ``URLError``
but lets the ones raised while reading the response (``ConnectionResetError``
and its ``RemoteDisconnected`` subclass among them) propagate unwrapped. A
freshly spawned server that resets the readiness probe must be waited out
within the deadline, so the fixture reports the timeout — or the dead
process and its log — instead of dying on the first reset (issue #1232).
"""

import http.client
import io
from typing import TYPE_CHECKING, cast
from urllib.error import URLError

import pytest

from app.kernel.testing import stack

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable

URL = "http://127.0.0.1:9/openapi.json"


class FakeResponse:
    """The part of an HTTP response ``_wait_for`` reads: a status, in a ``with``."""

    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeProcess:
    """A child with a fixed fate: ``poll``/``returncode`` plus its log bytes."""

    def __init__(self, exit_code: int | None, log: bytes) -> None:
        self.returncode = exit_code
        self._log_file = io.BytesIO(log)
        self._exit_code = exit_code

    def poll(self) -> int | None:
        return self._exit_code


class FakeClock:
    """``monotonic``/``sleep`` over a counter the test advances by sleeping."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _install_fakes(
    monkeypatch: pytest.MonkeyPatch, outcomes: list[BaseException | int]
) -> tuple[FakeClock, list[str]]:
    """Replace the probe and the clock; each outcome is raised or answered."""
    clock = FakeClock()
    calls: list[str] = []
    remaining = iter(outcomes)

    def fake_urlopen(url: str, timeout: float) -> FakeResponse:
        calls.append(url)
        outcome = next(remaining)
        if isinstance(outcome, BaseException):
            raise outcome
        return FakeResponse(outcome)

    monkeypatch.setattr(stack, "urlopen", fake_urlopen)
    monkeypatch.setattr(stack, "time", clock)
    return clock, calls


TRANSIENTS: list[Callable[[], BaseException]] = [
    lambda: URLError("connection refused"),
    lambda: TimeoutError(),
    lambda: ConnectionResetError(104, "Connection reset by peer"),
    lambda: http.client.RemoteDisconnected("Remote end closed connection without response"),
    lambda: BrokenPipeError(32, "Broken pipe"),
    lambda: ConnectionAbortedError(103, "Software caused connection abort"),
]


@pytest.mark.parametrize(
    "transient",
    TRANSIENTS,
    ids=["urlerror", "timeout", "reset", "remote-disconnected", "broken-pipe", "aborted"],
)
def test_a_transient_connection_error_is_retried_until_the_server_answers(
    monkeypatch: pytest.MonkeyPatch, transient: Callable[[], BaseException]
) -> None:
    clock, calls = _install_fakes(monkeypatch, [transient(), 200])

    stack._wait_for(URL, timeout=10)  # pyright: ignore[reportPrivateUsage]

    assert calls == [URL, URL]
    assert clock.sleeps == [0.5]


def test_a_non_connection_oserror_is_not_waited_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only connection-level failures mean not ready; the rest fail fast."""
    clock, calls = _install_fakes(monkeypatch, [OSError(5, "Input/output error")])

    with pytest.raises(OSError, match="Input/output error"):
        stack._wait_for(URL, timeout=10)  # pyright: ignore[reportPrivateUsage]

    assert calls == [URL]
    assert clock.sleeps == []


def test_persistent_connection_resets_raise_the_timeout_at_the_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock, calls = _install_fakes(
        monkeypatch, [ConnectionResetError(104, "Connection reset by peer")] * 10
    )
    process = cast("subprocess.Popen[bytes]", FakeProcess(None, b"still starting\n"))

    with pytest.raises(RuntimeError) as excinfo:
        stack._wait_for(URL, timeout=2, process=process)  # pyright: ignore[reportPrivateUsage]

    assert "did not answer within 2s" in str(excinfo.value)
    assert "still starting" in str(excinfo.value)
    assert calls == [URL] * 4
    assert clock.sleeps == [0.5] * 4


def test_a_reset_before_the_process_exits_reports_the_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fakes(monkeypatch, [ConnectionResetError(104, "Connection reset by peer")])
    process = cast("subprocess.Popen[bytes]", FakeProcess(3, b"address already in use\n"))

    with pytest.raises(RuntimeError) as excinfo:
        stack._wait_for(URL, timeout=10, process=process)  # pyright: ignore[reportPrivateUsage]

    assert "process exited 3" in str(excinfo.value)
    assert "address already in use" in str(excinfo.value)


def test_http_success_cannot_hide_a_dead_child(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fakes(monkeypatch, [200])
    process = cast("subprocess.Popen[bytes]", FakeProcess(3, b"address already in use\n"))
    with pytest.raises(RuntimeError, match="process exited 3"):
        stack._wait_for(URL, timeout=10, process=process)  # pyright: ignore[reportPrivateUsage]
