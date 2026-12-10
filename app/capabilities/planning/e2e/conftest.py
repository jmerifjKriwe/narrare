"""Full stack for the planning E2E: its own database, installed through the API.

The planning surfaces only exist on an installed instance, so every test
opens on a freshly installed one (the knowledge suite's pattern): ``installed``
empties the database — pytest-randomly shuffles, and no test may inherit
another's rows — and completes setup through the real API, the blank path
with known answers. The setup's own novel is deleted again straight after:
the user row is what makes the instance installed, and every test seeds
exactly the population it asserts on through the writing and planning APIs.

The non-fixture helpers and ``DATABASE`` live in ``helpers.py``; fixtures here
import them from there. The helpers drive the same HTTP surface the browser
uses — real API, real Postgres, never a database insert.
"""

from collections.abc import Iterator  # noqa: TC003

import pytest

from app.capabilities.planning.e2e.helpers import DATABASE, complete_setup, delete_novel
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import Stack, acquire_stack


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    running = acquire_stack("planning", database=DATABASE, seed_user=False)
    yield running


@pytest.fixture
def installed(stack: Stack) -> Stack:
    """Every planning test starts on a freshly installed, empty instance.

    One reset, one setup POST, one delete of the setup's own novel: the
    instance is installed (the user row exists) and the population is the
    test's own to seed.
    """
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return stack
