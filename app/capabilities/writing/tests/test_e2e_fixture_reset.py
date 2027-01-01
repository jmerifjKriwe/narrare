"""Writing's reset uses a lock-bounded truncate while the API stays up, and
falls back to stop/drain/restart on a lock conflict or a dead API; a non-lock
reset error propagates without stopping it, and attached mode resets directly."""

import socket
from collections.abc import Callable  # noqa: TC003
from subprocess import Popen
from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock

import pytest
from sqlalchemy.engine import make_url

from app.capabilities.writing.e2e import conftest
from app.kernel.db import testsupport
from app.kernel.db.testsupport import DestructiveTestDatabaseRefused
from app.kernel.testing import db_rows
from app.kernel.testing import fixtures as fixtures_support
from app.kernel.testing import stack as stack_support
from app.kernel.testing.stack import Stack


class _LockConflictError(Exception):
    """A reset failure shaped like a Postgres lock conflict."""

    def __init__(self, sqlstate: str = "55P03") -> None:
        super().__init__("lock conflict")
        self.orig = SimpleNamespace(sqlstate=sqlstate)


@pytest.fixture
def writing_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Callable[[str], Stack], Stack, list[str]]:
    old_api = Mock(spec=Popen, pid=111)
    old_api.poll.return_value = None
    new_api = Mock(spec=Popen, pid=222)
    owned = Stack(
        environment={"NARRE_DATABASE_URL": testsupport.url_for(conftest.DATABASE)},
        api=cast("Popen[bytes]", old_api),
        web=None,
        database=conftest.DATABASE,
    )
    events: list[str] = []

    def stop(process: Popen[bytes]) -> None:
        events.append(f"stop:{process.pid}")
        cast("Mock", process).poll.return_value = 0

    def restart(environment: dict[str, str], *, socket_fd: int | None = None) -> Popen[bytes]:
        assert environment == owned.environment
        assert socket_fd is not None
        with socket.fromfd(socket_fd, socket.AF_INET, socket.SOCK_STREAM) as listener:
            host, port = listener.getsockname()
            assert host == "127.0.0.1" and port > 0
            assert listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
        events.append("spawn")
        return cast("Popen[bytes]", new_api)

    def ready(url: str, *, process: Popen[bytes] | None = None) -> None:
        assert url == f"{stack_support.API_URL}/openapi.json"
        assert process is new_api
        events.append("ready")

    def reset(
        database: str, *, wait_for_clients: bool = False, lock_timeout: str | None = None
    ) -> None:
        assert database == conftest.DATABASE
        if wait_for_clients:
            events.append("drained reset")
        elif lock_timeout is not None:
            events.append("guarded reset")
        else:
            events.append("legacy reset")

    def setup() -> dict[str, str]:
        events.append("setup")
        return {"novel_id": "setup-book"}

    def delete(novel_id: str) -> None:
        assert novel_id == "setup-book"
        events.append("delete")

    monkeypatch.setattr(stack_support, "ATTACH", False)
    monkeypatch.setattr(stack_support, "API_PORT", 0)
    monkeypatch.setattr(stack_support, "_REFUSED_RESET_DATABASES", set[str]())
    monkeypatch.setattr(stack_support, "_stop", stop)
    monkeypatch.setattr(stack_support, "_group_exists", Mock(return_value=False))
    monkeypatch.setattr(stack_support, "_wait_for_free_port", Mock(return_value=None))
    monkeypatch.setattr(stack_support, "_spawn_api", restart)
    monkeypatch.setattr(stack_support, "_wait_for", ready)
    monkeypatch.setattr(db_rows, "reset", reset)
    # ``installed`` goes through the shared seam; ``installed_with_atelier`` stays
    # local and calls conftest's own binding.
    monkeypatch.setattr(fixtures_support, "complete_setup", setup)
    monkeypatch.setattr(fixtures_support, "delete_novel", delete)
    monkeypatch.setattr(conftest, "complete_setup", setup)

    def run(fixture: str) -> Stack:
        fixture_body = cast("Callable[[Stack], Stack]", getattr(conftest, fixture).__wrapped__)
        return fixture_body(owned)

    return run, owned, events


