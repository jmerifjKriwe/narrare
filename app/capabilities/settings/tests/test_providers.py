"""The provider surface: CRUD, masked keys, the gate, the delete guard.

The provider row is the endpoint a model names instead of repeating: the base
URL, the vendor, the key. Everything these tests pin follows from the key
being the one secret the row holds — no response carries the full key
(the create included), every answer shows the mask, the stored column is
ciphertext — plus the half-configuration gate that refuses a provider which
could never answer, and the delete guard that names the models still pointed
at the provider instead of a count.
"""

import asyncio
import logging
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import keyring
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError
from sqlalchemy import func, select, text

from app.api.main import app
from app.capabilities.settings import providers_service
from app.capabilities.settings.providers_service import ProviderService
from app.capabilities.settings.router import router as settings_router
from app.capabilities.settings.schemas import ProviderCreate, ProviderUpdate
from app.kernel.auth import LOCAL_USER_ID, current_user_id
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.llm.anthropic_messages import ANTHROPIC_VERSION
from app.kernel.llm.catalog import load_catalog, snapshot_date, vendor_models
from app.kernel.llm.models import LlmAttemptKey, LLMProvider, LlmUsageDaily, ProviderProfile
from app.kernel.llm.presets import PRESETS
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.network import is_private_endpoint, is_strict_private_endpoint
from app.kernel.secrets import load_key
from app.kernel.testing.vendor import chat_vendor, list_vendor, messages_vendor
from app.kernel.tests.vendor_server import vendor_server

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

    from fastapi.routing import APIRoute

pytestmark = pytest.mark.timeout(30)

SECRET = "sk-test-secret"
NEW_PROVIDER_KEY = "sk-test-neu-9876"
REMOTE = "https://api.vendor.example/v1"
LOCAL = "http://127.0.0.1:9/v1"
LAN_IP = "http://192.168.1.42:8080/v1"
LAN_NAME = "http://ollama.lan:11434/v1"

OTHER = uuid4()


@pytest.fixture(autouse=True)
def fernet_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Fernet tier: every test stores keys as ciphertext, never a keychain."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """An HTTP client that drives the real application through ASGI."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        yield client


@pytest.fixture
async def seeded_model() -> ProviderProfile:
    """A provider with one model pointed at it, seeded straight into the tables.

    Written the way the surface stores the pair: one provider, its model
    carrying the pointer and the model name (the routes do the same since
    the model write gate landed).
    """
    async with Session() as session:
        providers = ProviderRepository(session, LOCAL_USER_ID)
        provider = await providers.create(name="Vendor", kind="openai-chat", base_url=REMOTE)
        profiles = ProfileRepository(session, LOCAL_USER_ID)
        model = await profiles.create(name="GLM", provider_id=provider.id, model="GLM")
        await session.commit()
    return model


async def _create(
    client: AsyncClient, name: str = "Vendor", **overrides: object
) -> dict[str, object]:
    """Create one local openai-chat provider through the API, requiring the 201."""
    payload: dict[str, object] = {
        "name": name,
        "kind": "openai-chat",
        "base_url": "http://127.0.0.1:9/v1",
        "api_key": SECRET,
    }
    payload.update(overrides)
    response = await client.post("/api/settings/providers", json=payload)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _stored(provider_id: object, *columns: str) -> tuple[object, ...]:
    """The provider's stored columns, fresh from the table."""
    async with Session() as session:
        provider = await session.get(LLMProvider, provider_id)  # pyright: ignore[reportArgumentType]
    assert provider is not None
    return tuple(getattr(provider, column) for column in columns)


async def test_a_remote_provider_without_a_key_is_refused(client: AsyncClient) -> None:
    """The gate: a remote endpoint without a key could never answer."""
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Vendor",
            "kind": "openai-chat",
            "base_url": "https://api.vendor.example/v1",
        },
    )
    assert response.status_code == 422
    assert "api_key" in response.text


async def test_a_provider_with_models_cannot_be_deleted(
    client: AsyncClient, seeded_model: ProviderProfile
) -> None:
    """The delete guard names the models, not a count."""
    response = await client.delete(f"/api/settings/providers/{seeded_model.provider_id}")
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "provider-has-models"
    assert detail["models"] == ["GLM"]  # names the model, not a count


async def test_create_never_returns_the_key_and_masks_every_read_after(
    client: AsyncClient,
) -> None:
    """No response carries the plaintext: the create answers the mask like
    every read, and the stored column stays ciphertext."""
    created = await _create(client)
    provider_id = created["id"]
    assert "api_key" not in created  # never on the wire, not even once
    assert created["api_key_mask"] == "sk-…cret"

    listed = (await client.get("/api/settings/providers")).json()
    assert listed[0]["api_key_mask"] == "sk-…cret"
    assert "api_key" not in listed[0]

    renamed = await client.patch(f"/api/settings/providers/{provider_id}", json={"name": "Renamed"})
    assert renamed.status_code == 200
    assert renamed.json()["api_key_mask"] == "sk-…cret"
    assert "api_key" not in renamed.json()

    # The stored column is ciphertext: the plaintext never touches the table.
    (column, hint) = await _stored(provider_id, "api_key", "api_key_hint")
    assert column != SECRET
    assert SECRET not in str(column)
    assert hint == "cret"


async def test_the_list_is_ordered_by_name(client: AsyncClient) -> None:
    """``ordered`` is by name: the list's order does not follow insertion."""
    await _create(client, "Beta")
    await _create(client, "Alpha")
    listed = (await client.get("/api/settings/providers")).json()
    assert [provider["name"] for provider in listed] == ["Alpha", "Beta"]


async def test_an_update_stores_the_normalized_base_url(client: AsyncClient) -> None:
    """The gate computes a stripped endpoint; the row stores that spelling.

    The create strips a trailing slash before it gates; an update that kept
    the payload's raw form would store an endpoint the key tier and the
    locality tier read differently than the gate vetted.
    """
    provider = await _create(client, "Schrägstrich")
    response = await client.patch(
        f"/api/settings/providers/{provider['id']}",
        json={"base_url": "http://127.0.0.1:9/v1///"},
    )
    assert response.status_code == 200, response.text
    stored = (await client.get("/api/settings/providers")).json()[0]
    assert stored["base_url"] == "http://127.0.0.1:9/v1"


