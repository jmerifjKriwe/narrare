"""The process's shared schema owner: creation on demand, deletion at session end.

pytest loads this file — the repo-root conftest — for every suite it runs in
this repository: ``app``, ``scripts/tests`` and the E2E suites. It owns the
shared test database's lifetime, independent of which capability conftest a
run happened to import: the ``schema_owner`` fixture creates the run's database
only when a suite's ``schema`` fixture asks for it, and ``pytest_sessionfinish``
drops every database this process created once the last fixture has torn down
(engines disposed, stacks stopped — the order ``app/conftest.py``'s hook
already had).

Import has no effect: no autouse fixture, no environment change, no name
minted. The lifetime is creation, not import — a process that only minted
names (collection-only sessions, idle xdist workers; ``--noconftest`` runs
never load this file at all) touches no server, here or at session end. Every
suite resets through ``rebuild_schema``/``reset_tables``
(``app/kernel/testing/db_fixtures.py``), which fail closed with
``SchemaOwnerNotLoaded`` when the owner was never loaded. Under
``NARRE_E2E_ATTACH`` the owner refuses before any I/O and the session finish
does nothing.

mutmut runs several pytest.main sessions in one process; each session's
fixture re-ensures the run's own marked database idempotently and each
session's finish drops what that session registered.
"""

import pytest

from app.kernel.db import testsupport


@pytest.fixture(scope="session")
def schema_owner() -> None:
    """Create this process's shared test database, once, before the first reset.

    On demand: only a suite whose ``schema`` fixture depends on it pays for
    the database, so script-only and E2E runs that never reset get no
    database. Attached runs refuse before any I/O and register nothing.
    """
    testsupport.require_unattached("the shared schema owner")
    testsupport.ensure_database(testsupport.test_database())
    from app.kernel.testing.db_fixtures import activate_schema_owner

    activate_schema_owner()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Drop the databases this process created, once every fixture is torn down.

    The lifetime signal is creation: the read-only ``ensured_prefixes`` check
    observes ``ensure_database``'s once-per-prefix bookkeeping, so a
    collection-only session or an idle xdist worker — names minted, nothing
    ensured — opens no connection here. The drop itself is the public
    ``drop_run_databases``: exactly what this process registered, one stderr
    report per failing name, no raise to bury pytest's real result under.
    """
    if testsupport.attached():
        return
    if testsupport.ensured_prefixes():
        testsupport.drop_run_databases()
