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
from app.kernel.contracts.voice_profile import VoiceProfile, VoiceProfileRepository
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


async def test_a_second_and_third_patch_keep_uncarried_and_clear_blank() -> None:
    mira = await _character()
    async with _client() as client:
        first = await client.patch(
            _path(mira.id),
            json={"want": "Heim", "need": "Vertrauen", "catchphrases": ["Hör zu."]},
        )
        assert first.status_code == 200, first.text
        # Second PATCH carries only need: want and catchphrases stand (D6).
        second = await client.patch(_path(mira.id), json={"need": "Neues Vertrauen"})
        assert second.status_code == 200, second.text
        body = second.json()
        assert body["want"] == "Heim"
        assert body["need"] == "Neues Vertrauen"
        assert body["catchphrases"] == ["Hör zu."]
        # Third PATCH carries blanks: text clears to NULL, lists to empty,
        # and the uncarried need stands.
        third = await client.patch(_path(mira.id), json={"want": "   ", "catchphrases": ["  "]})
        assert third.status_code == 200, third.text
        body = third.json()
        assert body["want"] is None
        assert body["catchphrases"] == []
        assert body["need"] == "Neues Vertrauen"
        fetched = await client.get(_path(mira.id))
        assert fetched.json()["want"] is None


async def test_a_merge_repoints_the_source_profile_when_survivor_has_none() -> None:
    source, target = await _two_characters_one_novel()
    async with _client() as client:
        patched = await client.patch(
            _path(source.id), json={"want": "Aufbruch", "catchphrases": ["Los."]}
        )
        assert patched.status_code == 200, patched.text
        merged = await client.post(
            f"/api/knowledge/entities/{source.id}/merge", json={"target_id": str(target.id)}
        )
        assert merged.status_code == 200, merged.text
        # The source's row now hangs off the survivor — nothing dropped (D3).
        profile = await client.get(_path(target.id))
        assert profile.status_code == 200, profile.text
        assert profile.json()["want"] == "Aufbruch"
        assert profile.json()["catchphrases"] == ["Los."]
        assert profile.json()["entity_id"] == str(target.id)


async def test_a_merge_fills_only_the_survivors_empty_profile_fields() -> None:
    source, target = await _two_characters_one_novel()
    async with _client() as client:
        on_source = await client.patch(
            _path(source.id),
            json={
                "want": "Quell-Want",
                "need": "Quell-Need",
                "diction": "Quelle knapp",
                "catchphrases": ["Quell-Phrase."],
            },
        )
        assert on_source.status_code == 200, on_source.text
        on_target = await client.patch(_path(target.id), json={"want": "Ziel-Want"})
        assert on_target.status_code == 200, on_target.text
        merged = await client.post(
            f"/api/knowledge/entities/{source.id}/merge", json={"target_id": str(target.id)}
        )
        assert merged.status_code == 200, merged.text
        profile = await client.get(_path(target.id))
        assert profile.status_code == 200, profile.text
        body = profile.json()
        # Survivor's own statement wins; only its empty fields fold in.
        assert body["want"] == "Ziel-Want"
        assert body["need"] == "Quell-Need"
        assert body["diction"] == "Quelle knapp"
        assert body["catchphrases"] == ["Quell-Phrase."]


async def test_a_merge_into_a_non_character_survivor_drops_the_source_profile() -> None:
    source, target = await _two_characters_one_novel()
    # The survivor's type wins (D3); retype the target to a location first.
    async with _client() as client:
        retyped = await client.patch(
            f"/api/knowledge/entities/{target.id}", json={"type": "location"}
        )
        assert retyped.status_code == 200, retyped.text
        patched = await client.patch(_path(source.id), json={"want": "Aufbruch"})
        assert patched.status_code == 200, patched.text
        merged = await client.post(
            f"/api/knowledge/entities/{source.id}/merge", json={"target_id": str(target.id)}
        )
        assert merged.status_code == 200, merged.text
        assert merged.json()["type"] == "location"
        # No home on a location: the profile is gone with the source (the
        # merge docstring's stated exception), and the endpoint refuses.
        refused = await client.get(_path(target.id))
        assert refused.status_code == 400, refused.text
    async with Session() as session:
        from sqlalchemy import func, select

        count = await session.scalar(select(func.count()).select_from(VoiceProfile))
        assert count == 0


async def test_retyping_a_character_to_non_character_deletes_its_profile() -> None:
    mira = await _character()
    async with _client() as client:
        patched = await client.patch(_path(mira.id), json={"want": "Heim"})
        assert patched.status_code == 200, patched.text
        retyped = await client.patch(
            f"/api/knowledge/entities/{mira.id}", json={"type": "location"}
        )
        assert retyped.status_code == 200, retyped.text
        assert retyped.json()["type"] == "location"
    # Retyping back does not resurrect: the row was deleted, not hidden.
    async with _client() as client:
        back = await client.patch(f"/api/knowledge/entities/{mira.id}", json={"type": "character"})
        assert back.status_code == 200, back.text
        missing = await client.get(_path(mira.id))
        assert missing.status_code == 404