async def test_replacing_the_key_updates_the_mask_and_the_old_key_stops_loading(
    client: AsyncClient,
) -> None:
    """A PATCH with a new key stores the new one; the old plaintext is gone.

    Replacement, not addition: the column names one key, so after the patch
    the tier produces the new plaintext and could not produce the old even
    if something still held it.
    """
    provider = await _create(client)
    provider_id = UUID(str(provider["id"]))
    (before, _hint_before) = await _stored(provider_id, "api_key", "api_key_hint")
    assert load_key(provider_id, str(before)) == SECRET

    replaced = await client.patch(
        f"/api/settings/providers/{provider_id}", json={"api_key": "sk-second-key"}
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["api_key_mask"] == "sk-…-key"  # the new key's last four

    (column, hint) = await _stored(provider_id, "api_key", "api_key_hint")
    assert load_key(provider_id, str(column)) == "sk-second-key"
    assert column != before
    assert hint == "-key"


async def test_another_users_provider_is_invisible_and_untouchable(
    client: AsyncClient,
) -> None:
    """The surface is user-scoped: another user's provider is 404 everywhere.

    The reads never list it, and a patch, a delete or a discovery against it
    names no row — the same not-found a missing id gets, so the answer does
    not leak that the id exists for someone else.
    """
    await seed_user(OTHER)
    async with Session() as session:
        theirs = await ProviderRepository(session, OTHER).create(
            name="Their vendor", kind="openai-chat", base_url=REMOTE, api_key="their-key"
        )
        await session.commit()

    listed = (await client.get("/api/settings/providers")).json()
    assert all(provider["id"] != str(theirs.id) for provider in listed)

    for method, path in (
        ("PATCH", f"/api/settings/providers/{theirs.id}"),
        ("DELETE", f"/api/settings/providers/{theirs.id}"),
        ("GET", f"/api/settings/providers/{theirs.id}/models"),
    ):
        response = await client.request(method, path, json={"name": "Stolen"})
        assert response.status_code == 404, (method, response.text)
        assert response.json()["detail"] == "provider not found"


async def test_an_update_renames_the_provider(client: AsyncClient) -> None:
    """The name is a patchable column: a rename lands and stays on reads.

    The patch loop must carry the name like any other column — a 200 that
    silently kept the old one passed here once, and only the E2E's rename
    step caught it.
    """
    provider = await _create(client, "Alter Name")
    response = await client.patch(
        f"/api/settings/providers/{provider['id']}", json={"name": "Neuer Name"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "Neuer Name"
    stored = (await client.get("/api/settings/providers")).json()[0]
    assert stored["name"] == "Neuer Name"


async def test_a_patch_sets_every_column_the_schema_can_patch(client: AsyncClient) -> None:
    """Every column ``ProviderUpdate`` can patch survives one full patch.

    The update's copy list is hand-written, so a column added to the schema
    and missed there is silently not patched — this exact class bit twice in
    one wave (a base URL normalization, a dropped name). The patch below
    names every schema field, so the first assert fails when a field joins
    the schema without joining this table — and the stored row at the end
    fails when it joins this table without joining the service's copy list.
    """
    provider = await _create(client, "Vorher", base_url=REMOTE)
    patch = {
        "name": "Nachher",
        "base_url": "https://other.vendor.example/v2/",
        "models_url": "https://other.vendor.example/v2/models",
        "vendor": "other",
        "api_key": "sk-ersatz-key-42",
    }
    assert set(patch) == set(ProviderUpdate.model_fields)

    response = await client.patch(f"/api/settings/providers/{provider['id']}", json=patch)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == patch["name"]
    assert body["base_url"] == "https://other.vendor.example/v2"  # the stored normalization
    assert body["models_url"] == patch["models_url"]
    assert body["vendor"] == patch["vendor"]
    assert body["api_key_mask"] == "sk-…y-42"  # the new key's last four

    # The row itself carries every patched column — the plaintext key by
    # loading from its column, the rest at the spelling the row stores.
    provider_id = UUID(str(provider["id"]))
    (column, hint) = await _stored(provider_id, "api_key", "api_key_hint")
    assert load_key(provider_id, str(column)) == patch["api_key"]
    assert hint == "y-42"
    plain = sorted(set(patch) - {"api_key"})
    stored = dict(zip(plain, await _stored(provider_id, *plain), strict=True))
    assert stored == {
        "base_url": "https://other.vendor.example/v2",  # the gate's stripped form
        "models_url": "https://other.vendor.example/v2/models",
        "name": "Nachher",
        "vendor": "other",
    }


async def test_an_update_with_an_empty_key_keeps_the_stored_one(client: AsyncClient) -> None:
    """An empty ``api_key`` in an update means "keep the stored key", not "clear"."""
    provider = await _create(client)
    provider_id = provider["id"]
    before = await _stored(provider_id, "api_key")

    for payload in ({"name": "Umbenannt"}, {"api_key": ""}, {"api_key": None}):
        response = await client.patch(f"/api/settings/providers/{provider_id}", json=payload)
        assert response.status_code == 200, response.text
        assert response.json()["api_key_mask"] == "sk-…cret"

    assert await _stored(provider_id, "api_key") == before


async def test_deleting_a_provider_without_models_removes_the_row(client: AsyncClient) -> None:
    """A provider nothing points at deletes; the list is empty afterwards."""
    provider = await _create(client)
    deleted = await client.delete(f"/api/settings/providers/{provider['id']}")
    assert deleted.status_code == 204
    assert (await client.get("/api/settings/providers")).json() == []


async def test_a_refused_delete_never_touches_the_keychain(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The erase runs after the delete's flush, never before it.

    The erase is the one non-transactional side effect: run before the
    RESTRICT refusal, it would leave a live provider whose key is gone —
    the hint intact, every later call a 503, the only recovery a re-typed
    key. The suite's keyring-off tier makes the erase a no-op, so the
    order is pinned with a spy: the refused delete never erases, the
    stored key still loads from its column, and a delete that really goes
    through still erases.
    """
    erased: list[UUID] = []

    def _spy_erase(provider_id: UUID) -> None:
        erased.append(provider_id)

    monkeypatch.setattr(providers_service, "erase_key", _spy_erase)

    provider = await _create(client)
    stranger = uuid4()
    async with Session() as session:
        await session.execute(
            text("INSERT INTO users (id, created_at) VALUES (:id, now())"), {"id": stranger}
        )
        await session.execute(
            text(
                "INSERT INTO provider_profiles (id, user_id, name, provider_id, is_default,"
                " created_at, updated_at)"
                " VALUES (:id, :user_id, 'Fremd', :provider_id, false, now(), now())"
            ),
            {"id": uuid4(), "user_id": stranger, "provider_id": provider["id"]},
        )
        await session.commit()

    refused = await client.delete(f"/api/settings/providers/{provider['id']}")
    assert refused.status_code == 409, refused.text
    # The keychain never heard of the refusal: no erase ran.
    assert erased == []
    # The stored key still loads from its column — the tier's own read.
    [column] = await _stored(provider["id"], "api_key")
    assert load_key(UUID(str(provider["id"])), str(column)) == SECRET

    # The pointer goes, the delete goes through — and erases, as before.
    async with Session() as session:
        await session.execute(
            text("DELETE FROM provider_profiles WHERE user_id = :user"), {"user": stranger}
        )
        await session.commit()
    deleted = await client.delete(f"/api/settings/providers/{provider['id']}")
    assert deleted.status_code == 204
    assert erased == [UUID(str(provider["id"]))]


async def test_a_failed_erase_stops_the_delete_and_the_row_stays_listed(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A key-store failure at the erase aborts the delete: 503, row intact.

    What the pin forces is the erase before the commit: a key store that
    fails at the erase must leave the provider standing — still listed, its
    key still loading from its column, the session never committed — and
    the 503 is the router's mapping of the named key-store refusal. Moving
    ``erase_key`` after the commit fails here. The rest of the order is not
    this test's: an erase moved before the flush would pass, and
    guard-before-erase rests on the sibling test that refuses a delete
    whose provider still has models.
    """
    marker_key, marker_prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    marker = f"{marker_key} {marker_prose}"

    def broken_erase(provider_id: UUID) -> None:
        raise KeyringError(marker)

    monkeypatch.setattr(providers_service, "erase_key", broken_erase)
    provider = await _create(client)

    refused = await client.delete(f"/api/settings/providers/{provider['id']}")
    assert refused.status_code == 503
    assert refused.json()["detail"] == "the key store failed while erasing"
    assert marker_key not in refused.text + caplog.text
    assert marker_prose not in refused.text + caplog.text

    listed = (await client.get("/api/settings/providers")).json()
    assert [entry["name"] for entry in listed] == [provider["name"]]
    # The stored key is intact: nothing was erased behind a refused delete.
    provider_id = UUID(str(provider["id"]))
    [column] = await _stored(provider_id, "api_key")
    assert load_key(provider_id, str(column)) == SECRET


async def test_a_delete_the_guard_cannot_see_still_refuses_as_a_409(
    client: AsyncClient,
) -> None:
    """The RESTRICT backstop: a model pointer the guard cannot see refuses too.

    The delete guard counts the *user's* models; a model row of another
    user pointing at this provider — unstoreable through the write gate,
    which is why only a direct insert can plant it — is invisible to that
    count. The FK's RESTRICT is the atomic backstop: the delete dies at the
    database and the route answers the same 409 the guard gives. Before the
    backstop this delete was a 204 that cascaded the stranger's model away.
    """
    provider = await _create(client)
    stranger = uuid4()
    async with Session() as session:
        await session.execute(
            text("INSERT INTO users (id, created_at) VALUES (:id, now())"), {"id": stranger}
        )
        await session.execute(
            text(
                "INSERT INTO provider_profiles (id, user_id, name, provider_id, is_default,"
                " created_at, updated_at)"
                " VALUES (:id, :user_id, 'Fremd', :provider_id, false, now(), now())"
            ),
            {"id": uuid4(), "user_id": stranger, "provider_id": provider["id"]},
        )
        await session.commit()

    refused = await client.delete(f"/api/settings/providers/{provider['id']}")

    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    assert detail["code"] == "provider-has-models"
    assert "models" not in detail  # the guard could not see them, so it names none
    # The pointer is intact: nothing cascaded away behind the refusal.
    async with Session() as session:
        still_there = await session.scalar(
            text("SELECT count(*) FROM provider_profiles WHERE user_id = :user"),
            {"user": stranger},
        )
    assert still_there == 1


async def test_a_half_configured_provider_is_refused_with_named_fields(
    client: AsyncClient,
) -> None:
    """A remote-kind provider needs a base URL — the row is the endpoint."""
    no_base_url = await client.post(
        "/api/settings/providers", json={"name": "Ohne Ziel", "kind": "openai-chat"}
    )
    assert no_base_url.status_code == 422
    assert "base_url" in no_base_url.text

    no_base_url_anthropic = await client.post(
        "/api/settings/providers", json={"name": "Ohne Ziel", "kind": "anthropic"}
    )
    assert no_base_url_anthropic.status_code == 422
    assert "base_url" in no_base_url_anthropic.text

    unknown_kind = await client.post(
        "/api/settings/providers", json={"name": "Art", "kind": "mistral"}
    )
    assert unknown_kind.status_code == 422
    assert "kind" in unknown_kind.text

    # Nothing half-configured was stored.
    assert (await client.get("/api/settings/providers")).json() == []


async def test_the_missing_field_sentence_is_unchanged(client: AsyncClient) -> None:
    """The field-is-absent wording stays byte-identical; only the cleartext case differs."""
    no_base_url = await client.post(
        "/api/settings/providers",
        json={"name": "Ohne Ziel", "kind": "openai-chat"},
    )
    assert no_base_url.status_code == 422
    assert no_base_url.json()["detail"] == [
        {
            "loc": ["body", "base_url"],
            "msg": (
                "a half-configured openai-chat provider is refused; missing or unusable: base_url"
            ),
            "type": "value_error",
        }
    ]

    no_key = await client.post(
        "/api/settings/providers",
        json={"name": "Ohne Schlüssel", "kind": "openai-chat", "base_url": REMOTE},
    )
    assert no_key.status_code == 422
    assert no_key.json()["detail"] == [
        {
            "loc": ["body", "api_key"],
            "msg": (
                "a half-configured openai-chat provider is refused; missing or unusable: api_key"
            ),
            "type": "value_error",
        }
    ]


async def test_an_anthropic_provider_is_gated_like_openai_chat(client: AsyncClient) -> None:
    """The second remote kind: remote needs a key, and https when a key travels."""
    keyless_remote = await client.post(
        "/api/settings/providers",
        json={
            "name": "Ohne Schlüssel",
            "kind": "anthropic",
            "base_url": "https://api.anthropic.com/v1",
        },
    )
    assert keyless_remote.status_code == 422
    assert "api_key" in keyless_remote.text

    cleartext = await client.post(
        "/api/settings/providers",
        json={
            "name": "Klar",
            "kind": "anthropic",
            "base_url": "http://api.vendor.example",
            "api_key": SECRET,
        },
    )
    assert cleartext.status_code == 422
    assert "base_url" in cleartext.text

    # The secure twin saves, so the refusals were the key's and the scheme's,
    # not the kind's or the remote host's.
    secure = await client.post(
        "/api/settings/providers",
        json={
            "name": "Sicher",
            "kind": "anthropic",
            "base_url": "https://api.anthropic.com/v1",
            "api_key": SECRET,
        },
    )
    assert secure.status_code == 201, secure.text
    assert secure.json()["base_url"] == "https://api.anthropic.com/v1"


async def test_a_local_anthropic_endpoint_still_needs_no_key(client: AsyncClient) -> None:
    """Loopback plainly serves without a key, on the anthropic kind too."""
    response = await client.post(
        "/api/settings/providers",
        json={"name": "Lokal ohne Schlüssel", "kind": "anthropic", "base_url": LOCAL},
    )
    assert response.status_code == 201, response.text


async def test_a_remote_http_endpoint_carrying_a_key_is_refused(client: AsyncClient) -> None:
    """A key would cross the network in cleartext: the gate refuses the URL."""
    clear = await client.post(
        "/api/settings/providers",
        json={
            "name": "Klar",
            "kind": "openai-chat",
            "base_url": "http://api.vendor.example/v1",
            "api_key": SECRET,
        },
    )
    assert clear.status_code == 422
    assert "base_url" in clear.text
    assert (await client.get("/api/settings/providers")).json() == []

    # The secure twin saves, so the refusal is the scheme's, not the remote host's.
    secure = await client.post(
        "/api/settings/providers",
        json={"name": "Sicher", "kind": "openai-chat", "base_url": REMOTE, "api_key": SECRET},
    )
    assert secure.status_code == 201, secure.text


async def test_a_private_network_endpoint_accepts_cleartext_http_with_a_key(
    client: AsyncClient,
) -> None:
    """A homelab endpoint on the LAN is a private target: http is allowed."""
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Homelab",
            "kind": "openai-chat",
            "base_url": LAN_IP,
            "api_key": SECRET,
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["base_url"] == LAN_IP


async def test_a_suffix_named_cleartext_endpoint_with_a_key_is_refused(
    client: AsyncClient,
) -> None:
    """A ``.lan`` name is no private proof once a key would ride cleartext."""
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Ollama",
            "kind": "openai-chat",
            "base_url": LAN_NAME,
            "api_key": SECRET,
        },
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "base_url"]]
    assert detail[0]["type"] == "value_error.cleartext_refused"


async def test_a_short_key_reads_as_a_presence_only_mask(client: AsyncClient) -> None:
    """A hint shorter than four characters *is* the key: the mask shows
    presence only, on the create answer and every later read."""
    response = await client.post(
        "/api/settings/providers",
        json={"name": "Kurz", "kind": "openai-chat", "base_url": REMOTE, "api_key": "ab1"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["api_key_mask"] == "sk-…"
    listed = (await client.get("/api/settings/providers")).json()
    assert listed[0]["api_key_mask"] == "sk-…"


async def test_discovery_refuses_a_keyed_suffix_named_stored_base_url(
    client: AsyncClient,
) -> None:
    """A legacy saved keyed suffix endpoint: discovery refuses by name
    instead of asking it anonymously and failing unnamed downstream."""
    created = await _create(client)
    async with Session() as session:
        provider = await session.get(LLMProvider, created["id"])
        assert provider is not None
        provider.base_url = LAN_NAME
        await session.commit()
    response = await client.get(f"/api/settings/providers/{created['id']}/models")
    assert response.status_code == 409, response.text
    assert "cleartext" in response.text


async def test_patching_to_a_suffix_named_cleartext_base_url_with_the_stored_key_is_refused(
    client: AsyncClient,
) -> None:
    """The stored key rides the patch's gate: redirecting it to a ``.lan``
    http endpoint is the cleartext refusal, no key in the payload needed."""
    created = await _create(client)
    response = await client.patch(
        f"/api/settings/providers/{created['id']}", json={"base_url": LAN_NAME}
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "base_url"]]
    assert detail[0]["type"] == "value_error.cleartext_refused"


async def test_adding_a_key_to_a_keyless_provider_keeps_vetting_its_stored_models_url(
    client: AsyncClient,
) -> None:
    """A keyless local provider may name a ``.lan`` models_url; adding a key
    re-vets the *stored* models_url, not just the payload's."""
    created = await client.post(
        "/api/settings/providers",
        json={
            "name": "Lokal",
            "kind": "openai-chat",
            "base_url": LOCAL,
            "models_url": "http://lists.vendor.lan/v1/models",
        },
    )
    assert created.status_code == 201, created.text
    response = await client.patch(
        f"/api/settings/providers/{created.json()['id']}", json={"api_key": SECRET}
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "models_url"]]
    assert detail[0]["type"] == "value_error.cleartext_refused"


@pytest.mark.parametrize(
    ("host", "private"),
    [
        ("10.1.2.3", True),
        ("172.15.0.1", False),
        ("172.16.0.1", True),
        ("172.31.255.255", True),
        ("172.32.0.1", False),
        ("192.168.1.42", True),
        ("127.0.0.1", True),
        ("127.255.255.255", True),
        ("169.254.1.1", True),
        ("169.255.0.1", False),
        ("8.8.8.8", False),
        ("::1", True),
        ("fc00::1", True),
        ("fe80::1", True),
        ("2001:db8::1", False),
        ("::ffff:192.168.1.1", True),
        ("::ffff:c0a8:0101", True),
        ("::ffff:8.8.8.8", False),
        ("ollama.lan", True),
        ("host.local", True),
        ("db.internal", True),
        ("printer.home.arpa", True),
        ("OLLAMA.LAN", True),
        ("host.lan.", True),
        ("local", True),
        ("lan", True),
        ("home.arpa", True),
        ("notlan", False),
        ("foo.lanx", False),
        ("lan.example.com", False),
        ("evil.local.example.com", False),
        ("", False),
        (None, False),
    ],
)
def test_the_private_target_check_reads_literals_and_name_suffixes(
    host: str | None, private: bool
) -> None:
    """The definition is explicit: these blocks and endings, nothing resolved."""
    assert is_private_endpoint(host) is private


@pytest.mark.parametrize(
    ("host", "private"),
    [
        ("192.168.1.42", True),
        ("127.0.0.1", True),
        ("::1", True),
        ("::ffff:192.168.1.1", True),
        ("localhost", True),
        ("host.docker.internal", True),
        ("ollama.lan", False),
        ("db.internal", False),
        ("printer.home.arpa", False),
        ("local", False),
        ("8.8.8.8", False),
        ("foo.localhost", False),
        ("", False),
        (None, False),
    ],
)
def test_the_strict_private_check_reads_literals_and_exact_local_names(
    host: str | None, private: bool
) -> None:
    """The key-bearing rule: literals and exact local names only, never a suffix."""
    assert is_strict_private_endpoint(host) is private


async def test_a_public_cleartext_endpoint_names_the_cleartext_reason(
    client: AsyncClient,
) -> None:
    """A public http endpoint is still refused, and the message says why."""
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Klar",
            "kind": "openai-chat",
            "base_url": "http://api.vendor.example/v1",
            "api_key": SECRET,
        },
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "base_url"]]
    assert detail[0]["type"] == "value_error.cleartext_refused"
    message = detail[0]["msg"]
    assert "cleartext" in message
    assert "https" in message
    assert "API key" in message  # a key is present, so the message names it
    assert "missing" not in message
    assert "unusable: base_url" not in message
    assert (await client.get("/api/settings/providers")).json() == []

    # The public host itself is fine over https: only the scheme is refused.
    secure = await client.post(
        "/api/settings/providers",
        json={"name": "Sicher", "kind": "openai-chat", "base_url": REMOTE, "api_key": SECRET},
    )
    assert secure.status_code == 201, secure.text


