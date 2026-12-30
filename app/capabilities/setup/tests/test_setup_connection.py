"""Provisioning writes the connection in the one commit (plan PR 3 Task 7).

``POST /api/setup`` with a ``connection`` proves the whole connection by
value before any row exists — the LLM gated, probed, its key store checked
(the 503 stays the race guard), the catalogue entry re-proven through the
kernel's own check — and then writes, in one transaction: the user row
with the AI switch, the provider and its default profile, the embedding
profile born active, the novel and the four defaults. A failure anywhere
rolls the transaction back and erases the key that was already stored.
Continuing without AI is the explicit exception: ``ai_disabled`` instead
of a connection — never both, never neither.
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING

import keyring
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from keyring.backend import KeyringBackend
from keyring.compat import properties
from keyring.errors import PasswordDeleteError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings import onnx as onnx_embeddings
from app.kernel.embeddings.jobs import handlers as download_handlers
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.openai_compat import OpenAICompatibleEmbeddingProvider
from app.kernel.jobs.worker import Worker
from app.kernel.llm.models import LLMProvider, ProviderProfile
from app.kernel.secrets import load_key
from app.kernel.testing.catalog import TEST_CATALOG, stage_catalog_repos
from app.kernel.testing.vendor import (
    ChatVendor,
    EmbeddingsVendor,
    FilesVendor,
    chat_vendor,
    embeddings_vendor,
    files_vendor,
)

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator
    from uuid import UUID

pytestmark = pytest.mark.timeout(60)

ENTRY_ID = "tiny-embedder-test"
GATED_ENTRY_ID = "tiny-licensed-test"
SECRET = "sk-test-secret"

PIN_SHA = "5c1ab9576e04783b33634f70e530a8c855010964a35c2e84a1b432df138af3d4"


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


@pytest.fixture(autouse=True)
def clear_sessions() -> None:
    """No onnx session or tokenizer survives a test: the process caches are
    keyed by the pinned sha, so a warmed graph from another test's model
    directory would answer where the real one cannot load — the re-prove's
    corrupt-file face would never fire."""
    onnx_embeddings._SESSIONS.clear()  # pyright: ignore[reportPrivateUsage]  the cache is the unit under test
    onnx_embeddings._TOKENIZERS.clear()  # pyright: ignore[reportPrivateUsage]


@pytest.fixture(autouse=True)
def fernet_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Fernet tier: every test stores keys as ciphertext, never a keychain."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())


@pytest.fixture(autouse=True)
def catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The committed pinned catalog and a throwaway model directory."""
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_CATALOG))
    directory = tmp_path / "models"
    monkeypatch.setenv("NARRE_MODEL_DIR", str(directory))
    return directory


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[FilesVendor]:
    """The Hub-shaped stand-in serving every pinned entry's committed bytes."""
    mirror = tmp_path / "hub"
    stage_catalog_repos(mirror)
    with files_vendor(mirror) as vendor:
        monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", vendor.base_url)
        yield vendor


@pytest.fixture
def chat() -> Generator[ChatVendor]:
    """The chat stand-in: a private local endpoint the gate allows with a key."""
    with chat_vendor() as vendor:
        yield vendor


@pytest.fixture
def embeddings() -> Generator[EmbeddingsVendor]:
    """The embeddings stand-in: a real endpoint answering the /embeddings shape."""
    with embeddings_vendor() as vendor:
        yield vendor


class _MemoryKeyring(KeyringBackend):
    """The keychain stand-in: entries in a dict, so the erase is observable."""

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
def memory_keyring(monkeypatch: pytest.MonkeyPatch) -> Iterator[_MemoryKeyring]:
    """The keychain tier for one test, then the real backend back."""
    monkeypatch.setenv("NARRE_KEYRING", "on")  # the autouse fixture turned it off
    original = keyring.get_keyring()
    backend = _MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(original)


