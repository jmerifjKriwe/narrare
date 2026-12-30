"""Helpers for the chat E2E: the shared database name and the installed baseline."""

import httpx

from app.kernel.db import testsupport
from app.kernel.testing.db_rows import reset
from app.kernel.testing.seed import complete_setup as _complete_setup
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
        _complete_setup(client, SETUP_ANSWERS, status_check="exact")
