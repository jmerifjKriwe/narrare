"""Setup with a demo loads the archive through the engine; without one, the
blank first run is exactly what it was before the demos existed.
"""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.api.main import app
from app.capabilities.setup.service import SetupService
from app.kernel.contracts.models import Chapter, Entity, EntityRelation, Novel
from app.kernel.db.session import Session

pytestmark = pytest.mark.timeout(60)


async def test_complete_with_demo_loads_archive() -> None:
    async with Session() as session:
        result = await SetupService(session).complete("ignored for a demo", demo="dead-signal")

    async with Session() as session:
        stored = await session.get(Novel, result.novel_id)
        assert stored is not None
        # the archive's metadata wins: the demo carries its own identity
        assert stored.title == "Dead Signal"
        assert stored.author == "Narrare Demo"
        assert stored.genre == "Science Fiction"
        assert stored.language == "en"
        chapters = (
            await session.scalars(select(Chapter).where(Chapter.novel_id == result.novel_id))
        ).all()
        assert len(chapters) == 7
        entities = (
            await session.scalars(select(Entity).where(Entity.novel_id == result.novel_id))
        ).all()
        assert len(entities) == 18
        relations = (await session.scalars(select(EntityRelation))).all()
        assert len(relations) == 8
        assert all(relation.relation_type == "related_to" for relation in relations)
        by_name = {entity.name: entity for entity in entities}
        maya_to_aria = [
            relation
            for relation in relations
            if relation.from_entity_id == by_name["Dr. Maya Chen"].id
            and relation.to_entity_id
            == by_name["ARIA (Autonomous Response and Intelligence Algorithm)"].id
        ]
        assert len(maya_to_aria) == 1
        assert maya_to_aria[0].note is not None
        assert maya_to_aria[0].note.startswith("Complex partnership with ARIA")


async def test_complete_without_demo_is_unchanged() -> None:
    async with Session() as session:
        result = await SetupService(session).complete("Der Nebel")

    async with Session() as session:
        stored = await session.get(Novel, result.novel_id)
        assert stored is not None
        assert stored.title == "Der Nebel"
        assert stored.author is None and stored.language is None
        novels = (await session.scalars(select(Novel))).all()
        assert len(novels) == 1
        assert await session.scalar(select(func.count()).select_from(Chapter)) == 0
        assert await session.scalar(select(func.count()).select_from(Entity)) == 0
        assert await session.scalar(select(func.count()).select_from(EntityRelation)) == 0


async def test_demo_binds_user_settings_but_keeps_archive_identity() -> None:
    async with Session() as session:
        result = await SetupService(session).complete(
            "ignored for a demo",
            demo="dead-signal",
            target_words=65000,
            author_typology="plotter",
            dramatic_form="three-act",
            ai_role="lektor",
            canon_strictness=4,
        )

    async with Session() as session:
        stored = await session.get(Novel, result.novel_id)
        assert stored is not None
        # the archive's identity wins over anything the wizard might send
        assert stored.title == "Dead Signal"
        assert stored.genre == "Science Fiction"
        # the user's per-novel settings still bind onto the imported project
        assert stored.target_words == 65000
        assert stored.author_typology == "plotter"
        assert stored.dramatic_form == "three-act"
        assert stored.ai_role == "lektor"
        assert stored.canon_strictness == 4


async def test_blank_result_carries_the_provisioning_facts() -> None:
    async with Session() as session:
        result = await SetupService(session).complete(
            "Der Nebel",
            genre="Literary",
            target_words=65000,
            author_typology="plantser",
            dramatic_form="three-act",
            ai_role="lektor",
            canon_strictness=4,
        )

    # The result is what step 4 and the landing render: the settings as
    # answered, the blank novel's own genre, and no chapters created.
    assert result.novel_title == "Der Nebel"
    assert result.genre == "Literary"
    assert result.target_words == 65000
    assert result.author_typology == "plantser"
    assert result.dramatic_form == "three-act"
    assert result.ai_role == "lektor"
    assert result.canon_strictness == 4
    assert result.chapters == 0

    async with Session() as session:
        stored = await session.get(Novel, result.novel_id)
        assert stored is not None
        assert stored.title == result.novel_title
        assert stored.genre == result.genre


async def test_demo_result_carries_the_archives_chapters_and_genre() -> None:
    async with Session() as session:
        result = await SetupService(session).complete(
            "ignored for a demo",
            demo="im-stillen-wald",
            # The wizard's genre loses to the archive's own, in the result
            # as in the row.
            genre="Science Fiction",
            target_words=65000,
            author_typology="plotter",
            dramatic_form="three-act",
            ai_role="lektor",
            canon_strictness=4,
        )

    assert result.novel_title == "Im Stillen Wald"
    assert result.genre == "Literary"
    assert result.chapters == 2
    # The user's settings still bind onto the imported project.
    assert result.target_words == 65000
    assert result.author_typology == "plotter"
    assert result.dramatic_form == "three-act"
    assert result.ai_role == "lektor"
    assert result.canon_strictness == 4

    # The count is what actually landed, not a metadata re-read.
    async with Session() as session:
        chapters = (
            await session.scalars(select(Chapter).where(Chapter.novel_id == result.novel_id))
        ).all()
        assert len(chapters) == result.chapters


async def test_unknown_demo_slug_is_422() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        response = await client.post(
            "/api/setup", json={"novel_title": "Der Nebel", "demo": "no-such-demo"}
        )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert any(entry.get("loc") == ["body", "demo"] for entry in detail)
    async with Session() as session:
        assert await session.scalar(select(func.count()).select_from(Novel)) == 0
