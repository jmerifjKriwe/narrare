"""A new book inherits the atelier's answers (the dialog note's truth).

The new-book dialog promises that author typology, dramaturgy, AI role and
canon strictness come from the atelier. The atelier's answers live on the user
row — the explicit source the settings surface owns (#905), written by setup
and edited on `/settings`. ``create_novel`` reads the already-loaded user and
copies the four wizard columns onto the new row; the source is never written.
A column without an answer stays without one — no guessed default, and an
unanswered atelier leaves all four NULL.
"""

from collections.abc import Mapping  # noqa: TC003
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user

pytestmark = pytest.mark.timeout(60)

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")

# One of each settings vocabulary — the setup wizard's own answers.
ATELIER_ANSWERS = {
    "author_typology": "plantser",
    "dramatic_form": "three-act",
    "ai_role": "lektor",
    "canon_strictness": 3,
}

INHERITED = (
    ATELIER_ANSWERS["author_typology"],
    ATELIER_ANSWERS["dramatic_form"],
    ATELIER_ANSWERS["ai_role"],
    ATELIER_ANSWERS["canon_strictness"],
)


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _create_novel(client: AsyncClient, title: str) -> str:
    response = await client.post("/api/writing/novels", json={"title": title})
    assert response.status_code == 201
    return response.json()["id"]


async def _write_atelier_answers(
    answers: Mapping[str, object], *, user_id: UUID = LOCAL_USER_ID
) -> None:
    """The atelier's answers, written where they live — the user row the
    settings surface owns."""
    async with Session() as session:
        user = await session.get(User, user_id)
        assert user is not None
        for field, value in answers.items():
            setattr(user, field, value)
        await session.commit()


async def _write_book_answers(novel_id: str, **answers: object) -> None:
    """The four columns on a book's own row — the per-book override."""
    async with Session() as session:
        novel = await session.get(Novel, UUID(novel_id))
        assert novel is not None
        for field, value in answers.items():
            setattr(novel, field, value)
        await session.commit()


async def _atelier_answers(user_id: UUID = LOCAL_USER_ID) -> tuple[object, ...]:
    """The four wizard columns on the user row."""
    async with Session() as session:
        user = await session.get(User, user_id)
        assert user is not None
        return (
            user.author_typology,
            user.dramatic_form,
            user.ai_role,
            user.canon_strictness,
        )


async def _stored_answers(novel_id: str) -> tuple[object, ...]:
    """The four wizard columns where they live — the read response carries
    none of them, so the row itself is the honest check."""
    async with Session() as session:
        novel = await session.get(Novel, UUID(novel_id))
        assert novel is not None
        return (
            novel.author_typology,
            novel.dramatic_form,
            novel.ai_role,
            novel.canon_strictness,
        )


async def test_a_new_book_inherits_the_ateliers_answers() -> None:
    await _write_atelier_answers(ATELIER_ANSWERS)

    async with _client() as client:
        new_id = await _create_novel(client, "Die Prüferin")

    assert await _stored_answers(new_id) == INHERITED


async def test_no_answer_stays_no_answer() -> None:
    """The oldest book's answers are its own: with the atelier unanswered,
    the new book inherits the absence, not the book's four values."""
    async with _client() as client:
        first_id = await _create_novel(client, "Das Atelier-Buch")
        await _write_book_answers(first_id, **ATELIER_ANSWERS)

        new_id = await _create_novel(client, "Die Prüferin")

    assert await _stored_answers(first_id) == INHERITED
    assert await _stored_answers(new_id) == (None, None, None, None)


async def test_a_partial_answer_copies_column_by_column() -> None:
    """Each column rides on its own: an answered one copies, an unanswered
    one stays NULL — no all-or-nothing bundle."""
    await _write_atelier_answers({"author_typology": "pantser", "canon_strictness": 5})

    async with _client() as client:
        new_id = await _create_novel(client, "Die Prüferin")

    assert await _stored_answers(new_id) == ("pantser", None, None, 5)


async def test_the_create_leaves_the_atelier_answers_untouched() -> None:
    await _write_atelier_answers(ATELIER_ANSWERS)

    async with _client() as client:
        await _create_novel(client, "Die Prüferin")

    # Value-level check: the four stored answers stand unchanged after the
    # create. `users` has no ``updated_at``, so this proves the values, not
    # that no statement wrote them.
    assert await _atelier_answers() == INHERITED


async def test_editing_a_non_oldest_book_does_not_change_the_inheritance() -> None:
    """#905's critical case: the atelier row is the source, not any book's
    row. Both books are overwritten with answers of their own — the oldest
    and the non-oldest — so a new book that still inherits the atelier's
    four proves the user row wins over every book."""
    await _write_atelier_answers(ATELIER_ANSWERS)

    async with _client() as client:
        first_id = await _create_novel(client, "Das Atelier-Buch")
        await _write_book_answers(
            first_id,
            author_typology="plotter",
            dramatic_form="five-act",
            ai_role="archivar",
            canon_strictness=1,
        )
        second_id = await _create_novel(client, "Das zweite Buch")
        edited = await client.patch(
            f"/api/writing/novels/{second_id}",
            json={
                "author_typology": "pantser",
                "dramatic_form": "four-act",
                "ai_role": "coautor",
                "canon_strictness": 5,
            },
        )
        assert edited.status_code == 200

        new_id = await _create_novel(client, "Die Prüferin")

    # Both edits landed on the books they named — the test proves the two
    # scopes differ only while the books really changed.
    assert await _stored_answers(first_id) == ("plotter", "five-act", "archivar", 1)
    assert await _stored_answers(second_id) == ("pantser", "four-act", "coautor", 5)
    assert await _stored_answers(new_id) == INHERITED
    assert await _atelier_answers() == INHERITED


async def test_a_user_with_no_atelier_answers_gets_nulls() -> None:
    """No answer anywhere: a fresh instance whose user row was never
    answered creates a book that lies about nothing."""
    async with _client() as client:
        new_id = await _create_novel(client, "Die Prüferin")

    assert await _stored_answers(new_id) == (None, None, None, None)


async def test_another_users_atelier_answers_are_not_the_source() -> None:
    """The source is the USER's own row: a foreign atelier — answered,
    never read here — does not feed the local shelf's inheritance."""
    await seed_user(OTHER_USER)
    await _write_atelier_answers(ATELIER_ANSWERS, user_id=OTHER_USER)
    assert await _atelier_answers(OTHER_USER) == INHERITED

    async with _client() as client:
        new_id = await _create_novel(client, "Die Prüferin")

    assert await _stored_answers(new_id) == (None, None, None, None)


async def test_a_new_book_inherits_the_ateliers_author_name() -> None:
    """The book-settings draft's atelier note (W4 Task 19, D22): the
    standard author name „wird automatisch in neue Manuskripte eingesetzt"
    — the create copies the user row's answer onto the new book."""
    async with _client() as client:
        written = await client.patch(
            "/api/settings", json={"locale": None, "author_name": "H. Calder"}
        )
        assert written.status_code == 200
        new_id = await _create_novel(client, "Die Prüferin")
        read = await client.get(f"/api/writing/novels/{new_id}")
        assert read.json()["author"] == "H. Calder"


async def test_no_author_name_stays_no_author() -> None:
    """The unset atelier name inherits the absence, never a guessed label
    (the email fallback is the chrome's rendering, not a book's author)."""
    async with _client() as client:
        new_id = await _create_novel(client, "Die Prüferin")
        read = await client.get(f"/api/writing/novels/{new_id}")
        assert read.json()["author"] is None
