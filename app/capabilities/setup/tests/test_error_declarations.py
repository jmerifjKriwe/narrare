"""Declared-vs-sent error shapes on the setup routes (#1264)."""

import json
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.capabilities.setup.schemas import (
    SetupErrorRead,
    SetupJobLaneBusyBody,
    SetupLicenseBody,
    SetupValidationBody,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import onnx as onnx_embeddings
from app.kernel.embeddings.jobs import handlers as download_handlers
from app.kernel.jobs.worker import Worker
from app.kernel.testing.catalog import TEST_CATALOG, stage_catalog_repos
from app.kernel.testing.vendor import ChatVendor, FilesVendor, chat_vendor, files_vendor

if TYPE_CHECKING:
    from collections.abc import Generator

    from pydantic import BaseModel

pytestmark = pytest.mark.timeout(60)

ENTRY_ID = "tiny-embedder-test"
GATED_ENTRY_ID = "tiny-licensed-test"
SECRET = "sk-test-secret"
PIN_SHA = "5c1ab9576e04783b33634f70e530a8c855010964a35c2e84a1b432df138af3d4"
SPEC = app.openapi()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


@pytest.fixture(autouse=True)
def clear_sessions() -> None:
    """No warmed onnx session survives a test (the setup suite's rule)."""
    onnx_embeddings._SESSIONS.clear()  # pyright: ignore[reportPrivateUsage]
    onnx_embeddings._TOKENIZERS.clear()  # pyright: ignore[reportPrivateUsage]


@pytest.fixture(autouse=True)
def fernet_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())


@pytest.fixture(autouse=True)
def catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_CATALOG))
    directory = tmp_path / "models"
    monkeypatch.setenv("NARRE_MODEL_DIR", str(directory))
    return directory


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[FilesVendor]:
    mirror = tmp_path / "hub"
    stage_catalog_repos(mirror)
    with files_vendor(mirror) as vendor:
        monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", vendor.base_url)
        yield vendor


@pytest.fixture
def chat() -> Generator[ChatVendor]:
    with chat_vendor() as vendor:
        yield vendor


def _assert_declared(
    path: str, method: str, status: int, body: object, model: type[BaseModel]
) -> None:
    """The actual body validates against the named declared schema."""
    schema = SPEC["paths"][path][method]["responses"][str(status)]["content"]["application/json"][
        "schema"
    ]
    refs = schema.get("anyOf", [schema])
    names = {ref["$ref"].rsplit("/", 1)[-1] for ref in refs}
    assert model.__name__ in names, f"{method.upper()} {path} {status} declares {names}"
    model.model_validate(body)


async def _make_ready(source: FilesVendor) -> None:
    """The wizard's own download door, run to done: the entry reads ready."""
    async with _client() as client:
        asked = await client.post(
            f"/api/setup/embeddings/{ENTRY_ID}/download", json={"accept_license": True}
        )
        assert asked.status_code == 202, asked.text
    assert await Worker(Session, download_handlers).run_once() is True


def _stage_gated_install_without_acceptance(model_directory: Path) -> None:
    """A gated entry whose install is ready but whose manifest records no
    acceptance — the download that accepted nothing, hand-placed."""
    entry_dir = model_directory / GATED_ENTRY_ID
    entry_dir.mkdir(parents=True, exist_ok=True)
    for name in ("model.onnx", "tokenizer.json"):
        (entry_dir / name).write_bytes(
            (Path("app/kernel/testing/assets/tiny-embedder") / name).read_bytes()
        )
    manifest = {
        "files": [
            {
                "path": "tokenizer.json",
                "sha256": "5402555cb30d0db0f12a42a2b0c56677e7b6ecb84111b04c81083b6c6252b323",
                "bytes": 820,
            },
            {"path": "model.onnx", "sha256": PIN_SHA, "bytes": 1388},
        ]
    }
    (entry_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def _complete_payload(chat_url: str, embedding: dict[str, object]) -> dict[str, object]:
    return {
        "novel_title": "Der Nebel",
        "connection": {
            "llm": {
                "kind": "openai-chat",
                "base_url": chat_url,
                "api_key": SECRET,
                "model": "vendor-max",
            },
            "embedding": embedding,
        },
    }


async def test_the_complete_field_list_422_is_the_declared_shape() -> None:
    """The gate's per-field refusal validates against the declared 422 union's
    field-list member — before any probe runs, so no vendor is needed."""
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": "http://api.vendor.example/v1",
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {"base_url": "http://127.0.0.1:9", "model": "tiny"},
                },
            },
        )
    assert response.status_code == 422, response.text
    _assert_declared("/api/setup", "post", 422, response.json(), SetupValidationBody)


async def test_the_complete_unknown_entry_404_is_the_declared_shape(
    chat: ChatVendor,
) -> None:
    """An unknown catalogue id in the connection answers the declared 404."""
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json=_complete_payload(chat.base_url, {"catalog_id": "nope"}),
        )
    assert response.status_code == 404, response.text
    _assert_declared("/api/setup", "post", 404, response.json(), SetupErrorRead)