async def _make_ready(source: FilesVendor) -> None:
    """The wizard's own download door, run to done: the entry reads ``ready``."""
    async with _client() as client:
        asked = await client.post(
            f"/api/setup/embeddings/{ENTRY_ID}/download", json={"accept_license": True}
        )
        assert asked.status_code == 202, asked.text
    assert await Worker(Session, download_handlers).run_once() is True


async def _rows_of(model: type) -> int:
    async with Session() as session:
        count = await session.scalar(select(func.count()).select_from(model))
        return int(count or 0)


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


# The faces Review Focus 4 pins, one test each.


async def _green_endpoint_probe(**kwargs: object) -> None:
    """The stubbed green probe: the far host is not this test's subject."""
    return None


async def test_the_catalog_path_provisions_in_one_commit(
    source: FilesVendor, chat: ChatVendor
) -> None:
    """The happy path: user, provider, default profile, active embedding
    profile with the entry's own pin, the novel — all land together."""
    await _make_ready(source)
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "name": "Der Vendor",
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {"catalog_id": ENTRY_ID},
                },
            },
        )
        assert response.status_code == 201, response.text

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.ai_disabled is False

        provider = (
            (await session.execute(select(LLMProvider).where(LLMProvider.user_id == LOCAL_USER_ID)))
            .scalars()
            .one()
        )
        assert provider.kind == "openai-chat"
        assert provider.base_url == chat.base_url
        assert provider.api_key != SECRET  # ciphertext in the column
        assert load_key(provider.id, provider.api_key) == SECRET

        profile = (
            (
                await session.execute(
                    select(ProviderProfile).where(ProviderProfile.user_id == LOCAL_USER_ID)
                )
            )
            .scalars()
            .one()
        )
        assert profile.is_default is True
        assert profile.model == "vendor-max"
        assert profile.provider_id == provider.id

        embedding = (
            (
                await session.execute(
                    select(EmbeddingProfile).where(EmbeddingProfile.user_id == LOCAL_USER_ID)
                )
            )
            .scalars()
            .one()
        )
        assert embedding.kind == "onnx"
        assert embedding.is_active is True
        assert embedding.model_revision == PIN_SHA  # the entry's own pin
        assert embedding.license_accepted_at is not None
        assert embedding.last_check_ok is True

        novels = (
            (await session.execute(select(Novel).where(Novel.user_id == LOCAL_USER_ID)))
            .scalars()
            .all()
        )
        assert [novel.title for novel in novels] == ["Der Nebel"]


async def test_the_endpoint_path_provisions_an_active_endpoint_profile(
    source: FilesVendor, embeddings: EmbeddingsVendor, chat: ChatVendor
) -> None:
    """The endpoint branch: the form's endpoint becomes the active profile."""
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {
                        "name": "Der lokale Server",
                        "base_url": embeddings.base_url,
                        "model": "test-model",
                    },
                },
            },
        )
        assert response.status_code == 201, response.text

    async with Session() as session:
        embedding = (
            (
                await session.execute(
                    select(EmbeddingProfile).where(EmbeddingProfile.user_id == LOCAL_USER_ID)
                )
            )
            .scalars()
            .one()
        )
        assert embedding.kind == "openai-compatible"
        assert embedding.is_active is True
        assert embedding.name == "Der lokale Server"
        assert embedding.model == "test-model"
        assert embedding.base_url == embeddings.base_url


async def test_continuing_without_ai_sets_the_flag_and_writes_no_models() -> None:
    """The explicit exception: ``ai_disabled`` alone — the flag true, no
    provider, no profile, the novel intact."""
    async with _client() as client:
        response = await client.post(
            "/api/setup", json={"novel_title": "Der Nebel", "ai_disabled": True}
        )
        assert response.status_code == 201, response.text

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        assert user.ai_disabled is True
        assert (await _rows_of(LLMProvider)) == 0
        assert (await _rows_of(ProviderProfile)) == 0
        assert (await _rows_of(EmbeddingProfile)) == 0
        novel = (
            (await session.execute(select(Novel).where(Novel.user_id == LOCAL_USER_ID)))
            .scalars()
            .one()
        )
        assert novel.title == "Der Nebel"


