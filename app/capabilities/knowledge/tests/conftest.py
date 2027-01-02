"""Knowledge suite fixtures: the shared test database, rebuilt from the models."""

from asyncio import run

import pytest

from app.kernel.db.testsupport import test_database
from app.kernel.testing.db_fixtures import rebuild_schema, reset_tables

# The repo-root conftest's schema_owner fixture creates the database this
# process shares; this file says what to rebuild and what a test starts from.
DATABASE = test_database()


@pytest.fixture(scope="session", autouse=True)
def schema(schema_owner: None) -> None:
    """Rebuild the schema from the models: what the tests see is the source."""
    run(rebuild_schema(DATABASE))


@pytest.fixture(autouse=True)
async def empty_tables() -> None:
    await reset_tables()
