"""The effective task list: which provider serves each known key.

The page's task list no longer mirrors the kernel's keys; it renders one row
per ``KNOWN_TASK_KEYS`` entry and names the tier that actually serves it — the
exact assignment, a sibling's segment assignment, the default model, or the
environment. The list is a read: resolving never writes, audits nothing, and
leaves the assignments untouched.
"""

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import User
from app.kernel.db.session import Session
from app.kernel.llm.repositories import ProfileRepository, ProviderRepository
from app.kernel.llm.resolution import KNOWN_TASK_KEYS
from app.kernel.secrets import KeyUnavailableError, save_key

pytestmark = pytest.mark.timeout(30)


def _client() -> AsyncClient:
    """An HTTP client that drives the real application through ASGI."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _create_model(
    client: AsyncClient, name: str, model: str = "fake-model"
) -> dict[str, object]:
    """Create one fake provider and one model under it, requiring both 201s."""
    provider = await client.post(
        "/api/settings/providers", json={"name": f"{name} Anbieter", "kind": "fake"}
    )
    assert provider.status_code == 201, provider.text
    created = await client.post(
        "/api/settings/models",
        json={"name": name, "provider_id": provider.json()["id"], "model": model},
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


def _row(rows: list[dict[str, object]], task_key: str) -> dict[str, object]:
    """The one row of a task key, so a reordering shows up as a failed lookup."""
    [row] = [row for row in rows if row["task_key"] == task_key]
    return row


async def test_a_gate_refused_default_provider_still_lists_the_tasks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A legacy keyed suffix-named default provider refuses at resolution;
    the tasks read still lists every row (reading ``none``) so the settings
    page loads and the endpoint can be repaired there."""
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    async with Session() as session:
        providers = ProviderRepository(session, LOCAL_USER_ID)
        provider = await providers.create(
            name="Legacy", kind="openai-chat", base_url="http://ollama.lan:11434/v1"
        )
        column = save_key(provider.id, "sk-test-secret")
        await providers.update(provider, api_key=column, api_key_hint="cret")
        await ProfileRepository(session, LOCAL_USER_ID).create(
            name="Legacy model", provider_id=provider.id, model="m", is_default=True
        )
        await session.commit()
    async with _client() as client:
        response = await client.get("/api/settings/tasks")
        driver = await client.get("/api/settings/driver")
    assert response.status_code == 200, response.text
    rows = response.json()
    routed = [row for row in rows if row["assignable"]]
    assert routed and all(row["kind"] == "none" for row in routed)
    assert driver.status_code == 200, driver.text
    assert driver.json()["kind"] == "unconfigured"


async def test_every_known_key_has_exactly_one_row() -> None:
    """The list is the kernel's keys, in their order — no mirror to drift."""
    async with _client() as client:
        response = await client.get("/api/settings/tasks")

    assert response.status_code == 200
    rows = response.json()
    assert [row["task_key"] for row in rows] == list(KNOWN_TASK_KEYS)
    assert len(rows) == len(KNOWN_TASK_KEYS)


async def test_the_environment_tier_reports_the_fake_and_names_no_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no model and no environment choice the fake serves."""
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    async with _client() as client:
        rows = (await client.get("/api/settings/tasks")).json()

    routed = [row for row in rows if row["assignable"]]
    assert {row["kind"] for row in routed} == {"fake"}
    assert all(row["profile_id"] is None and row["profile_name"] is None for row in routed)


async def test_a_task_without_any_tier_reads_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing serves without the switch and the environment choice: every
    routed key says so, names no model and reserves no number."""
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    async with _client() as client:
        rows = (await client.get("/api/settings/tasks")).json()

    routed = [row for row in rows if row["assignable"]]
    assert routed
    assert {row["kind"] for row in routed} == {"none"}
    assert all(
        row["profile_id"] is None
        and row["profile_name"] is None
        and row["output_profile"] is None
        and row["resolved_output_tokens"] is None
        for row in routed
    )


async def test_a_disabled_user_reads_none_for_every_routed_task() -> None:
    """The user's own switch stands: no row names a model, because no tier
    may serve — a stored default model changes nothing.

    The rows answer ``none``, not the stored model: a regression here would
    have the settings page name a model every generation refuses (Review
    Focus 5; the plan's Task 2 pins this read)."""
    async with _client() as client:
        await _create_model(client, "Default")

    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        user.ai_disabled = True
        await session.commit()

    async with _client() as client:
        rows = (await client.get("/api/settings/tasks")).json()

    routed = [row for row in rows if row["assignable"]]
    assert routed
    assert {row["kind"] for row in routed} == {"none"}
    assert all(
        row["profile_id"] is None
        and row["profile_name"] is None
        and row["output_profile"] is None
        and row["resolved_output_tokens"] is None
        for row in routed
    )


async def test_the_environment_tier_reports_its_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``NARRE_LLM_PROVIDER`` names the serving adapter when no model does."""
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "openai-compatible")
    monkeypatch.setenv("NARRE_LLM_MODEL", "env-model")
    async with _client() as client:
        rows = (await client.get("/api/settings/tasks")).json()

    routed = [row for row in rows if row["assignable"]]
    assert {row["kind"] for row in routed} == {"openai-chat"}
    assert all(row["profile_id"] is None and row["profile_name"] is None for row in routed)


async def test_an_exact_assignment_names_that_model() -> None:
    """The task's own assignment is the first tier, and the row names it."""
    async with _client() as client:
        await _create_model(client, "Default")
        second = await _create_model(client, "Second")
        await client.put("/api/settings/assignments/chat.ask", json={"profile_id": second["id"]})
        rows = (await client.get("/api/settings/tasks")).json()

    assert _row(rows, "chat.ask") == {
        "task_key": "chat.ask",
        "profile_id": second["id"],
        "profile_name": "Second",
        "kind": "fake",
        "assignable": True,
        "output_profile": "balanced",
        "resolved_output_tokens": 4_096,
    }
    # The keys without an assignment still follow the default model.
    assert _row(rows, "writing.continuation")["profile_name"] == "Default"


