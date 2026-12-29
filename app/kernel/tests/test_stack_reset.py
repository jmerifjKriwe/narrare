"""The stack cache resets its database and restarts its API between modules.

A cached stack (cache hit) must have its database reset and its API process
restarted on the requested environment, so the next module sees a clean
database and no process state from the module before; a cache miss (fresh
stack) must not call the reset (because ``_start_capability_stack`` already
prepares the database); and an attached stack (``NARRE_E2E_ATTACH``) must
never reset (the database belongs to the artefact under test).
"""

import errno
import socket
from typing import TYPE_CHECKING
from unittest import mock

import pytest

from app.kernel.testing import stack

if TYPE_CHECKING:
    from collections.abc import Mapping


@pytest.fixture(autouse=True)
def _clean_capability_cache():
    """Ensure a clean module-level cache for each test."""
    stack._CAPABILITY_STACKS.clear()  # pyright: ignore[reportPrivateUsage]
    yield
    stack._CAPABILITY_STACKS.clear()  # pyright: ignore[reportPrivateUsage]


def _fake_stack(
    database: str = "testdb",
    seed_user: bool = True,
    poll_return: object = None,
    environment: Mapping[str, str] | None = None,
) -> stack.Stack:
    """A Stack whose API process reports as alive (or dead if poll_return is set)."""
    proc = mock.MagicMock()
    proc.poll.return_value = poll_return
    return stack.Stack(
        environment=dict(environment or {}),
        api=proc,  # pyright: ignore[reportArgumentType]
        web=None,
        database=database,
        seed_user=seed_user,
    )


def _no_processes(monkeypatch: pytest.MonkeyPatch) -> mock.MagicMock:
    """Keep a cache hit off the real process calls: `_stop` and `_wait_for`
    record, `_spawn_api` returns a fresh fake process."""

    def mark_stopped(process: mock.MagicMock) -> None:
        process.poll.return_value = 0

    def spawn_fake_process(*_args: object, **_kwargs: object) -> mock.MagicMock:
        return mock.MagicMock()

    stop_mock = mock.MagicMock(side_effect=mark_stopped)
    spawn_mock = mock.MagicMock(side_effect=spawn_fake_process)
    monkeypatch.setattr(stack, "_stop", stop_mock)  # pyright: ignore[reportUnknownMemberType]
    monkeypatch.setattr(stack, "_group_exists", mock.Mock(return_value=False))
    monkeypatch.setattr(stack, "API_PORT", 0)  # let the OS choose a free test port
    monkeypatch.setattr(stack, "_spawn_api", spawn_mock)  # pyright: ignore[reportUnknownMemberType]
    monkeypatch.setattr(stack, "_wait_for", mock.MagicMock())  # pyright: ignore[reportUnknownMemberType]
    return stop_mock


def test_a_cache_hit_resets_the_database(monkeypatch: pytest.MonkeyPatch) -> None:
    cached = _fake_stack(database="testdb", seed_user=True)
    stack._CAPABILITY_STACKS[stack._cache_key("cap", None, True)] = cached  # pyright: ignore[reportPrivateUsage]
    _no_processes(monkeypatch)

    reset_mock = mock.MagicMock()
    monkeypatch.setattr(stack, "_reset_cached_stack", reset_mock)  # pyright: ignore[reportUnknownMemberType]
    start_mock = mock.MagicMock()
    monkeypatch.setattr(stack, "_start_capability_stack", start_mock)  # pyright: ignore[reportUnknownMemberType]

    result = stack.acquire_stack("cap", database="testdb", seed_user=True)

    assert result is cached
    reset_mock.assert_called_once_with("testdb", True)
    start_mock.assert_not_called()


def test_a_cache_miss_does_not_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_mock = mock.MagicMock()
    monkeypatch.setattr(stack, "_reset_cached_stack", reset_mock)  # pyright: ignore[reportUnknownMemberType]
    start_mock = mock.MagicMock(return_value=_fake_stack())
    monkeypatch.setattr(stack, "_start_capability_stack", start_mock)  # pyright: ignore[reportUnknownMemberType]

    stack.acquire_stack("cap", database="testdb", seed_user=True)

    reset_mock.assert_not_called()
    start_mock.assert_called_once()


def test_a_dead_cached_stack_is_replaced_without_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    dead = _fake_stack(poll_return=1)  # process exited
    stack._CAPABILITY_STACKS[stack._cache_key("cap", None, True)] = dead  # pyright: ignore[reportPrivateUsage]
    _no_processes(monkeypatch)

    reset_mock = mock.MagicMock()
    monkeypatch.setattr(stack, "_reset_cached_stack", reset_mock)  # pyright: ignore[reportUnknownMemberType]
    start_mock = mock.MagicMock(return_value=_fake_stack())
    monkeypatch.setattr(stack, "_start_capability_stack", start_mock)  # pyright: ignore[reportUnknownMemberType]

    stack.acquire_stack("cap", database="testdb", seed_user=True)

    reset_mock.assert_not_called()
    start_mock.assert_called_once()


