"""The embedding profile surface: CRUD, the stamp, the probe, the activation.

The profile rows are the snapshot the knowledge base's generation rides on
(spec §5.4): the hashed columns refuse a patch by name, name/key/base URL
stay editable, and the activation moves exactly one active row per user.
``POST …/{id}/test`` writes the last-check stamp in the same transaction as
its answer — a failure overwrites an older success — while the by-value
probe stores nothing. The catalogue card's activation is the wire's guard
in A3's refusal order (unknown, unpinned, licence, state), probes before
the switch, and never starts a job: the stale count is the answer, the
re-embed is the user's own next click.
"""

import asyncio
import json
import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

import keyring
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from keyring.backend import KeyringBackend
from keyring.compat import properties
from keyring.errors import KeyringError, PasswordDeleteError
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.api.main import app
from app.capabilities.settings import probing
from app.capabilities.settings import profiles as profiles_module
from app.capabilities.settings.embedding_errors import EmbeddingActivationConflictError
from app.capabilities.settings.embedding_service import EmbeddingService
from app.capabilities.settings.schemas import (
    EmbeddingNotReadyBody,
    EmbeddingProbeLicenseBody,
    EmbeddingProbeRefusalBody,
    EmbeddingProfileCreate,
    EmbeddingProfileUpdate,
    SettingsErrorRead,
    SettingsValidationBody,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.knowledge import Document
from app.kernel.db.session import Session
from app.kernel.embeddings import onnx as onnx_embeddings
from app.kernel.embeddings import provision as provision_module
from app.kernel.embeddings.catalog import load_catalog
from app.kernel.embeddings.jobs import handlers
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.provision import create_profile, provision_endpoint_profile
from app.kernel.jobs.models import Job
from app.kernel.jobs.worker import Worker
from app.kernel.secrets import load_key
from app.kernel.testing.vendor import (
    EmbeddingsVendor,
    FilesVendor,
    embeddings_vendor,
    files_vendor,
)
from app.kernel.tests.vendor_server import vendor_server

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Generator, Iterator

    from pydantic import BaseModel

TEST_CATALOG = (
    Path(__file__).resolve().parents[3] / "kernel" / "testing" / "assets" / "test-catalog.json"
)
TINY_ASSETS = (
    Path(__file__).resolve().parents[3] / "kernel" / "testing" / "assets" / "tiny-embedder"
)
HUB_ROOT = "hub"
REPO = "test/tiny-embedder"
ENTRY_ID = "tiny-embedder-test"
GATED_ENTRY_ID = "gated-test"

# The committed pinned entry, exactly as the catalog file carries it.
_PINNED: dict[str, Any] = json.loads(TEST_CATALOG.read_text(encoding="utf-8"))["entries"][0]

DEAD_ENDPOINT = "http://127.0.0.1:1/v1"
REMOTE = "https://api.vendor.example/v1"
CLEARTEXT = "http://api.vendor.example/v1"

pytestmark = pytest.mark.timeout(30)


def _file_pin(row: dict[str, Any], path: str) -> dict[str, Any]:
    """One file's pin record out of a catalog row's ``files`` list."""
    return next(file for file in row["files"] if file["path"] == path)


SPEC = app.openapi()


def _assert_declared(path: str, status: int, body: object, model: type[BaseModel]) -> None:
    """The actual body validates against the schema this status declares (#1264)."""
    schema = SPEC["paths"][path]["post"]["responses"][str(status)]["content"]["application/json"][
        "schema"
    ]
    refs = schema.get("anyOf", [schema])
    names = {ref["$ref"].rsplit("/", 1)[-1] for ref in refs}
    assert model.__name__ in names, f"POST {path} {status} declares {names}"
    model.model_validate(body)


def _onnx_values(**overrides: object) -> dict[str, object]:
    """The shipped catalog's first entry as a real onnx snapshot; overrides win."""
    entry = load_catalog().entries[0]
    revision = next(file.sha256 for file in entry.files if file.path == entry.model_file)
    return {
        "name": "Lokal, int8",
        "kind": "onnx",
        "model": entry.id,
        "model_revision": revision,
        "dimensions": entry.dimensions,
        "normalisation": "l2",
        "prefix_rules": json.dumps(entry.role_rules, sort_keys=True, separators=(",", ":")),
        "language_range": ",".join(entry.languages),
        **overrides,
    }


def _catalog_file(
    tmp_path: Path, entries: list[dict[str, Any]], name: str = "catalog.json"
) -> Path:
    """A version-2 catalog file carrying these entries, for the per-test override."""
    path = tmp_path / name
    path.write_text(json.dumps({"catalog_version": 2, "entries": entries}), encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def fernet_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Fernet tier: every test stores keys as ciphertext, never a keychain."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())


@pytest.fixture(autouse=True)
def clear_sessions() -> Generator[None]:
    """No onnx session and no tokenizer survive a test: the process caches are
    keyed by the pinned sha, so a warmed graph from another test's model
    directory would answer where the real one cannot load."""
    onnx_embeddings._SESSIONS.clear()  # pyright: ignore[reportPrivateUsage]  the cache is the unit under test
    onnx_embeddings._TOKENIZERS.clear()  # pyright: ignore[reportPrivateUsage]
    yield
    onnx_embeddings._SESSIONS.clear()  # pyright: ignore[reportPrivateUsage]
    onnx_embeddings._TOKENIZERS.clear()  # pyright: ignore[reportPrivateUsage]


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """An HTTP client that drives the real application through ASGI."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        yield client


@pytest.fixture
def tmp_model_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The model directory this test's reads and downloads fill."""
    directory = tmp_path / "models"
    monkeypatch.setenv("NARRE_MODEL_DIR", str(directory))
    return directory


@pytest.fixture
def pinned_catalog(tmp_model_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog carrying the pinned tiny entry, named per test."""
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(_catalog_file(tmp_path, [_PINNED])))


@pytest.fixture
def licence_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog whose one entry is pinned and needs the licence accepted."""
    gated = {
        **_PINNED,
        "id": GATED_ENTRY_ID,
        "license_id": "gated",
        "license_requires_acceptance": True,
    }
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(_catalog_file(tmp_path, [gated])))


@pytest.fixture
def unpinned_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog whose one entry declares no checksum and no size on any file."""
    unpinned = {
        **_PINNED,
        "id": "unpinned-test",
        "files": [{**file, "sha256": "", "bytes": 0} for file in _PINNED["files"]],
    }
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(_catalog_file(tmp_path, [unpinned])))


@pytest.fixture
def vendor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[FilesVendor]:
    """The files vendor serving the tiny assets under the entry's repo, named
    as this test's download source — the Hub's file shape over a real socket."""
    target = tmp_path / HUB_ROOT / REPO
    target.mkdir(parents=True)
    for file in _PINNED["files"]:
        shutil.copy(TINY_ASSETS / file["path"], target / file["path"])
    with files_vendor(tmp_path / HUB_ROOT) as vendor:
        monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", vendor.base_url)
        yield vendor


@pytest.fixture
def embeddings() -> Generator[EmbeddingsVendor]:
    """The embeddings stand-in: a real endpoint answering the /embeddings shape."""
    with embeddings_vendor() as vendor:
        yield vendor


@pytest.fixture
async def profile() -> EmbeddingProfile:
    """The user's endpoint profile, committed: a dead local endpoint, no key.

    Every route the tests drive reads the row through the surface, so the
    fixture commits — the HTTP client's request runs on its own session.
    """
    async with Session() as session:
        profile = await create_profile(
            session,
            LOCAL_USER_ID,
            {
                "name": "Endpunkt",
                "kind": "openai-compatible",
                "base_url": DEAD_ENDPOINT,
                "model": "test-model",
                "dimensions": 8,
                "normalisation": "",
                "prefix_rules": "",
                "language_range": "",
            },
        )
        await session.commit()
        return profile


@pytest.fixture
async def active_profile(profile: EmbeddingProfile) -> EmbeddingProfile:
    """The profile, active: the row a failed activation must leave standing."""
    async with Session() as session:
        row = await session.get(EmbeddingProfile, profile.id)
        assert row is not None
        row.is_active = True
        await session.commit()
    return profile


@pytest.fixture
async def document(profile: EmbeddingProfile) -> Document:
    """One document of the profile's generation — the row the guards count."""
    async with Session() as session:
        stored = Document(
            user_id=LOCAL_USER_ID,
            title="Quelle",
            embedding_width=profile.dimensions or 0,
            embedding_profile_id=profile.id,
        )
        session.add(stored)
        await session.commit()
        return stored


async def _download(client: AsyncClient, entry_id: str) -> None:
    """The entry's download, run to done by the real worker: a verified install."""
    response = await client.post(
        f"/api/settings/embedding-catalog/{entry_id}/download", json={"accept_license": True}
    )
    assert response.status_code == 202
    await Worker(Session, handlers).run_once()


async def _list(client: AsyncClient) -> list[dict[str, Any]]:
    """The profiles read, as every test sees it."""
    body = await client.get("/api/settings/embedding-profiles")
    assert body.status_code == 200
    return list(body.json())


async def _job_rows() -> list[Job]:
    """Every job row in the table: the proof that no write started one."""
    async with Session() as session:
        return list((await session.execute(select(Job))).scalars().all())


async def test_the_list_counts_embedded_documents(
    client: AsyncClient, profile: EmbeddingProfile, document: Document
) -> None:
    """The row's document count is one grouped count, not a guess."""
    body = await _list(client)
    assert body[0]["embedded_documents"] == 1


async def test_a_snapshot_column_cannot_change(
    client: AsyncClient, profile: EmbeddingProfile
) -> None:
    """A hashed column in the patch body is refused by name: a snapshot."""
    response = await client.patch(
        f"/api/settings/embedding-profiles/{profile.id}", json={"model": "another"}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "model"


async def test_activation_answers_the_stale_count_and_starts_no_job(
    client: AsyncClient, profile: EmbeddingProfile, document: Document
) -> None:
    """The flip is old-false before new-true, and it probes nothing: no stamp,
    and never a job — the re-embed is the user's own next click."""
    body = (
        await client.patch(
            f"/api/settings/embedding-profiles/{profile.id}", json={"is_active": True}
        )
    ).json()
    assert body["is_active"] is True
    assert body["last_checked_at"] is None
    assert await _job_rows() == []


async def test_a_failed_catalog_activation_leaves_the_previous_profile_active(
    client: AsyncClient,
    tmp_model_dir: Path,
    pinned_catalog: None,
    vendor: FilesVendor,
    active_profile: EmbeddingProfile,
) -> None:
    """A ready install whose graph cannot load refuses the activation with the
    probe's own sentence — and the previous profile stays active, unstamped."""
    await _download(client, ENTRY_ID)
    (tmp_model_dir / ENTRY_ID / "model.onnx").write_bytes(b"not a graph")
    response = await client.post(f"/api/settings/embedding-catalog/{ENTRY_ID}/activate", json={})
    assert response.status_code == 422
    _assert_declared(
        "/api/settings/embedding-catalog/{entry_id}/activate",
        422,
        response.json(),
        EmbeddingProbeRefusalBody,
    )
    body = await _list(client)
    assert body[0]["is_active"] is True
    assert body[0]["last_check_ok"] is None


async def test_a_gated_entry_refuses_activation_until_the_licence_is_accepted(
    client: AsyncClient, licence_catalog: None
) -> None:
    """A licence-accepting entry whose manifest carries no acceptance is a 422
    naming the licence — before the state is even read."""
    response = await client.post(
        f"/api/settings/embedding-catalog/{GATED_ENTRY_ID}/activate", json={}
    )
    assert response.status_code == 422
    assert "gated" in response.text and "licence" in response.text
    _assert_declared(
        "/api/settings/embedding-catalog/{entry_id}/activate",
        422,
        response.json(),
        EmbeddingProbeLicenseBody,
    )


async def test_an_unpinned_entry_refuses_activation_naming_the_catalog(
    client: AsyncClient, unpinned_catalog: None
) -> None:
    """A blank pin is the operator's catalog to repair, by name."""
    response = await client.post("/api/settings/embedding-catalog/unpinned-test/activate", json={})
    assert response.status_code == 422
    assert "NARRE_EMBEDDING_CATALOG" in response.text
    _assert_declared(
        "/api/settings/embedding-catalog/{entry_id}/activate",
        422,
        response.json(),
        EmbeddingProbeRefusalBody,
    )


async def test_an_unknown_entry_answers_404(client: AsyncClient, pinned_catalog: None) -> None:
    """An activation for an entry no catalog carries is the scoped absence."""
    response = await client.post("/api/settings/embedding-catalog/nope/activate", json={})
    assert response.status_code == 404 and "nope" in response.text
    _assert_declared(
        "/api/settings/embedding-catalog/{entry_id}/activate",
        404,
        response.json(),
        SettingsErrorRead,
    )


async def test_an_absent_entry_refuses_activation_naming_the_state_and_the_files(
    client: AsyncClient, pinned_catalog: None
) -> None:
    """Nothing under the model directory: a 409 naming the state and every
    missing file — the download's own configuration_problems list."""
    response = await client.post(f"/api/settings/embedding-catalog/{ENTRY_ID}/activate", json={})
    assert response.status_code == 409
    assert "absent" in response.text
    assert "model.onnx" in response.text and "tokenizer.json" in response.text
    _assert_declared(
        "/api/settings/embedding-catalog/{entry_id}/activate",
        409,
        response.json(),
        EmbeddingNotReadyBody,
    )


async def test_a_downloaded_gated_entry_activates_and_copies_the_acceptance(
    client: AsyncClient,
    tmp_model_dir: Path,
    licence_catalog: None,
    vendor: FilesVendor,
    profile: EmbeddingProfile,
) -> None:
    """The card's one click, end to end: the downloaded entry builds the onnx
    profile, copies the manifest's acceptance onto it, stamps the passed
    probe, flips the active row and answers the stale count — reuse, not a
    duplicate, on the second click. No job ever appears."""
    await _download(client, GATED_ENTRY_ID)
    jobs_before = await _job_rows()
    async with Session() as session:
        session.add(Document(user_id=LOCAL_USER_ID, title="Env-Quelle", embedding_width=8))
        await session.commit()

    first = await client.post(
        f"/api/settings/embedding-catalog/{GATED_ENTRY_ID}/activate", json={"name": "Gemma"}
    )
    assert first.status_code == 200
    body = first.json()
    assert body["profile"]["kind"] == "onnx"
    assert body["profile"]["is_active"] is True
    assert body["profile"]["license_accepted_at"] is not None
    assert body["profile"]["last_check_ok"] is True
    assert body["profile"]["model_revision"] == _file_pin(_PINNED, "model.onnx")["sha256"]
    assert body["stale_documents"] == 1
    # No job beyond the test's own download setup: the activation starts none.
    assert [job.id for job in await _job_rows()] == [job.id for job in jobs_before]

    rows = await _list(client)
    assert [row["is_active"] for row in rows] == [True, False]

    again = await client.post(f"/api/settings/embedding-catalog/{GATED_ENTRY_ID}/activate", json={})
    assert again.status_code == 200
    assert again.json()["profile"]["id"] == body["profile"]["id"]
    assert len(await _list(client)) == 2


async def test_an_activation_copies_the_acceptance_without_a_gate(
    client: AsyncClient,
    tmp_model_dir: Path,
    pinned_catalog: None,
    vendor: FilesVendor,
    profile: EmbeddingProfile,
) -> None:
    """The acceptance is read from the manifest unconditionally: a non-gated
    entry's download records it whenever the request accepted, and the
    activation copies it — a re-activation must not strip it from a reused
    profile either."""
    await _download(client, ENTRY_ID)
    first = await client.post(f"/api/settings/embedding-catalog/{ENTRY_ID}/activate", json={})
    assert first.status_code == 200
    assert first.json()["profile"]["license_accepted_at"] is not None

    again = await client.post(f"/api/settings/embedding-catalog/{ENTRY_ID}/activate", json={})
    assert again.status_code == 200
    assert again.json()["profile"]["license_accepted_at"] is not None


async def test_a_deactivate_with_documents_is_refused_with_the_count(
    client: AsyncClient, profile: EmbeddingProfile, document: Document
) -> None:
    """Returning to the environment is refused while documents embed here."""
    response = await client.patch(
        f"/api/settings/embedding-profiles/{profile.id}", json={"is_active": False}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["count"] == 1


async def test_a_deactivate_without_documents_serves_the_environment_again(
    client: AsyncClient, active_profile: EmbeddingProfile
) -> None:
    """No documents, no refusal: the environment generation serves again."""
    response = await client.patch(
        f"/api/settings/embedding-profiles/{active_profile.id}", json={"is_active": False}
    )
    assert response.status_code == 200
    assert response.json()["is_active"] is False


async def test_delete_refuses_with_the_count_while_documents_embed(
    client: AsyncClient, profile: EmbeddingProfile, document: Document
) -> None:
    """A generation deletion would erase: the guard answers with the count."""
    response = await client.delete(f"/api/settings/embedding-profiles/{profile.id}")
    assert response.status_code == 409
    assert response.json()["detail"]["count"] == 1


async def test_delete_refuses_while_the_profile_is_active(
    client: AsyncClient, active_profile: EmbeddingProfile
) -> None:
    """The active row is not deletable: activate another profile first."""
    response = await client.delete(f"/api/settings/embedding-profiles/{active_profile.id}")
    assert response.status_code == 409


async def test_delete_removes_an_unused_profile(
    client: AsyncClient, profile: EmbeddingProfile
) -> None:
    """A profile with no documents and no activation goes quietly."""
    response = await client.delete(f"/api/settings/embedding-profiles/{profile.id}")
    assert response.status_code == 204
    assert await _list(client) == []


async def test_a_failed_erase_on_delete_hides_sentinels(
    client: AsyncClient,
    profile: EmbeddingProfile,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A key-store failure while erasing is a fixed 503, never raw backend text."""
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{marker_key} {marker_prose}"

    def broken_erase(profile_id: UUID) -> None:
        raise KeyringError(marker)

    monkeypatch.setattr(profiles_module, "erase_key", broken_erase)
    refused = await client.delete(f"/api/settings/embedding-profiles/{profile.id}")
    assert refused.status_code == 503
    assert refused.json()["detail"] == "the key store failed while erasing"
    assert marker_key not in refused.text + caplog.text
    assert marker_prose not in refused.text + caplog.text
    assert [row["id"] for row in await _list(client)] == [str(profile.id)]


async def test_a_create_refuses_a_remote_endpoint_without_a_key(client: AsyncClient) -> None:
    """A remote endpoint needs a key: the gate refuses by field."""
    response = await client.post(
        "/api/settings/embedding-profiles",
        json={"name": "Cloud", "base_url": REMOTE, "model": "text-embedding-3-small"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "api_key"]


async def test_a_create_refuses_cleartext_to_a_public_endpoint(client: AsyncClient) -> None:
    """A key would cross the network: plain http to a public host is refused,
    with the machine-readable cleartext type on the field."""
    response = await client.post(
        "/api/settings/embedding-profiles",
        json={"name": "Cloud", "base_url": CLEARTEXT, "api_key": "sk-x", "model": "m"},
    )
    assert response.status_code == 422
    refusal = response.json()["detail"][0]
    assert refusal["loc"] == ["body", "base_url"]
    assert refusal["type"] == "value_error.cleartext_refused"


async def test_the_create_stores_the_key_and_answers_the_mask(client: AsyncClient) -> None:
    """A create answers 201 with the row; the key shows as the hint only."""
    response = await client.post(
        "/api/settings/embedding-profiles",
        json={
            "name": "Cloud",
            "base_url": REMOTE,
            "api_key": "sk-test-secret",
            "model": "text-embedding-3-small",
            "dimensions": 1536,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["has_key"] is True
    assert body["api_key_hint"] == "cret"
    assert body["kind"] == "openai-compatible"
    assert body["is_active"] is False
    assert (await _list(client))[0]["has_key"] is True


async def test_a_short_key_answers_no_hint_only_presence(client: AsyncClient) -> None:
    """A hint shorter than four characters *is* the key: the read answers
    ``has_key`` without the hint value."""
    response = await client.post(
        "/api/settings/embedding-profiles",
        json={
            "name": "Kurz",
            "base_url": REMOTE,
            "api_key": "ab1",
            "model": "text-embedding-3-small",
            "dimensions": 1536,
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["has_key"] is True
    assert body["api_key_hint"] is None


async def test_a_create_refuses_the_onnx_kind(client: AsyncClient) -> None:
    """An onnx profile is born by activation: the create form is endpoints."""
    response = await client.post(
        "/api/settings/embedding-profiles",
        json={"name": "Lokal", "kind": "onnx", "model": "something"},
    )
    assert response.status_code == 422


async def test_a_patch_can_rename_and_rekey(client: AsyncClient, profile: EmbeddingProfile) -> None:
    """Name, base URL and key stay editable; the snapshot columns do not run."""
    response = await client.patch(
        f"/api/settings/embedding-profiles/{profile.id}",
        json={"name": "Umbenannt", "api_key": "sk-test-secret"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Umbenannt"
    assert body["has_key"] is True


async def test_a_patch_refuses_an_unknown_field_by_name(
    client: AsyncClient, profile: EmbeddingProfile
) -> None:
    """A field the patch does not carry is refused by name, not answered
    200 changed-nothing — silence would hide the client's bug."""
    response = await client.patch(
        f"/api/settings/embedding-profiles/{profile.id}", json={"embedded_documents": 99}
    )
    assert response.status_code == 422
    refusal = response.json()["detail"][0]
    assert refusal["loc"] == ["body", "embedded_documents"]
    row = (await _list(client))[0]
    assert row["name"] == "Endpunkt" and row["embedded_documents"] == 0


async def test_an_onnx_row_refuses_the_endpoint_fields(client: AsyncClient) -> None:
    """An onnx profile has no endpoint and stores no key: a patch carrying
    either is refused by field, so the row never stores a credential it
    cannot read."""
    async with Session() as session:
        row = await create_profile(session, LOCAL_USER_ID, _onnx_values())
        await session.commit()
        profile_id = row.id
    for field, value in (("api_key", "sk-test-secret"), ("base_url", REMOTE)):
        response = await client.patch(
            f"/api/settings/embedding-profiles/{profile_id}", json={field: value}
        )
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["body", field]
    # The normalization strips only a falsy api_key: a non-empty carried
    # string beside the activity change still refuses, by field name.
    combined = await client.patch(
        f"/api/settings/embedding-profiles/{profile_id}",
        json={"is_active": True, "api_key": "sk-test-secret"},
    )
    assert combined.status_code == 422
    assert combined.json()["detail"][0]["loc"] == ["body", "api_key"]
    body = (await _list(client))[0]
    assert body["has_key"] is False and body["base_url"] is None


async def test_an_onnx_row_keeps_on_a_null_or_empty_carried_key(
    client: AsyncClient,
) -> None:
    """A carried null or empty api_key means keep, not a key field: the
    snapshot gate refuses only a NON-empty carried string for an onnx
    profile, and the keep leaves the row untouched while the flip lands."""
    for key_value in (None, ""):
        async with Session() as session:
            row = await create_profile(session, LOCAL_USER_ID, _onnx_values())
            await session.commit()
            profile_id = row.id
        payload: dict[str, Any] = {"is_active": True}
        if key_value is None:
            payload["api_key"] = None
        else:
            payload["api_key"] = key_value
        response = await client.patch(
            f"/api/settings/embedding-profiles/{profile_id}", json=payload
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["is_active"] is True
        assert body["has_key"] is False
        rows = await _list(client)
        assert rows[0]["has_key"] is False


async def test_an_endpoint_row_keeps_its_stored_key_on_an_empty_patch_key(
    client: AsyncClient, profile: EmbeddingProfile
) -> None:
    """Today's truth, pinned: an explicitly empty api_key keeps the stored
    one — a stored key survives the keep, it is not cleared."""
    stored = await client.patch(
        f"/api/settings/embedding-profiles/{profile.id}", json={"api_key": "sk-stored-secret"}
    )
    assert stored.status_code == 200
    assert (await _list(client))[0]["has_key"] is True
    keep = await client.patch(
        f"/api/settings/embedding-profiles/{profile.id}", json={"api_key": ""}
    )
    assert keep.status_code == 200
    assert (await _list(client))[0]["has_key"] is True


async def test_an_endpoint_row_keeps_its_stored_key_on_a_null_patch_key(
    client: AsyncClient, profile: EmbeddingProfile
) -> None:
    """The null keep beside the activity change: the falsy normalization
    mirrors the onnx pin on the endpoint surface — the stored key survives
    the flip's combined patch."""
    stored = await client.patch(
        f"/api/settings/embedding-profiles/{profile.id}", json={"api_key": "sk-stored-secret"}
    )
    assert stored.status_code == 200
    assert (await _list(client))[0]["has_key"] is True
    keep_and_flip = await client.patch(
        f"/api/settings/embedding-profiles/{profile.id}",
        json={"is_active": True, "api_key": None},
    )
    assert keep_and_flip.status_code == 200
    body = keep_and_flip.json()
    assert body["is_active"] is True
    assert body["has_key"] is True
    assert (await _list(client))[0]["has_key"] is True


async def test_the_test_answers_a_refused_onnx_construction_as_data(
    client: AsyncClient,
) -> None:
    """An onnx row whose pin has moved refuses at the adapter's construction:
    the answer is the 200 that carries the sentence, and the stamp honestly
    records the failed check — not a 500."""
    async with Session() as session:
        row = await create_profile(session, LOCAL_USER_ID, _onnx_values(model_revision="0" * 64))
        await session.commit()
        profile_id = row.id
    response = await client.post(f"/api/settings/embedding-profiles/{profile_id}/test")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "model_revision" in body["error"]
    stamped = (await _list(client))[0]
    assert stamped["last_check_ok"] is False
    assert stamped["last_checked_at"] is not None


async def test_the_test_stamps_success_then_failure(
    client: AsyncClient, profile: EmbeddingProfile, embeddings: EmbeddingsVendor
) -> None:
    """The stamp is one check's truth, not a health claim: a success stores
    true, and a later failure overwrites it with its own time."""
    moved = await client.patch(
        f"/api/settings/embedding-profiles/{profile.id}",
        json={"base_url": embeddings.base_url},
    )
    assert moved.status_code == 200
    good = await client.post(f"/api/settings/embedding-profiles/{profile.id}/test")
    assert good.status_code == 200
    body = good.json()
    assert body["ok"] is True
    assert body["dimension"] == 384
    assert body["error"] is None
    stamped = (await _list(client))[0]
    assert stamped["last_check_ok"] is True
    assert stamped["last_checked_at"] is not None

    await client.patch(
        f"/api/settings/embedding-profiles/{profile.id}", json={"base_url": DEAD_ENDPOINT}
    )
    bad = await client.post(f"/api/settings/embedding-profiles/{profile.id}/test")
    assert bad.status_code == 200
    assert bad.json()["ok"] is False
    assert bad.json()["error"]
    stamped = (await _list(client))[0]
    assert stamped["last_check_ok"] is False
    assert stamped["last_checked_at"] is not None


async def test_the_probe_answers_by_value_and_stores_nothing(
    client: AsyncClient, profile: EmbeddingProfile, embeddings: EmbeddingsVendor
) -> None:
    """The form's probe never writes: no row is created and no stamp moves."""
    response = await client.post(
        "/api/settings/embedding-profiles/probe",
        json={"name": "Form", "base_url": embeddings.base_url, "model": "test-model"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["dimension"] == 384
    rows = await _list(client)
    assert len(rows) == 1
    assert rows[0]["last_check_ok"] is None


async def test_the_probe_refuses_a_remote_endpoint_without_a_key(client: AsyncClient) -> None:
    """The probe vets the configuration before any request runs."""
    response = await client.post(
        "/api/settings/embedding-profiles/probe",
        json={"name": "Form", "base_url": REMOTE, "model": "m"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "api_key"]


async def test_a_probe_without_a_base_url_is_refused_even_past_the_gate(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate refuses the missing URL first (the test above). Were it ever to
    let one through, the probe refuses by name instead of building an endpoint
    out of nothing — a no-op double of the gate stands in for that day."""

    def open_gate(**_gate: object) -> None:
        return None  # the gate that lets everything through

    monkeypatch.setattr(probing, "gate_endpoint", open_gate)
    with pytest.raises(
        RuntimeError, match="the endpoint gate let a probe through without a base URL"
    ):
        await client.post(
            "/api/settings/embedding-profiles/probe",
            json={"name": "Form", "model": "m"},
        )


async def test_a_never_checked_row_answers_null_stamps(
    client: AsyncClient, profile: EmbeddingProfile
) -> None:
    """Empty means never checked: both stamp fields answer null together."""
    body = (await _list(client))[0]
    assert body["last_checked_at"] is None
    assert body["last_check_ok"] is None


async def test_an_empty_table_answers_an_empty_list(client: AsyncClient) -> None:
    """No rows, no counts: the read creates nothing."""
    assert await _list(client) == []


# --- The keyring tier and the failed-commit restore ---------------------------


class _MemoryKeyring(KeyringBackend):
    """A dict with the backend interface: the keyring tier without a
    keychain, the kernel test suite's own shape, so this suite can hold a
    keychain-backed profile without touching a developer's keychain."""

    @properties.classproperty
    def priority(cls) -> float:  # noqa: N805  keyring's class-property idiom
        return 1.0

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, username: str, password: str) -> None:
        self.entries[(service, username)] = password

    def get_password(self, service: str, username: str) -> str | None:
        return self.entries.get((service, username))

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self.entries:
            raise PasswordDeleteError(f"no entry for {username} on {service}")
        del self.entries[(service, username)]


@pytest.fixture
def memory_keyring() -> Iterator[_MemoryKeyring]:
    """Install the in-memory backend for one test, then restore the real one."""
    original = keyring.get_keyring()
    backend = _MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(original)


PRIOR_KEY = "sk-erstes-geheimnis"
NEW_KEY = "sk-zweites-geheimnis"


async def test_a_failed_commit_restores_a_keychain_backed_profiles_key(
    memory_keyring: _MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A keychain-backed profile (empty column) whose rekey fails at the
    commit: the save had already overwritten the keyring entry, and the
    prior credential — captured before the overwrite — is put back, so the
    profile does not end keyless."""
    monkeypatch.setenv("NARRE_KEYRING", "on")  # the tier the autouse fixture turned off
    async with Session() as session:
        created = await EmbeddingService(session, LOCAL_USER_ID).create(
            EmbeddingProfileCreate(
                name="Wolke",
                base_url=REMOTE,
                api_key=PRIOR_KEY,
                model="text-embedding-3-small",
            )
        )
        await session.commit()
        profile_id = created.id
    # The keychain tier: the column is empty, the entry holds the plaintext.
    assert created.api_key == ""
    assert load_key(profile_id, "") == PRIOR_KEY

    async with Session() as session:
        service = EmbeddingService(session, LOCAL_USER_ID)
        real_commit = session.commit
        commits = {"count": 0}

        async def failing_commit() -> None:
            commits["count"] += 1
            if commits["count"] == 1:
                raise RuntimeError("the commit failed")
            await real_commit()

        monkeypatch.setattr(session, "commit", failing_commit)
        with pytest.raises(RuntimeError, match="the commit failed"):
            await service.update(profile_id, EmbeddingProfileUpdate(api_key=NEW_KEY))

    # The entry the save overwrote holds the prior key again — not the new one.
    assert load_key(profile_id, "") == PRIOR_KEY
    assert NEW_KEY not in memory_keyring.entries.values()
    async with Session() as session:
        row = await session.get(EmbeddingProfile, profile_id)
        assert row is not None
        assert row.api_key == ""  # still keychain-backed
        assert row.api_key_hint == PRIOR_KEY[-4:]


async def test_the_probe_says_the_store_problem_before_anything_is_stored(
    client: AsyncClient,
    embeddings: EmbeddingsVendor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """§5.6 on the embedding side too: a probe that carries a key checks
    that a key can be stored and reports its absence as the probe problem —
    a 200 carrying the remedy (a probe that ran answers 200), the user
    learns it at the probe and not with a 503 at provisioning. Nothing is
    stored."""
    monkeypatch.delenv("NARRE_SECRET_KEY", raising=False)  # keyring off via the fixture
    response = await client.post(
        "/api/settings/embedding-profiles/probe",
        json={
            "name": "Wolke",
            "base_url": embeddings.base_url,
            "api_key": "sk-embedding-secret",
            "model": "text-embedding-3-small",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is False
    assert body["dimension"] is None
    assert "NARRE_SECRET_KEY" in body["error"]
    assert "keychain" in body["error"]
    assert (await _list(client)) == []  # the probe door stores nothing


# The catalogue branch of the probe door: the activation's own check, by
# value — nothing stored, the refusals in the activation's own codes.


async def test_a_ready_catalogue_entry_probes_green_by_value(
    client: AsyncClient,
    tmp_model_dir: Path,
    pinned_catalog: None,
    vendor: FilesVendor,
    profile: EmbeddingProfile,
) -> None:
    """A downloaded entry answers the entry's own dimension by value — and
    nothing is written: no profile, no stamp, no job beyond the download."""
    await _download(client, ENTRY_ID)
    jobs_before = [job.id for job in await _job_rows()]
    rows_before = await _list(client)

    response = await client.post(
        "/api/settings/embedding-profiles/probe", json={"catalog_id": ENTRY_ID}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["dimension"] == _PINNED["dimensions"]
    assert body["error"] is None
    assert isinstance(body["latency_ms"], int)

    assert await _list(client) == rows_before  # no row, no stamp
    assert [job.id for job in await _job_rows()] == jobs_before  # no job either


async def test_an_unknown_catalogue_entry_answers_404(
    client: AsyncClient, pinned_catalog: None
) -> None:
    """An entry no catalog carries is the activation's scoped absence."""
    response = await client.post(
        "/api/settings/embedding-profiles/probe", json={"catalog_id": "nope"}
    )
    assert response.status_code == 404
    assert "nope" in response.text
    _assert_declared(
        "/api/settings/embedding-profiles/probe", 404, response.json(), SettingsErrorRead
    )


async def test_an_unpinned_catalogue_entry_refuses_naming_the_catalog(
    client: AsyncClient, unpinned_catalog: None
) -> None:
    """A blank pin is the operator's catalog to repair, by name."""
    response = await client.post(
        "/api/settings/embedding-profiles/probe", json={"catalog_id": "unpinned-test"}
    )
    assert response.status_code == 422
    assert "NARRE_EMBEDDING_CATALOG" in response.text
    _assert_declared(
        "/api/settings/embedding-profiles/probe", 422, response.json(), EmbeddingProbeRefusalBody
    )


async def test_a_gated_catalogue_entry_refuses_the_licence(
    client: AsyncClient, licence_catalog: None
) -> None:
    """The licence refusal is the activation's own: the id names the checkbox."""
    response = await client.post(
        "/api/settings/embedding-profiles/probe", json={"catalog_id": GATED_ENTRY_ID}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["license_id"] == "gated"
    _assert_declared(
        "/api/settings/embedding-profiles/probe", 422, response.json(), EmbeddingProbeLicenseBody
    )


async def test_a_not_downloaded_catalogue_entry_refuses_not_ready(
    client: AsyncClient, pinned_catalog: None
) -> None:
    """Nothing under the model directory: the 409 names the state and the files."""
    response = await client.post(
        "/api/settings/embedding-profiles/probe", json={"catalog_id": ENTRY_ID}
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["state"] == "absent"
    assert "model.onnx" in detail["problems"][1] and "tokenizer.json" in detail["problems"][0]
    _assert_declared(
        "/api/settings/embedding-profiles/probe", 409, response.json(), EmbeddingNotReadyBody
    )


async def test_a_broken_graph_refuses_the_catalogue_probe_as_a_422(
    client: AsyncClient,
    tmp_model_dir: Path,
    pinned_catalog: None,
    vendor: FilesVendor,
) -> None:
    """A ready install whose graph cannot load fails the check with the
    provider's own sentence — the activation's 422, nothing stored."""
    await _download(client, ENTRY_ID)
    (tmp_model_dir / ENTRY_ID / "model.onnx").write_bytes(b"not a graph")
    response = await client.post(
        "/api/settings/embedding-profiles/probe", json={"catalog_id": ENTRY_ID}
    )
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str) and response.json()["detail"]
    _assert_declared(
        "/api/settings/embedding-profiles/probe", 422, response.json(), EmbeddingProbeRefusalBody
    )
    rows = await _list(client)
    assert rows == []


async def test_a_catalogue_probe_failure_hides_sentinels(
    client: AsyncClient,
    tmp_model_dir: Path,
    pinned_catalog: None,
    vendor: FilesVendor,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The catalogue probe's 422 carries a fixed sentence, never provider markers."""
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{marker_key} {marker_prose}"
    await _download(client, ENTRY_ID)

    async def exploding_embed(
        self: object, texts: object, role: str = "passage"
    ) -> list[list[float]]:
        raise RuntimeError(marker)

    monkeypatch.setattr(onnx_embeddings.OnnxEmbeddingProvider, "embed", exploding_embed)
    response = await client.post(
        "/api/settings/embedding-profiles/probe", json={"catalog_id": ENTRY_ID}
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "the embedding model could not be probed"
    assert marker_key not in response.text + caplog.text
    assert marker_prose not in response.text + caplog.text


@pytest.mark.parametrize(
    "payload",
    [
        {"data": "sk-SENTINEL-KEY-18 SENTINEL-PROSE-18"},
        {"data": [None]},
        {"data": [{"index": 0}]},
    ],
)
async def test_an_endpoint_probe_with_a_wrong_shape_hides_sentinels(
    client: AsyncClient,
    caplog: pytest.LogCaptureFixture,
    payload: object,
) -> None:
    """The by-value endpoint probe turns a wrong JSON shape into a fixed sentence."""
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    with vendor_server(body=json.dumps(payload)) as vendor:
        response = await client.post(
            "/api/settings/embedding-profiles/probe",
            json={"name": "Form", "base_url": vendor.base_url, "model": "m"},
        )
    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert response.json()["error"] == "the embedding endpoint answered an unexpected shape"
    assert marker_key not in response.text + caplog.text
    assert marker_prose not in response.text + caplog.text


EMBED_ORIGIN_KEY = "sk-embed-origin-marker"


async def _create_endpoint_profile(
    client: AsyncClient, base_url: str, api_key: str | None = None
) -> str:
    body: dict[str, object] = {"name": "Origin-Profil", "base_url": base_url, "model": "test-model"}
    if api_key:
        body["api_key"] = api_key
    response = await client.post("/api/settings/embedding-profiles", json=body)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def _stored_profile(profile_id: UUID) -> EmbeddingProfile:
    async with Session() as session:
        row = await session.get(EmbeddingProfile, profile_id)
        assert row is not None
        return row


async def test_embedding_origin_binding(client: AsyncClient, profile: EmbeddingProfile) -> None:
    path = f"/api/settings/embedding-profiles/{profile.id}"
    keyed = await client.patch(path, json={"api_key": EMBED_ORIGIN_KEY})
    assert keyed.status_code == 200, keyed.text
    before = await _stored_profile(profile.id)
    for changed in ("http://127.0.0.2:1/v1", "https://127.0.0.1:1/v1", "http://127.0.0.1:2/v1"):
        for extra in ({}, {"api_key": ""}):
            refused = await client.patch(path, json={"base_url": changed, **extra})
            assert refused.status_code == 422, refused.text
            assert refused.json()["detail"][0]["loc"] == ["body", "base_url"]
            row = await _stored_profile(profile.id)
            assert row.base_url == DEAD_ENDPOINT
            assert (row.api_key, row.api_key_hint) == (before.api_key, before.api_key_hint)
            assert load_key(row.id, row.api_key) == EMBED_ORIGIN_KEY
    cases = (
        (DEAD_ENDPOINT, "http://127.0.0.1:1/v2/"),
        ("http://127.0.0.1/v1", "http://127.0.0.1:80/v1"),
        ("https://api.vendor.example/v1", "https://api.vendor.example:443/v2"),
    )
    for old, new in cases:
        kept_id = await _create_endpoint_profile(client, old, EMBED_ORIGIN_KEY)
        kept = await client.patch(
            f"/api/settings/embedding-profiles/{kept_id}", json={"base_url": new}
        )
        assert kept.status_code == 200 and kept.json()["base_url"] == new.rstrip("/"), kept.text
        row = await _stored_profile(UUID(kept_id))
        assert load_key(row.id, row.api_key) == EMBED_ORIGIN_KEY
    new = "sk-neues-ziel"
    moved = await client.patch(path, json={"base_url": "http://127.0.0.2:1/v1", "api_key": new})
    assert moved.status_code == 200, moved.text
    stored = await _stored_profile(profile.id)
    assert load_key(stored.id, stored.api_key) == new
    keyless_id = await _create_endpoint_profile(client, DEAD_ENDPOINT)
    free_path = f"/api/settings/embedding-profiles/{keyless_id}"
    free = await client.patch(free_path, json={"base_url": "http://localhost:1/v1"})
    assert free.status_code == 200 and free.json()["base_url"] == "http://localhost:1/v1", free.text
    assert free.json()["has_key"] is False
    legacy_id = await _create_endpoint_profile(client, REMOTE, EMBED_ORIGIN_KEY)
    async with Session() as session:
        row = await session.get(EmbeddingProfile, UUID(legacy_id))
        assert row is not None
        row.base_url = None
        await session.commit()
    legacy_path = f"/api/settings/embedding-profiles/{legacy_id}"
    refused = await client.patch(legacy_path, json={"base_url": "https://api.vendor.example/v2"})
    assert refused.status_code == 422, refused.text
    ok = await client.patch(legacy_path, json={"base_url": "https://api.openai.com:443/v2"})
    assert ok.status_code == 200, ok.text
    row = await _stored_profile(UUID(legacy_id))
    assert row.base_url == "https://api.openai.com:443/v2"
    assert load_key(row.id, row.api_key) == EMBED_ORIGIN_KEY
    with embeddings_vendor() as old, embeddings_vendor() as new:
        live = await _create_endpoint_profile(client, f"{old.base_url}/v1", EMBED_ORIGIN_KEY)
        live_path = f"/api/settings/embedding-profiles/{live}"
        new_url, new_key = f"{new.base_url}/v1", "sk-new-embed-marker"
        refused = await client.patch(live_path, json={"base_url": new_url})
        assert refused.status_code == 422, refused.text
        assert new.received_texts() == []
        moved = await client.patch(live_path, json={"base_url": new_url, "api_key": new_key})
        assert moved.status_code == 200, moved.text
        tested = await client.post(f"{live_path}/test")
        assert tested.status_code == 200 and tested.json()["ok"] is True
        assert new.received_texts() and old.received_texts() == []
        assert new.received_headers()[-1]["authorization"] == f"Bearer {new_key}"
        assert EMBED_ORIGIN_KEY not in str(new.received_headers())


async def test_the_malformed_probe_and_activation_422s_are_declared(
    client: AsyncClient, pinned_catalog: None
) -> None:
    """Framework validation items carry input/ctx — the declared item keys."""
    declared = SPEC["components"]["schemas"]["SettingsValidationItem"]["properties"]
    assert set(declared) == {"loc", "msg", "type", "input", "ctx"}
    cases: list[tuple[str, str, dict[str, object]]] = [
        ("/api/settings/embedding-profiles/probe", "/api/settings/embedding-profiles/probe", {}),
        (
            "/api/settings/embedding-catalog/{entry_id}/activate",
            f"/api/settings/embedding-catalog/{ENTRY_ID}/activate",
            {"name": 123},
        ),
    ]
    for spec_path, path, body in cases:
        response = await client.post(path, json=body)
        assert response.status_code == 422, response.text
        _assert_declared(spec_path, 422, response.json(), SettingsValidationBody)
        for item in response.json()["detail"]:
            assert set(item) <= {"loc", "msg", "type", "input", "ctx"}
            assert "input" in item


async def _dead_commit(*args: object, **kwargs: object) -> None:
    raise RuntimeError("the commit failed")


async def _wait_contender(pid: int, finished: asyncio.Event, *, wait_seconds: float = 10.0) -> None:
    """Wait until a contender blocked on the row lock or finished its commit."""
    deadline = asyncio.get_running_loop().time() + wait_seconds
    async with Session() as probe:
        while not finished.is_set():
            blocked = await probe.scalar(
                text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"), {"pid": pid}
            )
            if blocked:
                return
            if asyncio.get_running_loop().time() >= deadline:
                raise AssertionError("contender neither blocked on the row nor finished")
            await asyncio.sleep(0.01)


def _profile(key: str) -> EmbeddingProfileCreate:
    return EmbeddingProfileCreate(name="W", base_url=REMOTE, api_key=key, model="m")


async def test_keychain_embedding_create_replace_and_rollback(
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("NARRE_KEYRING", "on")
    async with Session() as session:
        service = EmbeddingService(session, LOCAL_USER_ID)
        created = await service.create(_profile(PRIOR_KEY))
        assert created.api_key == "" and load_key(created.id, "") == PRIOR_KEY
        updated, _ = await service.update(created.id, EmbeddingProfileUpdate(api_key=NEW_KEY))
        assert updated.api_key == "" and updated.api_key_hint == NEW_KEY[-4:]
    assert load_key(created.id, "") == NEW_KEY
    assert list(memory_keyring.entries.values()) == [NEW_KEY]
    async with Session() as session:
        monkeypatch.setattr(session, "commit", _dead_commit)
        with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError) as raised:
            await EmbeddingService(session, LOCAL_USER_ID).create(_profile("sk-test-fail-9999"))
        assert list(memory_keyring.entries.values()) == [NEW_KEY]
        assert len((await session.scalars(select(EmbeddingProfile))).all()) == 1
    assert "sk-test-fail-9999" not in caplog.text and "sk-test-fail-9999" not in str(raised.value)


async def test_fernet_embedding_create_and_replace_failures_leave_state_unchanged(
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async with Session() as session:
        monkeypatch.setattr(session, "commit", _dead_commit)
        with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError):
            await EmbeddingService(session, LOCAL_USER_ID).create(_profile(PRIOR_KEY))
        assert (await session.scalars(select(EmbeddingProfile))).all() == []
    async with Session() as session:
        created = await EmbeddingService(session, LOCAL_USER_ID).create(_profile(PRIOR_KEY))
        profile_id, original_column = created.id, created.api_key
    assert original_column and load_key(profile_id, original_column) == PRIOR_KEY
    monkeypatch.setenv("NARRE_KEYRING", "on")
    async with Session() as session:
        monkeypatch.setattr(session, "commit", _dead_commit)
        with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError) as raised:
            await EmbeddingService(session, LOCAL_USER_ID).update(
                profile_id, EmbeddingProfileUpdate(api_key=NEW_KEY)
            )
        assert memory_keyring.entries == {}
        row = await session.get(EmbeddingProfile, profile_id)
        assert row is not None and row.api_key == original_column
        assert row.api_key_hint == PRIOR_KEY[-4:] and load_key(row.id, row.api_key) == PRIOR_KEY
    assert all(m not in caplog.text + str(raised.value) for m in (PRIOR_KEY, NEW_KEY))


async def test_concurrent_profile_key_replacement_keeps_the_winners_key(
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two keychain-tier PATCHes of one profile: the loser's failed commit
    restores the key that matches the committed row under the row lock, not
    the stale predecessor captured before the winner committed."""
    monkeypatch.setenv("NARRE_KEYRING", "on")
    prior_key = "sk-stale-0000"
    winner_key, loser_key = "sk-winner-1111", "sk-loser-2222"
    async with Session() as session:
        created = await EmbeddingService(session, LOCAL_USER_ID).create(_profile(prior_key))
        profile_id = created.id
    assert load_key(profile_id, "") == prior_key

    loser_at_gate = asyncio.Event()
    loser_release = asyncio.Event()
    winner_committed = asyncio.Event()
    winner_pid_ready = asyncio.Event()
    ids: dict[str, int] = {}

    async def loser() -> str:
        async with Session() as session:
            real_flush = session.flush

            async def paused_flush(*args: Any, **kwargs: Any) -> None:
                loser_at_gate.set()
                await loser_release.wait()
                await real_flush(*args, **kwargs)

            async def failing_commit(*args: object, **kwargs: object) -> None:
                raise RuntimeError("the commit failed")

            monkeypatch.setattr(session, "flush", paused_flush)
            monkeypatch.setattr(session, "commit", failing_commit)
            try:
                await EmbeddingService(session, LOCAL_USER_ID).update(
                    profile_id, EmbeddingProfileUpdate(api_key=loser_key)
                )
                return "committed"
            except RuntimeError as error:
                assert str(error) == "the commit failed"
                return "loser-failed"

    async def winner() -> str:
        async with Session() as session:
            ids["winner"] = int(await session.scalar(text("SELECT pg_backend_pid()")) or 0)
            winner_pid_ready.set()
            real_commit = session.commit

            async def committing(*args: object, **kwargs: object) -> None:
                await real_commit(*args, **kwargs)
                winner_committed.set()

            monkeypatch.setattr(session, "commit", committing)
            await EmbeddingService(session, LOCAL_USER_ID).update(
                profile_id, EmbeddingProfileUpdate(api_key=winner_key)
            )
            return "winner"

    tasks: list[asyncio.Task[str]] = []
    try:
        tasks.append(asyncio.create_task(loser()))
        await asyncio.wait_for(loser_at_gate.wait(), timeout=5)
        tasks.append(asyncio.create_task(winner()))
        await asyncio.wait_for(winner_pid_ready.wait(), timeout=5)
        await _wait_contender(ids["winner"], winner_committed)
        loser_release.set()
        outcomes = await asyncio.wait_for(asyncio.gather(*tasks), timeout=15)
    finally:
        loser_release.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    assert outcomes == ["loser-failed", "winner"]
    async with Session() as session:
        row = await session.get(EmbeddingProfile, profile_id)
    assert row is not None
    assert (row.api_key, row.api_key_hint) == ("", winner_key[-4:])
    assert load_key(profile_id, "") == winner_key


async def test_a_failed_commit_restores_a_keychain_backed_profiles_key_on_delete(
    memory_keyring: _MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A keychain-backed profile (empty column) whose delete fails at the
    commit: the erase already removed the keyring entry, and the prior
    credential — captured before the erase — is put back, so the row that
    the rollback restores is not left keyless."""
    monkeypatch.setenv("NARRE_KEYRING", "on")  # the tier the autouse fixture turned off
    async with Session() as session:
        created = await EmbeddingService(session, LOCAL_USER_ID).create(_profile(PRIOR_KEY))
        await session.commit()
        profile_id = created.id
    # The keychain tier: the column is empty, the entry holds the plaintext.
    assert created.api_key == ""
    assert load_key(profile_id, "") == PRIOR_KEY

    async with Session() as session:
        monkeypatch.setattr(session, "commit", _dead_commit)
        with pytest.raises(RuntimeError, match="the commit failed"):
            await EmbeddingService(session, LOCAL_USER_ID).delete(profile_id)
        row = await session.get(EmbeddingProfile, profile_id)
        assert row is not None
        assert row.api_key == ""  # still keychain-backed
        assert row.api_key_hint == PRIOR_KEY[-4:]

    assert load_key(profile_id, "") == PRIOR_KEY


async def test_delete_keeps_an_intact_keychain_key_when_capture_failed(
    memory_keyring: _MemoryKeyring, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed capture plus a no-op erase must not delete the intact key.

    When the keychain is transiently unavailable at capture, previous_key
    returns None; the erase may no-op for the same reason, leaving the key
    intact. If the commit then fails and compensation blindly called
    rollback_key with None, it would delete that intact key. The delete
    compensation therefore skips rollback when no prior key was captured.
    """
    monkeypatch.setenv("NARRE_KEYRING", "on")  # the tier the autouse fixture turned off
    async with Session() as session:
        created = await EmbeddingService(session, LOCAL_USER_ID).create(_profile(PRIOR_KEY))
        await session.commit()
        profile_id = created.id
    assert created.api_key == ""
    assert load_key(profile_id, "") == PRIOR_KEY

    # Simulate the capture-failure + no-op-erase ordering at the service
    # boundary while the keychain is usable again at compensation time.
    def no_capture(_profile_id: UUID, _column: str, _hint: str | None) -> str | None:
        return None

    def no_erase(_profile_id: UUID) -> None:
        return None

    monkeypatch.setattr(profiles_module, "previous_key", no_capture)
    monkeypatch.setattr(profiles_module, "erase_key", no_erase)
    async with Session() as session:
        monkeypatch.setattr(session, "commit", _dead_commit)
        with pytest.raises(RuntimeError, match="the commit failed"):
            await EmbeddingService(session, LOCAL_USER_ID).delete(profile_id)
        row = await session.get(EmbeddingProfile, profile_id)
        assert row is not None
        assert row.api_key == ""  # still keychain-backed
        assert row.api_key_hint == PRIOR_KEY[-4:]

    assert load_key(profile_id, "") == PRIOR_KEY


# --- Concurrent activation races -------------------------------------------


async def _active_profile_ids() -> list[UUID]:
    async with Session() as session:
        rows = (
            await session.scalars(
                select(EmbeddingProfile).where(
                    EmbeddingProfile.user_id == LOCAL_USER_ID,
                    EmbeddingProfile.is_active,
                )
            )
        ).all()
    return [row.id for row in rows]


def _endpoint_values(name: str, model: str, dimensions: int) -> dict[str, object]:
    return {
        "name": name,
        "kind": "openai-compatible",
        "base_url": DEAD_ENDPOINT,
        "model": model,
        "dimensions": dimensions,
        "normalisation": "",
        "prefix_rules": "",
        "language_range": "",
        "batch_size": None,
    }


def _pause_scalar(
    session: Any, entered: asyncio.Event, wait_for: asyncio.Event | None = None
) -> None:
    """Hold an activation between its bulk UPDATE and its own-row autoflush."""
    original = session.scalar

    async def paused(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        if wait_for is not None:
            await wait_for.wait()
        return await original(*args, **kwargs)

    session.scalar = paused


async def test_concurrent_activation_deadlock_maps_to_the_named_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two PATCH flips lock each other's row after their bulk UPDATE, then
    each own-row flush waits on the other lock (40P01); one maps to the
    named 409, the survivor commits, exactly one profile stays active."""
    async with Session() as session:
        first = await create_profile(session, LOCAL_USER_ID, _endpoint_values("A", "m-a", 8))
        second = await create_profile(session, LOCAL_USER_ID, _endpoint_values("B", "m-b", 16))
        await session.commit()
        first_id, second_id = first.id, second.id

    first_at, second_at = asyncio.Event(), asyncio.Event()
    real_activate = profiles_module.activate

    async def gated(session: Any, user_id: UUID, profile: EmbeddingProfile) -> int:
        if profile.id == first_id:
            _pause_scalar(session, first_at, second_at)
        elif profile.id == second_id:
            _pause_scalar(session, second_at)
        try:
            return await real_activate(session, user_id, profile)
        finally:
            session.__dict__.pop("scalar", None)

    monkeypatch.setattr(profiles_module, "activate", gated)

    async def attempt(profile_id: UUID) -> str:
        async with Session() as session:
            try:
                await EmbeddingService(session, LOCAL_USER_ID).update(
                    profile_id, EmbeddingProfileUpdate(is_active=True)
                )
                return "activated"
            except EmbeddingActivationConflictError as error:
                assert error.status == 409
                assert "reload and retry" in str(error)
                return "conflict"

    tasks: list[asyncio.Task[str]] = []
    try:
        tasks.append(asyncio.create_task(attempt(first_id)))
        await asyncio.wait_for(first_at.wait(), timeout=5)
        tasks.append(asyncio.create_task(attempt(second_id)))
        outcomes = await asyncio.wait_for(asyncio.gather(*tasks), timeout=15)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    assert sorted(outcomes) == ["activated", "conflict"]
    active = await _active_profile_ids()
    assert len(active) == 1 and active[0] in {first_id, second_id}


@pytest.mark.parametrize("loser", ["patch", "catalog"])
async def test_activation_insert_race_maps_unique_violation_to_the_named_409(
    loser: str,
    client: AsyncClient,
    tmp_model_dir: Path,
    pinned_catalog: None,
    vendor: FilesVendor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A flip paused after its bulk UPDATE loses to a new active provision
    committing first: its own-row flush trips 23505 and maps to the same
    named 409 — in the PATCH caller and in activate_entry's catalog caller —
    and only the new profile stays active (the catalog newcomer rolls back)."""
    existing_id: UUID | None = None
    if loser == "patch":
        async with Session() as session:
            existing = await create_profile(
                session, LOCAL_USER_ID, _endpoint_values("Alt", "m-a", 8)
            )
            await session.commit()
            existing_id = existing.id
    else:
        await _download(client, ENTRY_ID)

    paused, release = asyncio.Event(), asyncio.Event()
    real_activate = provision_module.activate
    left_session: dict[str, Any] = {}

    async def held(session: Any, user_id: UUID, profile: EmbeddingProfile) -> int:
        if session is left_session.get("session"):
            _pause_scalar(session, paused, release)
        try:
            return await real_activate(session, user_id, profile)
        finally:
            session.__dict__.pop("scalar", None)

    monkeypatch.setattr(profiles_module, "activate", held)
    monkeypatch.setattr(provision_module, "activate", held)

    async def activate_left() -> str:
        assert existing_id is not None or loser == "catalog"
        async with Session() as session:
            left_session["session"] = session
            service = EmbeddingService(session, LOCAL_USER_ID)
            try:
                if loser == "patch":
                    assert existing_id is not None
                    await service.update(existing_id, EmbeddingProfileUpdate(is_active=True))
                else:
                    await service.activate_entry(ENTRY_ID, None)
                return "activated"
            except EmbeddingActivationConflictError as error:
                assert error.status == 409
                assert "reload and retry" in str(error)
                return "conflict"

    async def provision_new() -> UUID:
        async with Session() as session:
            profile = await provision_endpoint_profile(
                session, LOCAL_USER_ID, _endpoint_values("Neu", "m-b", 16)
            )
            await session.commit()
            return profile.id

    left = asyncio.create_task(activate_left())
    try:
        await asyncio.wait_for(paused.wait(), timeout=15)
        new_id = await asyncio.wait_for(provision_new(), timeout=5)
        release.set()
        outcome = await asyncio.wait_for(left, timeout=10)
    finally:
        release.set()
        if not left.done():
            left.cancel()
        await asyncio.gather(left, return_exceptions=True)
    assert outcome == "conflict"
    assert await _active_profile_ids() == [new_id]
    if loser == "catalog":
        async with Session() as session:
            rows = (
                await session.scalars(
                    select(EmbeddingProfile).where(EmbeddingProfile.user_id == LOCAL_USER_ID)
                )
            ).all()
        assert [row.id for row in rows] == [new_id]


async def test_a_connection_operational_error_stays_unmapped(
    profile: EmbeddingProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a deadlock is a conflict; a dropped connection stays raw."""

    class DriverFailureError(Exception):
        def __init__(self, sqlstate: str) -> None:
            super().__init__(sqlstate)
            self.sqlstate = self.pgcode = sqlstate

    async def connection_lost(*args: Any, **kwargs: Any) -> int:
        raise OperationalError("UPDATE", {}, DriverFailureError("08006"))

    monkeypatch.setattr(profiles_module, "activate", connection_lost)
    async with Session() as session:
        with pytest.raises(OperationalError):
            await EmbeddingService(session, LOCAL_USER_ID).update(
                profile.id, EmbeddingProfileUpdate(is_active=True)
            )
