"""Full stack for the prompts E2E: its own database, installed through the API.

The Prompts surface is a post-setup surface behind the same setup gate as the
shelf and the settings pages, so every test opens on a freshly installed
instance (the settings suite's pattern): ``installed`` empties the database —
pytest-randomly shuffles, and no test may inherit another's rows — and
completes setup through the real API, the blank path with known answers. The
setup's own novel is deleted again straight after: every test seeds exactly
the population it asserts on through the APIs.

The non-fixture helpers and ``DATABASE`` live in ``helpers.py``; fixtures here
import them from there. The helpers drive the same HTTP surface the browser
uses — real API, real Postgres, never a database insert.
"""

from typing import TYPE_CHECKING

import pytest

from app.capabilities.prompts.e2e.helpers import DATABASE, complete_setup, delete_novel
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import Stack, acquire_stack

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    running = acquire_stack("prompts", database=DATABASE, seed_user=False)
    yield running


@pytest.fixture
def installed(stack: Stack) -> Stack:
    """Every prompts test starts on a freshly installed, empty instance."""
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return stack