def test_attach_mode_never_resets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stack, "ATTACH", True)  # pyright: ignore[reportUnknownMemberType]
    cached = _fake_stack(database="testdb", seed_user=True)
    stack._CAPABILITY_STACKS[stack._cache_key("cap", None, True)] = cached  # pyright: ignore[reportPrivateUsage]
    _no_processes(monkeypatch)

    reset_mock = mock.MagicMock()
    monkeypatch.setattr(stack, "_reset_cached_stack", reset_mock)  # pyright: ignore[reportUnknownMemberType]

    stack.acquire_stack("cap", database="testdb", seed_user=True)

    reset_mock.assert_not_called()


def test_a_cache_hit_starts_a_fresh_api_on_the_requested_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cached = _fake_stack(environment={"NARRE_EMBEDDING_MODEL": "named-by-a-test"})
    stack._CAPABILITY_STACKS[stack._cache_key("cap", {"A": "1"}, True)] = cached  # pyright: ignore[reportPrivateUsage]
    old_api = cached.api
    reset_mock = mock.MagicMock()
    monkeypatch.setattr(stack, "_reset_cached_stack", reset_mock)  # pyright: ignore[reportUnknownMemberType]
    stop_mock = _no_processes(monkeypatch)

    result = stack.acquire_stack("cap", database="testdb", seed_user=True, env={"A": "1"})

    assert result is cached
    assert result.api is not old_api
    stop_mock.assert_called_once_with(old_api)
    assert result.environment == stack._environment("testdb", {"A": "1"})  # pyright: ignore[reportPrivateUsage]
    reset_mock.assert_called_once_with("testdb", True)


def test_two_environments_of_one_capability_keep_separate_stacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one = _fake_stack(environment={"A": "1"})
    two = _fake_stack(environment={"A": "2"})
    stack._CAPABILITY_STACKS[stack._cache_key("cap", {"A": "1"}, True)] = one  # pyright: ignore[reportPrivateUsage]
    stack._CAPABILITY_STACKS[stack._cache_key("cap", {"A": "2"}, True)] = two  # pyright: ignore[reportPrivateUsage]
    one_old, two_old = one.api, two.api
    monkeypatch.setattr(stack, "_reset_cached_stack", mock.MagicMock())  # pyright: ignore[reportUnknownMemberType]
    stop_mock = _no_processes(monkeypatch)

    result = stack.acquire_stack("cap", database="testdb", seed_user=True, env={"A": "1"})

    assert result is one
    assert stop_mock.call_args_list == [mock.call(two_old), mock.call(one_old)]


@pytest.mark.parametrize("same_key", [False, True], ids=["handover", "dead-leader"])
def test_acquire_retains_a_stack_whose_group_could_not_stop(
    monkeypatch: pytest.MonkeyPatch, same_key: bool
) -> None:
    owned = _fake_stack(poll_return=1)
    key = stack._cache_key("writing", None, True)  # pyright: ignore[reportPrivateUsage]
    stack._CAPABILITY_STACKS[key] = owned  # pyright: ignore[reportPrivateUsage]
    stop = mock.Mock(side_effect=RuntimeError("owned group still running"))
    start = mock.Mock()
    monkeypatch.setattr(stack, "_stop", stop)
    monkeypatch.setattr(stack, "_start_capability_stack", start)
    capability = "writing" if same_key else "other"
    with pytest.raises(RuntimeError, match="owned group still running"):
        stack.acquire_stack(capability, database="testdb", seed_user=True)
    assert stack._CAPABILITY_STACKS[key] is owned  # pyright: ignore[reportPrivateUsage]
    start.assert_not_called()

    stop.side_effect = None
    stack.stop_capability_stacks()
    assert stop.call_args_list == [mock.call(owned.api)] * 2


def test_a_cache_hit_rejects_a_foreign_listener_that_takes_the_port_during_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cached = _fake_stack()
    key = stack._cache_key("writing", None, True)  # pyright: ignore[reportPrivateUsage]
    stack._CAPABILITY_STACKS[key] = cached  # pyright: ignore[reportPrivateUsage]
    old_api = cached.api
    _no_processes(monkeypatch)
    spawn = mock.Mock()
    ready = mock.Mock()
    monkeypatch.setattr(stack, "_spawn_api", spawn)
    monkeypatch.setattr(stack, "_wait_for", ready)

    with socket.socket() as foreign:
        # Reserve a test port while still allowing us to choose when it
        # starts answering, independently of any real API or DB process.
        foreign.bind(("127.0.0.1", 0))
        monkeypatch.setattr(stack, "API_PORT", foreign.getsockname()[1])

        def take_port(database: str, seed_user: bool) -> None:
            assert database == "testdb" and seed_user
            foreign.listen()

        monkeypatch.setattr(stack, "_reset_cached_stack", take_port)
        with pytest.raises(OSError) as excinfo:
            stack.acquire_stack("writing", database="testdb", seed_user=True)

        assert excinfo.value.errno == errno.EADDRINUSE
        assert foreign.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)

    assert cached.api is old_api
    spawn.assert_not_called()
    ready.assert_not_called()