async def test_neither_connection_nor_ai_disabled_is_a_422() -> None:
    """Neither way forward: the 422 names the two fields."""
    async with _client() as client:
        response = await client.post("/api/setup", json={"novel_title": "Der Nebel"})
    assert response.status_code == 422
    assert "connection" in response.text and "ai_disabled" in response.text
    assert (await _rows_of(User)) == 0


async def test_connection_and_ai_disabled_together_are_a_422(
    source: FilesVendor, chat: ChatVendor
) -> None:
    """Both ways forward: the same refusal — a connection and the flag do not
    compose."""
    await _make_ready(source)
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "ai_disabled": True,
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {"catalog_id": ENTRY_ID},
                },
            },
        )
    assert response.status_code == 422
    assert "connection" in response.text and "ai_disabled" in response.text
    assert SECRET not in response.text
    assert (await _rows_of(User)) == 0


async def test_a_gated_entry_without_acceptance_is_refused(
    source: FilesVendor,
    catalog: Path,
    chat: ChatVendor,
) -> None:
    """Review Focus 7: a ready, gated entry whose manifest records no
    acceptance refuses the activation's own refusal."""
    _stage_gated_install_without_acceptance(catalog)
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {"catalog_id": GATED_ENTRY_ID},
                },
            },
        )
        assert response.status_code == 422, response.text
        assert response.json()["detail"]["license_id"] == "test-terms"
    assert (await _rows_of(User)) == 0


async def test_provisioning_reprobes_a_ready_entry(
    source: FilesVendor, catalog: Path, chat: ChatVendor
) -> None:
    """Review Focus 2: the server re-proves the entry — a ready install
    whose graph cannot load fails the provisioning probe, and no row lands."""
    await _make_ready(source)
    (catalog / ENTRY_ID / "model.onnx").write_bytes(b"not a graph")
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {"catalog_id": ENTRY_ID},
                },
            },
        )
        assert response.status_code == 422, response.text
        assert isinstance(response.json()["detail"], str)
    assert (await _rows_of(User)) == 0
    assert (await _rows_of(LLMProvider)) == 0
    assert (await _rows_of(EmbeddingProfile)) == 0


async def test_a_failing_endpoint_probe_hides_sentinels(
    chat: ChatVendor,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Setup's endpoint probe carries a fixed safe sentence, never provider markers."""
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{marker_key} {marker_prose}"

    async def exploding_embed(
        self: object, texts: object, role: str = "passage"
    ) -> list[list[float]]:
        raise RuntimeError(marker)

    monkeypatch.setattr(OpenAICompatibleEmbeddingProvider, "embed", exploding_embed)
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {
                        "base_url": "http://127.0.0.1:9/v1",
                        "api_key": SECRET,
                        "model": "test-model",
                    },
                },
            },
        )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "the embedding endpoint failed the probe"
    assert marker_key not in response.text + caplog.text
    assert marker_prose not in response.text + caplog.text
    assert (await _rows_of(User)) == 0
    assert (await _rows_of(EmbeddingProfile)) == 0


async def test_a_failing_catalogue_probe_hides_sentinels(
    source: FilesVendor,
    chat: ChatVendor,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Setup's catalogue re-probe carries a fixed safe sentence, never markers."""
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{marker_key} {marker_prose}"
    await _make_ready(source)

    async def exploding_embed(
        self: object, texts: object, role: str = "passage"
    ) -> list[list[float]]:
        raise RuntimeError(marker)

    monkeypatch.setattr(onnx_embeddings.OnnxEmbeddingProvider, "embed", exploding_embed)
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {"catalog_id": ENTRY_ID},
                },
            },
        )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "the embedding model could not be probed"
    assert marker_key not in response.text + caplog.text
    assert marker_prose not in response.text + caplog.text
    assert (await _rows_of(User)) == 0
    assert (await _rows_of(EmbeddingProfile)) == 0


