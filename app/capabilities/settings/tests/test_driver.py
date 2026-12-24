"""The driver read: the instance's serving truth as one word.

``unconfigured`` while nothing serves any assignable task, ``fake`` while
every serving tier is the local fake adapter, ``configured`` once any
provider adapter serves one, ``disabled`` while the user's own AI switch
stands — the tasks read's own resolution reduced to one word, never a second
derivation, so the offline card's claim can never disagree with the task
list's rows. The read also names whether the development switch permits
fakes. The read is resolution only: it writes nothing and contacts no
endpoint.
"""

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.main import app
from app.capabilities.settings.models_service import ModelService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session
from app.kernel.llm.resolution import AUDIT_ONLY_TASK_KEYS, KNOWN_TASK_KEYS
from app.kernel.secrets import KeyUnavailableError

pytestmark = pytest.mark.timeout(30)


@pytest.fixture(autouse=True)
def fernet_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Fernet tier: configured providers store keys as ciphertext, never
    a keychain — the provider suite's own convention."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())


def _client() -> AsyncClient:
    """An HTTP client that drives the real application through ASGI."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _create_model(
    client: AsyncClient,
    name: str,
    kind: str = "fake",
    model: str = "fake-model",
) -> dict[str, object]:
    """Create one provider of ``kind`` and one model under it, both 201s."""
    payload: dict[str, object] = {"name": f"{name} Anbieter", "kind": kind}
    if kind != "fake":
        payload |= {"base_url": "http://127.0.0.1:9/v1", "api_key": f"sk-{name.lower()}"}
    provider = await client.post("/api/settings/providers", json=payload)
    assert provider.status_code == 201, provider.text
    created = await client.post(
        "/api/settings/models",
        json={"name": name, "provider_id": provider.json()["id"], "model": model},
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def test_the_switched_instance_answers_fake() -> None:
    """No model, no environment choice, the switch on: the cascade's floor
    serves, and the read names it — the offline card's honest standing."""
    async with _client() as client:
        response = await client.get("/api/settings/driver")

    assert response.status_code == 200
    assert response.json() == {"kind": "fake", "fakeAllowed": True}


async def test_the_unconfigured_instance_answers_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the switch and with no environment choice, nothing serves:
    the word says so and every routed row reads ``none``."""
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    async with Session() as session:
        service = ModelService(session, LOCAL_USER_ID)
        assert await service.driver() == "unconfigured"
        routed = [row for row in await service.tasks() if row.assignable]

    assert {(row.task_key, row.kind) for row in routed} == {
        (key, "none") for key in KNOWN_TASK_KEYS if key not in AUDIT_ONLY_TASK_KEYS
    }


async def test_the_driver_read_names_whether_fakes_are_allowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The read carries the switch's own answer beside the word, so no face
    has to guess whether a fake is a development choice or an absence."""
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    async with _client() as client:
        assert (await client.get("/api/settings/driver")).json() == {
            "kind": "unconfigured",
            "fakeAllowed": False,
        }
        monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
        assert (await client.get("/api/settings/driver")).json()["fakeAllowed"] is True


async def test_a_fake_provider_still_answers_fake() -> None:
    """A stored fake model is the fake adapter all the same: the default
    tier answers through it and the word does not move."""
    async with _client() as client:
        await _create_model(client, "Default")
        response = await client.get("/api/settings/driver")

    assert response.status_code == 200
    assert response.json() == {"kind": "fake", "fakeAllowed": True}


async def test_the_audit_only_key_never_counts_toward_the_word() -> None:
    """The audit-only ruling, pinned: ``settings.test`` is audited but
    never routed, so its row in the tasks read names no serving tier and
    its stored assignment has no consumer. A fully fake instance with an
    assignment parked on the audit-only key answers ``fake`` — the word
    counts assignable tasks only, and an ``audit`` kind leaking into the
    reduction would answer ``configured`` and fail here."""
    async with _client() as client:
        model = await _create_model(client, "Default")
        stored = await client.put(
            "/api/settings/assignments/settings.test", json={"profile_id": model["id"]}
        )
        assert stored.status_code == 200, stored.text
        assignments = (await client.get("/api/settings/assignments")).json()
        response = await client.get("/api/settings/driver")

    # The landscape is real: the audit-only assignment stands on the books,
    # and the word ignores it all the same.
    assert assignments == [
        {
            "task_key": "settings.test",
            "profile_id": model["id"],
            "output_profile": "balanced",
            "output_profile_custom": None,
        }
    ]
    assert response.status_code == 200
    assert response.json() == {"kind": "fake", "fakeAllowed": True}


