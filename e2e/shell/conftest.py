"""Full stack for the shell E2E: its own database, installed through the API.

The shell-level suite (the help centre's TopBar door lives in the shell, not
in any capability) follows the capability suites' pattern: the kernel's
testing stack is the shared harness; this conftest only names the shell's
own database and installs a fresh instance per test (``installed`` empties
the database — pytest-randomly shuffles, and no test may inherit another's
rows — and completes setup through the real API, the blank path with known
answers, then retires the setup's own novel).

The one exception is the update check: the stack's ``NARRE_UPDATE_CHECK_URL``
points at the session's ``ReleaseVendor`` (a real local server), so the
release-notes leg exercises the browser, the API and the release source
without GitHub. The vendor's default tag is the running version — every
other test sees no banner.

The non-fixture helpers and ``DATABASE`` live in ``helpers.py``; fixtures here
import them from there.
"""

from collections.abc import Iterator  # noqa: TC003
from typing import TYPE_CHECKING

import pytest

from app.kernel.db.testsupport import attached, drop_run_databases
from app.kernel.testing.release_vendor import ReleaseVendor
from app.kernel.testing.stack import Stack, acquire_stack, stop_capability_stacks, stop_shared_web
from e2e.shell.helpers import DATABASE, complete_setup, delete_novel

if TYPE_CHECKING:
    from asyncio import Runner


@pytest.fixture(scope="session", autouse=True)
def _stop_the_shared_web(_session_scoped_runner: Runner) -> Iterator[None]:
    """End this process's stacks once, at session teardown.

    ``app/conftest.py`` carries this fixture for the capability trees; this
    tree sits outside ``app/`` and that conftest never loads here, so without
    its own copy a shell-only run orphans its API and Vite on their ports and
    the next run cannot bind them. Both stops are idempotent, so a mixed run
    (capability suites beside this one, where ``app/conftest.py`` also
    loads) ends everything exactly once. The run's recorded databases drop
    here too, after the stacks stop: the repo-root conftest's
    ``pytest_sessionfinish`` does the same for its trees and runs after this
    finalizer, so a standalone shell run drops here and the session finish
    finds an empty registration — a second drop is a no-op.
    ``drop_run_databases`` drops only the names
    ``test_database`` recorded this run, so an attached instance's database
    (never recorded) is untouched.

    Holding the session runner is ordering, not use (#1296): it must be
    set up before Playwright's session fixture starts its sync dispatcher
    loop — marked running in this thread for the whole session — so that
    it is torn down after Playwright stops; ``Runner.run``/close in this
    thread refuse while that mark stands. Autouse session fixtures run
    before the non-autouse playwright fixture at the first shell test; a
    mixed run's app tree holds the same runner through its own autouse
    fixture.
    """
    yield
    stop_capability_stacks()
    stop_shared_web()
    if not attached():
        drop_run_databases()


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args: dict[str, object]) -> dict[str, object]:
    """The browser's own language is fixed, so the machine's is not part of the result.

    The capability suites pin this in ``app/capabilities/conftest.py``; that
    conftest does not cover this tree, so the pin is repeated here — a test
    outside ``app/`` gets no other pin, and every leg here asserts catalog
    text literally.
    """
    return {**browser_context_args, "locale": "de-DE"}


@pytest.fixture(scope="session")
def release_vendor() -> Iterator[ReleaseVendor]:
    """The update check's release source for this worker: a real local server.

    The shell stack is a suite that points ``NARRE_UPDATE_CHECK_URL`` at a
    stand-in, so the banner can be exercised without GitHub. The default tag
    is the running version, so every other shell test sees no banner; the
    release-notes leg changes the mutable ``state`` for its own walk.
    """
    with ReleaseVendor() as vendor:
        yield vendor


@pytest.fixture(scope="module")
def stack(release_vendor: ReleaseVendor) -> Iterator[Stack]:
    """The shell stack. The two fakes are named explicitly: ``app/conftest.py``
    sets them in the pytest process's environment for the capability trees,
    but this tree sits outside ``app/`` and that conftest never loads here —
    the stack's own environment is the deterministic place."""
    running = acquire_stack(
        "shell",
        database=DATABASE,
        seed_user=False,
        env={
            "NARRE_ALLOW_FAKE": "1",
            "NARRE_EMBEDDING_PROVIDER": "fake",
            "NARRE_UPDATE_CHECK_URL": release_vendor.base_url,
            "NARRE_UPDATE_CHECK_CACHE_SECONDS": "0",
        },
    )
    yield running


@pytest.fixture
def installed(stack: Stack) -> Stack:
    """Every shell test starts on a freshly installed instance.

    One reset, one setup POST, one delete of the setup's own novel: the
    instance is installed (the user row exists) and the shelf is empty — the
    TopBar stands either way, which is all the help centre's door needs.
    """
    stack.reset_database()
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return stack
