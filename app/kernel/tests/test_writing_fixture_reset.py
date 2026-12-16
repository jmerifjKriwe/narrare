"""Writing's per-test reset must run between its owned API processes."""

import asyncio
import socket
from collections.abc import Callable  # noqa: TC003
from subprocess import Popen
from typing import cast
from unittest.mock import Mock

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.kernel.db import testsupport
from app.kernel.testing import db_rows
from app.kernel.testing import stack as stack_support
from app.kernel.testing.stack import Stack


@pytest.fixture
def writing_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Callable[[str], Stack], Stack, list[str]]:
    from app.capabilities.writing.e2e import conftest

    old_api = Mock(spec=Popen, pid=111)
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

    def reset(database: str, *, wait_for_clients: bool = False) -> None:
        assert database == conftest.DATABASE
        events.append("drained reset" if wait_for_clients else "legacy reset")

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
    monkeypatch.setattr(conftest, "reset", reset)
    monkeypatch.setattr(conftest, "ATTACH", False)
    monkeypatch.setattr(conftest, "complete_setup", setup)
    monkeypatch.setattr(conftest, "delete_novel", delete)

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
def test_writing_resets_only_between_owned_api_processes(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    fixture: str,
    after_ready: list[str],
) -> None:
    run, owned, events = writing_reset
    assert run(fixture) is owned
    assert events == ["stop:111", "drained reset", "spawn", "ready", *after_ready]


def test_writing_keeps_the_attached_fixture_path(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.capabilities.writing.e2e import conftest

    run, owned, events = writing_reset
    owned.api = None
    monkeypatch.setattr(conftest, "ATTACH", True)
    monkeypatch.setattr(stack_support, "ATTACH", True)
    assert run("installed") is owned
    assert events == ["legacy reset", "setup", "delete"]


def test_writing_does_not_reset_if_the_api_group_survives(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, _, events = writing_reset

    def still_running(process: Popen[bytes]) -> None:
        events.append(f"stop:{process.pid}")
        raise RuntimeError("API process group still running")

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
    from app.capabilities.writing.e2e import conftest

    run, _, events = writing_reset

    def blocked(database: str, *, wait_for_clients: bool = False) -> None:
        assert database == conftest.DATABASE
        assert wait_for_clients
        raise RuntimeError("clients did not drain")

    monkeypatch.setattr(db_rows, "reset", blocked)
    monkeypatch.setattr(conftest, "reset", blocked)
    with pytest.raises(RuntimeError, match="clients did not drain"):
        run("installed")
    assert events == ["stop:111"]


def test_writing_stops_the_replacement_if_readiness_fails(
    writing_reset: tuple[Callable[[str], Stack], Stack, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, _, events = writing_reset

    def unavailable(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("replacement never ready")

    monkeypatch.setattr(stack_support, "_wait_for", unavailable)
    with pytest.raises(RuntimeError, match="replacement never ready"):
        run("installed")
    assert events == ["stop:111", "drained reset", "spawn", "stop:222"]


async def test_guarded_reset_fails_closed_on_its_own_db_and_ignores_other_databases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if stack_support.ATTACH:
        pytest.skip("the reset proof requires disposable databases")
    # Each database is minted by testsupport and cleaned by app/conftest.py.
    owned = testsupport.test_database("narrare_test_reset_owned")
    neighbor = testsupport.test_database("narrare_test_reset_neighbor")
    for database in (owned, neighbor):
        testsupport.ensure_database(database)
        engine = create_async_engine(testsupport.url_for(database))
        try:
            async with engine.begin() as connection:
                await connection.execute(text("CREATE TABLE reset_probe (id integer)"))
                await connection.execute(text("INSERT INTO reset_probe VALUES (42)"))
        finally:
            await engine.dispose()

    monkeypatch.setattr(db_rows, "_CLIENT_DRAIN_TIMEOUT", 0.5, raising=False)
    holder = create_async_engine(testsupport.url_for(owned))
    other = create_async_engine(testsupport.url_for(neighbor))
    try:
        async with other.begin() as untouched:
            assert await untouched.scalar(text("SELECT id FROM reset_probe")) == 42
            async with holder.connect() as busy:
                # A real AccessShareLock, kept until the connection closes.
                assert await busy.scalar(text("SELECT id FROM reset_probe")) == 42
                with pytest.raises(RuntimeError, match="clients did not drain"):
                    await asyncio.to_thread(db_rows.reset, owned, wait_for_clients=True)
                assert await busy.scalar(text("SELECT id FROM reset_probe")) == 42
            await holder.dispose()
            await asyncio.to_thread(db_rows.reset, owned, wait_for_clients=True)
            assert db_rows.rows(owned, "SELECT id FROM reset_probe") == []
            assert await untouched.scalar(text("SELECT id FROM reset_probe")) == 42
    finally:
        await holder.dispose()
        await other.dispose()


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

        def finish_reset(database: str, *, wait_for_clients: bool = False) -> None:
            assert database and wait_for_clients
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
    run, owned, _ = writing_reset
    assert owned.api is not None
    api = cast("Mock", owned.api)
    api.poll.return_value = 0
    key = stack_support._cache_key("writing", None, False)  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(stack_support, "_CAPABILITY_STACKS", {key: owned})

    def refuse(database: str, *, wait_for_clients: bool = False) -> None:
        assert database == owned.database and wait_for_clients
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
