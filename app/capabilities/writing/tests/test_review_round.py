"""Review-round regressions: setup guard, empty chapter titles, stream hygiene."""

import json
from collections.abc import AsyncIterator  # noqa: TC003
from typing import TYPE_CHECKING
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.main import app
from app.kernel.db.session import Session
from app.kernel.llm.contract import CompletionEvent, CompletionRequest, Delta
from app.kernel.llm.resolution import ENV_PROVIDERS
from app.kernel.testing.streams import event_names

if TYPE_CHECKING:
    from app.kernel.llm.execution.policy import AttemptObserver

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _remove_users() -> None:
    async with Session() as session:
        await session.execute(text("DELETE FROM users"))
        await session.commit()


def _deltas(body: str) -> list[str]:
    """The text of every SSE data line that carries a delta, in order."""
    deltas: list[str] = []
    for line in body.splitlines():
        if line.startswith("data: "):
            payload = json.loads(line[len("data: ") :])
            if "delta" in payload:
                deltas.append(payload["delta"])
    return deltas


class _FailingProvider:
    """A catalog entry that may echo a frame marker, then dies on the next pull.

    With a marker the delta's text carries the literal ``event: done`` the old
    substring assertion read as a frame; ``event_names`` sees a message, then
    the error. Without one it fails on the first pull, the zero-delta body.
    """

    def __init__(self, marker: str | None = None) -> None:
        self.marker = marker

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        if self.marker is not None:
            yield Delta(self.marker)
        raise RuntimeError("provider unavailable")


async def test_a_novel_cannot_be_created_before_setup() -> None:
    await _remove_users()
    async with _client() as client:
        response = await client.post("/api/writing/novels", json={"title": "Vorzeitig"})
        assert response.status_code == 409
        assert response.json()["detail"] == "setup required"


async def test_a_chapter_can_be_created_without_a_title() -> None:
    async with _client() as client:
        novel = await client.post("/api/writing/novels", json={"title": "Nebel"})
        created = await client.post(f"/api/writing/novels/{novel.json()['id']}/chapters", json={})
        assert created.status_code == 201
        assert created.json()["title"] == ""


async def test_the_continuation_stream_is_not_cached() -> None:
    async with _client() as client:
        novel = await client.post("/api/writing/novels", json={"title": "Nebel"})
        chapter = await client.post(
            f"/api/writing/novels/{novel.json()['id']}/chapters", json={"title": "Kapitel"}
        )
        scene = await client.post(
            f"/api/writing/chapters/{chapter.json()['id']}/scenes", json={"body": "Prosa."}
        )
        response = await client.post(f"/api/writing/scenes/{scene.json()['id']}/continue")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("marker", [None, "event: done"], ids=["no-delta", "marker-delta"])
async def test_a_failing_provider_ends_the_stream_with_an_error_event(
    marker: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(ENV_PROVIDERS, "failing", lambda: _FailingProvider(marker))
    monkeypatch.setenv("NARRE_LLM_PROVIDER", "failing")
    async with _client() as client:
        novel = await client.post("/api/writing/novels", json={"title": "Nebel"})
        chapter = await client.post(
            f"/api/writing/novels/{novel.json()['id']}/chapters", json={"title": "Kapitel"}
        )
        scene = await client.post(
            f"/api/writing/chapters/{chapter.json()['id']}/scenes", json={"body": "Prosa."}
        )
        response = await client.post(f"/api/writing/scenes/{scene.json()['id']}/continue")
        assert response.status_code == 200
        assert _deltas(response.text) == ([] if marker is None else [marker])
        names = event_names(response.text)
        assert "error" in names
        assert "done" not in names
