"""One database for pytest's whole session, named before anything binds it.

``app/kernel/db/session.py`` reads its URL once, at import. The first import
decides, and pytest collects ``app/api`` before ``app/capabilities``: without
this file the API tests bind the session to the *development* database, and
every capability conftest then resets a test database that nobody talks to. The
symptom stays quiet — the suite passes while truncating the developer's own data
— until a model change reaches the test database and not the development one.

This file is collected before every test module under ``app/``, so the decision
is made once, in one place. The name is per run — worktree token plus a
per-run token (``test_database``) — so a second pytest run, in a second
worktree or a second process, creates, truncates and drops a database of its
own and cannot reach this one mid-suite (#611). ``pytest_sessionfinish`` then
drops the names this run recorded; databases left behind by a run that died
mid-suite the next run's sweep reclaims. The E2E stacks pass their own URL to
the API process they start; this is only the pytest process's own connection.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

import pytest
from hypothesis import settings

from app.kernel.db.testsupport import (
    attached,
    drop_run_databases,
    ensure_database,
    test_database,
    url_for,
)

if TYPE_CHECKING:
    from asyncio import Runner
    from collections.abc import Iterator

# Property tests: the 200 ms default deadline is a flake source on loaded xdist
# workers, so disable it whenever tests run under xdist or CI.
settings.register_profile("loaded", deadline=None)
settings.load_profile(
    os.environ.get(
        "HYPOTHESIS_PROFILE",
        "loaded" if os.environ.get("CI") or os.environ.get("PYTEST_XDIST_WORKER") else "default",
    )
)

DATABASE = test_database()
os.environ["NARRE_DATABASE_URL"] = url_for(DATABASE)

_created = False


@pytest.fixture(scope="session", autouse=True)
def _database_created() -> None:
    """Re-create the run's database at the start of every pytest session.

    mutmut runs several pytest.main sessions in one process — listing the
    tests, collecting statistics, then the clean pass — and each session's
    ``pytest_sessionfinish`` drops the recorded name while this module's
    ``DATABASE`` constant and the session URL survive in ``sys.modules``.
    Idempotent: ``ensure_database`` creates only what is missing; the drop
    contract of ``pytest_sessionfinish`` (#611) stays untouched. db/tests'
    conftest ensures per module fixture for the same reason.
    """
    global _created
    if attached():
        return
    ensure_database(DATABASE)
    _created = True


# The suites choose both fakes here, for the whole pytest process and the API
# stacks the E2E conftests spawn: the seeded relevance is the embedding fake's
# deterministic word hashing, and the switch restores the LLM fake when no
# NARRE_LLM_PROVIDER is set. A stack without the switch is the honest-state leg
# (Task 2).
os.environ["NARRE_EMBEDDING_PROVIDER"] = "fake"
os.environ["NARRE_ALLOW_FAKE"] = "1"


@pytest.fixture(scope="session", autouse=True)
def _dispose_shared_engine(_session_scoped_runner: Runner) -> Iterator[None]:
    """Dispose the shared engine once the process is done with it.

    Kernel and capability tests talk through ``app.kernel.db.session``'s
    module-level engine, which is never disposed by their own fixtures. The
    pool's asyncpg connections then outlive the event loop and surface as an
    intermittent ``ResourceWarning`` at interpreter shutdown (#966). The API
    suite drains this engine in its wrapped lifespan; this is the safety net
    for every other suite in the process.

    It disposes on the session loop, so every pooled connection must belong to
    that loop; the API suite keeps portal-loop connections from leaking into
    the shared pool (``app/api/conftest.py``).

    Sync, deliberately (#1296): an async fixture's setup goes through
    ``Runner.run`` in this thread, which refuses while any loop is marked
    running here — and Playwright's sync dispatcher loop stays marked
    running in the main thread for the whole session once a shell test has
    started it, so the first app test after a shell test could never set
    this fixture up. Setup needs no loop; teardown still drives the
    dispose coroutine on the session loop, just from a worker thread
    that carries no such mark. The runner is pytest-asyncio's own
    session-scoped runner fixture, named as it registers itself —
    private API with no public equivalent in 1.5; a rename fails
    fixture setup loudly, which is the acceptable failure.
    """
    yield
    from app.kernel.db.session import engine

    loop = _session_scoped_runner.get_loop()
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(loop.run_until_complete, engine.dispose()).result()


@pytest.fixture(scope="session", autouse=True)
def delete_output_dir() -> None:
    """pytest-playwright's own session fixture removes the whole artifact
    folder at session start — once per xdist worker, so a late worker would
    delete the failures an early one already wrote. The E2E recipes clear the
    folder before pytest starts: one deletion per run, before any worker exists.
    """


@pytest.fixture(scope="session", autouse=True)
def _stop_the_shared_web() -> Iterator[None]:
    """End the one Vite dev server the E2E stacks start, once per process.

    A stack starts the dev server on first use and leaves it running: it is
    stateless, while the API and its database are the state each module owns
    (``app/kernel/testing/stack.py``). This fixture is the other end of that
    lifetime, and it runs in an xdist worker too — where a stack usually lives.
    """
    yield
    from app.kernel.testing.stack import stop_capability_stacks, stop_shared_web

    try:
        stop_capability_stacks()
    finally:
        stop_shared_web()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Drop this run's recorded names once the last test is over.

    Only when this process actually created one: a collection-only session
    (--collect-only, an IDE's outline) never ran the fixture and must not
    reach the server just to drop a name nobody created.
    """
    if _created:
        drop_run_databases()
