"""Author voice profiles (contract 2.3, Task 3): the settings seam.

Resolution is per-novel override -> user-wide default -> 404 (spec A1);
PATCH writes the addressed scope only (absent novel_id is the user-wide
default, entity_id stays NULL, novel_id never moves per row); the
psychological block is refused for an author subject (400, spec 5.2);
meta sent by the client never changes (origin stays user, prompt and
shape facts stand); a novel of another user answers 404 like an absent
one, and a second user's service sees neither the local rows nor writes
over them. List fields normalise exactly like the character seam
(trim, drop blanks, dedupe keep-first) and blank text clears to NULL.
"""

from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.main import app
from app.capabilities.settings.schemas import AuthorVoiceProfileUpdate
from app.capabilities.settings.service import SettingsService
from app.capabilities.settings.voice_errors import (
    AuthorVoiceProfileNotFoundError,
    InvalidAuthorVoiceProfileError,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel
from app.kernel.contracts.voice_profile import VoiceProfile
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")
PATH = "/api/settings/voice-profile"


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _novel(
    title: str = "Dead Signal", *, author: str | None = None, user_id: UUID = LOCAL_USER_ID
) -> Novel:
    async with Session() as session:
        novel = Novel(user_id=user_id, title=title, author=author)
        session.add(novel)
        await session.commit()
        return novel


async def test_get_answers_404_until_a_row_exists_at_either_scope() -> None:
    book = await _novel()
    async with _client() as client:
        assert (await client.get(PATH)).status_code == 404
        assert (await client.get(PATH, params={"novel_id": str(book.id)})).status_code == 404


async def test_default_patch_then_get_round_trips_with_author_shape() -> None:
    async with _client() as client:
        created = await client.patch(
            PATH,
            json={
                "diction": "knapp und klar",
                "narrative_person": "Ich-Erzähler",
                "tense": "Präsens",
                "pov_habits": "nah, eng geführt",
                "narrator_distance": "nah",
                "catchphrases": ["Hör zu."],
            },
        )
        assert created.status_code == 200, created.text
        body = created.json()
        assert body["subject_kind"] == "author"
        assert body["entity_id"] is None
        assert body["novel_id"] is None
        assert body["origin"] == "user"
        assert body["shape_version"] == "voice-profile/1"
        assert body["narrative_person"] == "Ich-Erzähler"
        assert body["want"] is None

        fetched = await client.get(PATH)
        assert fetched.status_code == 200
        assert fetched.json()["diction"] == "knapp und klar"
        assert fetched.json()["catchphrases"] == ["Hör zu."]


async def test_per_novel_override_wins_and_another_novel_falls_back_to_the_default() -> None:
    book_a = await _novel("Buch A")
    book_b = await _novel("Buch B")
    async with _client() as client:
        default = await client.patch(PATH, json={"diction": "Standard", "tense": "Präteritum"})
        assert default.status_code == 200, default.text
        override = await client.patch(
            f"{PATH}?novel_id={book_a.id}", json={"diction": "Nur A", "tense": "Präsens"}
        )
        assert override.status_code == 200, override.text
        assert override.json()["novel_id"] == str(book_a.id)
        assert override.json()["entity_id"] is None

        got_a = await client.get(PATH, params={"novel_id": str(book_a.id)})
        assert got_a.status_code == 200
        assert got_a.json()["diction"] == "Nur A"

        got_b = await client.get(PATH, params={"novel_id": str(book_b.id)})
        assert got_b.status_code == 200
        assert got_b.json()["diction"] == "Standard"
        assert got_b.json()["novel_id"] is None

        got_default = await client.get(PATH)
        assert got_default.json()["diction"] == "Standard"

        rewritten = await client.patch(PATH, json={"diction": "Standard neu"})
        assert rewritten.status_code == 200, rewritten.text
        still_a = await client.get(PATH, params={"novel_id": str(book_a.id)})
        assert still_a.json()["diction"] == "Nur A"
        fallback_b = await client.get(PATH, params={"novel_id": str(book_b.id)})
        assert fallback_b.json()["diction"] == "Standard neu"


async def test_resolution_lives_in_the_service() -> None:
    book_a = await _novel("Buch A")
    book_b = await _novel("Buch B")
    async with Session() as session:
        service = SettingsService(session, LOCAL_USER_ID)
        await service.write_author_voice_profile(None, AuthorVoiceProfileUpdate(diction="Standard"))
        await service.write_author_voice_profile(
            book_a.id, AuthorVoiceProfileUpdate(diction="Nur A")
        )
        override = await service.read_author_voice_profile(book_a.id)
        assert override.diction == "Nur A"
        assert override.novel_id == book_a.id
        fallback = await service.read_author_voice_profile(book_b.id)
        assert fallback.diction == "Standard"
        assert fallback.novel_id is None
        default = await service.read_author_voice_profile(None)
        assert default.diction == "Standard"


@pytest.mark.parametrize("field", ["want", "need", "lie"])
async def test_a_psych_field_on_an_author_is_refused_400(field: str) -> None:
    async with _client() as client:
        refused = await client.patch(PATH, json={field: "Kein Stück für die Autorin"})
        assert refused.status_code == 400, refused.text
        assert (await client.get(PATH)).status_code == 404


async def test_a_patch_body_carrying_meta_never_changes_it() -> None:
    async with _client() as client:
        patched = await client.patch(
            PATH,
            json={
                "diction": "knapp",
                "origin": "ai",
                "prompt_key": "fremd",
                "prompt_version": "99",
                "shape_version": "falsch",
            },
        )
        assert patched.status_code == 200, patched.text
        body = patched.json()
        assert body["origin"] == "user"
        assert body["prompt_key"] is None
        assert body["prompt_version"] is None
        assert body["shape_version"] == "voice-profile/1"
        fetched = await client.get(PATH)
        assert fetched.json()["origin"] == "user"
        assert fetched.json()["prompt_version"] is None


async def test_a_foreign_or_absent_novel_answers_404_and_writes_nothing() -> None:
    await seed_user(OTHER_USER)
    foreign = await _novel("Fremdes Buch", user_id=OTHER_USER)
    async with _client() as client:
        got = await client.get(PATH, params={"novel_id": str(foreign.id)})
        assert got.status_code == 404, got.text
        patched = await client.patch(
            f"{PATH}?novel_id={foreign.id}", json={"diction": "Gehört mir nicht"}
        )
        assert patched.status_code == 404, patched.text
        absent = await client.patch(
            f"{PATH}?novel_id={uuid4()}", json={"diction": "Dieses Buch gibt es nicht"}
        )
        assert absent.status_code == 404, absent.text
        assert (await client.get(PATH)).status_code == 404


async def test_first_author_patch_answers_404_if_the_novel_is_deleted_after_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    book = await _novel()
    owned_novel = getattr(SettingsService, "_owned_novel")  # noqa: B009

    async def delete_after_read(service: SettingsService, novel_id: UUID) -> Novel:
        novel = await owned_novel(service, novel_id)
        async with Session() as deleting:
            await deleting.execute(delete(Novel).where(Novel.id == novel_id))
            await deleting.commit()
        return novel

    monkeypatch.setattr(SettingsService, "_owned_novel", delete_after_read)
    async with _client() as client:
        response = await client.patch(
            PATH, params={"novel_id": str(book.id)}, json={"diction": "knapp"}
        )
    assert response.status_code == 404, response.text
    assert response.json() == {"detail": "novel not found"}


@pytest.mark.parametrize(
    ("novel_scoped", "sqlstate"),
    [(False, "23503"), (True, "23503"), (True, "23514")],
    ids=["default-user-fk", "novel-user-fk", "check"],
)
async def test_first_author_patch_propagates_unrelated_insert_constraint_failures(
    monkeypatch: pytest.MonkeyPatch, novel_scoped: bool, sqlstate: str
) -> None:
    params = {"novel_id": str((await _novel()).id)} if novel_scoped else {}
    add = AsyncSession.add

    def add_invalid_profile(session: AsyncSession, instance: object) -> None:
        if isinstance(instance, VoiceProfile):
            if sqlstate == "23503":
                instance.user_id = uuid4()
            else:
                instance.subject_kind = "invalid"
        add(session, instance)

    monkeypatch.setattr(AsyncSession, "add", add_invalid_profile)
    async with _client() as client:
        with pytest.raises(IntegrityError) as failure:
            await client.patch(PATH, params=params, json={"diction": "knapp"})
    assert getattr(failure.value.orig, "sqlstate", None) == sqlstate


async def test_a_second_user_neither_reads_nor_overwrites_the_local_rows() -> None:
    await seed_user(OTHER_USER)
    book = await _novel("Lokales Buch")
    async with _client() as client:
        created = await client.patch(PATH, json={"diction": "Lokal"})
        assert created.status_code == 200, created.text

    async with Session() as session:
        other = SettingsService(session, OTHER_USER)
        with pytest.raises(AuthorVoiceProfileNotFoundError):
            await other.read_author_voice_profile(None)
        with pytest.raises(AuthorVoiceProfileNotFoundError):
            await other.read_author_voice_profile(book.id)
        with pytest.raises(AuthorVoiceProfileNotFoundError):
            await other.write_author_voice_profile(
                book.id, AuthorVoiceProfileUpdate(diction="Fremd")
            )
        with pytest.raises(InvalidAuthorVoiceProfileError):
            await other.write_author_voice_profile(None, AuthorVoiceProfileUpdate(want="Fremd"))
        own = await other.write_author_voice_profile(
            None, AuthorVoiceProfileUpdate(diction="Eigen")
        )
        assert own.diction == "Eigen"

    async with _client() as client:
        fetched = await client.get(PATH)
        assert fetched.status_code == 200
        assert fetched.json()["diction"] == "Lokal"


async def test_lists_normalise_and_blank_text_clears_like_the_character_seam() -> None:
    async with _client() as client:
        patched = await client.patch(
            PATH,
            json={
                "diction": "knapp",
                "catchphrases": ["  Hör zu. ", "", "  ", "Hör zu.", "Komm her."],
                "taboo_words": [" vielleicht ", "vielleicht"],
                "example_lines": [],
            },
        )
        assert patched.status_code == 200, patched.text
        body = patched.json()
        assert body["catchphrases"] == ["Hör zu.", "Komm her."]
        assert body["taboo_words"] == ["vielleicht"]

        cleared = await client.patch(PATH, json={"diction": "   ", "catchphrases": ["  "]})
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["diction"] is None
        assert cleared.json()["catchphrases"] == []
        assert cleared.json()["taboo_words"] == ["vielleicht"]


async def test_first_novel_patch_seeds_from_the_default_instead_of_blanking() -> None:
    """Copy-on-first-write (F2): a sparse per-book PATCH {diction} inherits
    every uncarried editable field from the user-wide default; the default
    row itself is unchanged and another book still falls back to it."""
    book_a = await _novel("Buch A")
    book_b = await _novel("Buch B")
    full_default = {
        "diction": "Standard",
        "syntax_habits": "kurze Sätze",
        "rhythm_cadence": "stakkato",
        "speech_habits": "trocken",
        "address_forms": "Sie",
        "catchphrases": ["Hör zu."],
        "taboo_words": ["vielleicht"],
        "example_lines": ["Komm her."],
        "narrative_person": "Ich-Erzähler",
        "tense": "Präteritum",
        "pov_habits": "nah, eng geführt",
        "narrator_distance": "nah",
    }
    async with _client() as client:
        created_default = await client.patch(PATH, json=full_default)
        assert created_default.status_code == 200, created_default.text

        sparse = await client.patch(f"{PATH}?novel_id={book_a.id}", json={"diction": "Nur A"})
        assert sparse.status_code == 200, sparse.text
        body = sparse.json()
        assert body["novel_id"] == str(book_a.id)
        assert body["diction"] == "Nur A"
        # Every uncarried sibling was seeded from the default, not blanked.
        for field, expected in full_default.items():
            if field == "diction":
                continue
            assert body[field] == expected, field

        got_a = await client.get(PATH, params={"novel_id": str(book_a.id)})
        assert got_a.status_code == 200
        assert got_a.json()["diction"] == "Nur A"
        assert got_a.json()["tense"] == "Präteritum"
        assert got_a.json()["catchphrases"] == ["Hör zu."]

        # Another book has no override row: it still resolves the default.
        got_b = await client.get(PATH, params={"novel_id": str(book_b.id)})
        assert got_b.status_code == 200
        assert got_b.json()["novel_id"] is None
        assert got_b.json()["diction"] == "Standard"
        assert got_b.json()["tense"] == "Präteritum"

        # The default row is unchanged by the per-book write.
        got_default = await client.get(PATH)
        assert got_default.status_code == 200
        for field, expected in full_default.items():
            assert got_default.json()[field] == expected, field


async def test_a_carried_blank_clears_at_novel_scope_over_the_seed() -> None:
    """The seed never swallows an explicit clear: a carried null/blank at
    the novel scope clears that field there (and only there)."""
    book = await _novel()
    async with _client() as client:
        created = await client.patch(
            PATH, json={"diction": "Standard", "tense": "Präteritum", "catchphrases": ["Hör zu."]}
        )
        assert created.status_code == 200, created.text
        seeded = await client.patch(
            f"{PATH}?novel_id={book.id}",
            json={"diction": "Nur dieses Buch", "tense": None, "catchphrases": ["  "]},
        )
        assert seeded.status_code == 200, seeded.text
        body = seeded.json()
        assert body["diction"] == "Nur dieses Buch"
        assert body["tense"] is None
        assert body["catchphrases"] == []

        got_default = await client.get(PATH)
        assert got_default.json()["tense"] == "Präteritum"
        assert got_default.json()["catchphrases"] == ["Hör zu."]
        assert got_default.json()["diction"] == "Standard"
