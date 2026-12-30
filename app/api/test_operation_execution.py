"""Execution proof for the declared operations' real routes.

The catalog lists what an operation offers; the handlers still decide at
execution. These tests drive the real routes and prove the refusals leave no
job row and no LlmAttemptKey row behind for the user.
"""

from asyncio import sleep
from time import monotonic
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.jobs.models import QUEUED, Job
from app.kernel.llm.models import LlmAttemptKey
from app.kernel.llm.repositories import (
    AssignmentRepository,
    ProfileRepository,
    ProviderRepository,
)
from app.kernel.testing.jobs import POLL_INTERVAL_S

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable
    from contextlib import AbstractContextManager

    from fastapi.testclient import TestClient

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()

ALPHA = "Alpha scene text."
BRAVO = "Bravo scene text."


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _reset_ai_state() -> None:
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
    """The local user exists and the AI switch starts off for every test."""
    await _reset_ai_state()
    yield
    await _reset_ai_state()


async def _serving_assignment() -> None:
    """One keyless stored model assigned to the consistency check."""
    async with Session() as session:
        provider = await ProviderRepository(session, LOCAL_USER_ID).create(
            name="Lokal", kind="openai-chat", base_url="http://127.0.0.1:9/v1"
        )
        profile = await ProfileRepository(session, LOCAL_USER_ID).create(
            name="Lokal", provider_id=provider.id, model="acme/turbo-3"
        )
        await AssignmentRepository(session, LOCAL_USER_ID).set(
            "knowledge.check-consistency", profile.id
        )
        await session.commit()


async def _remove_serving_assignment() -> None:
    """Remove the serving model: its assignment, profile and provider row."""
    async with Session() as session:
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


async def _jobs_for_user() -> int:
    async with Session() as session:
        value = await session.scalar(
            select(func.count()).select_from(Job).where(Job.user_id == LOCAL_USER_ID)
        )
    return int(value or 0)


async def _attempts_for_user() -> int:
    async with Session() as session:
        value = await session.scalar(
            select(func.count())
            .select_from(LlmAttemptKey)
            .where(LlmAttemptKey.user_id == LOCAL_USER_ID)
        )
    return int(value or 0)


async def _evidence() -> tuple[int, int]:
    return (await _jobs_for_user(), await _attempts_for_user())


async def _create_novel(client: AsyncClient, title: str) -> dict[str, Any]:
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


async def test_a_check_is_refused_when_the_model_disappears_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    await _serving_assignment()
    jobs_before, calls_before = await _evidence()
    async with _client() as client:
        novel = await _create_novel(client, "Ohne Modell")
        available = await client.get(
            "/api/operations/knowledge.check-consistency/availability",
            params={"novel_id": novel["id"]},
        )
        assert available.status_code == 200, available.text
        assert available.json()["state"] == "ready"
        await _remove_serving_assignment()
        response = await client.post(f"/api/knowledge/consistency/{novel['id']}")

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {"code": "llm-not-configured"}
    assert await _evidence() == (jobs_before, calls_before)


async def test_a_check_is_refused_when_ai_is_switched_off_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    jobs_before, calls_before = await _evidence()
    async with _client() as client:
        novel = await _create_novel(client, "KI aus")
        available = await client.get(
            "/api/operations/knowledge.check-consistency/availability",
            params={"novel_id": novel["id"]},
        )
        assert available.status_code == 200, available.text
        assert available.json()["state"] == "ready"
        switched = await client.patch("/api/settings", json={"ai_disabled": True})
        assert switched.status_code == 200, switched.text
        try:
            response = await client.post(f"/api/knowledge/consistency/{novel['id']}")
        finally:
            restored = await client.patch("/api/settings", json={"ai_disabled": False})
            assert restored.status_code == 200, restored.text

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {"code": "ai-disabled"}
    assert await _evidence() == (jobs_before, calls_before)


async def test_a_foreign_novel_answers_404_once_a_model_serves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    foreign_id = await _foreign_novel()
    jobs_before, _ = await _evidence()
    async with _client() as client:
        response = await client.post(f"/api/knowledge/consistency/{foreign_id}")

    assert response.status_code == 404, response.text
    assert await _jobs_for_user() == jobs_before


async def test_ai_switched_off_and_a_foreign_novel_answer_409_as_the_handler_documents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    foreign_id = await _foreign_novel()
    jobs_before, calls_before = await _evidence()
    async with _client() as client:
        switched = await client.patch("/api/settings", json={"ai_disabled": True})
        assert switched.status_code == 200, switched.text
        try:
            response = await client.post(f"/api/knowledge/consistency/{foreign_id}")
        finally:
            restored = await client.patch("/api/settings", json={"ai_disabled": False})
            assert restored.status_code == 200, restored.text

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {"code": "ai-disabled"}
    assert await _evidence() == (jobs_before, calls_before)


