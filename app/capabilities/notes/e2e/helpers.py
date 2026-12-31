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

from playwright.sync_api import Page, expect

from app.kernel.db import testsupport
from app.kernel.testing.fixtures import api_client as _client
from app.kernel.testing.fixtures import complete_setup as complete_setup
from app.kernel.testing.fixtures import delete_novel as delete_novel
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t

DATABASE = testsupport.test_database("narrare_v2_notes_e2e")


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