async def test_a_missing_key_store_is_the_503(
    source: FilesVendor, chat: ChatVendor, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Call 14: the probe cannot replace provisioning's own guard — no store,
    no rows, and the 503 names the remedy."""
    monkeypatch.delenv("NARRE_SECRET_KEY", raising=False)
    await _make_ready(source)
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {"catalog_id": ENTRY_ID},
                },
            },
        )
        assert response.status_code == 503, response.text
        assert "NARRE_SECRET_KEY" in response.json()["detail"]
    assert (await _rows_of(User)) == 0
    assert (await _rows_of(LLMProvider)) == 0
    assert (await _rows_of(EmbeddingProfile)) == 0


async def test_a_failed_commit_erases_the_stored_key(
    source: FilesVendor,
    chat: ChatVendor,
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review Focus 4: a failure after ``save_key`` rolls the transaction
    back and erases the stored key — no orphaned secret behind rows that
    never landed."""
    await _make_ready(source)

    async def dead_provision(*args: object, **kwargs: object) -> object:
        raise RuntimeError("the lane died mid-provision")

    monkeypatch.setattr("app.capabilities.setup.service.provision_catalog_profile", dead_provision)
    with pytest.raises(RuntimeError, match="the lane died mid-provision"):
        # The service re-raises after the rollback and the erase; the ASGI
        # transport carries the unhandled error to the test instead of a
        # 500 body — the outcome rows are what the face asserts.
        async with _client() as client:
            await client.post(
                "/api/setup",
                json={
                    "novel_title": "Der Nebel",
                    "connection": {
                        "llm": {
                            "kind": "openai-chat",
                            "base_url": chat.base_url,
                            "api_key": SECRET,
                            "model": "vendor-max",
                        },
                        "embedding": {"catalog_id": ENTRY_ID},
                    },
                },
            )

    assert memory_keyring.entries == {}  # the stored key is erased
    assert (await _rows_of(User)) == 0
    assert (await _rows_of(LLMProvider)) == 0
    assert (await _rows_of(ProviderProfile)) == 0
    assert (await _rows_of(EmbeddingProfile)) == 0
    assert (await _rows_of(Novel)) == 0


# Important 1's faces: the endpoint's carried key is probed, provisioned and
# erased — never dropped, never stored as plaintext.


async def test_the_endpoint_path_stores_a_carried_key(
    source: FilesVendor, embeddings: EmbeddingsVendor, chat: ChatVendor
) -> None:
    """A keyed endpoint profile carries the key through the two-tier store:
    the column holds the ciphertext, the tier produces the plaintext again."""
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {
                        "base_url": embeddings.base_url,
                        "api_key": SECRET,
                        "model": "test-model",
                    },
                },
            },
        )
        assert response.status_code == 201, response.text

    async with Session() as session:
        embedding = (
            (
                await session.execute(
                    select(EmbeddingProfile).where(EmbeddingProfile.user_id == LOCAL_USER_ID)
                )
            )
            .scalars()
            .one()
        )
        assert embedding.api_key != SECRET  # ciphertext in the column
        assert embedding.api_key_hint == SECRET[-4:]
        assert load_key(embedding.id, embedding.api_key) == SECRET


