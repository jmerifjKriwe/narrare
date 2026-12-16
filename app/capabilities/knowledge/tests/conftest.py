"""Knowledge suite fixtures: the shared test database, rebuilt from the models."""

from asyncio import run

import pytest
from sqlalchemy import text

from app.kernel.db.testsupport import test_database, url_for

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
    # Imported here: the module reads its URL once, at import.
    from app.kernel.auth import LOCAL_USER_ID
    from app.kernel.contracts.models import User
    from app.kernel.db.session import Session

    async with Session() as session:
        await session.execute(
            text(
                "TRUNCATE voice_profiles, entities, entity_suggestions, entity_relations,"
                " consistency_findings, jobs, chunks, documents, novels, chapters, users CASCADE"
            )
        )
        # The local user exists: these tests exercise a set-up instance. The
        # guard test deletes it again to see the refusal.
        session.add(User(id=LOCAL_USER_ID))
        await session.commit()
