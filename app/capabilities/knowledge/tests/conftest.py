"""Knowledge suite fixtures: the shared test database, rebuilt from the models."""

from asyncio import run

import pytest

from app.kernel.db.testsupport import test_database, url_for
from app.kernel.testing.db_fixtures import reset_tables

# app/conftest.py names the database and the app binds it; this file says what
# to rebuild and what a test starts from.
DATABASE = test_database()


@pytest.fixture(scope="session", autouse=True)
def schema() -> None:
    """Rebuild the schema from the models: what the tests see is the source."""
    from app.kernel.db.init import reset_schema

    run(reset_schema(url_for(DATABASE)))


@pytest.fixture(autouse=True)
async def empty_tables() -> None:
    await reset_tables()
