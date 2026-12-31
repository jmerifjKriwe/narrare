"""The shared E2E seams without a stack.

Pins the client configuration, the adapters' wiring onto ``seed.py``, the
reset → setup → delete order of ``install_empty``, the shared theme setter
and continuation stand-in assignment with their capability and shell
re-exports, the provider-less ``acquire_bare_stack`` contract with its
ATTACH skip, and the session-scoped model-directory and staged-files-vendor
helpers.
"""

from collections.abc import Generator  # noqa: TC003
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest

from app.kernel.testing import fixtures as testing_fixtures
from app.kernel.testing.fixtures import install_empty
from app.kernel.testing.stack import API_URL, Stack

if TYPE_CHECKING:
    from pathlib import Path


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


class _Response:
    def __init__(self, status_code: int = 200, payload: Any = None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class _Recorder:
    def __init__(self, *responses: _Response) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.entered = self.exited = 0
        self._responses = list(responses)

    def __enter__(self) -> _Recorder:
        self.entered += 1
        return self

    def __exit__(self, *_args: object) -> None:
        self.exited += 1

    def _call(self, method: str, path: str, json: Any = None) -> _Response:
        self.calls.append((method, path, json))
        return self._responses.pop(0) if self._responses else _Response()

    def post(self, path: str, *, json: Any = None) -> _Response:
        return self._call("POST", path, json)

    def put(self, path: str, *, json: Any = None) -> _Response:
        return self._call("PUT", path, json)

    def patch(self, path: str, *, json: Any = None) -> _Response:
        return self._call("PATCH", path, json)


def test_set_theme_patches_theme_including_none_and_propagates_a_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Recorder(_Response(), _Response(), _Response(500))
    monkeypatch.setattr(testing_fixtures, "api_client", lambda: client)
    testing_fixtures.set_theme("dark")
    testing_fixtures.set_theme(None)
    with pytest.raises(RuntimeError):
        testing_fixtures.set_theme("light")
    assert (client.entered, client.exited) == (3, 3)
    assert client.calls == [
        ("PATCH", "/api/settings/theme", {"theme": "dark"}),
        ("PATCH", "/api/settings/theme", {"theme": None}),
        ("PATCH", "/api/settings/theme", {"theme": "light"}),
    ]


def test_assign_continuation_to_standin_wires_providers_model_and_assignment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Recorder(
        _Response(201, {"id": "p-fake"}),
        _Response(201, {"id": "m-fake"}),
        _Response(201, {"id": "p-standin"}),
        _Response(201, {"id": "m-standin"}),
        _Response(200),
    )
    monkeypatch.setattr(testing_fixtures, "api_client", lambda: client)
    testing_fixtures.assign_continuation_to_standin("http://127.0.0.1:9911")
    assert (client.entered, client.exited) == (1, 1)
    assert client.calls == [
        ("POST", "/api/settings/providers", {"name": "E2E Fake", "kind": "fake"}),
        (
            "POST",
            "/api/settings/models",
            {"name": "E2E Fake Default", "provider_id": "p-fake", "model": "fake"},
        ),
        (
            "POST",
            "/api/settings/providers",
            {
                "name": "E2E Stand-in",
                "kind": "openai-chat",
                "base_url": "http://127.0.0.1:9911",
                "api_key": "sk-e2e-standin",
            },
        ),
        (
            "POST",
            "/api/settings/models",
            {"name": "E2E Stand-in Model", "provider_id": "p-standin", "model": "vendor-max"},
        ),
        ("PUT", "/api/settings/assignments/writing.continuation", {"profile_id": "m-standin"}),
    ]


def test_capability_helpers_re_export_shared_helpers() -> None:
    from app.capabilities.knowledge.e2e import helpers as knowledge
    from app.capabilities.planning.e2e import helpers as planning
    from app.capabilities.prompts.e2e import helpers as prompts
    from app.capabilities.settings.e2e import helpers as settings
    from app.capabilities.writing.e2e import helpers as writing

    for helper in (knowledge, planning, prompts, settings, writing):
        assert helper.set_theme is testing_fixtures.set_theme
    shared = testing_fixtures.assign_continuation_to_standin
    for helper in (knowledge, writing):
        assert helper.assign_continuation_to_standin is shared


def test_shell_helpers_use_the_shared_setup_seams_and_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from e2e.shell import helpers as shell_helpers

    assert shell_helpers.SETUP_ANSWERS is testing_fixtures.SETUP_ANSWERS
    assert shell_helpers.complete_setup is testing_fixtures.complete_setup
    assert shell_helpers.delete_novel is testing_fixtures.delete_novel
    client = _Recorder()
    monkeypatch.setattr(shell_helpers, "_client", lambda: client)
    shell_helpers.set_locale("de")
    assert (client.entered, client.exited) == (1, 1)
    assert client.calls == [("PATCH", "/api/settings", {"locale": "de"})]


class _TempPathFactory:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.prefixes: list[str] = []

    def mktemp(self, basename: str) -> Path:
        self.prefixes.append(basename)
        return self.root / basename


def test_bare_stack_env_keeps_the_providerless_keys_and_adds_extras() -> None:
    assert testing_fixtures.bare_stack_env() == {
        "NARRE_ALLOW_FAKE": "",
        "NARRE_EMBEDDING_PROVIDER": "",
        "NARRE_LLM_PROVIDER": "",
    }
    assert testing_fixtures.bare_stack_env({"NARRE_UPDATE_CHECK_URL": "off"}) == {
        "NARRE_ALLOW_FAKE": "",
        "NARRE_EMBEDDING_PROVIDER": "",
        "NARRE_LLM_PROVIDER": "",
        "NARRE_UPDATE_CHECK_URL": "off",
    }


def test_acquire_bare_stack_passes_capability_database_and_bare_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = _FakeStack([])
    calls: list[tuple[str, dict[str, object]]] = []

    def acquire(capability: str, **kwargs: object) -> Stack:
        calls.append((capability, kwargs))
        return sentinel

    monkeypatch.setattr(testing_fixtures, "ATTACH", False)
    monkeypatch.setattr(testing_fixtures, "acquire_stack", acquire)
    assert (
        testing_fixtures.acquire_bare_stack(
            "settings", database="settings-db", env={"NARRE_UPDATE_CHECK_URL": "off"}
        )
        is sentinel
    )
    assert calls == [
        (
            "settings",
            {
                "database": "settings-db",
                "seed_user": False,
                "env": {
                    "NARRE_ALLOW_FAKE": "",
                    "NARRE_EMBEDDING_PROVIDER": "",
                    "NARRE_LLM_PROVIDER": "",
                    "NARRE_UPDATE_CHECK_URL": "off",
                },
            },
        )
    ]


def test_acquire_bare_stack_skips_an_attached_instance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_args: object, **_kwargs: object) -> Stack:
        raise AssertionError("acquire_stack must not run for an attached instance")

    monkeypatch.setattr(testing_fixtures, "ATTACH", True)
    monkeypatch.setattr(testing_fixtures, "acquire_stack", fail)
    with pytest.raises(pytest.skip.Exception, match="a bare instance needs a spawned stack"):
        testing_fixtures.acquire_bare_stack("knowledge", database="knowledge-db")


