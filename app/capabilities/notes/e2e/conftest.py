"""Full stack for the notes E2E: its own database, installed through the API.

The scratchpad only exists on an installed instance, so every test opens
on a freshly installed one (the planning suite's pattern): ``installed``
empties the database — pytest-randomly shuffles, and no test may inherit
another's rows — and completes setup through the real API. The setup's
own novel is deleted again straight after: the user row is what makes
the instance installed, and every test seeds exactly the population it
asserts on through the notes API.

The non-fixture helpers and ``DATABASE`` live in ``helpers.py``; fixtures
here import them from there.
"""

from collections.abc import Iterator  # noqa: TC003

import pytest

from app.capabilities.notes.e2e.helpers import DATABASE, complete_setup, delete_novel
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import Stack, acquire_stack


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    running = acquire_stack("notes", database=DATABASE, seed_user=False)
    yield running


@pytest.fixture
def installed(stack: Stack) -> Stack:
    """Every notes test starts on a freshly installed, empty instance."""
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return stack
