"""Helpers for the planning E2E: the API steps the tests seed the planning
surfaces through.

``DATABASE`` is defined here once; the fixtures import it and the tests
import the API helpers from this module. The helpers drive the same HTTP
surface the browser uses —
real API, real Postgres, never a database insert. No provider fake is needed
here at all: planning is pure CRUD and deterministic structure math, so the
suite seeds events, scene aggregates, stages and remaps through the product's
own doors and reads the server's truth back through the same doors after every
write the browser makes.
"""

from typing import Any
from uuid import uuid4

import httpx
from playwright.sync_api import Page, expect

from app.kernel.db import testsupport
from app.kernel.testing.stack import API_URL, WEB_URL

DATABASE = testsupport.test_database("narrare_v2_planning_e2e")

# The blank path's known answers — the wizard's step-1 defaults and one of
# each settings vocabulary, so the installed instance is a real, complete one.
SETUP_ANSWERS: dict[str, Any] = {
    "novel_title": "Das Atelier-Buch",
    "genre": "Literarische Belletristik",
    "target_words": 65000,
    "author_typology": "plantser",
    "dramatic_form": "three-act",
    "ai_role": "lektor",
    "canon_strictness": 3,
}


def _client() -> httpx.Client:
    """One client per call against this worker's stack — nothing to leak."""
    return httpx.Client(base_url=API_URL, timeout=30.0)


def complete_setup() -> dict[str, Any]:
    """The one POST that installs the instance; return the provisioning facts."""
    with _client() as client:
        # Task 7's exactly-one contract: the seeding states the no-AI way
        # forward, then switches it off — restoring the pre-3b state (flag
        # false, no provider) every suite family assumes. A suite wanting
        # the disabled state PATCHes true itself.
        response = client.post("/api/setup", json={**SETUP_ANSWERS, "ai_disabled": True})
        response.raise_for_status()
        switched = client.patch("/api/settings", json={"locale": None, "ai_disabled": False})
        switched.raise_for_status()
    result: dict[str, Any] = response.json()
    assert result["novel_title"] == SETUP_ANSWERS["novel_title"]
    return result


def delete_novel(novel_id: str) -> None:
    with _client() as client:
        response = client.delete(f"/api/writing/novels/{novel_id}")
    response.raise_for_status()


def create_novel(title: str, *, target_words: int | None = None) -> dict[str, Any]:
    """Seed one book through the writing API — the shelf's own create door."""
    body: dict[str, Any] = {"title": title}
    if target_words is not None:
        body["target_words"] = target_words
    with _client() as client:
        response = client.post("/api/writing/novels", json=body)
    response.raise_for_status()
    novel: dict[str, Any] = response.json()
    return novel


def create_chapter(novel_id: str, title: str = "") -> dict[str, Any]:
    with _client() as client:
        response = client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": title})
    response.raise_for_status()
    chapter: dict[str, Any] = response.json()
    return chapter


def write_scene(chapter_id: str, body: str, *, title: str | None = None) -> dict[str, Any]:
    """Write one prose scene through the writing API — the manuscript's own
    door; planning reads the row back, it never writes it."""
    payload: dict[str, Any] = {"body": body}
    if title is not None:
        payload["title"] = title
    with _client() as client:
        response = client.post(f"/api/writing/chapters/{chapter_id}/scenes", json=payload)
    response.raise_for_status()
    scene: dict[str, Any] = response.json()
    return scene


def mint() -> str:
    """A client-minted scene id — the dock's own rule: an id no row owns is
    the PUT's create."""
    return str(uuid4())


def scene(
    title: str = "",
    *,
    purpose: str = "",
    conflict: str = "",
    resolution: str = "",
    beats: list[str] | None = None,
    status: str = "planned",
) -> dict[str, Any]:
    """One SceneUpsert body, the id minted here — the aggregate PUT's shape."""
    return {
        "id": mint(),
        "title": title,
        "purpose": purpose,
        "conflict": conflict,
        "resolution": resolution,
        "beats": beats if beats is not None else [],
        "status": status,
    }


def save_scenes(novel_id: str, chapter_id: str, scenes: list[dict[str, Any]]) -> dict[str, Any]:
    """Write the chapter's whole scene list through the aggregate PUT — the
    dock's own save door, and the suite's seed seam for scenes with plans."""
    with _client() as client:
        response = client.put(
            f"/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes",
            json={"scenes": scenes},
        )
    response.raise_for_status()
    aggregate: dict[str, Any] = response.json()
    return aggregate


def read_scenes(novel_id: str, chapter_id: str) -> dict[str, Any]:
    """The chapter's aggregate — the server's truth behind the dock."""
    with _client() as client:
        response = client.get(f"/api/planning/novels/{novel_id}/chapters/{chapter_id}/scenes")
    response.raise_for_status()
    aggregate: dict[str, Any] = response.json()
    return aggregate


def create_event(novel_id: str, **fields: Any) -> dict[str, Any]:
    """Seed one timeline event through the planning API."""
    with _client() as client:
        response = client.post(f"/api/planning/novels/{novel_id}/timeline-events", json=fields)
    response.raise_for_status()
    event: dict[str, Any] = response.json()
    return event


def list_events(novel_id: str) -> list[dict[str, Any]]:
    """The novel's events in the server's manual order."""
    with _client() as client:
        response = client.get(f"/api/planning/novels/{novel_id}/timeline-events")
    response.raise_for_status()
    events: list[dict[str, Any]] = response.json()
    return events


def get_storyboard(novel_id: str) -> dict[str, Any]:
    """The novel's storyboard read — structure, stages, chapter rows."""
    with _client() as client:
        response = client.get(f"/api/planning/novels/{novel_id}/storyboard")
    response.raise_for_status()
    storyboard: dict[str, Any] = response.json()
    return storyboard


def remap(novel_id: str, structure_id: str, *, confirm: bool) -> httpx.Response:
    """The raw remap call for the refusal legs — the status is the finding."""
    with _client() as client:
        return client.post(
            f"/api/planning/novels/{novel_id}/remap",
            json={"structure_id": structure_id, "confirm": confirm},
        )


def set_theme(theme: str) -> None:
    """The settings row's theme — the shell adopts it at boot (dark face)."""
    with _client() as client:
        response = client.patch("/api/settings/theme", json={"theme": theme})
    response.raise_for_status()


def goto_timeline(page: Page, novel_id: str) -> None:
    """Open the chronology and wait for its ready-state surface."""
    page.goto(f"{WEB_URL}/novels/{novel_id}/planning/timeline")
    expect(page.get_by_test_id("timeline-page")).to_be_visible()


def goto_storyboard(page: Page, novel_id: str) -> None:
    """Open the storyboard and wait for its ready-state surface."""
    page.goto(f"{WEB_URL}/novels/{novel_id}/planning/storyboard")
    expect(page.get_by_test_id("storyboard-page")).to_be_visible()


def goto_causality(page: Page, novel_id: str) -> None:
    """Open the causality strip and wait for its ready-state surface."""
    page.goto(f"{WEB_URL}/novels/{novel_id}/planning/causality")
    expect(page.get_by_test_id("causality-page")).to_be_visible()
