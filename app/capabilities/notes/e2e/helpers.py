"""Helpers for the notes E2E: the API steps the tests seed the scratchpad
through, and the rail-door walk onto the page.

``DATABASE`` is defined here once; the fixtures import it and the tests
import the API helpers from this module. The helpers drive the same HTTP
surface the browser uses — real API, real Postgres, never a database
insert (the ``rows()`` read-back in the tests is the one direct read, and
it only reads). No provider fake is needed: notes are pure CRUD, so the
suite seeds through the product's own API and reads the server's truth
back after every write the browser makes.
"""

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from app.kernel.db import testsupport
from app.kernel.testing.stack import API_URL, WEB_URL
from app.kernel.testing.texts import t

DATABASE = testsupport.test_database("narrare_v2_notes_e2e")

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
        # The seeding states the no-AI way forward, then switches it off —
        # restoring the flag-false state every suite family assumes.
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


def create_note(**overrides: Any) -> dict[str, Any]:
    """Seed one note through the notes API — the scratchpad's own door."""
    payload: dict[str, Any] = {"body": "a seeded thought"}
    payload.update(overrides)
    with _client() as client:
        response = client.post("/api/notes", json=payload)
        response.raise_for_status()
    return response.json()


def list_notes(**params: str) -> list[dict[str, Any]]:
    """Read the server's truth back through the same door the browser uses."""
    with _client() as client:
        response = client.get("/api/notes", params=params or None)
        response.raise_for_status()
    return response.json()


def goto_notes(page: Page) -> None:
    """Walk the rail's Notizen door from the shelf onto the scratchpad —
    the door is the global entry, so the leg starts at ``/`` and clicks it
    rather than deep-linking the route."""
    page.goto(f"{WEB_URL}/")
    rail = page.locator("aside").filter(
        has=page.get_by_role("navigation", name=t("shell.nav.label"))
    )
    door = rail.get_by_role("link", name=t("shell.nav.notes"))
    expect(door).to_have_attribute("href", "/notes")
    door.click()
    expect(page.get_by_test_id("notes-page")).to_be_visible()
    expect(door).to_have_attribute("aria-current", "page")
