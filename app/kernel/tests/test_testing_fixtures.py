"""The shared installed-instance E2E seam without a stack.

Pins the client configuration, the adapters' wiring onto ``seed.py`` and the
reset → setup → delete order of ``install_empty`` with its returned stack.
"""

import httpx
import pytest

from app.kernel.testing import fixtures as testing_fixtures
from app.kernel.testing.fixtures import install_empty
from app.kernel.testing.stack import API_URL, Stack


class _FakeStack(Stack):
    def __init__(self, events: list[str]) -> None:
        super().__init__(environment={}, api=None, web=None, database="fake")
        self.events = events

    def reset_database(self) -> None:
        self.events.append("reset")


class _Client:
    """The minimum client surface a context-managed adapter call touches."""

    def __init__(self) -> None:
        self.entered = 0
        self.exited = 0

    def __enter__(self) -> _Client:
        self.entered += 1
        return self

    def __exit__(self, *_args: object) -> None:
        self.exited += 1


@pytest.fixture
def events() -> list[str]:
    return []


@pytest.fixture
def stack(events: list[str], monkeypatch: pytest.MonkeyPatch) -> _FakeStack:
    def setup() -> dict[str, str]:
        events.append("setup")
        return {"novel_id": "setup-book"}

    def delete(novel_id: str) -> None:
        events.append(f"delete:{novel_id}")

    monkeypatch.setattr(testing_fixtures, "complete_setup", setup)
    monkeypatch.setattr(testing_fixtures, "delete_novel", delete)
    return _FakeStack(events)


def test_api_client_uses_the_stack_url_and_a_thirty_second_timeout() -> None:
    with testing_fixtures.api_client() as client:
        assert client.base_url == httpx.URL(API_URL)
        assert client.timeout == httpx.Timeout(30.0)


def test_complete_setup_uses_api_client_and_the_seed_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client()
    result: dict[str, object] = {
        "novel_id": "setup-book",
        "novel_title": "Das Atelier-Buch",
    }
    calls: list[tuple[object, object]] = []

    def seed_complete(client_arg: object, answers: object) -> dict[str, object]:
        calls.append((client_arg, answers))
        return result

    monkeypatch.setattr(testing_fixtures, "api_client", lambda: client)
    monkeypatch.setattr(testing_fixtures, "_complete_setup", seed_complete)
    assert testing_fixtures.complete_setup() == result
    assert (client.entered, client.exited) == (1, 1)
    assert len(calls) == 1
    assert calls[0][0] is client
    assert calls[0][1] is testing_fixtures.SETUP_ANSWERS


def test_delete_novel_uses_api_client_and_the_seed_door(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client()
    calls: list[tuple[object, str]] = []

    def seed_delete(client_arg: object, novel_id: str) -> None:
        calls.append((client_arg, novel_id))

    monkeypatch.setattr(testing_fixtures, "api_client", lambda: client)
    monkeypatch.setattr(testing_fixtures, "_delete_novel", seed_delete)
    testing_fixtures.delete_novel("setup-book")
    assert (client.entered, client.exited) == (1, 1)
    assert len(calls) == 1
    assert calls[0][0] is client
    assert calls[0][1] == "setup-book"


def test_install_empty_resets_setup_deletes_and_returns_its_stack(
    stack: _FakeStack, events: list[str]
) -> None:
    assert install_empty(stack) is stack
    assert events == ["reset", "setup", "delete:setup-book"]