async def test_a_restore_of_a_version_that_belongs_to_another_scene_is_refused() -> None:
    async with _client() as client:
        novel = await _create_novel(client, "Falsche Szene")
        chapter = await client.post(
            f"/api/writing/novels/{novel['id']}/chapters", json={"title": "One"}
        )
        assert chapter.status_code == 201, chapter.text
        first = await client.post(
            f"/api/writing/chapters/{chapter.json()['id']}/scenes",
            json={"title": "First", "body": ALPHA},
        )
        assert first.status_code == 201, first.text
        second = await client.post(
            f"/api/writing/chapters/{chapter.json()['id']}/scenes",
            json={"title": "Second", "body": BRAVO},
        )
        assert second.status_code == 201, second.text
        first_scene = first.json()
        second_scene = second.json()
        snapshot = await client.post(f"/api/writing/scenes/{first_scene['id']}/versions", json={})
        assert snapshot.status_code == 201, snapshot.text
        version = snapshot.json()

        first_versions_before = (
            await client.get(f"/api/writing/scenes/{first_scene['id']}/versions")
        ).json()
        second_versions_before = (
            await client.get(f"/api/writing/scenes/{second_scene['id']}/versions")
        ).json()

        response = await client.post(
            f"/api/writing/scenes/{second_scene['id']}/versions/{version['id']}/restore",
            json={"expected_version": second_scene["body_version"]},
        )

        assert response.status_code == 404, response.text
        assert (await client.get(f"/api/writing/scenes/{second_scene['id']}")).json()[
            "body"
        ] == BRAVO
        assert (
            await client.get(f"/api/writing/scenes/{first_scene['id']}/versions")
        ).json() == first_versions_before
        assert (
            await client.get(f"/api/writing/scenes/{second_scene['id']}/versions")
        ).json() == second_versions_before


async def test_a_ready_check_enqueues_one_job_for_the_users_novel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    baseline = await _jobs_for_user()
    assert baseline >= 0
    async with _client() as client:
        novel = await _create_novel(client, "Positivkontrolle")
        response = await client.post(f"/api/knowledge/consistency/{novel['id']}")

    assert response.status_code == 202, response.text
    payload = response.json()
    assert isinstance(payload.get("job_id"), str) and payload["job_id"]
    assert await _jobs_for_user() == baseline + 1


async def _enqueue_ready_check(client: AsyncClient, title: str) -> str:
    """Create a one-scene novel and enqueue its consistency check."""
    novel = await _create_novel(client, title)
    chapter = await client.post(
        f"/api/writing/novels/{novel['id']}/chapters", json={"title": "Chapter"}
    )
    assert chapter.status_code == 201, chapter.text
    scene = await client.post(
        f"/api/writing/chapters/{chapter.json()['id']}/scenes",
        json={"title": "Scene", "body": ALPHA},
    )
    assert scene.status_code == 201, scene.text
    response = await client.post(f"/api/knowledge/consistency/{novel['id']}")
    assert response.status_code == 202, response.text
    return str(response.json()["job_id"])


def test_clean_worker_tables_is_autouse(request: pytest.FixtureRequest) -> None:
    """The worker-table cleanup is autouse, not something each test must ask for."""
    assert "_clean_worker_tables_before_each_api_test" in request.fixturenames


SETTLE_TIMEOUT_S = 15.0


async def _wait_for_settled(client: TestClient, job_id: str) -> dict[str, Any]:
    """Poll the job's own state route until it settles, or fail on the deadline."""
    deadline = monotonic() + SETTLE_TIMEOUT_S
    last: dict[str, Any] = {}
    while monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in {"done", "failed"}:
            return last
        await sleep(POLL_INTERVAL_S)
    pytest.fail(f"job {job_id} did not settle within {SETTLE_TIMEOUT_S}s (last: {last})")


async def test_cleanup_removes_a_leftover_job_before_a_sentinel_job_runs(
    client_factory: Callable[[], AbstractContextManager[TestClient]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cleanup removes a leftover queued job while the next client runs a sentinel.

    ``_client`` drives the app without a lifespan, so the leftover job L stays
    queued until a worker starts. ``clean_worker_tables`` removes it; then a
    real client lifespan claims and finishes a fresh sentinel job S. S's done
    row and single attempt key prove the worker ran and claimed from the queue,
    while L's id is gone: had cleanup not run, L would have been claimed first
    and executed alongside S.
    """
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    monkeypatch.delenv("NARRE_LLM_PROVIDER", raising=False)
    async with _client() as client:
        leftover_id = await _enqueue_ready_check(client, "Ueberrest")
    async with Session() as session:
        row = await session.scalar(select(Job).where(Job.id == UUID(leftover_id)))
    assert row is not None and row.status == QUEUED
    assert await _evidence() == (1, 0)

    from app.api import conftest as api_conftest

    await api_conftest.clean_worker_tables()
    assert await _evidence() == (0, 0)

    async with _client() as client:
        sentinel_id = await _enqueue_ready_check(client, "Waechter")
    async with Session() as session:
        sentinel = await session.scalar(select(Job).where(Job.id == UUID(sentinel_id)))
    assert sentinel is not None and sentinel.status == QUEUED

    # The client fixture starts with an empty shared pool for the portal loop.
    await api_conftest._empty_the_shared_pool()  # pyright: ignore[reportPrivateUsage]
    with client_factory() as started:
        settled = await _wait_for_settled(started, sentinel_id)
    assert settled["status"] == "done"

    async with Session() as session:
        leftover = await session.scalar(select(Job).where(Job.id == UUID(leftover_id)))
    assert leftover is None
    assert await _jobs_for_user() == 1
    assert await _attempts_for_user() == 1