@pytest.mark.parametrize(
    ("fixture", "after_ready"),
    [
        ("installed", ["setup", "delete"]),
        ("installed_with_atelier", ["setup"]),
        ("uninstalled", []),
    ],
)
def test_writing_resets_on_the_live_stack_fast_path(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    fixture: str,
    after_ready: list[str],
) -> None:
    run, owned, events = writing_reset
    assert run(fixture) is owned
    assert events == ["guarded reset", *after_ready]


def test_writing_restarts_a_dead_api_instead_of_the_fast_path(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, owned, events = writing_reset
    assert owned.api is not None
    cast("Mock", owned.api).poll.return_value = 1

    def reset(
        database: str, *, wait_for_clients: bool = False, lock_timeout: str | None = None
    ) -> None:
        assert database == conftest.DATABASE
        assert lock_timeout is None, "fast path must not run with a dead API"
        assert wait_for_clients
        events.append("drained reset")

    monkeypatch.setattr(db_rows, "reset", reset)
    assert run("installed") is owned
    assert events == ["stop:111", "drained reset", "spawn", "ready", "setup", "delete"]


@pytest.mark.parametrize("sqlstate", ["55P03", "40P01"])
def test_writing_falls_back_to_the_guarded_restart_on_a_lock_conflict(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
    sqlstate: str,
) -> None:
    run, owned, events = writing_reset

    def reset(
        database: str, *, wait_for_clients: bool = False, lock_timeout: str | None = None
    ) -> None:
        assert database == conftest.DATABASE
        if lock_timeout is not None:
            events.append("guarded reset")
            raise _LockConflictError(sqlstate)
        assert wait_for_clients
        events.append("drained reset")

    monkeypatch.setattr(db_rows, "reset", reset)
    assert run("installed") is owned
    assert events == [
        "guarded reset",
        "stop:111",
        "drained reset",
        "spawn",
        "ready",
        "setup",
        "delete",
    ]


def test_writing_propagates_a_non_lock_reset_error_without_stopping_the_api(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, _, events = writing_reset

    def broken(
        database: str, *, wait_for_clients: bool = False, lock_timeout: str | None = None
    ) -> None:
        assert database == conftest.DATABASE
        assert lock_timeout is not None
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(db_rows, "reset", broken)
    with pytest.raises(RuntimeError, match="database unavailable"):
        run("installed")
    assert events == []


def test_writing_refuses_the_attached_fixture_path(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, owned, events = writing_reset
    owned.api = None
    monkeypatch.setattr(stack_support, "ATTACH", True)
    monkeypatch.setattr(
        testsupport,
        "_ATTACH",
        make_url("postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:1/sentinel"),
    )
    with pytest.raises(DestructiveTestDatabaseRefused):
        run("uninstalled")
    assert events == []


def test_writing_does_not_reset_if_the_api_group_survives(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, _, events = writing_reset

    def still_running(process: Popen[bytes]) -> None:
        events.append(f"stop:{process.pid}")
        raise RuntimeError("API process group still running")

    def conflict(
        database: str, *, wait_for_clients: bool = False, lock_timeout: str | None = None
    ) -> None:
        assert database == conftest.DATABASE
        if lock_timeout is None:
            raise AssertionError("fallback reset must not run after a failed stop")
        raise _LockConflictError()

    monkeypatch.setattr(db_rows, "reset", conflict)
    monkeypatch.setattr(stack_support, "_stop", still_running)
    with pytest.raises(RuntimeError, match="still running"):
        run("installed")
    assert events == ["stop:111"]


def test_writing_does_not_touch_a_mismatched_database(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
) -> None:
    run, owned, events = writing_reset
    owned.database = "not-the-api-database"
    with pytest.raises(RuntimeError, match="does not own"):
        run("installed")
    assert events == []


def test_writing_does_not_start_or_install_when_reset_fails(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, _, events = writing_reset

    def blocked(
        database: str, *, wait_for_clients: bool = False, lock_timeout: str | None = None
    ) -> None:
        assert database == conftest.DATABASE
        if lock_timeout is not None:
            raise _LockConflictError()
        assert wait_for_clients
        raise RuntimeError("clients did not drain")

    monkeypatch.setattr(db_rows, "reset", blocked)
    with pytest.raises(RuntimeError, match="clients did not drain"):
        run("installed")
    assert events == ["stop:111"]


def test_writing_stops_the_replacement_if_readiness_fails(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, _, events = writing_reset

    def conflict_then_drain(
        database: str, *, wait_for_clients: bool = False, lock_timeout: str | None = None
    ) -> None:
        assert database == conftest.DATABASE
        if lock_timeout is not None:
            raise _LockConflictError()
        assert wait_for_clients
        events.append("drained reset")

    def unavailable(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("replacement never ready")

    monkeypatch.setattr(db_rows, "reset", conflict_then_drain)
    monkeypatch.setattr(stack_support, "_wait_for", unavailable)
    with pytest.raises(RuntimeError, match="replacement never ready"):
        run("installed")
    assert events == ["stop:111", "drained reset", "spawn", "stop:222"]


def test_writing_cannot_take_a_foreign_listener_for_its_replacement(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, _, events = writing_reset
    with socket.socket() as foreign:
        # Keep the port allocated while the harness passes the old free-port check.
        foreign.bind(("127.0.0.1", 0))
        port = foreign.getsockname()[1]
        monkeypatch.setattr(stack_support, "API_PORT", port)

        def finish_reset(
            database: str, *, wait_for_clients: bool = False, lock_timeout: str | None = None
        ) -> None:
            assert database
            if lock_timeout is not None:
                raise _LockConflictError()
            assert wait_for_clients
            foreign.listen()
            events.append("foreign listening")

        monkeypatch.setattr(db_rows, "reset", finish_reset)
        with pytest.raises(OSError, match="Address already in use"):
            run("installed")
        assert events == ["stop:111", "foreign listening"]
        assert foreign.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)


def test_refused_reset_cannot_rebuild_the_owned_db_even_after_a_cache_handover(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.capabilities.writing.e2e import helpers

    assert helpers.set_theme is fixtures_support.set_theme
    assert helpers.assign_continuation_to_standin is fixtures_support.assign_continuation_to_standin
    run, owned, _ = writing_reset
    assert owned.api is not None
    api = cast("Mock", owned.api)
    api.poll.return_value = 0
    key = stack_support._cache_key("writing", None, False)  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(stack_support, "_CAPABILITY_STACKS", {key: owned})

    def refuse(
        database: str, *, wait_for_clients: bool = False, lock_timeout: str | None = None
    ) -> None:
        assert database == owned.database
        if lock_timeout is not None:
            raise _LockConflictError()
        assert wait_for_clients
        raise RuntimeError("clients did not drain")

    rebuild = Mock()
    monkeypatch.setattr(db_rows, "reset", refuse)
    monkeypatch.setattr(stack_support, "_start_capability_stack", rebuild)
    with pytest.raises(RuntimeError, match="clients did not drain"):
        run("installed")
    with pytest.raises(RuntimeError, match="reset was refused"):
        stack_support.acquire_stack("writing", database=owned.database, seed_user=False)
    rebuild.assert_not_called()

    stack_support.acquire_stack("other", database="separate", seed_user=True)
    rebuild.assert_called_once_with("other", database="separate", seed_user=True, env=None)
    with pytest.raises(RuntimeError, match="reset was refused"):
        stack_support.acquire_stack(
            "writing", database=owned.database, seed_user=False, env={"alternate": "1"}
        )
    rebuild.assert_called_once()
