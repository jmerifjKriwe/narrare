"""Setup suite fixtures, pointing at the shared throwaway database."""

from asyncio import run

import pytest
from sqlalchemy import text

from app.kernel.db.testsupport import test_database, url_for

# The repo-root conftest's schema_owner fixture creates the database this
# process shares; this file says what to rebuild and what a test starts from.
DATABASE = test_database()


@pytest.fixture(scope="session", autouse=True)
def schema(schema_owner: None) -> None:
    """Rebuild the schema from the models: what the tests see is the source."""
    from app.kernel.db.init import reset_schema

    run(reset_schema(url_for(DATABASE)))


@pytest.fixture(autouse=True)
async def empty_tables() -> None:
    # Imported here: the module reads its URL once, at import.
    from app.kernel.db.session import Session

    async with Session() as session:
        await session.execute(text("TRUNCATE novels, chapters, users CASCADE"))
        await session.commit()
