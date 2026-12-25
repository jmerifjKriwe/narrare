"""Helpers for the chat E2E: the shared database name and the installed baseline."""

import httpx

from app.kernel.db import testsupport
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import API_URL

DATABASE = testsupport.test_database()

SETUP_ANSWERS: dict[str, str] = {"novel_title": "Das Chat-Buch"}


def install_instance() -> None:
    """Reset and install one clean chat instance through the real setup API."""
    reset(DATABASE)
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        # Task 7's exactly-one contract: the seeding states the no-AI way
        # forward, then switches it off — restoring the pre-3b state (flag
        # false, no provider) the chat modes assume. A suite wanting the
        # disabled state PATCHes true itself.
        response = client.post("/api/setup", json={**SETUP_ANSWERS, "ai_disabled": True})
        assert response.status_code == 201, response.text
        switched = client.patch("/api/settings", json={"locale": None, "ai_disabled": False})
        assert switched.status_code == 200, switched.text