async def test_concurrent_first_patches_answer_200_with_one_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mira = await _character()
    original = VoiceProfileRepository.by_entity
    raced = {"done": False}

    async def racing_by_entity(
        self: VoiceProfileRepository, entity_id: UUID
    ) -> VoiceProfile | None:
        if not raced["done"]:
            raced["done"] = True
            # A competing first PATCH commits between the service's read
            # and its insert — the deterministic stand-in for the race.
            async with Session() as session:
                session.add(
                    VoiceProfile(
                        user_id=LOCAL_USER_ID,
                        subject_kind="character",
                        entity_id=entity_id,
                        novel_id=mira.novel_id,
                        origin="user",
                        shape_version="voice-profile/1",
                        want="Konkurrent",
                    )
                )
                await session.commit()
            return None
        return await original(self, entity_id)

    monkeypatch.setattr(VoiceProfileRepository, "by_entity", racing_by_entity)
    async with _client() as client:
        patched = await client.patch(_path(mira.id), json={"need": "Mein Bedarf"})
        assert patched.status_code == 200, patched.text
        body = patched.json()
        # The winning row stands; this PATCH's fields fold into it.
        assert body["want"] == "Konkurrent"
        assert body["need"] == "Mein Bedarf"


async def test_subject_kind_and_entity_must_agree_at_the_database() -> None:
    mira = await _character()
    from sqlalchemy.exc import IntegrityError

    async with Session() as session:
        session.add(
            VoiceProfile(
                user_id=LOCAL_USER_ID,
                subject_kind="author",
                entity_id=mira.id,
                novel_id=None,
                origin="user",
                shape_version="voice-profile/1",
            )
        )
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()
        session.add(
            VoiceProfile(
                user_id=LOCAL_USER_ID,
                subject_kind="character",
                entity_id=None,
                novel_id=mira.novel_id,
                origin="user",
                shape_version="voice-profile/1",
            )
        )
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


async def test_entity_delete_cascades_its_voice_profile() -> None:
    mira = await _character()
    async with _client() as client:
        patched = await client.patch(_path(mira.id), json={"want": "Heim"})
        assert patched.status_code == 200, patched.text
        deleted = await client.delete(f"/api/knowledge/entities/{mira.id}")
        assert deleted.status_code == 204, deleted.text
    async with Session() as session:
        from sqlalchemy import func, select

        count = await session.scalar(
            select(func.count()).select_from(VoiceProfile).where(VoiceProfile.entity_id == mira.id)
        )
        assert count == 0


async def test_novel_delete_cascades_profiles_and_default_survives() -> None:
    first, second = await _two_characters_one_novel()
    novel_id = first.novel_id
    async with _client() as client:
        for entity in (first, second):
            patched = await client.patch(_path(entity.id), json={"want": "Weg"})
            assert patched.status_code == 200, patched.text
        default = await client.patch(
            "/api/settings/voice-profile", json={"diction": "Standard", "tense": "Präteritum"}
        )
        assert default.status_code == 200, default.text
        override = await client.patch(
            "/api/settings/voice-profile",
            params={"novel_id": str(novel_id)},
            json={"diction": "Nur dieses Buch"},
        )
        assert override.status_code == 200, override.text
        deleted = await client.delete(f"/api/writing/novels/{novel_id}")
        assert deleted.status_code == 204, deleted.text
        # The user-wide default is not the novel's row: it survives.
        surviving = await client.get("/api/settings/voice-profile")
        assert surviving.status_code == 200, surviving.text
        assert surviving.json()["diction"] == "Standard"
        assert surviving.json()["novel_id"] is None
        # The deleted novel's scope answers the seam's 404.
        gone = await client.get("/api/settings/voice-profile", params={"novel_id": str(novel_id)})
        assert gone.status_code == 404
    async with Session() as session:
        from sqlalchemy import func, select

        novel_scoped = await session.scalar(
            select(func.count()).select_from(VoiceProfile).where(VoiceProfile.novel_id == novel_id)
        )
        assert novel_scoped == 0
        total = await session.scalar(select(func.count()).select_from(VoiceProfile))
        assert total == 1


async def test_author_default_override_and_two_character_profiles_coexist() -> None:
    first, second = await _two_characters_one_novel()
    novel_id = first.novel_id
    async with _client() as client:
        default = await client.patch(
            "/api/settings/voice-profile", json={"diction": "Standard", "tense": "Präteritum"}
        )
        assert default.status_code == 200, default.text
        override = await client.patch(
            "/api/settings/voice-profile",
            params={"novel_id": str(novel_id)},
            json={"diction": "Nur dieses Buch"},
        )
        assert override.status_code == 200, override.text
        assert override.json()["novel_id"] == str(novel_id)
        one = await client.patch(_path(first.id), json={"want": "Aufbruch"})
        assert one.status_code == 200, one.text
        two = await client.patch(_path(second.id), json={"want": "Ankommen"})
        assert two.status_code == 200, two.text

        got_default = await client.get("/api/settings/voice-profile")
        assert got_default.json()["diction"] == "Standard"
        got_override = await client.get(
            "/api/settings/voice-profile", params={"novel_id": str(novel_id)}
        )
        assert got_override.json()["diction"] == "Nur dieses Buch"
        assert got_override.json()["novel_id"] == str(novel_id)
        assert (await client.get(_path(first.id))).json()["want"] == "Aufbruch"
        assert (await client.get(_path(second.id))).json()["want"] == "Ankommen"
    async with Session() as session:
        from sqlalchemy import func, select

        authors = await session.scalar(
            select(func.count())
            .select_from(VoiceProfile)
            .where(VoiceProfile.subject_kind == "author")
        )
        characters = await session.scalar(
            select(func.count())
            .select_from(VoiceProfile)
            .where(VoiceProfile.subject_kind == "character")
        )
        assert authors == 2
        assert characters == 2
