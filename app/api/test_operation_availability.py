"""The availability route: one read-only answer for the knowledge pre-check.

The route answers C7 and C8 from the operation registry, the mounted binding,
the user-scoped novel repository and the one model resolution cascade. These
tests drive the real app and the real test database; the only providers are
the permitted fakes under the development switch.
"""

from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import text

from app.api import operations
from app.api.main import app
from app.api.operations import Availability
from app.api.operations_router import router as operations_router
from app.capabilities.knowledge.prompts import CONSISTENCY_KEY
from app.generated import operations as generated_operations
from app.generated.operations import OPERATIONS, RetiredOperationView
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.llm.repositories import (
    AssignmentRepository,
    ProfileRepository,
    ProviderRepository,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()
AVAILABILITY = "/api/operations/knowledge.check-consistency/availability"


def _client(application: FastAPI = app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=application), base_url="http://localhost")


async def _reset_ai_config() -> None:
    """The local user exists, AI is on and no stored provider serves."""
    await seed_user(LOCAL_USER_ID)
    async with Session() as session:
        await session.execute(
            text("UPDATE users SET ai_disabled = false WHERE id = :id"),
            {"id": LOCAL_USER_ID},
        )
        await session.execute(
            text("DELETE FROM task_assignments WHERE user_id = :id"),
            {"id": LOCAL_USER_ID},
        )
        await session.execute(
            text("DELETE FROM provider_profiles WHERE user_id = :id"),
            {"id": LOCAL_USER_ID},
        )
        await session.execute(
            text("DELETE FROM llm_providers WHERE user_id = :id"),
            {"id": LOCAL_USER_ID},
        )
        await session.commit()


@pytest.fixture(autouse=True)
async def _installed_local_user() -> AsyncIterator[None]:
    await _reset_ai_config()
    yield
    await _reset_ai_config()