async def test_a_keyless_public_cleartext_endpoint_names_no_key(client: AsyncClient) -> None:
    """Without a key there is no credential to lose; the message must not claim one."""
    response = await client.post(
        "/api/settings/providers",
        json={"name": "Klar", "kind": "openai-chat", "base_url": "http://api.vendor.example/v1"},
    )
    assert response.status_code == 422
    by_field = {entry["loc"][-1]: entry["msg"] for entry in response.json()["detail"]}
    type_by_field = {entry["loc"][-1]: entry["type"] for entry in response.json()["detail"]}
    assert set(by_field) == {"api_key", "base_url"}
    assert type_by_field == {
        "api_key": "value_error",
        "base_url": "value_error.cleartext_refused",
    }
    assert by_field["api_key"] == (
        "a half-configured openai-chat provider is refused; missing or unusable: api_key"
    )
    assert "cleartext" in by_field["base_url"]
    assert "https" in by_field["base_url"]
    assert "API key" not in by_field["base_url"]


async def test_a_keyless_lan_name_provider_still_needs_a_key(client: AsyncClient) -> None:
    """The name form is exempt from only the scheme rule, exactly as the IP form."""
    response = await client.post(
        "/api/settings/providers",
        json={"name": "Ollama", "kind": "openai-chat", "base_url": LAN_NAME},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "api_key"]]
    assert "missing or unusable: api_key" in detail[0]["msg"]


