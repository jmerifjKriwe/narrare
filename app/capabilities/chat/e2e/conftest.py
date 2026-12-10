"""One chat app stack, attached to the image or spawned for local PR runs.

The non-fixture ``DATABASE`` lives in ``helpers.py``; fixtures here import
it from there.
"""

from collections.abc import Iterator  # noqa: TC003

import httpx
import pytest

from app.capabilities.chat.e2e.helpers import DATABASE
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import API_URL, ATTACH, Stack, acquire_stack

SETUP_ANSWERS: dict[str, str] = {"novel_title": "Das Chat-Buch"}


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    """Attach seeds only the local user; spawn starts an uninstalled clean stack."""
    running = acquire_stack("chat", database=DATABASE, seed_user=ATTACH)
    yield running


@pytest.fixture(scope="module")
def installed(stack: Stack) -> Stack:
    """Give both modes an installed instance without resetting an attached image."""
    if ATTACH:
        return stack
    reset(DATABASE)
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        # Task 7's exactly-one contract: the seeding states the no-AI way
        # forward, then switches it off — restoring the pre-3b state (flag
        # false, no provider) the chat modes assume. A suite wanting the
        # disabled state PATCHes true itself.
        response = client.post("/api/setup", json={**SETUP_ANSWERS, "ai_disabled": True})
        assert response.status_code == 201
        response.raise_for_status()
        switched = client.patch("/api/settings", json={"locale": None, "ai_disabled": False})
        switched.raise_for_status()
    return stack
