"""Character voice profiles (contract 2.3, Task 2): the dossier seam.

PATCH upserts the character row (origin=user, shape_version pinned,
novel_id copied from the entity), GET answers 404 until a row exists,
subject-kind fields never cross (narrative fields on a character -> 400,
non-character entities refused -> 400, D9), meta sent by the client never
changes (origin stays user), two characters in one novel both save (the
author partial indexes carry their subject predicate, review B1), a
second novel's character never cross-reads, and list fields normalise
(trim, drop blanks, dedupe keep-first).
"""

from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Entity, Novel
from app.kernel.db.session import Session

pytestmark = pytest.mark.timeout(60)


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _character(
    novel_title: str = "Die Stimme", name: str = "Mira", type_: str = "character"
) -> Entity:
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title=novel_title)
        session.add(novel)
        await session.flush()
        entity = Entity(user_id=LOCAL_USER_ID, novel_id=novel.id, name=name, type=type_, content="")
        session.add(entity)
        await session.commit()
        return entity


async def _two_characters_one_novel() -> tuple[Entity, Entity]:
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Die Stimme")
        session.add(novel)
        await session.flush()
        first = Entity(
            user_id=LOCAL_USER_ID, novel_id=novel.id, name="Mira", type="character", content=""
        )
        second = Entity(
            user_id=LOCAL_USER_ID, novel_id=novel.id, name="Kavic", type="character", content=""
        )
        session.add_all([first, second])
        await session.commit()
        return first, second


def _path(entity_id: UUID) -> str:
    return f"/api/knowledge/entities/{entity_id}/voice-profile"


async def test_get_answers_404_until_a_row_exists() -> None:
    mira = await _character()
    async with _client() as client:
        missing = await client.get(_path(mira.id))
        assert missing.status_code == 404


async def test_patch_creates_the_row_and_get_returns_it() -> None:
    mira = await _character()
    async with _client() as client:
        created = await client.patch(
            _path(mira.id),
            json={
                "want": "Heimkehren",
                "need": "Vertrauen",
                "lie": "Ich brauche niemanden.",
                "diction": "knapp und klar",
                "catchphrases": ["Hör zu."],
            },
        )
        assert created.status_code == 200, created.text
        body = created.json()
        assert body["origin"] == "user"
        assert body["shape_version"] == "voice-profile/1"
        assert body["subject_kind"] == "character"
        assert body["entity_id"] == str(mira.id)
        assert body["novel_id"] == str(mira.novel_id)
        assert body["want"] == "Heimkehren"

        fetched = await client.get(_path(mira.id))
        assert fetched.status_code == 200
        assert fetched.json()["need"] == "Vertrauen"
        assert fetched.json()["catchphrases"] == ["Hör zu."]


async def test_a_narrative_field_on_a_character_is_refused_400() -> None:
    mira = await _character()
    async with _client() as client:
        refused = await client.patch(_path(mira.id), json={"narrative_person": "Ich-Erzähler"})
        assert refused.status_code == 400, refused.text


async def test_a_non_character_entity_is_refused_400() -> None:
    ort = await _character(name="Kavic, Ort", type_="location")
    async with _client() as client:
        refused = await client.patch(_path(ort.id), json={"want": "Ruhe"})
        assert refused.status_code == 400, refused.text
        fetched = await client.get(_path(ort.id))
        assert fetched.status_code == 400, fetched.text


async def test_a_patch_body_carrying_origin_does_not_change_it() -> None:
    mira = await _character()
    async with _client() as client:
        patched = await client.patch(_path(mira.id), json={"want": "Heim", "origin": "ai"})
        assert patched.status_code == 200, patched.text
        assert patched.json()["origin"] == "user"
        fetched = await client.get(_path(mira.id))
        assert fetched.json()["origin"] == "user"


async def test_two_character_profiles_in_one_novel_both_save() -> None:
    first, second = await _two_characters_one_novel()
    async with _client() as client:
        one = await client.patch(_path(first.id), json={"want": "Aufbruch"})
        assert one.status_code == 200, one.text
        two = await client.patch(_path(second.id), json={"want": "Ankommen"})
        assert two.status_code == 200, two.text
        assert (await client.get(_path(first.id))).json()["want"] == "Aufbruch"
        assert (await client.get(_path(second.id))).json()["want"] == "Ankommen"


async def test_a_second_novel_character_does_not_cross_read() -> None:
    first = await _character(novel_title="Erstes Buch", name="Mira")
    second = await _character(novel_title="Zweites Buch", name="Mira")
    assert first.novel_id != second.novel_id
    async with _client() as client:
        patched = await client.patch(_path(first.id), json={"want": "Nur hier"})
        assert patched.status_code == 200, patched.text
        other = await client.get(_path(second.id))
        assert other.status_code == 404


async def test_list_fields_are_normalised() -> None:
    mira = await _character()
    async with _client() as client:
        patched = await client.patch(
            _path(mira.id),
            json={
                "catchphrases": ["  Hör zu. ", "", "  ", "Hör zu.", "Komm her."],
                "taboo_words": [" vielleicht ", "vielleicht"],
                "example_lines": [],
            },
        )
        assert patched.status_code == 200, patched.text
        body = patched.json()
        assert body["catchphrases"] == ["Hör zu.", "Komm her."]
        assert body["taboo_words"] == ["vielleicht"]
        assert body["example_lines"] == []
        absent = await client.get(_path(uuid4()))
        assert absent.status_code == 404
