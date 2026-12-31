"""The shared E2E seams without a stack.

Pins the client configuration, the adapters' wiring onto ``seed.py``, the
reset → setup → delete order of ``install_empty``, the provider-less
``acquire_bare_stack`` contract with its ATTACH skip, and the session-scoped
model-directory and staged-files-vendor helpers.
"""

import asyncio
from collections.abc import Generator  # noqa: TC003
from contextlib import contextmanager
from typing import TYPE_CHECKING, cast

import httpx
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.llm.models import LLMProvider, ProviderProfile, TaskAssignment
from app.kernel.testing import fixtures as testing_fixtures
from app.kernel.testing.fixtures import install_empty
from app.kernel.testing.stack import API_URL, Stack
from e2e.shell import helpers as shell_helpers

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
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


class _SyncASGIClient:
    """Run the fixtures' sync requests on the test loop against the real ASGI app."""

    def __init__(self, client: AsyncClient, loop: asyncio.AbstractEventLoop) -> None:
        self._client, self._loop = client, loop

    def __enter__(self) -> _SyncASGIClient:
        return self

    def __exit__(self, *_args: object) -> None:
        pass

    def _send(self, method: str, url: str, json: object) -> httpx.Response:
        request = self._client.request(method, url, json=json)
        return asyncio.run_coroutine_threadsafe(request, self._loop).result()

    def post(self, url: str, *, json: object = None) -> httpx.Response:
        return self._send("POST", url, json)

    def put(self, url: str, *, json: object = None) -> httpx.Response:
        return self._send("PUT", url, json)

    def patch(self, url: str, *, json: object = None) -> httpx.Response:
        return self._send("PATCH", url, json)


@pytest.fixture
async def bridge(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_SyncASGIClient]:
    loop = asyncio.get_running_loop()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        sync = _SyncASGIClient(client, loop)
        monkeypatch.setattr(testing_fixtures, "api_client", lambda: sync)
        yield sync


async def _stored_user() -> User:
    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        return user


@pytest.mark.usefixtures("schema", "empty_tables")
async def test_set_theme_persists_theme_none_and_refuses_invalid(
    bridge: _SyncASGIClient,
) -> None:
    await seed_user(LOCAL_USER_ID)
    await asyncio.to_thread(testing_fixtures.set_theme, "dark")
    assert (await _stored_user()).theme == "dark"
    await asyncio.to_thread(testing_fixtures.set_theme, None)
    assert (await _stored_user()).theme is None
    with pytest.raises(httpx.HTTPStatusError) as error:
        await asyncio.to_thread(testing_fixtures.set_theme, "sepia")
    assert error.value.response.status_code == 422


@pytest.mark.usefixtures("schema", "empty_tables")
async def test_assign_continuation_to_standin_persists_provider_model_assignment(
    monkeypatch: pytest.MonkeyPatch, bridge: _SyncASGIClient
) -> None:
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    await seed_user(LOCAL_USER_ID)
    standin_url = "http://127.0.0.1:9911"
    await asyncio.to_thread(testing_fixtures.assign_continuation_to_standin, standin_url)
    async with Session() as session:
        providers = {p.name: p for p in (await session.scalars(select(LLMProvider))).all()}
        fake, standin = providers["E2E Fake"], providers["E2E Stand-in"]
        assert (fake.kind, standin.kind, standin.base_url) == ("fake", "openai-chat", standin_url)
        assert standin.api_key != "sk-e2e-standin"
        models = {m.name: m for m in (await session.scalars(select(ProviderProfile))).all()}
        fm, sm = models["E2E Fake Default"], models["E2E Stand-in Model"]
        assert (fm.model, fm.provider_id, fm.is_default) == ("fake", fake.id, True)
        assert (sm.model, sm.provider_id, sm.is_default) == ("vendor-max", standin.id, False)
        assignments = (await session.scalars(select(TaskAssignment))).all()
        assert [(a.task_key, a.profile_id) for a in assignments] == [
            ("writing.continuation", sm.id)
        ]


def test_shell_helpers_reexport_shared_setup_seams() -> None:
    assert shell_helpers.api_client is testing_fixtures.api_client
    assert shell_helpers.SETUP_ANSWERS is testing_fixtures.SETUP_ANSWERS
    assert shell_helpers.complete_setup is testing_fixtures.complete_setup
    assert shell_helpers.delete_novel is testing_fixtures.delete_novel


@pytest.mark.usefixtures("schema", "empty_tables")
async def test_shell_set_locale_persists_locale_through_real_api(
    monkeypatch: pytest.MonkeyPatch, bridge: _SyncASGIClient
) -> None:
    monkeypatch.setattr(shell_helpers, "api_client", lambda: bridge)
    with pytest.raises(httpx.HTTPStatusError) as error:
        await asyncio.to_thread(shell_helpers.set_locale, "de")
    assert error.value.response.status_code == 409
    await seed_user(LOCAL_USER_ID)
    await asyncio.to_thread(shell_helpers.set_locale, "de")
    assert (await _stored_user()).locale == "de"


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