def test_session_model_dir_uses_the_supplied_prefix(tmp_path: Path) -> None:
    factory = _TempPathFactory(tmp_path)
    assert testing_fixtures.session_model_dir(
        cast("pytest.TempPathFactory", factory), prefix="connection-models"
    ) == (tmp_path / "connection-models")
    assert factory.prefixes == ["connection-models"]


def test_staged_catalog_vendor_stages_the_mirror_and_keeps_the_vendor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = _TempPathFactory(tmp_path)
    sentinel = object()
    events: list[tuple[str, object]] = []

    def stage(root: Path) -> None:
        events.append(("stage", root))

    @contextmanager
    def vendor(root: Path) -> Generator[object]:
        events.append(("serve", root))
        yield sentinel
        events.append(("close", root))

    monkeypatch.setattr(testing_fixtures, "stage_catalog_repos", stage)
    monkeypatch.setattr(testing_fixtures, "files_vendor", vendor)
    with testing_fixtures.staged_catalog_vendor(
        cast("pytest.TempPathFactory", factory), prefix="catalog-hub"
    ) as vendor_obj:
        assert vendor_obj is sentinel
        assert events == [
            ("stage", tmp_path / "catalog-hub"),
            ("serve", tmp_path / "catalog-hub"),
        ]
    assert events == [
        ("stage", tmp_path / "catalog-hub"),
        ("serve", tmp_path / "catalog-hub"),
        ("close", tmp_path / "catalog-hub"),
    ]
    assert factory.prefixes == ["catalog-hub"]