async def test_the_audit_only_key_is_not_routed_and_not_assignable() -> None:
    """``settings.test`` is audited by the probe, never served by the cascade."""
    async with _client() as client:
        await _create_model(client, "Default")
        rows = (await client.get("/api/settings/tasks")).json()

    assert _row(rows, "settings.test") == {
        "task_key": "settings.test",
        "profile_id": None,
        "profile_name": None,
        "kind": "audit",
        "assignable": False,
        "output_profile": None,
        "resolved_output_tokens": None,
    }
    assert all(row["assignable"] is True for row in rows if row["task_key"] != "settings.test")


async def test_a_task_inherits_the_segment_prefix_assignment() -> None:
    """A sibling's assignment stands in for the segment, visibly."""
    async with _client() as client:
        await _create_model(client, "Default")
        second = await _create_model(client, "Second")
        await client.put(
            "/api/settings/assignments/knowledge.check-consistency",
            json={"profile_id": second["id"]},
        )
        rows = (await client.get("/api/settings/tasks")).json()

    inherited = _row(rows, "knowledge.extract-entities")
    assert inherited["profile_id"] == second["id"]
    assert inherited["profile_name"] == "Second"


async def test_a_task_without_an_assignment_inherits_the_default() -> None:
    """The default model is the third tier; every row names it."""
    async with _client() as client:
        default = await _create_model(client, "Default")
        await _create_model(client, "Second")
        rows = (await client.get("/api/settings/tasks")).json()

    for row in rows:
        if not row["assignable"]:
            continue
        assert row["profile_id"] == default["id"]
        assert row["profile_name"] == "Default"


async def test_listing_tasks_writes_nothing_and_audits_nothing() -> None:
    """Resolution is a read: no assignment is created, no call is recorded."""
    async with _client() as client:
        await _create_model(client, "Default")
        assert (await client.get("/api/settings/tasks")).status_code == 200
        assignments = (await client.get("/api/settings/assignments")).json()

    assert assignments == []
    async with Session() as session:
        calls = await session.scalar(text("SELECT count(*) FROM llm_usage_daily"))
    assert calls == 0


async def test_task_rows_carry_the_profile_and_the_resolved_number() -> None:
    """The honesty seam: each row names the task's profile and the number a
    call reserves — min(target, the model's stored ceiling), the target
    uncapped when no ceiling is stored."""
    async with _client() as client:
        await _create_model(client, "Default")
        provider = await client.post(
            "/api/settings/providers", json={"name": "Capped Anbieter", "kind": "fake"}
        )
        assert provider.status_code == 201, provider.text
        created = await client.post(
            "/api/settings/models",
            json={
                "name": "Capped",
                "provider_id": provider.json()["id"],
                "model": "fake-model",
                "max_output_tokens": 512,
            },
        )
        assert created.status_code == 201, created.text
        await client.put(
            "/api/settings/assignments/knowledge.extract-entities",
            json={"profile_id": created.json()["id"], "output_profile": "comprehensive"},
        )
        await client.put(
            "/api/settings/assignments/chat.ask",
            json={"profile_id": created.json()["id"], "output_profile": 300},
        )
        rows = (await client.get("/api/settings/tasks")).json()

    # 32 768 capped at the model's stored 512.
    extraction = _row(rows, "knowledge.extract-entities")
    assert (extraction["output_profile"], extraction["resolved_output_tokens"]) == (
        "comprehensive",
        512,
    )
    # The custom 300 rides: under the ceiling, the number itself answers.
    chat = _row(rows, "chat.ask")
    assert (chat["output_profile"], chat["resolved_output_tokens"]) == ("custom", 300)
    # No assignment: balanced — and the default model stores no ceiling, so
    # the target stands uncapped, shown as is.
    continuation = _row(rows, "writing.continuation")
    assert (continuation["output_profile"], continuation["resolved_output_tokens"]) == (
        "balanced",
        4_096,
    )


async def test_a_lost_provider_key_is_a_named_503(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key its tier can no longer produce fails the read, not the whole page.

    The list resolves every routable key, so a lost key is the read's failure:
    the coded 503 names it (as discovery answers a lost key), and the client
    can keep the models it did receive.
    """
    monkeypatch.setenv("NARRE_KEYRING", "off")
    monkeypatch.setenv("NARRE_SECRET_KEY", Fernet.generate_key().decode())
    async with _client() as client:
        provider = await client.post(
            "/api/settings/providers",
            json={
                "name": "Lost key",
                "kind": "openai-chat",
                "base_url": "http://127.0.0.1:9/v1",
                "api_key": "sk-lost-key",
            },
        )
        assert provider.status_code == 201, provider.text
        created = await client.post(
            "/api/settings/models",
            json={
                "name": "Lost key model",
                "provider_id": provider.json()["id"],
                "model": "vendor-mini",
            },
        )
        assert created.status_code == 201, created.text

        from app.kernel.llm import resolution

        def broken_key(profile_id: object, column: str) -> str:
            raise KeyUnavailableError("the stored key cannot be produced")

        monkeypatch.setattr(resolution, "load_key", broken_key)
        response = await client.get("/api/settings/tasks")

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "key-unavailable"
    assert "key" in response.json()["detail"]["detail"]
