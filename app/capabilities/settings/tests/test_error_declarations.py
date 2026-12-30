"""Declared-vs-sent error shapes on the settings routes (#1305, #1309)."""

import asyncio
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.main import app
from app.capabilities.settings import probing
from app.capabilities.settings import profiles as profiles_module
from app.capabilities.settings.embedding_errors import EmbeddingActivationConflictError
from app.capabilities.settings.schemas import (
    DefaultProfileBody,
    EmbeddingDeleteGuardBody,
    EmbeddingProfileSnapshotBody,
    KeyUnavailableBody,
    SettingsErrorRead,
    SettingsValidationBody,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.knowledge import Document
from app.kernel.db.session import Session
from app.kernel.embeddings.provision import create_profile
from app.kernel.llm.repositories import ProfileRepository

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import BaseModel

    from app.kernel.embeddings.models import EmbeddingProfile
    from app.kernel.llm.models import ProviderProfile

pytestmark = pytest.mark.timeout(60)

REMOTE = "https://api.vendor.example/v1"
LOCAL = "http://127.0.0.1:9/v1"
SECRET = "sk-test-secret"
TEST_CATALOG = (
    Path(__file__).resolve().parents[3] / "kernel" / "testing" / "assets" / "test-catalog.json"
)
SPEC = app.openapi()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


@pytest.fixture(autouse=True)
def fernet_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test uses the Fernet tier by default unless it removes the key store."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())


def _assert_declared(
    path: str, method: str, status: int, body: object, model: type[BaseModel]
) -> None:
    """The actual body validates against the named declared schema."""
    responses = SPEC["paths"][path][method]["responses"]
    assert str(status) in responses, f"{method.upper()} {path} does not declare {status}"
    schema = responses[str(status)]["content"]["application/json"]["schema"]
    refs = schema.get("anyOf", [schema])
    names = {ref["$ref"].rsplit("/", 1)[-1] for ref in refs}
    assert model.__name__ in names, f"{method.upper()} {path} {status} declares {names}"
    model.model_validate(body)


async def _create_provider(
    client: AsyncClient,
    *,
    name: str = "Vendor",
    kind: str = "openai-chat",
    base_url: str = LOCAL,
    api_key: str | None = SECRET,
) -> dict[str, object]:
    body: dict[str, object] = {"name": name, "kind": kind, "base_url": base_url}
    if api_key is not None:
        body["api_key"] = api_key
    response = await client.post("/api/settings/providers", json=body)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _create_embedding_profile() -> EmbeddingProfile:
    async with Session() as session:
        profile = await create_profile(
            session,
            LOCAL_USER_ID,
            {
                "name": "Endpoint",
                "kind": "openai-compatible",
                "base_url": LOCAL,
                "model": "test-model",
                "dimensions": 8,
                "normalisation": "",
                "prefix_rules": "",
                "language_range": "",
            },
        )
        await session.commit()
        return profile


async def test_tasks_lost_key_503_is_the_declared_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /api/settings/tasks 503 on an unreadable provider key matches the declared schema."""
    async with _client() as client:
        provider = await _create_provider(client)
        created = await client.post(
            "/api/settings/models",
            json={
                "name": "Lost key model",
                "provider_id": provider["id"],
                "model": "vendor-mini",
            },
        )
        assert created.status_code == 201, created.text
        monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
        response = await client.get("/api/settings/tasks")

    assert response.status_code == 503, response.text
    assert response.json()["detail"]["code"] == "key-unavailable"
    _assert_declared("/api/settings/tasks", "get", 503, response.json(), KeyUnavailableBody)


async def test_provider_create_no_keystore_503_is_the_declared_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /api/settings/providers 503 without a key store matches SettingsErrorRead."""
    monkeypatch.delenv("NARRE_SECRET_KEY", raising=False)
    async with _client() as client:
        response = await client.post(
            "/api/settings/providers",
            json={"name": "NoStore", "kind": "openai-chat", "base_url": REMOTE, "api_key": SECRET},
        )

    assert response.status_code == 503, response.text
    assert isinstance(response.json()["detail"], str)
    _assert_declared("/api/settings/providers", "post", 503, response.json(), SettingsErrorRead)


async def test_provider_patch_404_and_503_are_the_declared_shapes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PATCH /api/settings/providers/{provider_id} 404 and 503 match SettingsErrorRead."""
    async with _client() as client:
        missing = await client.patch(f"/api/settings/providers/{uuid4()}", json={"name": "Gone"})
        provider = await _create_provider(client, base_url=REMOTE, api_key=SECRET)
        monkeypatch.delenv("NARRE_SECRET_KEY", raising=False)
        no_store = await client.patch(
            f"/api/settings/providers/{provider['id']}", json={"api_key": "sk-new-secret"}
        )

    assert missing.status_code == 404, missing.text
    assert missing.json()["detail"] == "provider not found"
    _assert_declared(
        "/api/settings/providers/{provider_id}", "patch", 404, missing.json(), SettingsErrorRead
    )
    assert no_store.status_code == 503, no_store.text
    assert isinstance(no_store.json()["detail"], str)
    _assert_declared(
        "/api/settings/providers/{provider_id}", "patch", 503, no_store.json(), SettingsErrorRead
    )


async def test_model_create_default_race_409_is_the_declared_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /api/settings/models 409 on a lost default-create race matches DefaultProfileBody."""
    async with _client() as setup_client:
        provider = await _create_provider(setup_client)

    first_entered = asyncio.Event()
    second_done = asyncio.Event()
    calls = 0
    original_ordered = ProfileRepository.ordered

    async def held_ordered(self: ProfileRepository) -> Sequence[ProviderProfile]:
        nonlocal calls
        calls += 1
        if calls == 1:
            first_entered.set()
            await second_done.wait()
            return ()
        await first_entered.wait()
        return await original_ordered(self)

    monkeypatch.setattr(ProfileRepository, "ordered", held_ordered)
    payload = {"name": "Race", "provider_id": provider["id"], "model": "vendor-mini"}

    async def post_first() -> tuple[int, Any]:
        async with _client() as client:
            res = await client.post("/api/settings/models", json=payload)
            return res.status_code, res.json()

    async def post_second() -> tuple[int, Any]:
        await first_entered.wait()
        async with _client() as client:
            res = await client.post("/api/settings/models", json=payload | {"name": "Race two"})
            second_done.set()
            return res.status_code, res.json()

    first, second = await asyncio.gather(post_first(), post_second())
    assert first[0] == 409, first
    assert second[0] == 201, second
    assert first[1]["detail"]["code"] == "default-profile"
    _assert_declared("/api/settings/models", "post", 409, first[1], DefaultProfileBody)


async def test_model_patch_delete_and_test_404_are_the_declared_shapes() -> None:
    """Missing model id answers the declared SettingsErrorRead 404 on PATCH, DELETE and test."""
    missing = uuid4()
    async with _client() as client:
        patched = await client.patch(f"/api/settings/models/{missing}", json={"name": "Nope"})
        deleted = await client.delete(f"/api/settings/models/{missing}")
        tested = await client.post(f"/api/settings/models/{missing}/test")

    for path, method, response in (
        ("/api/settings/models/{model_id}", "patch", patched),
        ("/api/settings/models/{model_id}", "delete", deleted),
        ("/api/settings/models/{model_id}/test", "post", tested),
    ):
        assert response.status_code == 404, (method, path, response.text)
        assert response.json()["detail"] == "profile not found"
        _assert_declared(path, method, 404, response.json(), SettingsErrorRead)


async def test_model_delete_default_409_is_the_declared_shape() -> None:
    """DELETE /api/settings/models/{model_id} 409 on default matches DefaultProfileBody."""
    async with _client() as client:
        provider = await _create_provider(client)
        created = await client.post(
            "/api/settings/models",
            json={"name": "Default", "provider_id": provider["id"], "model": "vendor-mini"},
        )
        assert created.status_code == 201, created.text
        deleted = await client.delete(f"/api/settings/models/{created.json()['id']}")

    assert deleted.status_code == 409, deleted.text
    assert deleted.json()["detail"]["code"] == "default-profile"
    _assert_declared(
        "/api/settings/models/{model_id}", "delete", 409, deleted.json(), DefaultProfileBody
    )


async def test_embedding_profile_create_no_keystore_503_is_the_declared_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /api/settings/embedding-profiles 503 without a key store matches SettingsErrorRead."""
    monkeypatch.delenv("NARRE_SECRET_KEY", raising=False)
    async with _client() as client:
        response = await client.post(
            "/api/settings/embedding-profiles",
            json={
                "name": "NoStore",
                "base_url": REMOTE,
                "api_key": SECRET,
                "model": "text-embedding-3-small",
            },
        )

    assert response.status_code == 503, response.text
    assert isinstance(response.json()["detail"], str)
    _assert_declared(
        "/api/settings/embedding-profiles", "post", 503, response.json(), SettingsErrorRead
    )


async def test_embedding_profile_patch_errors_are_the_declared_shapes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PATCH /api/settings/embedding-profiles/{profile_id} 404, 409, 422 union and 503 match."""
    profile = await _create_embedding_profile()
    async with Session() as session:
        session.add(
            Document(
                user_id=LOCAL_USER_ID,
                title="Quelle",
                embedding_width=profile.dimensions or 0,
                embedding_profile_id=profile.id,
            )
        )
        await session.commit()

    path = "/api/settings/embedding-profiles/{profile_id}"
    async with _client() as client:
        missing = await client.patch(
            f"/api/settings/embedding-profiles/{uuid4()}", json={"name": "Gone"}
        )
        in_use = await client.patch(
            f"/api/settings/embedding-profiles/{profile.id}", json={"is_active": False}
        )
        snapshot = await client.patch(
            f"/api/settings/embedding-profiles/{profile.id}", json={"model": "another"}
        )
        malformed = await client.patch(
            f"/api/settings/embedding-profiles/{profile.id}", json={"is_active": "not-a-bool"}
        )
        monkeypatch.delenv("NARRE_SECRET_KEY", raising=False)
        no_store = await client.patch(
            f"/api/settings/embedding-profiles/{profile.id}",
            json={"base_url": REMOTE, "api_key": SECRET},
        )

    assert missing.status_code == 404, missing.text
    assert missing.json()["detail"] == "profile not found"
    _assert_declared(path, "patch", 404, missing.json(), SettingsErrorRead)

    assert in_use.status_code == 409, in_use.text
    assert in_use.json()["detail"]["count"] == 1
    _assert_declared(path, "patch", 409, in_use.json(), EmbeddingDeleteGuardBody)

    assert snapshot.status_code == 422, snapshot.text
    assert snapshot.json()["detail"]["field"] == "model"
    _assert_declared(path, "patch", 422, snapshot.json(), EmbeddingProfileSnapshotBody)

    assert malformed.status_code == 422, malformed.text
    _assert_declared(path, "patch", 422, malformed.json(), SettingsValidationBody)
    for item in malformed.json()["detail"]:
        assert set(item) <= {"loc", "msg", "type", "input", "ctx"}
        assert "input" in item

    assert no_store.status_code == 503, no_store.text
    assert isinstance(no_store.json()["detail"], str)
    _assert_declared(path, "patch", 503, no_store.json(), SettingsErrorRead)


async def test_embedding_activation_conflict_409_is_the_declared_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PATCH profile and POST catalog activation 409 races match SettingsErrorRead."""
    profile = await _create_embedding_profile()

    async def conflicted(*_args: object, **_kwargs: object) -> None:
        raise EmbeddingActivationConflictError(
            "another profile was activated at the same moment; reload and retry"
        )

    monkeypatch.setattr(profiles_module, "activate", conflicted)
    monkeypatch.setattr(probing, "provision_catalog_profile", conflicted)
    async with _client() as client:
        patched = await client.patch(
            f"/api/settings/embedding-profiles/{profile.id}", json={"is_active": True}
        )
        activated = await client.post("/api/settings/embedding-catalog/any-entry/activate", json={})

    for path, method, response in (
        ("/api/settings/embedding-profiles/{profile_id}", "patch", patched),
        ("/api/settings/embedding-catalog/{entry_id}/activate", "post", activated),
    ):
        assert response.status_code == 409, response.text
        assert isinstance(response.json()["detail"], str)
        _assert_declared(path, method, 409, response.json(), SettingsErrorRead)


async def test_provider_delete_and_models_404_are_the_declared_shapes() -> None:
    """Missing provider id answers the declared SettingsErrorRead 404 on DELETE and models GET."""
    missing = uuid4()
    async with _client() as client:
        deleted = await client.delete(f"/api/settings/providers/{missing}")
        listed = await client.get(f"/api/settings/providers/{missing}/models")

    for path, method, response in (
        ("/api/settings/providers/{provider_id}", "delete", deleted),
        ("/api/settings/providers/{provider_id}/models", "get", listed),
    ):
        assert response.status_code == 404, (method, path, response.text)
        assert response.json()["detail"] == "provider not found"
        _assert_declared(path, method, 404, response.json(), SettingsErrorRead)


async def test_provider_models_discovery_502_is_the_declared_shape() -> None:
    """GET /api/settings/providers/{provider_id}/models 502 matches SettingsErrorRead."""
    async with _client() as client:
        provider = await _create_provider(client)
        response = await client.get(f"/api/settings/providers/{provider['id']}/models")

    assert response.status_code == 502, response.text
    _assert_declared(
        "/api/settings/providers/{provider_id}/models",
        "get",
        502,
        response.json(),
        SettingsErrorRead,
    )


async def test_provider_models_lost_key_503_is_the_declared_shape() -> None:
    """GET /api/settings/providers/{provider_id}/models 503 matches KeyUnavailableBody."""
    async with _client() as client:
        provider = await _create_provider(client, base_url=REMOTE, api_key=SECRET)
        provider_id = provider["id"]
    async with Session() as session:
        await session.execute(
            text("UPDATE llm_providers SET api_key = 'gAAAAA-not-ciphertext' WHERE id = :id"),
            {"id": provider_id},
        )
        await session.commit()
    async with _client() as client:
        response = await client.get(f"/api/settings/providers/{provider_id}/models")

    assert response.status_code == 503, response.text
    assert response.json()["detail"]["code"] == "key-unavailable"
    _assert_declared(
        "/api/settings/providers/{provider_id}/models",
        "get",
        503,
        response.json(),
        KeyUnavailableBody,
    )


async def test_assignment_put_404_is_the_declared_shape() -> None:
    """PUT /api/settings/assignments/{task_key} 404 on unknown profile matches SettingsErrorRead."""
    async with _client() as client:
        response = await client.put(
            "/api/settings/assignments/chat.ask", json={"profile_id": str(uuid4())}
        )

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "profile not found"
    _assert_declared(
        "/api/settings/assignments/{task_key}", "put", 404, response.json(), SettingsErrorRead
    )


async def test_embedding_catalog_download_errors_are_the_declared_shapes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /api/settings/embedding-catalog/{entry_id}/download 404 and 422 union match."""
    catalog_data = json.loads(TEST_CATALOG.read_text(encoding="utf-8"))
    pinned = catalog_data["entries"][0]
    unpinned = {
        **pinned,
        "id": "unpinned-test",
        "files": [{**file, "sha256": "", "bytes": 0} for file in pinned["files"]],
    }
    unpinned_catalog = tmp_path / "unpinned.json"
    unpinned_catalog.write_text(
        json.dumps({"catalog_version": 2, "entries": [unpinned]}), encoding="utf-8"
    )

    path = "/api/settings/embedding-catalog/{entry_id}/download"
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_CATALOG))
    async with _client() as client:
        missing = await client.post("/api/settings/embedding-catalog/nope/download", json={})
        licence_refused = await client.post(
            "/api/settings/embedding-catalog/tiny-licensed-test/download",
            json={"accept_license": False},
        )
        malformed = await client.post(
            "/api/settings/embedding-catalog/tiny-licensed-test/download",
            json={"accept_license": "not-a-bool"},
        )
        monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(unpinned_catalog))
        unpinned_refused = await client.post(
            "/api/settings/embedding-catalog/unpinned-test/download",
            json={"accept_license": True},
        )

    assert missing.status_code == 404, missing.text
    assert "nope" in missing.json()["detail"]
    _assert_declared(path, "post", 404, missing.json(), SettingsErrorRead)

    assert licence_refused.status_code == 422, licence_refused.text
    assert "licence" in licence_refused.json()["detail"]
    _assert_declared(path, "post", 422, licence_refused.json(), SettingsErrorRead)

    assert unpinned_refused.status_code == 422, unpinned_refused.text
    assert "NARRE_EMBEDDING_CATALOG" in unpinned_refused.json()["detail"]
    _assert_declared(path, "post", 422, unpinned_refused.json(), SettingsErrorRead)

    assert malformed.status_code == 422, malformed.text
    _assert_declared(path, "post", 422, malformed.json(), SettingsValidationBody)
    for item in malformed.json()["detail"]:
        assert set(item) <= {"loc", "msg", "type", "input", "ctx"}
        assert "input" in item
