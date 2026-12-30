"""Helpers for the prompts E2E: the API steps the tests seed the prompts
surfaces through.

``DATABASE`` is defined here once; the fixtures import it and the tests
import the API helpers from this module. The helpers drive the same HTTP
surface the browser uses — real API, real Postgres, never a database
insert. The LLM boundary holds the suite's one permitted fake: a provider
row of kind ``fake`` whose models answer locally, so the live test leg
runs against the wire without a network call — the fake is configuration,
never a test branch (rule 2).
"""

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from app.kernel.db import testsupport
from app.kernel.testing.seed import SETUP_ANSWERS
from app.kernel.testing.seed import complete_setup as _complete_setup
from app.kernel.testing.seed import create_chapter as _create_chapter
from app.kernel.testing.seed import create_novel as _create_novel
from app.kernel.testing.seed import delete_novel as _delete_novel
from app.kernel.testing.seed import write_scene as _write_scene
from app.kernel.testing.stack import API_URL, WEB_URL

DATABASE = testsupport.test_database("narrare_v2_prompts_e2e")


def _client() -> httpx.Client:
    """One client per call against this worker's stack — nothing to leak."""
    return httpx.Client(base_url=API_URL, timeout=30.0)


def complete_setup() -> dict[str, Any]:
    """The one POST that installs the instance; return the provisioning facts."""
    with _client() as client:
        return _complete_setup(client, SETUP_ANSWERS)


def delete_novel(novel_id: str) -> None:
    with _client() as client:
        _delete_novel(client, novel_id)


def create_novel(title: str = "Dead Signal") -> str:
    """One book through the writing API; return its id."""
    with _client() as client:
        return _create_novel(client, title, shape="id")


def create_chapter(novel_id: str, title: str = "") -> str:
    """One chapter under the book; return its id."""
    with _client() as client:
        return _create_chapter(client, novel_id, title, shape="id")


def write_scene(chapter_id: str, body: str, title: str | None = None) -> str:
    """One prose scene under the chapter — the writer's latest-touched scene
    the live test's assembly rides; return its id."""
    with _client() as client:
        return _write_scene(client, chapter_id, body, title=title, shape="id")


def create_fake_provider(name: str = "Lokal-E2E") -> str:
    """One fake-kind provider: no endpoint, no key — its models answer
    locally (the live test's honest mark)."""
    with _client() as client:
        response = client.post("/api/settings/providers", json={"name": name, "kind": "fake"})
    assert response.status_code == 201, response.text
    provider: dict[str, Any] = response.json()
    return str(provider["id"])


def create_model(
    provider_id: str, name: str = "Lokal-Schreiber", model_id: str = "llama3:8b"
) -> str:
    """One model under the provider; the first is the default, so the whole
    cascade — the live test's tier ride included — answers through it."""
    with _client() as client:
        response = client.post(
            "/api/settings/models",
            json={"name": name, "provider_id": provider_id, "model": model_id},
        )
    assert response.status_code == 201, response.text
    model: dict[str, Any] = response.json()
    return str(model["id"])


def set_theme(theme: str | None) -> None:
    """The settings row's theme — the shell adopts it at boot (dark face)."""
    with _client() as client:
        response = client.patch("/api/settings/theme", json={"theme": theme})
    response.raise_for_status()


def save_override(key: str, content: str, novel_id: str | None = None) -> httpx.Response:
    """The raw PUT — the seeding legs read the marks it moves; the refusal
    legs read the status. ``novel_id`` absent saves the global tier."""
    with _client() as client:
        return client.put(
            f"/api/prompts/{key}",
            json={"content": content, "novel_id": novel_id},
        )


def goto_prompts(page: Page) -> Page:
    """Open the Prompts surface and wait for its ready-state surface: the
    page's testid, then the catalog's cards, then the editor — the reads
    only render once they answered."""
    page.goto(f"{WEB_URL}/settings/prompts")
    expect_prompts(page)
    return page


def expect_prompts(page: Page) -> None:
    """The page's own ready face: the testid stood, the catalog answered
    (six bundled keys), the editor opened on the first key."""
    expect(page.get_by_test_id("prompts-page")).to_be_visible()
    expect(page.get_by_test_id("prompt-card")).to_have_count(6)
    expect(page.get_by_test_id("prompts-editor")).to_be_visible()
