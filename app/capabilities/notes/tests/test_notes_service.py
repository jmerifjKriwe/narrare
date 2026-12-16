"""Notes: capture, curate, find, delete — over the owner's own rows only.

An untitled, untagged capture is the quick path and round-trips as
``other`` with no tags. A foreign note reads as missing on every door —
the coded 404, never an oracle — and never appears in the owner's list.
Refusals keep the two declared 422 shapes apart: the service's sentence
for a blank body or over-limit tags, the framework field list for an
unknown type or an over-long tag list.
"""

from typing import Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.capabilities.notes.models import Note
from app.kernel.contracts.models import User
from app.kernel.db.session import Session

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _create(client: AsyncClient, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"body": "a thought"}
    payload.update(overrides)
    response = await client.post("/api/notes", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def _seed_foreign_note() -> Note:
    async with Session() as session:
        session.add(User(id=OTHER_USER))
        await session.flush()
        note = Note(
            user_id=OTHER_USER,
            title="not yours",
            note_type="idea",
            body="someone else's thought",
            tags=["secret"],
        )
        session.add(note)
        await session.commit()
        await session.refresh(note)
        return note


async def test_untitled_untagged_capture_round_trips_as_other() -> None:
    async with _client() as client:
        created = await _create(client, body="  a thought on a walk  ")
        assert created["title"] is None
        assert created["note_type"] == "other"
        assert created["tags"] == []
        # Verbatim: surrounding whitespace is the writer's Markdown, kept.
        assert created["body"] == "  a thought on a walk  "

        fetched = await client.get(f"/api/notes/{created['id']}")
        assert fetched.status_code == 200
        assert fetched.json() == created

        listed = await client.get("/api/notes")
        assert [row["id"] for row in listed.json()] == [created["id"]]


async def test_filters_by_type_tag_and_text() -> None:
    async with _client() as client:
        idea = await _create(
            client,
            title="Archive opening",
            note_type="idea",
            body="a clerk and a ledger",
            tags=["Craft"],
        )
        await _create(
            client,
            title="POV rule",
            note_type="concept",
            body="the narrator omits the wing",
            tags=["pov"],
        )
        await _create(client, note_type="question", body="how did telegraph repairs work?")

        by_type = await client.get("/api/notes", params={"note_type": "idea"})
        assert [row["id"] for row in by_type.json()] == [idea["id"]]

        by_tag = await client.get("/api/notes", params={"tag": "CRAFT"})
        assert [row["id"] for row in by_tag.json()] == [idea["id"]]

        by_body = await client.get("/api/notes", params={"q": "ledger"})
        assert [row["id"] for row in by_body.json()] == [idea["id"]]

        by_title = await client.get("/api/notes", params={"q": "pov rule"})
        assert [row["title"] for row in by_title.json()] == ["POV rule"]

        combined = await client.get("/api/notes", params={"note_type": "idea", "tag": "pov"})
        assert combined.json() == []


async def test_foreign_note_reads_as_missing_on_every_door() -> None:
    foreign = await _seed_foreign_note()
    async with _client() as client:
        for method in ("GET", "DELETE"):
            response = await client.request(method, f"/api/notes/{foreign.id}")
            assert response.status_code == 404
            assert response.json()["detail"]["code"] == "not-found"
            assert response.json()["detail"]["detail"] == "note not found"

        patched = await client.patch(f"/api/notes/{foreign.id}", json={"body": "hijacked"})
        assert patched.status_code == 404

        listed = await client.get("/api/notes")
        assert listed.json() == []


async def test_absent_id_answers_the_coded_not_found() -> None:
    async with _client() as client:
        response = await client.get(f"/api/notes/{uuid4()}")
        assert response.status_code == 404
        assert response.json() == {"detail": {"code": "not-found", "detail": "note not found"}}


async def test_refusals_keep_their_declared_shapes() -> None:
    async with _client() as client:
        blank = await client.post("/api/notes", json={"body": "   "})
        assert blank.status_code == 422
        assert blank.json() == {"detail": "note body is empty"}

        bad_type = await client.post("/api/notes", json={"body": "a thought", "note_type": "bogus"})
        assert bad_type.status_code == 422
        assert isinstance(bad_type.json()["detail"], list)

        long_tag = await client.post("/api/notes", json={"body": "a thought", "tags": ["x" * 51]})
        assert long_tag.status_code == 422
        assert long_tag.json() == {"detail": "a tag is too long"}

        many_tags = await client.post(
            "/api/notes",
            json={"body": "a thought", "tags": [f"t{i}" for i in range(21)]},
        )
        assert many_tags.status_code == 422

        created = await _create(client)
        null_body = await client.patch(f"/api/notes/{created['id']}", json={"body": None})
        assert null_body.status_code == 422
        assert null_body.json() == {"detail": "note body is empty"}


async def test_update_normalizes_and_delete_removes() -> None:
    async with _client() as client:
        created = await _create(client, title="Draft thought", body="first wording")

        updated = await client.patch(
            f"/api/notes/{created['id']}",
            json={"tags": ["New", "new", " Pacing "], "body": "  second wording  "},
        )
        assert updated.status_code == 200
        assert updated.json()["tags"] == ["new", "pacing"]
        assert updated.json()["body"] == "  second wording  "
        assert updated.json()["title"] == "Draft thought"

        cleared = await client.patch(f"/api/notes/{created['id']}", json={"title": None})
        assert cleared.json()["title"] is None

        untouched = await client.patch(f"/api/notes/{created['id']}", json={})
        assert untouched.json()["tags"] == ["new", "pacing"]

        deleted = await client.delete(f"/api/notes/{created['id']}")
        assert deleted.status_code == 204

        gone = await client.get(f"/api/notes/{created['id']}")
        assert gone.status_code == 404
        listed = await client.get("/api/notes")
        assert listed.json() == []


async def test_updated_note_sorts_first() -> None:
    async with _client() as client:
        first = await _create(client, body="older thought")
        second = await _create(client, body="newer thought")
        await client.patch(f"/api/notes/{first['id']}", json={"body": "older thought, revised"})

        listed = await client.get("/api/notes")
        assert [row["id"] for row in listed.json()] == [first["id"], second["id"]]


async def test_indented_code_block_round_trips_verbatim() -> None:
    """A body starting with an indented code block keeps its indentation:
    blankness is refused, meaningful Markdown whitespace is preserved
    on create and on update (the M3 review finding)."""
    async with _client() as client:
        created = await _create(client, body="    example\n\nbody text")
        assert created["body"] == "    example\n\nbody text"

        fetched = await client.get(f"/api/notes/{created['id']}")
        assert fetched.json()["body"] == "    example\n\nbody text"

        updated = await client.patch(
            f"/api/notes/{created['id']}", json={"body": "\n\n    code again"}
        )
        assert updated.status_code == 200
        assert updated.json()["body"] == "\n\n    code again"