async def test_a_remote_keyed_endpoint_provisions_without_a_422(
    source: FilesVendor,
    chat: ChatVendor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A remote ``https://`` endpoint with a key is exactly the configuration
    the wizard sends: the probe is green (the wire stubbed — the contract
    under test is the key's passage, not the far host), the second gate
    passes with the carried key, and the profile stores it."""
    monkeypatch.setattr(
        "app.capabilities.setup.service.probe_endpoint",
        _green_endpoint_probe,
    )
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {
                        "base_url": "https://embeddings.vendor.example/v1",
                        "api_key": SECRET,
                        "model": "text-embedding-3-small",
                    },
                },
            },
        )
        assert response.status_code == 201, response.text

    async with Session() as session:
        embedding = (
            (
                await session.execute(
                    select(EmbeddingProfile).where(EmbeddingProfile.user_id == LOCAL_USER_ID)
                )
            )
            .scalars()
            .one()
        )
        assert embedding.base_url == "https://embeddings.vendor.example/v1"
        assert load_key(embedding.id, embedding.api_key) == SECRET


async def test_a_missing_embedding_key_store_is_the_503(
    source: FilesVendor,
    chat: ChatVendor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Call 14 covers both keys: a carried embedding key with no store
    answers the same 503 the language model's does — same input, same
    status, whatever the key family."""
    monkeypatch.delenv("NARRE_SECRET_KEY", raising=False)
    await _make_ready(source)
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "model": "vendor-max",
                    },
                    "embedding": {
                        "base_url": "http://127.0.0.1:9/v1",
                        "api_key": SECRET,
                        "model": "test-model",
                    },
                },
            },
        )
        assert response.status_code == 503, response.text
        assert "NARRE_SECRET_KEY" in response.json()["detail"]
    assert (await _rows_of(User)) == 0
    assert (await _rows_of(EmbeddingProfile)) == 0


async def test_a_failed_commit_erases_both_stored_keys(
    source: FilesVendor,
    embeddings: EmbeddingsVendor,
    chat: ChatVendor,
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The endpoint branch's key joins the failed-commit erasure beside the
    provider's: both stored keys are erased, no row lands."""
    await _make_ready(source)

    async def dead_commit(self: AsyncSession) -> None:
        raise RuntimeError("the commit died after both keys were stored")

    monkeypatch.setattr(AsyncSession, "commit", dead_commit)
    async with _client() as client:
        with pytest.raises(RuntimeError, match="the commit died"):
            await client.post(
                "/api/setup",
                json={
                    "novel_title": "Der Nebel",
                    "connection": {
                        "llm": {
                            "kind": "openai-chat",
                            "base_url": chat.base_url,
                            "api_key": SECRET,
                            "model": "vendor-max",
                        },
                        "embedding": {
                            "base_url": embeddings.base_url,
                            "api_key": SECRET,
                            "model": "test-model",
                        },
                    },
                },
            )

    assert memory_keyring.entries == {}  # both keys erased
    assert (await _rows_of(User)) == 0
    assert (await _rows_of(LLMProvider)) == 0
    assert (await _rows_of(EmbeddingProfile)) == 0


async def test_a_store_failure_after_the_keychain_write_erases_both_new_keys(
    embeddings: EmbeddingsVendor,
    chat: ChatVendor,
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.capabilities.setup.service import store_key as real_store

    def store_then_fail(profile_id: UUID, plaintext: str) -> tuple[str, str | None]:
        real_store(profile_id, plaintext)
        raise RuntimeError("the store died after writing")

    monkeypatch.setattr("app.capabilities.setup.service.store_key", store_then_fail)
    llm = {"kind": "openai-chat", "base_url": chat.base_url, "api_key": SECRET, "model": "m"}
    embedding = {"base_url": embeddings.base_url, "api_key": SECRET, "model": "m"}
    body = {"novel_title": "N", "connection": {"llm": llm, "embedding": embedding}}
    async with _client() as client:
        with pytest.raises(RuntimeError) as raised:
            await client.post("/api/setup", json=body)
    assert memory_keyring.entries == {} and "store died after writing" in str(raised.value)


# HeyDeer 079dde64: derived display names are bounded to the name column —
# the model string itself never is.


async def test_long_derived_names_are_bounded_and_the_model_stays_whole(
    source: FilesVendor, chat: ChatVendor
) -> None:
    """A 200-character model identifier with no name provisions: the derived
    display names are truncated to the column's width while the full model
    string reaches the adapter and lands whole on the profile."""
    long_model = "m" * 200
    await _make_ready(source)
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": long_model,
                    },
                    "embedding": {"catalog_id": ENTRY_ID},
                },
            },
        )
        assert response.status_code == 201, response.text

    # The adapter ran with the full identifier — the vendor saw it whole.
    assert chat.received[-1]["body"]["model"] == long_model
    async with Session() as session:
        provider = (
            (await session.execute(select(LLMProvider).where(LLMProvider.user_id == LOCAL_USER_ID)))
            .scalars()
            .one()
        )
        assert provider.name == long_model[:120]  # the derived name, bounded
        profile = (
            (
                await session.execute(
                    select(ProviderProfile).where(ProviderProfile.user_id == LOCAL_USER_ID)
                )
            )
            .scalars()
            .one()
        )
        assert profile.name == long_model[:120]  # bounded too…
        assert profile.model == long_model  # …the model string never is
        assert len(provider.name) <= 120 and len(profile.name) <= 120


