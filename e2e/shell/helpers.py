"""Helpers for the shell E2E: the API steps the tests install the instance through.

``DATABASE`` is defined here once; the tests import it and the API helpers
from this module. The helpers drive the same HTTP surface the browser uses —
real API, real Postgres, never a database insert. The install step is the
settings/writing suites' own (each capability suite carries its copy; the
shell is a suite of its own, so it carries its too — the shared harness is
the kernel's testing stack, imported by ``conftest.py``).
"""

from typing import Any

import httpx

from app.kernel.db import testsupport
from app.kernel.testing.stack import API_URL

DATABASE = testsupport.test_database("narrare_v2_shell_e2e")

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


def set_locale(locale: str) -> None:
    """The stored language choice, written through the settings PATCH the
    language switcher uses — the shell adopts it at boot."""
    with _client() as client:
        response = client.patch("/api/settings", json={"locale": locale})
    response.raise_for_status()