async def test_the_complete_licence_422_is_the_declared_shape(
    catalog: Path, chat: ChatVendor
) -> None:
    """The gated entry's licence facts validate against the declared member."""
    _stage_gated_install_without_acceptance(catalog)
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json=_complete_payload(chat.base_url, {"catalog_id": GATED_ENTRY_ID}),
        )
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["license_id"] == "test-terms"
    _assert_declared("/api/setup", "post", 422, response.json(), SetupLicenseBody)


async def test_the_complete_reprobe_string_422_is_the_declared_shape(
    source: FilesVendor, catalog: Path, chat: ChatVendor
) -> None:
    """A ready install whose graph cannot load fails the re-prove as the
    declared string-detail 422."""
    await _make_ready(source)
    (catalog / ENTRY_ID / "model.onnx").write_bytes(b"not a graph")
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json=_complete_payload(chat.base_url, {"catalog_id": ENTRY_ID}),
        )
    assert response.status_code == 422, response.text
    assert isinstance(response.json()["detail"], str)
    _assert_declared("/api/setup", "post", 422, response.json(), SetupErrorRead)


async def test_the_malformed_bodies_422_are_the_declared_shape() -> None:
    """Framework validation items carry input/ctx — the declared item keys."""
    cases: list[tuple[str, str, dict[str, object]]] = [
        ("/api/setup", "/api/setup", {}),
        (
            "/api/setup/embeddings/{entry_id}/download",
            f"/api/setup/embeddings/{ENTRY_ID}/download",
            {"accept_license": "not-a-bool"},
        ),
    ]
    async with _client() as client:
        for spec_path, path, body in cases:
            response = await client.post(path, json=body)
            assert response.status_code == 422, response.text
            _assert_declared(spec_path, "post", 422, response.json(), SetupValidationBody)
            for item in response.json()["detail"]:
                assert set(item) <= {"loc", "msg", "type", "input", "ctx"}
                assert "input" in item


async def test_the_download_unknown_entry_404_is_the_declared_shape() -> None:
    """An entry no catalogue carries answers the declared 404 on the door."""
    async with _client() as client:
        refused = await client.post(
            "/api/setup/embeddings/nope/download", json={"accept_license": False}
        )
    assert refused.status_code == 404, refused.text
    _assert_declared(
        "/api/setup/embeddings/{entry_id}/download",
        "post",
        404,
        refused.json(),
        SetupErrorRead,
    )


async def test_the_download_licence_422_is_the_declared_shape() -> None:
    """The unaccepted licence answers the declared string-detail 422."""
    async with _client() as client:
        refused = await client.post(
            f"/api/setup/embeddings/{GATED_ENTRY_ID}/download",
            json={"accept_license": False},
        )
    assert refused.status_code == 422, refused.text
    _assert_declared(
        "/api/setup/embeddings/{entry_id}/download",
        "post",
        422,
        refused.json(),
        SetupErrorRead,
    )


async def test_the_download_busy_lane_409_is_the_declared_shape() -> None:
    """The second ask while the first is queued answers the declared coded 409."""
    async with _client() as client:
        first = await client.post(
            f"/api/setup/embeddings/{ENTRY_ID}/download", json={"accept_license": True}
        )
        assert first.status_code == 202, first.text
        second = await client.post(
            f"/api/setup/embeddings/{ENTRY_ID}/download", json={"accept_license": True}
        )
    assert second.status_code == 409, second.text
    assert second.json()["detail"]["code"] == "job-lane-busy"
    _assert_declared(
        "/api/setup/embeddings/{entry_id}/download",
        "post",
        409,
        second.json(),
        SetupJobLaneBusyBody,
    )


async def test_the_closed_door_409s_are_the_declared_shape() -> None:
    """Once a user row exists, both download doors answer the declared 409."""
    await seed_user(LOCAL_USER_ID)
    async with _client() as client:
        download = await client.post(
            f"/api/setup/embeddings/{ENTRY_ID}/download", json={"accept_license": True}
        )
        read = await client.get(f"/api/setup/embeddings/downloads/{uuid4()}")
    assert download.status_code == 409, download.text
    _assert_declared(
        "/api/setup/embeddings/{entry_id}/download",
        "post",
        409,
        download.json(),
        SetupErrorRead,
    )
    assert read.status_code == 409, read.text
    _assert_declared(
        "/api/setup/embeddings/downloads/{job_id}",
        "get",
        409,
        read.json(),
        SetupErrorRead,
    )


async def test_the_download_read_unknown_job_404_is_the_declared_shape() -> None:
    """An absent job id answers the declared 404 on the poll door."""
    async with _client() as client:
        refused = await client.get(f"/api/setup/embeddings/downloads/{uuid4()}")
    assert refused.status_code == 404, refused.text
    _assert_declared(
        "/api/setup/embeddings/downloads/{job_id}",
        "get",
        404,
        refused.json(),
        SetupErrorRead,
    )