async def _create_novel(client: AsyncClient, title: str = "Roman") -> dict[str, Any]:
    response = await client.post("/api/writing/novels", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()


async def _foreign_novel() -> str:
    await seed_user(OTHER_USER)
    async with Session() as session:
        novel = Novel(user_id=OTHER_USER, title="Fremder Roman")
        session.add(novel)
        await session.commit()
        return str(novel.id)


async def _availability(client: AsyncClient, novel_id: str) -> Any:
    return await client.get(AVAILABILITY, params={"novel_id": novel_id})


async def test_a_serving_model_answers_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    async with _client() as client:
        novel = await _create_novel(client)
        response = await _availability(client, novel["id"])

    assert response.status_code == 200, response.text
    assert response.json() == {
        "operation_id": "knowledge.check-consistency",
        "state": "ready",
        "reason": None,
    }


async def test_ai_switched_off_answers_unavailable_ai_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    async with _client() as client:
        novel = await _create_novel(client)
        switched = await client.patch("/api/settings", json={"ai_disabled": True})
        assert switched.status_code == 200, switched.text
        response = await _availability(client, novel["id"])

    assert response.status_code == 200, response.text
    assert response.json() == {
        "operation_id": "knowledge.check-consistency",
        "state": "unavailable",
        "reason": "ai-disabled",
    }


async def test_no_serving_tier_answers_unavailable_llm_not_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    async with _client() as client:
        novel = await _create_novel(client)
        response = await _availability(client, novel["id"])

    assert response.status_code == 200, response.text
    assert response.json() == {
        "operation_id": "knowledge.check-consistency",
        "state": "unavailable",
        "reason": "llm-not-configured",
    }


async def test_a_key_that_cannot_be_produced_answers_unavailable_key_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.kernel.llm.resolution as resolution
    from app.kernel.secrets import KeyUnavailableError

    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    async with Session() as session:
        provider = await ProviderRepository(session, LOCAL_USER_ID).create(
            name="Broken", kind="openai-chat", base_url="https://api.vendor.example/v1"
        )
        profile = await ProfileRepository(session, LOCAL_USER_ID).create(
            name="Broken model", provider_id=provider.id, model="acme/turbo-3"
        )
        await AssignmentRepository(session, LOCAL_USER_ID).set(CONSISTENCY_KEY, profile.id)
        await session.commit()

    def lost_key(profile_id: Any, column: str) -> str:
        raise KeyUnavailableError(f"the key of provider {profile_id}")

    monkeypatch.setattr(resolution, "load_key", lost_key)
    async with _client() as client:
        novel = await _create_novel(client)
        response = await _availability(client, novel["id"])

    assert response.status_code == 200, response.text
    assert response.json() == {
        "operation_id": "knowledge.check-consistency",
        "state": "unavailable",
        "reason": "key-unavailable",
    }


async def test_an_unknown_a_deleted_and_a_foreign_novel_answer_the_same_forbidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    foreign_id = await _foreign_novel()
    async with _client() as client:
        novel = await _create_novel(client, "Geloescht")
        deleted = await client.delete(f"/api/writing/novels/{novel['id']}")
        assert deleted.status_code == 204, deleted.text
        unknown = await _availability(client, str(uuid4()))
        gone = await _availability(client, novel["id"])
        foreign = await _availability(client, foreign_id)

    assert unknown.status_code == 200, unknown.text
    assert gone.status_code == 200, gone.text
    assert foreign.status_code == 200, foreign.text
    expected = {
        "operation_id": "knowledge.check-consistency",
        "state": "forbidden",
        "reason": None,
    }
    assert unknown.json() == expected
    assert gone.json() == expected
    assert foreign.json() == expected


async def test_a_forbidden_target_reads_no_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    foreign_id = await _foreign_novel()
    calls: list[tuple[object, ...]] = []
    original = operations.resolve_provider

    async def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append(args)
        return await original(*args, **kwargs)

    monkeypatch.setattr(operations, "resolve_provider", counting)
    async with _client() as client:
        unknown = await _availability(client, str(uuid4()))
        foreign = await _availability(client, foreign_id)

    assert unknown.status_code == 200, unknown.text
    assert foreign.status_code == 200, foreign.text
    assert unknown.json()["state"] == "forbidden"
    assert foreign.json()["state"] == "forbidden"
    assert calls == []


async def test_an_operation_without_a_check_answers_404() -> None:
    async with _client() as client:
        response = await client.get(
            "/api/operations/writing.restore-scene-version/availability",
            params={"novel_id": str(uuid4())},
        )
    assert response.status_code == 404, response.text


async def test_an_unknown_a_retired_and_an_unmounted_operation_answer_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    retired = RetiredOperationView(
        id="knowledge.retired-check",
        replaced_by="knowledge.check-consistency",
        reason="replaced by the current check",
    )
    assert retired.id not in {operation.id for operation in OPERATIONS}
    monkeypatch.setattr(generated_operations, "RETIRED", (*generated_operations.RETIRED, retired))

    mounted_only = FastAPI()
    mounted_only.include_router(operations_router)
    async with _client() as client:
        novel = await _create_novel(client)
        params = {"novel_id": novel["id"]}
        successor = await client.get(
            f"/api/operations/{retired.replaced_by}/availability", params=params
        )
        unknown = await client.get(
            "/api/operations/knowledge.no-such-operation/availability",
            params=params,
        )
        old = await client.get(
            f"/api/operations/{retired.id}/availability",
            params=params,
        )
    async with _client(mounted_only) as client:
        unmounted = await _availability(client, novel["id"])

    assert successor.status_code == 200, successor.text
    assert successor.json() == {
        "operation_id": retired.replaced_by,
        "state": "ready",
        "reason": None,
    }
    assert unknown.status_code == 404, unknown.text
    assert old.status_code == 404, old.text
    assert unmounted.status_code == 404, unmounted.text
    assert unknown.json() == old.json() == unmounted.json()


async def test_a_missing_or_malformed_target_answers_422() -> None:
    async with _client() as client:
        missing = await client.get(AVAILABILITY)
        malformed = await client.get(AVAILABILITY, params={"novel_id": "kein-uuid"})

    assert missing.status_code == 422, missing.text
    assert malformed.status_code == 422, malformed.text


def test_an_inconsistent_pairing_cannot_be_built() -> None:
    with pytest.raises(ValidationError):
        Availability(state="ready", reason="ai-disabled")
    with pytest.raises(ValidationError):
        Availability(state="forbidden", reason="llm-not-configured")
    with pytest.raises(ValidationError):
        Availability(state="unavailable", reason=None)


async def test_the_answer_carries_only_id_state_and_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    async with _client() as client:
        novel = await _create_novel(client)
        response = await _availability(client, novel["id"])

    assert response.status_code == 200, response.text
    assert set(response.json()) == {"operation_id", "state", "reason"}