async def test_a_keyless_lan_http_provider_still_needs_a_key(client: AsyncClient) -> None:
    """The private-target exemption lifts the scheme rule, never the key rule."""
    response = await client.post(
        "/api/settings/providers",
        json={"name": "Ohne Schlüssel", "kind": "openai-chat", "base_url": LAN_IP},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    # The cleartext endpoint is allowed now; only the missing key is named.
    assert [entry["loc"] for entry in detail] == [["body", "api_key"]]
    assert "missing or unusable: api_key" in detail[0]["msg"]


async def test_a_bare_endpoint_without_scheme_is_refused(client: AsyncClient) -> None:
    """``not-a-url`` has no host, so it counts as remote and never as https."""
    response = await client.post(
        "/api/settings/providers",
        json={"name": "Kaputt", "kind": "openai-chat", "base_url": "not-a-url"},
    )
    assert response.status_code == 422
    assert "base_url" in response.text


@pytest.mark.parametrize(
    "endpoint",
    [
        "https:/192.168.1.20:8080/v1",
        "https:host",
        "HTTPS:HOST",
        "http:/host",
        "https://",  # the old startswith accepted this one: tightened on purpose
    ],
)
async def test_an_endpoint_without_a_host_is_refused_as_base_url(
    client: AsyncClient, endpoint: str
) -> None:
    """A scheme alone is not an endpoint; broken config never reaches a call.

    The old ``startswith("https://")`` refused the slash-less forms, and the
    first https check after the private-target change let them through with an
    empty host. The authority is part of what the gate vets now, so every form
    is a missing-field refusal with the unchanged sentence. ``https://`` was
    accepted before (it starts with the prefix); pinning it as refused is the
    deliberate tightening, because the stored row could never answer.
    """
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Ohne Host",
            "kind": "openai-chat",
            "base_url": endpoint,
            "api_key": SECRET,
        },
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "base_url"]]
    assert detail[0]["msg"] == (
        "a half-configured openai-chat provider is refused; missing or unusable: base_url"
    )
    assert (await client.get("/api/settings/providers")).json() == []


async def test_a_base_url_with_an_unusable_port_is_refused(client: AsyncClient) -> None:
    """A port ``httpx`` cannot read is an endpoint no fetch could speak to.

    ``https://example.com:abc/v1`` parses for nobody: the locality read
    treats it as remote, and the shape refusal lands on the field as the
    shared missing-or-unusable sentence — never a crash of the save.
    """
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Falscher Port",
            "kind": "openai-chat",
            "base_url": "https://example.com:abc/v1",
            "api_key": SECRET,
        },
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "base_url"]]
    assert detail[0]["type"] == "value_error"
    assert detail[0]["msg"] == (
        "a half-configured openai-chat provider is refused; missing or unusable: base_url"
    )
    assert (await client.get("/api/settings/providers")).json() == []


async def test_create_refuses_a_cleartext_remote_models_url(client: AsyncClient) -> None:
    """A list URL over public http is refused at create, like a cleartext base URL.

    The stored key would ride the discovery request to that list URL; the
    gate vets the second URL under the same endpoint rules it applies to
    the first, and names the field.
    """
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Klar",
            "kind": "openai-chat",
            "base_url": REMOTE,
            "api_key": SECRET,
            "models_url": "http://8.8.8.8/v1/models",
        },
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "models_url"]]
    assert detail[0]["type"] == "value_error.cleartext_refused"
    assert "cleartext" in detail[0]["msg"]
    assert (await client.get("/api/settings/providers")).json() == []


async def test_create_refuses_a_models_url_without_a_host(client: AsyncClient) -> None:
    """A list URL with no authority is missing or unusable, named on its field."""
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Ohne Host",
            "kind": "openai-chat",
            "base_url": REMOTE,
            "api_key": SECRET,
            "models_url": "models",
        },
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "models_url"]]
    assert detail[0]["type"] == "value_error"
    assert detail[0]["msg"] == (
        "a half-configured openai-chat provider is refused; missing or unusable: models_url"
    )


async def test_create_refuses_a_models_url_with_a_foreign_scheme(client: AsyncClient) -> None:
    """``ftp://`` names no fetchable list endpoint: the missing-field wording."""
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Fremd",
            "kind": "openai-chat",
            "base_url": REMOTE,
            "api_key": SECRET,
            "models_url": "ftp://127.0.0.1/models",
        },
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "models_url"]]
    assert detail[0]["type"] == "value_error"
    assert detail[0]["msg"] == (
        "a half-configured openai-chat provider is refused; missing or unusable: models_url"
    )


async def test_create_refuses_a_models_url_with_an_unusable_port(client: AsyncClient) -> None:
    """A list URL with a nonnumeric port is missing or unusable, named on its field.

    ``httpx`` refuses the URL before the gate can read its shape — the
    refusal must still land on ``models_url``, not crash the save.
    """
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Falscher Port",
            "kind": "openai-chat",
            "base_url": REMOTE,
            "api_key": SECRET,
            "models_url": "https://example.com:abc/models",
        },
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "models_url"]]
    assert detail[0]["type"] == "value_error"
    assert detail[0]["msg"] == (
        "a half-configured openai-chat provider is refused; missing or unusable: models_url"
    )
    assert (await client.get("/api/settings/providers")).json() == []


async def test_create_accepts_https_and_private_http_models_urls(client: AsyncClient) -> None:
    """The exemption rides the second URL too: https anywhere, http only private."""
    secure = await _create(
        client, "Sicher", base_url=REMOTE, models_url="https://8.8.8.8/v1/models"
    )
    assert secure["models_url"] == "https://8.8.8.8/v1/models"
    private = await _create(client, "Lokal", models_url="http://127.0.0.1:1234/models")
    assert private["models_url"] == "http://127.0.0.1:1234/models"


async def test_a_patch_to_a_cleartext_remote_models_url_is_refused(client: AsyncClient) -> None:
    """Redirecting the list to public cleartext is refused at update, like the base URL."""
    provider = await _create(
        client, "Umzug", base_url=REMOTE, models_url="https://8.8.8.8/v1/models"
    )
    response = await client.patch(
        f"/api/settings/providers/{provider['id']}",
        json={"models_url": "http://8.8.8.8/v1/models"},
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "models_url"]]
    assert detail[0]["type"] == "value_error.cleartext_refused"


async def test_a_patch_to_a_models_url_with_an_unusable_port_is_refused(
    client: AsyncClient,
) -> None:
    """Redirecting the list to a URL ``httpx`` cannot read is refused at update."""
    provider = await _create(
        client, "Umzug", base_url=REMOTE, models_url="https://8.8.8.8/v1/models"
    )
    response = await client.patch(
        f"/api/settings/providers/{provider['id']}",
        json={"models_url": "https://example.com:abc/models"},
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "models_url"]]
    assert detail[0]["type"] == "value_error"


async def test_a_local_endpoint_still_needs_no_key(client: AsyncClient) -> None:
    """Loopback plainly serves without a key; the scheme rule spares the local case."""
    response = await client.post(
        "/api/settings/providers",
        json={
            "name": "Lokal ohne Schlüssel",
            "kind": "openai-chat",
            "base_url": "http://127.0.0.1:9/v1",
        },
    )
    assert response.status_code == 201, response.text


async def test_a_patch_to_a_remote_http_endpoint_is_refused_with_a_stored_key(
    client: AsyncClient,
) -> None:
    """Redirecting a stored credential to a cleartext endpoint is refused too."""
    provider = await _create(client, "Weiterleitung")
    response = await client.patch(
        f"/api/settings/providers/{provider['id']}",
        json={"base_url": "http://api.vendor.example/v1"},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "base_url"]]
    assert detail[0]["type"] == "value_error.cleartext_refused"
    stored = (await client.get("/api/settings/providers")).json()[0]
    assert stored["base_url"] == "http://127.0.0.1:9/v1"

    # A base_url refusal that is not the cleartext rule keeps the plain type.
    unsupported = await client.patch(
        f"/api/settings/providers/{provider['id']}",
        json={"base_url": "ftp://api.vendor.example/v1"},
    )
    assert unsupported.status_code == 422
    assert unsupported.json()["detail"][0]["type"] == "value_error"