async def test_one_configured_provider_answers_configured() -> None:
    """One provider adapter on the default tier is enough: the instance is
    configured, whatever the remaining keys answer."""
    async with _client() as client:
        await _create_model(client, "Cloud", kind="openai-chat", model="vendor-mini")
        response = await client.get("/api/settings/driver")

    assert response.status_code == 200
    assert response.json() == {"kind": "configured", "fakeAllowed": True}


async def test_one_anthropic_provider_answers_configured_too() -> None:
    """The word names the fact that a provider answers, not which one: the
    anthropic adapter configures the instance exactly as the chat one does."""
    async with _client() as client:
        await _create_model(client, "Claude", kind="anthropic", model="vendor-sonnet")
        response = await client.get("/api/settings/driver")

    assert response.status_code == 200
    assert response.json() == {"kind": "configured", "fakeAllowed": True}


async def test_a_switched_off_user_answers_disabled_even_when_configured() -> None:
    """The user's own AI switch stands above the cascade's word: even with a
    configured provider stored, the read names ``disabled`` — the row is read
    before the reduction, because what may answer shadows what would. The
    switch off again, the configured word returns."""
    async with _client() as client:
        await _create_model(client, "Cloud", kind="openai-chat", model="vendor-mini")
        switched = await client.patch("/api/settings", json={"locale": None, "ai_disabled": True})
        assert switched.status_code == 200, switched.text
        response = await client.get("/api/settings/driver")
        assert response.status_code == 200
        assert response.json() == {"kind": "disabled", "fakeAllowed": True}

        cleared = await client.patch("/api/settings", json={"locale": None, "ai_disabled": False})
        assert cleared.status_code == 200, cleared.text
        assert (await client.get("/api/settings/driver")).json() == {
            "kind": "configured",
            "fakeAllowed": True,
        }


async def test_a_configured_environment_tier_answers_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The environment tier is a serving tier like the stored ones: an
    instance pointed at a real adapter by ``NARRE_LLM_PROVIDER`` alone —
    no rows at all — is configured."""
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_LLM_MODEL", "env-model")
    async with _client() as client:
        response = await client.get("/api/settings/driver")

    assert response.status_code == 200
    assert response.json() == {"kind": "configured", "fakeAllowed": True}


async def test_the_read_writes_nothing_and_audits_nothing() -> None:
    """Resolution is a read: no assignment is created, no call is recorded
    — both halves probed, so the name's whole claim can fail."""
    async with _client() as client:
        await _create_model(client, "Default")
        assert (await client.get("/api/settings/driver")).status_code == 200
        assignments = (await client.get("/api/settings/assignments")).json()

    assert assignments == []
    async with Session() as session:
        calls = await session.scalar(text("SELECT count(*) FROM llm_usage_daily"))
    assert calls == 0


async def test_a_lost_provider_key_is_a_named_503(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key its tier can no longer produce fails the read, as it fails the
    tasks read: the same resolution, so the same failure shape — the coded
    503 that names the row, and a card that claims nothing."""
    async with _client() as client:
        await _create_model(client, "Lost key", kind="openai-chat", model="vendor-mini")

        from app.kernel.llm import resolution

        def broken_key(profile_id: object, column: str) -> str:
            raise KeyUnavailableError("the stored key cannot be produced")

        monkeypatch.setattr(resolution, "load_key", broken_key)
        response = await client.get("/api/settings/driver")

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "key-unavailable"
    assert "key" in response.json()["detail"]["detail"]
