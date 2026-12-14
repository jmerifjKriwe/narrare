"""Review Focus 5's cross-door pin: every wire door answers ``ai-disabled``.

The kernel's sentinel is pinned by the kernel suites (the resolvers,
``require_*``); the byte-exact stream pins live in their own capability
suites (writing, chat); the job lane's terminal refusal lives in
``test_knowledge.py``. This file is the plan's Review Focus 5 sweep: the
wire doors of PR 3a, driven through the *real* flag — the user's own
switch, never a monkeypatched resolver — must name ``ai-disabled`` and
never ``llm-not-configured``. A door that grows a second resolution path
cannot quietly keep the old code.

The doors live in their own capability folders — one capability is one
folder, and this sweep imports none of the others — so the pin is
distributed, and this map is what keeps every call site auditable:

- ``writing.continuation`` — here, and byte-exact in the writing suite
  (``test_continuation.py``).
- ``chat.ask`` — here for the real flag's embedding half; the model half's
  own branch is the chat suite's twin (``test_chat.py``).
- ``chat.interview-turn``, ``knowledge.upload``, ``knowledge.search``,
  ``knowledge.extract-enqueue``, ``knowledge.check-enqueue``,
  ``settings.tasks`` — here.
- ``prompts.live-test`` — the prompts folder's own pin
  (``test_prompts_preview_live.py``:
  ``test_a_live_test_for_a_disabled_user_is_a_named_409``), which clears
  the live test's rate-limit window only as its own capability may.
- the job lane (no wire door) — ``test_knowledge.py``:
  ``test_a_disabled_user_ends_the_reembed_as_failed_naming_the_switch``.

The switch outranks every tier, so the doors need no configured model and no
seeded corpus: setup is novels, chapters, a scene and an interview — none of
it AI work.
"""

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import User
from app.kernel.db.session import Session

pytestmark = pytest.mark.timeout(60)

SSE = "sse"
JSON = "json"
ROWS = "rows"

DOORS: list[tuple[str, str]] = [
    ("writing.continuation", SSE),
    ("chat.ask", SSE),
    ("chat.interview-turn", JSON),
    ("knowledge.upload", JSON),
    ("knowledge.search", JSON),
    ("knowledge.extract-enqueue", JSON),
    ("knowledge.check-enqueue", JSON),
    ("settings.tasks", ROWS),
]
"""Every wire door this folder may drive, with the shape its answer takes.

The prompts live-test door is pinned in its own folder (see the map above);
the job lane is not a wire door — its ``JobFailed`` refusal is the
knowledge suite's own pin (``test_knowledge.py``).
"""


def _client() -> AsyncClient:
    """An HTTP client that drives the real application through ASGI."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _set_ai_disabled() -> None:
    """The user's own switch, on: the suite's seeded local user is the row."""
    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        user.ai_disabled = True
        await session.commit()


async def _scene(client: AsyncClient) -> str:
    """One scene of one chapter of one novel, all through the API."""
    novel = (await client.post("/api/writing/novels", json={"title": "Der Nebel"})).json()
    chapter = (
        await client.post(f"/api/writing/novels/{novel['id']}/chapters", json={"title": "Ankunft"})
    ).json()
    scene = await client.post(f"/api/writing/chapters/{chapter['id']}/scenes", json={"body": ""})
    return str(scene.json()["id"])


async def _drive(client: AsyncClient, door: str) -> Any:
    """Drive one door to its refusal, setup included; nothing here needs AI."""
    if door == "writing.continuation":
        scene_id = await _scene(client)
        return await client.post(f"/api/writing/scenes/{scene_id}/continue", json={})
    if door == "chat.ask":
        # The real flag reaches this door through its embedding half first —
        # retrieval is refused before the language model is resolved. The
        # model half's own branch is the chat suite's twin
        # (``test_a_chat_for_a_disabled_user_ends_the_stream_with_the_code``).
        return await client.post("/api/chat/ask", json={"question": "Wo war der Leuchtturm?"})
    if door == "chat.interview-turn":
        novel = (await client.post("/api/writing/novels", json={"title": "Der Nebel"})).json()
        session = (
            await client.post(
                "/api/chat/sessions",
                json={
                    "mode": "knowledge.entity",
                    "novel_id": novel["id"],
                    "entity_type": "character",
                },
            )
        ).json()
        return await client.post(
            f"/api/chat/sessions/{session['id']}/turns", json={"text": "Sie heißt Mira."}
        )
    if door == "knowledge.upload":
        return await client.post(
            "/api/knowledge/documents",
            files={"file": ("Notiz.md", b"Erster Text.", "text/plain")},
        )
    if door == "knowledge.search":
        return await client.post("/api/knowledge/search", json={"query": "Leuchtturm"})
    if door == "knowledge.extract-enqueue":
        novel = (await client.post("/api/writing/novels", json={"title": "Der Nebel"})).json()
        chapter = (
            await client.post(
                f"/api/writing/novels/{novel['id']}/chapters", json={"title": "Ankunft"}
            )
        ).json()
        return await client.post(
            f"/api/knowledge/extraction/{novel['id']}", json={"chapter_id": chapter["id"]}
        )
    if door == "knowledge.check-enqueue":
        novel = (await client.post("/api/writing/novels", json={"title": "Der Nebel"})).json()
        return await client.post(f"/api/knowledge/consistency/{novel['id']}")
    # settings.tasks — the read, not a refusal: the rows state what serves.
    return await client.get("/api/settings/tasks")


@pytest.mark.parametrize(("door", "kind"), DOORS)
async def test_every_call_site_answers_ai_disabled(door: str, kind: str) -> None:
    """The switch stands and the door answers ``ai-disabled`` — its own code,
    never ``llm-not-configured`` (Review Focus 5)."""
    await _set_ai_disabled()
    async with _client() as client:
        response = await _drive(client, door)

    if kind == SSE:
        assert response.status_code == 200
        assert response.text == 'event: error\ndata: {"code": "ai-disabled"}\n\n'
    elif kind == JSON:
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "ai-disabled"
        assert "llm-not-configured" not in response.text
    else:
        assert response.status_code == 200
        rows = response.json()
        routed = [row for row in rows if row["assignable"]]
        assert routed
        assert {row["kind"] for row in routed} == {"none"}
        assert all(row["profile_id"] is None and row["profile_name"] is None for row in routed)