async def test_a_patch_to_a_private_http_endpoint_needs_a_new_key(
    client: AsyncClient,
) -> None:
    """A LAN cleartext endpoint is allowed, but the stored key may not move there."""
    provider = await _create(client, "Umzug")
    refused = await client.patch(
        f"/api/settings/providers/{provider['id']}",
        json={"base_url": LAN_IP},
    )
    assert refused.status_code == 422
    assert refused.json()["detail"][0]["loc"] == ["body", "base_url"]
    moved = await client.patch(
        f"/api/settings/providers/{provider['id']}",
        json={"base_url": LAN_IP, "api_key": "sk-umzug"},
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["base_url"] == LAN_IP
    assert moved.json()["api_key_mask"] == "sk-…mzug"


async def test_a_patch_cannot_clear_the_name(client: AsyncClient) -> None:
    """``name`` is NOT NULL; a present null is refused with the field, not a 500."""
    provider = await _create(client, "Bleibt")
    response = await client.patch(f"/api/settings/providers/{provider['id']}", json={"name": None})
    assert response.status_code == 422
    assert "name" in response.text
    assert (await client.get("/api/settings/providers")).json()[0]["name"] == "Bleibt"


async def test_a_fake_provider_is_refused_without_the_switch(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fake is a development tool, not a provider kind for users.

    The create's one gate names the switch; a 422 that silently accepted the
    row would hand every later resolution a provider that can never serve.
    """
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    response = await client.post("/api/settings/providers", json={"name": "Lokal", "kind": "fake"})
    assert response.status_code == 422
    assert "NARRE_ALLOW_FAKE" in response.text
    assert (await client.get("/api/settings/providers")).json() == []


async def test_the_preset_list_offers_no_fake_without_the_switch(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The create form takes its kind from a preset, so the preset list must
    not carry a kind the gate would refuse — with or without the switch."""
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    presets = (await client.get("/api/settings/presets")).json()
    assert [preset["id"] for preset in presets] == [
        "openai",
        "anthropic",
        "xai",
        "google",
        "openrouter",
        "opencode",
        "opencode-go",
        "zai",
        "zai-coding-plan",
    ]
    assert not [preset for preset in presets if preset["kind"] == "fake"]


async def test_a_fake_provider_needs_no_endpoint_and_discovery_is_refused(
    client: AsyncClient,
) -> None:
    """A fake has no endpoint to name and none to discover models on."""
    created = await client.post("/api/settings/providers", json={"name": "Geist", "kind": "fake"})
    assert created.status_code == 201
    body = created.json()
    assert body["base_url"] is None
    assert "api_key" not in body  # nothing was stored, nothing to confirm

    response = await client.get(f"/api/settings/providers/{body['id']}/models")
    assert response.status_code == 409


async def test_discovery_lists_the_vendors_models(client: AsyncClient) -> None:
    """``GET {base_url}/models`` through the provider's endpoint and key."""
    with chat_vendor() as vendor:
        provider = await _create(client, base_url=vendor.base_url)
        listed = await client.get(f"/api/settings/providers/{provider['id']}/models")

    assert listed.status_code == 200
    assert listed.json() == ["vendor-max", "vendor-mini"]
    [request] = vendor.received
    assert request["path"] == "/v1/models"
    assert request["headers"]["authorization"] == f"Bearer {SECRET}"


async def test_discovery_asks_the_providers_own_list_url(client: AsyncClient) -> None:
    """``models_url`` is where the list lives: asked directly, base/models never.

    The OpenCode presets keep their list on a path of its own, off the chat
    base URL — discovery must ask the URL the row names, not the endpoint's
    conventional ``/models`` beside it.
    """
    with chat_vendor() as vendor:
        vendor.serve_models_at("/vendor-list/models")
        provider = await _create(
            client,
            base_url=vendor.base_url,
            models_url=f"{vendor.origin}/vendor-list/models",
        )
        listed = await client.get(f"/api/settings/providers/{provider['id']}/models")

    assert listed.status_code == 200, listed.text
    assert "vendor-mini" in listed.json()
    # The own list path was asked once, with the credential (the hosts are
    # the same); the ``/models`` path on the base URL was never asked.
    assert vendor.list_requests == 1
    assert vendor.last["path"] == "/vendor-list/models"
    assert vendor.last["headers"]["authorization"] == f"Bearer {SECRET}"
    assert all(entry["path"] != "/v1/models" for entry in vendor.received)


async def test_discovery_keeps_the_key_on_the_endpoint_host(client: AsyncClient) -> None:
    """A list on another host is asked anonymously: the key never arrives there.

    The chat vendor answers under ``127.0.0.1``, the list stand-in under
    ``localhost`` — a different host on the same machine — so a models URL
    pointed there proves the rule: the port routes the request, the host
    name keeps the credential away. The stand-in's catalog arrives unsorted
    and with one duplicate, so the parse's sort and dedupe are pinned too.
    """
    with chat_vendor() as vendor, list_vendor() as other:
        provider = await _create(
            client, base_url=vendor.base_url, models_url=f"{other.base_url}/models"
        )
        listed = await client.get(f"/api/settings/providers/{provider['id']}/models")

    assert listed.status_code == 200, listed.text
    assert listed.json() == ["vendor-max", "vendor-mini"]
    # The endpoint's own host was never asked either: only the list URL.
    assert vendor.received == []
    assert other.authorization is None
    assert "x-api-key" not in other.last["headers"]


async def test_discovery_keeps_the_anthropic_key_on_the_endpoint_host(
    client: AsyncClient,
) -> None:
    """An anthropic list on another host is asked anonymously: no key arrives there.

    The same rule as the bearer wire, other header: the messages vendor
    serves the endpoint under ``127.0.0.1``, the list stand-in under
    ``localhost`` — the version header still rides (protocol, not
    credential), the key stays home.
    """
    with messages_vendor() as vendor, list_vendor() as other:
        provider = await client.post(
            "/api/settings/providers",
            json={
                "name": "Anthropic",
                "kind": "anthropic",
                "base_url": vendor.base_url,
                "api_key": SECRET,
                "models_url": f"{other.base_url}/models",
            },
        )
        assert provider.status_code == 201, provider.text
        listed = await client.get(f"/api/settings/providers/{provider.json()['id']}/models")

    assert listed.status_code == 200, listed.text
    assert listed.json() == ["vendor-max", "vendor-mini"]  # sorted, deduplicated
    # The endpoint's own host was never asked; the list saw no credential.
    assert vendor.received == []
    assert "x-api-key" not in other.last["headers"]
    assert "authorization" not in other.last["headers"]
    # The protocol header is not a credential: it rides every anthropic ask.
    assert other.last["headers"]["anthropic-version"] == "2023-06-01"


async def test_discovery_keeps_the_key_to_the_endpoints_origin(client: AsyncClient) -> None:
    """A same-host list on another port is asked anonymously — the rule is the origin.

    The credential follows scheme AND host AND port, never the host name
    alone: a models_url that shares the endpoint's ``127.0.0.1`` but not its
    port answers from another server on this machine, and the key must stay
    home — on both wires, the bearer and ``x-api-key``. The host-only check
    this test replaces sent the credential to that other server.
    """
    with chat_vendor() as vendor, messages_vendor(), list_vendor() as other:
        provider = await _create(
            client,
            base_url=vendor.base_url,
            models_url=f"{other.loopback_url}/models",
        )
        listed = await client.get(f"/api/settings/providers/{provider['id']}/models")

    assert listed.status_code == 200, listed.text
    assert listed.json() == ["vendor-max", "vendor-mini"]
    # The endpoint was never asked; the same-host list saw no credential.
    assert vendor.received == []
    assert other.authorization is None
    assert "x-api-key" not in other.last["headers"]

    # The anthropic wire, same mistake barred: the version header is
    # protocol and rides, the key is a credential and does not.
    with messages_vendor() as vendor, list_vendor() as other:
        provider = await client.post(
            "/api/settings/providers",
            json={
                "name": "Anthropic",
                "kind": "anthropic",
                "base_url": vendor.base_url,
                "api_key": SECRET,
                "models_url": f"{other.loopback_url}/models",
            },
        )
        assert provider.status_code == 201, provider.text
        listed = await client.get(f"/api/settings/providers/{provider.json()['id']}/models")

    assert listed.status_code == 200, listed.text
    assert "x-api-key" not in other.last["headers"]
    assert "authorization" not in other.last["headers"]
    assert other.last["headers"]["anthropic-version"] == ANTHROPIC_VERSION


async def test_discovery_asks_an_anthropic_provider_for_its_models(
    client: AsyncClient,
) -> None:
    """The anthropic wire: its own list route, ``x-api-key`` and the version header."""
    with messages_vendor() as vendor:
        provider = await client.post(
            "/api/settings/providers",
            json={
                "name": "Anthropic",
                "kind": "anthropic",
                "base_url": vendor.base_url,
                "api_key": SECRET,
            },
        )
        assert provider.status_code == 201, provider.text
        listed = await client.get(f"/api/settings/providers/{provider.json()['id']}/models")

    assert listed.status_code == 200, listed.text
    assert listed.json() == ["vendor-large", "vendor-small"]
    [request] = vendor.received
    assert request["path"] == "/v1/models"
    assert request["headers"]["x-api-key"] == SECRET
    assert request["headers"]["anthropic-version"] == "2023-06-01"
    # The bearer scheme is the other wire's: none of it here.
    assert "authorization" not in request["headers"]


async def test_a_keyless_local_endpoint_is_asked_without_a_credential(
    client: AsyncClient,
) -> None:
    """No key stored, loopback endpoint: the discovery request carries none."""
    with chat_vendor() as vendor:
        provider = await client.post(
            "/api/settings/providers",
            json={"name": "Lokal", "kind": "openai-chat", "base_url": vendor.base_url},
        )
        assert provider.status_code == 201, provider.text
        listed = await client.get(f"/api/settings/providers/{provider.json()['id']}/models")

    assert listed.status_code == 200, listed.text
    assert listed.json() == ["vendor-max", "vendor-mini"]
    assert "authorization" not in vendor.last["headers"]


async def test_an_unreachable_endpoint_fails_discovery_as_a_502(client: AsyncClient) -> None:
    """A transport failure is the router's 502, not a traceback or an empty list."""
    provider = await _create(client, base_url=LOCAL)
    response = await client.get(f"/api/settings/providers/{provider['id']}/models")
    assert response.status_code == 502


async def test_a_refusing_endpoint_fails_discovery_as_a_502(client: AsyncClient) -> None:
    """An endpoint that answers 401 to the list request maps to the same 502."""
    with chat_vendor() as vendor:
        provider = await _create(client, base_url=vendor.base_url)
        vendor.refuse_requests()
        response = await client.get(f"/api/settings/providers/{provider['id']}/models")

    assert response.status_code == 502


async def test_a_redirecting_list_url_fails_discovery_as_a_502(client: AsyncClient) -> None:
    """A redirect is not a list: the hop is refused, and no second request runs.

    The saved URL is answered 302 — following it would carry the ask,
    credential included, to wherever the endpoint points (a redirect is a
    new host answering, the one place the key-withholding rule cannot
    look). httpx follows no redirect by default, so the answer is the
    router's 502: one request on the wire, its key on its own host.
    """
    with chat_vendor() as vendor:
        provider = await _create(client, base_url=vendor.base_url)
        vendor.redirect_models()
        response = await client.get(f"/api/settings/providers/{provider['id']}/models")

    assert response.status_code == 502
    [request] = vendor.received
    assert request["headers"]["authorization"] == f"Bearer {SECRET}"


async def test_a_list_body_that_is_not_the_wires_shape_fails_as_a_502(
    client: AsyncClient,
) -> None:
    """Non-JSON, a missing ``data`` list, entries without ``id``: 502, never a 500.

    A lying endpoint is a failed discovery, not a crash — every malformed
    shape lands in the router's closed answer, the way an unreachable one
    does. The ids come from real bytes on a real socket.
    """
    with list_vendor() as other:
        provider = await _create(client, base_url=LOCAL, models_url=f"{other.base_url}/models")
        other.serve_body(b"<html>not the wire</html>")
        not_json = await client.get(f"/api/settings/providers/{provider['id']}/models")
        other.serve_body(b'{"object": "list"}')
        no_data = await client.get(f"/api/settings/providers/{provider['id']}/models")
        other.serve_body(b'{"data": {"id": "one-object-where-a-list-belongs"}}')
        not_a_list = await client.get(f"/api/settings/providers/{provider['id']}/models")
        other.serve_body(b'{"data": [{"object": "model"}]}')
        no_id = await client.get(f"/api/settings/providers/{provider['id']}/models")

    for response in (not_json, no_data, not_a_list, no_id):
        assert response.status_code == 502, response.text


async def test_a_provider_whose_key_is_lost_fails_discovery_by_name(
    client: AsyncClient,
) -> None:
    """Undecryptable ciphertext is the coded 503 naming the provider, never a 500."""
    provider = await _create(client, base_url=REMOTE)
    provider_id = provider["id"]
    async with Session() as session:
        await session.execute(
            text("UPDATE llm_providers SET api_key = 'gAAAAA-not-ciphertext' WHERE id = :id"),
            {"id": provider_id},
        )
        await session.commit()

    response = await client.get(f"/api/settings/providers/{provider_id}/models")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "key-unavailable"
    assert str(provider_id) in response.json()["detail"]["detail"]


async def test_discovery_refuses_a_stored_cleartext_remote_models_url(
    client: AsyncClient,
) -> None:
    """A legacy row whose stored models_url fails the endpoint rules: 409, no request.

    The gate landed after some rows were saved, so the create's 422 cannot
    cover them — discovery runs the same URL rules over the stored value
    before any request leaves, and the refusal lands in the 409 the fake
    answers with.
    """
    with chat_vendor() as vendor:
        provider = await _create(
            client, base_url=vendor.base_url, models_url="https://8.8.8.8/v1/models"
        )
        provider_id = provider["id"]
        async with Session() as session:
            await session.execute(
                text(
                    "UPDATE llm_providers SET models_url = 'http://8.8.8.8/v1/models'"
                    " WHERE id = :id"
                ),
                {"id": provider_id},
            )
            await session.commit()
        response = await client.get(f"/api/settings/providers/{provider_id}/models")

    assert response.status_code == 409, response.text
    assert "cleartext" in response.json()["detail"]
    # The stand-in heard nothing: the refusal came before any request.
    assert vendor.received == []


async def test_discovery_refuses_a_stored_models_url_with_an_unusable_port(
    client: AsyncClient,
) -> None:
    """A legacy row whose stored models_url no fetch could speak: 409, no request.

    ``httpx`` refuses the nonnumeric port before the gate can read the
    URL's shape — the refusal must still land in the 409 the fake answers
    with, not the generic 502.
    """
    with chat_vendor() as vendor:
        provider = await _create(
            client, base_url=vendor.base_url, models_url="https://8.8.8.8/v1/models"
        )
        provider_id = provider["id"]
        async with Session() as session:
            await session.execute(
                text(
                    "UPDATE llm_providers SET models_url = 'https://example.com:abc/models'"
                    " WHERE id = :id"
                ),
                {"id": provider_id},
            )
            await session.commit()
        response = await client.get(f"/api/settings/providers/{provider_id}/models")

    assert response.status_code == 409, response.text
    assert "unusable" in response.json()["detail"]
    # The stand-in heard nothing: the refusal came before any request.
    assert vendor.received == []


async def test_a_missing_provider_is_a_404_on_every_named_route(client: AsyncClient) -> None:
    """Patch, delete and discovery all name the missing provider the same way."""
    missing = "00000000-0000-0000-0000-000000000099"
    for method, path in (
        ("PATCH", f"/api/settings/providers/{missing}"),
        ("DELETE", f"/api/settings/providers/{missing}"),
        ("GET", f"/api/settings/providers/{missing}/models"),
    ):
        response = await client.request(method, path, json={} if method == "PATCH" else None)
        assert response.status_code == 404, (method, response.text)
        assert response.json()["detail"] == "provider not found"


async def test_a_raw_keyring_failure_becomes_the_named_refusal_not_a_500(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A keyring backend that dies mid-save surfaces as the closed 503 vocabulary."""
    import app.kernel.llm.provision as provision

    def broken_save(provider_id: object, plaintext: str) -> str:
        raise KeyringError("the backend died between probe and write")

    monkeypatch.setattr(provision, "save_key", broken_save)
    response = await client.post(
        "/api/settings/providers",
        json={"name": "Kaputt", "kind": "openai-chat", "base_url": REMOTE, "api_key": SECRET},
    )
    assert response.status_code == 503
    assert (await client.get("/api/settings/providers")).json() == []


# The presets: the create form's one read, and the picker vocabulary it carries.


async def test_the_presets_list_the_nine_with_their_catalog_models(
    client: AsyncClient,
) -> None:
    """Every preset with its picker vocabulary and the snapshot's date.

    The models are the vendor's catalog ids — bare, sorted — and the date is
    the snapshot's own: the picker's honesty mark rides the same response,
    so the form needs no second call. The Coding Plan preset carries its
    note key; the OpenCode presets keep their model list's own URL.
    """
    response = await client.get("/api/settings/presets")
    assert response.status_code == 200
    presets = response.json()
    assert [entry["id"] for entry in presets] == [entry.id for entry in PRESETS]

    coding = presets[-1]
    assert coding["label"] == "Z.ai Coding Plan"
    assert coding["kind"] == "openai-chat"
    assert coding["base_url"] == "https://api.z.ai/api/coding/paas/v4"
    assert coding["models_url"] is None
    assert coding["vendor"] == "zai-coding-plan"
    assert coding["model"] == "glm-5.3"
    assert coding["note_key"] == "settings.providers.note.zaiCodingPlan"
    assert coding["models"] == sorted(
        entry.split("/", 1)[1] for entry in load_catalog() if entry.startswith("zai-coding-plan/")
    )
    assert coding["snapshot_date"] == snapshot_date()

    opencode = next(entry for entry in presets if entry["id"] == "opencode")
    assert opencode["models_url"] == "https://opencode.ai/inference/v1/models"
    # A vendor the catalog carries fills its preset's list — none ships empty.
    assert all(entry["models"] for entry in presets)


async def test_the_preset_join_is_built_once_per_process(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second read re-serves the cache; the snapshot is scanned once.

    The catalog is static, so the join is per process: a settings visit must
    not re-walk the 2.5 MB snapshot per request.
    """
    from app.capabilities.settings import providers_service

    reads = 0

    def counting_vendor_models(vendor: str) -> tuple[str, ...]:
        nonlocal reads
        reads += 1
        return vendor_models(vendor)

    monkeypatch.setattr(providers_service, "_preset_cache", None)
    monkeypatch.setattr(providers_service, "vendor_models", counting_vendor_models)
    first = await client.get("/api/settings/presets")
    second = await client.get("/api/settings/presets")
    assert first.status_code == second.status_code == 200
    assert second.json() == first.json()
    assert reads == len(PRESETS)  # the first read built the join; the second walked the cache


# The by-value probe: the wizard's "Verbindung prüfen", storing nothing.


async def test_the_probe_answers_green_against_a_serving_endpoint(
    client: AsyncClient,
) -> None:
    """The values build the adapter, one completion runs, the outcome is green."""
    with chat_vendor() as vendor:
        response = await client.post(
            "/api/settings/providers/probe",
            json={
                "kind": "openai-chat",
                "base_url": vendor.base_url,
                "api_key": SECRET,
                "model": "vendor-max",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["ok"] is True
    assert body["error"] is None
    assert isinstance(body["latency_ms"], int)
    assert body["latency_ms"] >= 0
    [request] = vendor.received
    assert request["path"] == "/v1/chat/completions"
    assert request["headers"]["authorization"] == f"Bearer {SECRET}"
    assert request["body"]["model"] == "vendor-max"


async def test_a_probe_against_a_dead_endpoint_answers_red_not_an_error_status(
    client: AsyncClient,
) -> None:
    """A probe that cannot reach the endpoint is a 200 carrying the failure."""
    response = await client.post(
        "/api/settings/providers/probe",
        json={"kind": "openai-chat", "base_url": LOCAL, "model": "vendor-max"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is False
    assert body["error"]
    assert body["latency_ms"] >= 0


async def test_a_probe_with_a_key_and_no_key_store_names_the_remedy(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A carried key with nowhere to store it is the probe problem, not the 503.

    The wizard says it at the probe so the environment is fixed before
    provisioning; the save's own 503 stays the race guard for a store that
    vanishes between probe and commit.
    """
    monkeypatch.delenv("NARRE_SECRET_KEY", raising=False)  # NARRE_KEYRING=off from the fixture
    response = await client.post(
        "/api/settings/providers/probe",
        json={"kind": "openai-chat", "base_url": LOCAL, "api_key": SECRET, "model": "vendor-max"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is False
    assert "NARRE_SECRET_KEY" in body["error"]
    assert "keychain" in body["error"]


async def test_a_probe_keeps_the_gates_field_refusals(client: AsyncClient) -> None:
    """The gate's 422s are the create's: the field list, the cleartext type."""
    cleartext = await client.post(
        "/api/settings/providers/probe",
        json={
            "kind": "openai-chat",
            "base_url": "http://api.vendor.example/v1",
            "api_key": SECRET,
            "model": "vendor-max",
        },
    )
    assert cleartext.status_code == 422
    detail = cleartext.json()["detail"]
    assert [entry["loc"] for entry in detail] == [["body", "base_url"]]
    assert detail[0]["type"] == "value_error.cleartext_refused"
    assert "cleartext" in detail[0]["msg"]

    missing = await client.post(
        "/api/settings/providers/probe",
        json={"kind": "openai-chat", "model": "vendor-max"},
    )
    assert missing.status_code == 422
    assert missing.json()["detail"] == [
        {
            "loc": ["body", "base_url"],
            "msg": (
                "a half-configured openai-chat provider is refused; missing or unusable: base_url"
            ),
            "type": "value_error",
        }
    ]


async def test_a_probe_refuses_an_unknown_kind(client: AsyncClient) -> None:
    """The kind vocabulary gates the probe like the create."""
    response = await client.post(
        "/api/settings/providers/probe",
        json={"kind": "mistral", "base_url": REMOTE, "api_key": SECRET, "model": "vendor-max"},
    )
    assert response.status_code == 422
    assert "kind" in response.text


async def test_a_probe_stores_nothing(client: AsyncClient) -> None:
    """A green probe leaves no provider, no profile, no usage booking anywhere."""
    with chat_vendor() as vendor:
        green = await client.post(
            "/api/settings/providers/probe",
            json={
                "kind": "openai-chat",
                "base_url": vendor.base_url,
                "api_key": SECRET,
                "model": "vendor-max",
            },
        )
    assert green.status_code == 200 and green.json()["ok"] is True

    assert (await client.get("/api/settings/providers")).json() == []
    async with Session() as session:
        for model in (LLMProvider, ProviderProfile, LlmUsageDaily, LlmAttemptKey):
            count = await session.scalar(select(func.count()).select_from(model))
            assert (count or 0) == 0


ORIGIN_KEY = "sk-origin-marker"


async def test_provider_origin_binding(client: AsyncClient) -> None:
    provider = await _create(client)
    provider_id = UUID(str(provider["id"]))
    path = f"/api/settings/providers/{provider['id']}"
    before = await _stored(provider_id, "base_url", "api_key", "api_key_hint")
    for changed in ("http://127.0.0.2:9/v1", "https://127.0.0.1:9/v1", "http://127.0.0.1:10/v1"):
        for extra in ({}, {"api_key": ""}):
            refused = await client.patch(path, json={"base_url": changed, **extra})
            assert refused.status_code == 422, refused.text
            assert refused.json()["detail"][0]["loc"] == ["body", "base_url"]
            assert await _stored(provider_id, "base_url", "api_key", "api_key_hint") == before
            assert load_key(provider_id, str(before[1])) == SECRET
    cases = (
        ("http://127.0.0.1:9/v1", "http://127.0.0.1:9/v2/"),
        ("http://127.0.0.1/v1", "http://127.0.0.1:80/v1"),
        ("https://api.vendor.example/v1", "https://api.vendor.example:443/v2"),
    )
    for index, (old, new) in enumerate(cases):
        kept = await _create(client, f"Gleich {index}", base_url=old)
        kept_id = UUID(str(kept["id"]))
        kept_path = f"/api/settings/providers/{kept['id']}"
        response = await client.patch(kept_path, json={"base_url": new})
        assert response.status_code == 200, response.text
        assert response.json()["base_url"] == new.rstrip("/")
        assert load_key(kept_id, str((await _stored(kept_id, "api_key"))[0])) == SECRET
    ok = await client.patch(path, json={"base_url": "http://127.0.0.2:9/v1", "api_key": ORIGIN_KEY})
    assert ok.status_code == 200, ok.text
    assert load_key(provider_id, str((await _stored(provider_id, "api_key"))[0])) == ORIGIN_KEY
    keyless = await _create(client, "Leer", api_key=None)
    free_path = f"/api/settings/providers/{keyless['id']}"
    free = await client.patch(free_path, json={"base_url": "http://localhost:9/v1"})
    assert free.status_code == 200 and free.json()["api_key_mask"] is None, free.text
    assert free.json()["base_url"] == "http://localhost:9/v1"
    legacy = await _create(client, "Alt", base_url=REMOTE)
    legacy_id = UUID(str(legacy["id"]))
    async with Session() as session:
        row = await session.get(LLMProvider, legacy_id)
        assert row is not None
        row.base_url = None
        await session.commit()
    legacy_path = f"/api/settings/providers/{legacy['id']}"
    refused = await client.patch(legacy_path, json={"base_url": "https://api.vendor.example/v2"})
    assert refused.status_code == 422, refused.text
    dflt = await client.patch(legacy_path, json={"base_url": "https://api.openai.com:443/v2"})
    assert dflt.status_code == 200, dflt.text
    assert await _stored(legacy_id, "base_url") == ("https://api.openai.com:443/v2",)
    assert load_key(legacy_id, str((await _stored(legacy_id, "api_key"))[0])) == SECRET
    with chat_vendor() as old, chat_vendor() as new:
        provider = await _create(client, "Live", base_url=old.base_url)
        model = await client.post(
            "/api/settings/models",
            json={"name": "Live", "provider_id": provider["id"], "model": "vendor-max"},
        )
        assert model.status_code == 201, model.text
        model_id, path = model.json()["id"], f"/api/settings/providers/{provider['id']}"
        refused = await client.patch(path, json={"base_url": new.base_url})
        assert refused.status_code == 422, refused.text
        assert new.received == []
        tested = await client.post(f"/api/settings/models/{model_id}/test")
        assert tested.status_code == 200 and tested.json()["ok"] is True
        assert old.last["headers"]["authorization"] == f"Bearer {SECRET}"
        new_key = "sk-new-origin-marker"
        moved = await client.patch(path, json={"base_url": new.base_url, "api_key": new_key})
        assert moved.status_code == 200, moved.text
        retested = await client.post(f"/api/settings/models/{model_id}/test")
        assert retested.status_code == 200 and retested.json()["ok"] is True
        assert new.last["headers"]["authorization"] == f"Bearer {new_key}"
        assert SECRET not in str(new.received)
        assert all(new_key not in str(entry) for entry in old.received)


def test_the_probe_route_rides_the_user_dependency() -> None:
    """The probe's signature carries the user dependency, like every sibling.

    Storing nothing removes the session from this route, not the user: the
    kernel auth boundary's contract is that routers receive a user id, and
    when real auth lands this must not be the one settings door that
    triggers outbound model calls without one.
    """
    route = cast(
        "APIRoute",
        next(
            entry
            for entry in settings_router.routes
            if getattr(entry, "path", "") == "/api/settings/providers/probe"
        ),
    )
    calls = [dependency.call for dependency in route.dependant.dependencies]
    assert current_user_id in calls


async def test_settings_http_audit_and_logs_hide_sentinels(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    key, prose = "sk-SENTINEL-KEY-18", "SENTINEL-PROSE-18"
    with chat_vendor() as vendor:
        url = vendor.base_url
        provider = await _create(client, base_url=url)
        model = await client.post(
            "/api/settings/models",
            json={"name": "M", "provider_id": str(provider["id"]), "model": "m"},
        )
        vendor.refuse_requests(401, {"error": {"message": f"{key} {prose}", "type": "auth"}})
        probe = await client.post(
            "/api/settings/providers/probe",
            json={"kind": "openai-chat", "base_url": url, "api_key": SECRET, "model": "m"},
        )
        tested = await client.post(f"/api/settings/models/{model.json()['id']}/test")
        discovery = await client.get(f"/api/settings/providers/{provider['id']}/models")
    for response in (probe, tested):
        assert response.status_code == 200 and response.json()["ok"] is False
        assert response.json()["error"] == "the endpoint refused the credential (401)"
        assert key not in response.text and prose not in response.text
    assert discovery.status_code == 502 and "model discovery failed" in discovery.text
    assert key not in discovery.text + caplog.text and prose not in discovery.text + caplog.text
    assert "model discovery failed for provider" in caplog.text
    async with Session() as session:
        bucket = (
            await session.execute(
                text("SELECT calls, errors FROM llm_usage_daily WHERE task_key = 'settings.test'")
            )
        ).one()
        assert (bucket.calls, bucket.errors) == (1, 1)
        profile = await session.get(ProviderProfile, UUID(model.json()["id"]))
        assert profile is not None
        assert profile.last_error_code == "provider-auth"
        stored = (
            await session.execute(
                text(
                    "SELECT coalesce("
                    "(SELECT string_agg(row_to_json(t)::text, ' ') FROM llm_usage_daily t), ''"
                    ") || ' ' || coalesce("
                    "(SELECT string_agg(row_to_json(k)::text, ' ') FROM llm_attempt_keys k), ''"
                    ")"
                )
            )
        ).scalar_one()
        assert key not in str(stored) and prose not in str(stored)
    refusal = f'{{"error": {{"message": "{key} {prose}"}}}}'
    with vendor_server(body=refusal, status=401) as vendor:
        e_probe = await client.post(
            "/api/settings/embedding-profiles/probe",
            json={"name": "Form", "base_url": vendor.base_url, "model": "m"},
        )
    assert e_probe.status_code == 200 and e_probe.json()["ok"] is False
    assert e_probe.json()["error"] == "the embedding endpoint answered 401"
    assert key not in e_probe.text and prose not in e_probe.text


class _MemoryKeyring(KeyringBackend):
    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, username: str, password: str) -> None:
        self.entries[service, username] = password

    def get_password(self, service: str, username: str) -> str | None:
        return self.entries.get((service, username))

    def delete_password(self, service: str, username: str) -> None:
        del self.entries[service, username]


@pytest.fixture
def memory_keyring(monkeypatch: pytest.MonkeyPatch) -> Iterator[_MemoryKeyring]:
    monkeypatch.setenv("NARRE_KEYRING", "on")
    original, backend = keyring.get_keyring(), _MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(original)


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


async def test_keychain_provider_create_fails_clean(
    client: AsyncClient,
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async with Session() as session:
        monkeypatch.setattr(session, "commit", _dead_commit)
        with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError) as raised:
            await ProviderService(session, LOCAL_USER_ID).create(
                ProviderCreate(name="Neu", kind="openai-chat", base_url=REMOTE, api_key=SECRET)
            )
    assert not memory_keyring.entries and not (await client.get("/api/settings/providers")).json()
    assert SECRET not in caplog.text + str(raised.value)


async def test_keychain_provider_replace_succeeds_rolls_back_and_compensates_update(
    client: AsyncClient,
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with chat_vendor() as vendor:
        provider_id = UUID(str((await _create(client, base_url=vendor.base_url))["id"]))
        path = f"/api/settings/providers/{provider_id}"
        assert load_key(provider_id, "") == SECRET
        ok = await client.patch(path, json={"api_key": "sk-test-ok-1111"})
        assert ok.status_code == 200 and load_key(provider_id, "") == "sk-test-ok-1111"
        update = ProviderUpdate(api_key=NEW_PROVIDER_KEY)
        async with Session() as session:
            monkeypatch.setattr(session, "commit", _dead_commit)
            with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError) as raised:
                await ProviderService(session, LOCAL_USER_ID).update(provider_id, update)
        assert load_key(provider_id, "") == "sk-test-ok-1111"
        monkeypatch.setattr(ProviderRepository, "update", _dead_commit)
        async with Session() as session:
            with pytest.raises(RuntimeError, match="commit failed"):
                await ProviderService(session, LOCAL_USER_ID).update(provider_id, update)
        assert load_key(provider_id, "") == "sk-test-ok-1111"
        assert await _stored(provider_id, "api_key", "api_key_hint") == ("", "1111")
        assert (await client.get(f"{path}/models")).status_code == 200
        assert vendor.last["headers"]["authorization"] == "Bearer sk-test-ok-1111"
    text = caplog.text + str(raised.value)
    assert all(m not in text for m in (SECRET, "sk-test-ok-1111", NEW_PROVIDER_KEY, SECRET[-4:]))


async def test_concurrent_provider_key_replacement_keeps_the_winners_key(
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two keychain-tier PATCHes of one provider: the loser's failed commit
    restores the key that matches the committed row under the row lock, not
    the stale predecessor captured before the winner committed."""
    prior_key, winner_key, loser_key = "sk-stale-0000", "sk-winner-1111", "sk-loser-2222"
    async with Session() as session:
        created = await ProviderService(session, LOCAL_USER_ID).create(
            ProviderCreate(name="W", kind="openai-chat", base_url=REMOTE, api_key=prior_key)
        )
        provider_id = created.id
    assert load_key(provider_id, "") == prior_key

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
                await ProviderService(session, LOCAL_USER_ID).update(
                    provider_id, ProviderUpdate(api_key=loser_key)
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
            await ProviderService(session, LOCAL_USER_ID).update(
                provider_id, ProviderUpdate(api_key=winner_key)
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
    assert await _stored(provider_id, "api_key", "api_key_hint") == ("", winner_key[-4:])
    assert load_key(provider_id, "") == winner_key


async def test_fernet_provider_create_and_replace_failures_leave_state_unchanged(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async with Session() as session:
        monkeypatch.setattr(session, "commit", _dead_commit)
        with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError):
            await ProviderService(session, LOCAL_USER_ID).create(
                ProviderCreate(name="Neu", kind="openai-chat", base_url=REMOTE, api_key=SECRET)
            )
    assert (await client.get("/api/settings/providers")).json() == []
    provider_id = UUID(str((await _create(client))["id"]))
    before = await _stored(provider_id, "api_key", "api_key_hint")
    update = ProviderUpdate(api_key=NEW_PROVIDER_KEY)
    async with Session() as session:
        monkeypatch.setattr(session, "commit", _dead_commit)
        with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError) as raised:
            await ProviderService(session, LOCAL_USER_ID).update(provider_id, update)
    assert await _stored(provider_id, "api_key", "api_key_hint") == before
    assert load_key(provider_id, str(before[0])) == SECRET
    assert all(m not in caplog.text + str(raised.value) for m in (SECRET, NEW_PROVIDER_KEY))


async def test_keychain_provider_delete_restores_the_key_when_commit_fails(
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failed commit after the erase puts the keychain key back.

    The delete flushes, then erases the keychain entry, then commits; when
    the commit fails the row rolls back into existence, so the erase is
    compensated or the live row would answer 503 on every later load.
    """
    async with Session() as session:
        provider = await ProviderService(session, LOCAL_USER_ID).create(
            ProviderCreate(name="Wolke", kind="openai-chat", base_url=REMOTE, api_key=SECRET)
        )
        provider_id = provider.id
    assert provider.api_key == ""
    assert load_key(provider_id, "") == SECRET

    async with Session() as session:
        monkeypatch.setattr(session, "commit", _dead_commit)
        with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError):
            await ProviderService(session, LOCAL_USER_ID).delete(provider_id)
        row = await session.get(LLMProvider, provider_id)
        assert row is not None
        assert row.api_key == "" and row.api_key_hint == SECRET[-4:]

    assert load_key(provider_id, "") == SECRET
    assert SECRET not in caplog.text


async def test_keychain_provider_delete_keeps_an_intact_key_when_capture_failed(
    memory_keyring: _MemoryKeyring,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failed capture plus a no-op erase must not delete the intact key.

    When the keychain is transiently unavailable at capture, previous_key
    returns None; the erase may no-op for the same reason, leaving the key
    intact. If the commit then fails and compensation blindly called
    rollback_key with None, it would delete that intact key. The delete
    compensation therefore skips rollback when no prior key was captured.
    """
    async with Session() as session:
        provider = await ProviderService(session, LOCAL_USER_ID).create(
            ProviderCreate(name="Wolke", kind="openai-chat", base_url=REMOTE, api_key=SECRET)
        )
        provider_id = provider.id
    assert provider.api_key == ""
    assert load_key(provider_id, "") == SECRET

    # Simulate the capture-failure + no-op-erase ordering at the service
    # boundary while the keychain is usable again at compensation time.
    def no_capture(_profile_id: UUID, _column: str, _hint: str | None) -> str | None:
        return None

    def no_erase(_profile_id: UUID) -> None:
        return None

    monkeypatch.setattr(providers_service, "previous_key", no_capture)
    monkeypatch.setattr(providers_service, "erase_key", no_erase)
    async with Session() as session:
        monkeypatch.setattr(session, "commit", _dead_commit)
        with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError):
            await ProviderService(session, LOCAL_USER_ID).delete(provider_id)
        row = await session.get(LLMProvider, provider_id)
        assert row is not None
        assert row.api_key == "" and row.api_key_hint == SECRET[-4:]

    assert load_key(provider_id, "") == SECRET
