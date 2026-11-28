"""One chat app stack, attached to the image or spawned for local PR runs."""

from collections.abc import Iterator  # noqa: TC003

import httpx
import pytest

from app.kernel.db import testsupport
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import API_URL, ATTACH, Stack, acquire_stack

DATABASE = testsupport.test_database()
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
        response = client.post("/api/setup", json=SETUP_ANSWERS)
        assert response.status_code == 201
        response.raise_for_status()
    return stack
