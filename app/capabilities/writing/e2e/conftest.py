"""Full stack for the writing E2E: its own database, installed through the API.

The shelf only exists on an installed instance, so every shelf test opens on
a freshly installed one: ``installed`` empties the database (the setup suite's
fresh-instance pattern — pytest-randomly shuffles, and no test may inherit
another's rows) and completes setup through the real API — the blank path
with known answers, one POST, never a wizard walkthrough. The setup's own
novel is deleted again straight after: the user row is what makes the
instance installed, and every test seeds the shelf's population it asserts on
through the writing API. The user row keeps the four atelier answers setup
wrote — the inheritance source lives there, not on any book (#905).
``installed_with_atelier`` is the same install with the setup novel kept
standing as the shelf's one book, so the dialog's inheritance face has the
setup book beside the atelier row. ``uninstalled`` is the same stack's
second face: emptied and NOT set up — the pre-setup gate's precondition.

The non-fixture helpers and ``DATABASE`` live in ``helpers.py``; fixtures here
import them from there. The helpers drive the same HTTP surface the browser
uses — real API, real Postgres, never a database insert.
"""

from collections.abc import Iterator  # noqa: TC003

import pytest

from app.capabilities.writing.e2e.helpers import DATABASE, complete_setup, delete_novel
from app.kernel.llm.fake import STREAM_CHUNK_DELAY_ENV
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import ATTACH, Stack, acquire_stack


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    """The writing stack holds every prose stream open for a beat between
    delta chunks: #899 runs axe against the live streaming face, and the fake
    otherwise crosses localhost before the assertion can see it."""
    running = acquire_stack(
        "writing",
        database=DATABASE,
        seed_user=False,
        env={STREAM_CHUNK_DELAY_ENV: "1500"},
    )
    yield running


@pytest.fixture(scope="module")
def bare_stack() -> Iterator[Stack]:
    """The same stack with no AI configuration at all: no fake switch, no
    LLM provider, no embedding provider. A distinct environment makes
    ``acquire_stack`` hand the one API port over instead of reusing the
    configured stack, so only one stack is alive at a time.

    An attached instance cannot serve this face: the container brought its
    own environment and was already spawned with it, so a bare instance
    cannot be produced here.
    """
    if ATTACH:
        pytest.skip("a bare instance needs a spawned stack")
    running = acquire_stack(
        "writing",
        database=DATABASE,
        seed_user=False,
        env={
            "NARRE_ALLOW_FAKE": "",
            "NARRE_EMBEDDING_PROVIDER": "",
            "NARRE_LLM_PROVIDER": "",
        },
    )
    yield running


def _reset_database(stack: Stack) -> None:
    if ATTACH:
        reset(DATABASE)
    else:
        # Leftover requests from the previous page can deadlock with TRUNCATE.
        stack.reset_database()


@pytest.fixture
def installed(stack: Stack) -> Stack:
    """Every shelf test starts on a freshly installed, empty shelf.

    One reset, one setup POST, one delete of the setup's own novel: the
    instance is installed (the user row exists, carrying the atelier's four
    answers setup wrote) and the shelf's population is the test's own to seed.
    """
    _reset_database(stack)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return stack


@pytest.fixture
def installed_with_atelier(stack: Stack) -> Stack:
    """The installed instance with its first book still standing: setup's
    own novel is NOT deleted, so the shelf carries one book — the inheritance
    face of the new-book dialog (spec 7) reads its answers from the user row
    setup wrote in the same transaction. The population is exactly the setup
    book; the test seeds nothing else."""
    _reset_database(stack)
    complete_setup()
    return stack


@pytest.fixture
def uninstalled(stack: Stack) -> Stack:
    """The suite instance's second face: emptied, nobody has set up yet."""
    _reset_database(stack)
    return stack