async def test_the_endpoint_name_fallback_is_bounded_too(
    source: FilesVendor, embeddings: EmbeddingsVendor, chat: ChatVendor
) -> None:
    """The embedding branch's ``model`` fallback is bounded the same way."""
    long_model = "e" * 200
    async with _client() as client:
        response = await client.post(
            "/api/setup",
            json={
                "novel_title": "Der Nebel",
                "connection": {
                    "llm": {
                        "kind": "openai-chat",
                        "base_url": chat.base_url,
                        "api_key": SECRET,
                        "model": "vendor-max",
                    },
                    "embedding": {
                        "base_url": embeddings.base_url,
                        "model": long_model,
                    },
                },
            },
        )
        assert response.status_code == 201, response.text

    async with Session() as session:
        embedding = (
            (
                await session.execute(
                    select(EmbeddingProfile).where(EmbeddingProfile.user_id == LOCAL_USER_ID)
                )
            )
            .scalars()
            .one()
        )
        assert embedding.name == long_model[:120]
        assert embedding.model == long_model  # the endpoint embeds the whole string


# HeyDeer 61defc88: the concurrent-setup loser is the named 409, not a 500 —
# and an unrelated database failure keeps its own error.


async def test_a_concurrent_setup_answers_409_not_500(
    source: FilesVendor, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two overlapping setups both pass ``is_complete()``; the loser's
    fixed-id insert dies on the primary key — which is the instance saying
    it is already set up (the 409), not an unhandled 500."""
    from app.capabilities.setup.service import SetupService

    async def lying_is_complete(self: SetupService) -> bool:
        # The concurrent winner commits its user while this loser is past
        # its own check.
        await seed_user(LOCAL_USER_ID)
        return False

    monkeypatch.setattr(SetupService, "is_complete", lying_is_complete)
    async with _client() as client:
        response = await client.post(
            "/api/setup", json={"novel_title": "Der Nebel", "ai_disabled": True}
        )
        assert response.status_code == 409, response.text
        assert response.json()["detail"] == "setup already complete"

    async with Session() as session:
        assert await session.get(User, LOCAL_USER_ID) is not None  # the winner's row stands
        assert (await _rows_of(Novel)) == 0  # the loser wrote nothing


async def test_an_unrelated_database_failure_is_not_masked(
    source: FilesVendor, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The narrow catch names the race only: a different database failure at
    the user's flush surfaces as itself, never dressed as setup-already-complete."""
    from sqlalchemy.ext.asyncio import AsyncSession

    async def dead_flush(self: AsyncSession) -> None:
        from sqlalchemy.exc import IntegrityError

        raise IntegrityError(
            "insert or update on table users violates some other constraint",
            None,
            Exception("some_other_constraint"),
        )

    monkeypatch.setattr(AsyncSession, "flush", dead_flush)
    with pytest.raises(IntegrityError, match="some other constraint"):
        async with _client() as client:
            await client.post("/api/setup", json={"novel_title": "Der Nebel", "ai_disabled": True})
    assert (await _rows_of(User)) == 0
