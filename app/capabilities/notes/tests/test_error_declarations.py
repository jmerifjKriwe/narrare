"""Declared-vs-sent error shapes on the notes routes (#1305).

Every route declares its refusals in ``responses=``; these tests bind real
answers — the coded 404, the sentence 422 and the framework field list —
to the schemas the OpenAPI document names for the same status.
"""

from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.capabilities.notes.models import Note
from app.capabilities.notes.schemas import (
    NoteNotFoundBody,
    NotesErrorRead,
    NotesValidationBody,
)
from app.kernel.contracts.models import User
from app.kernel.db.session import Session

if TYPE_CHECKING:
    from pydantic import BaseModel

pytestmark = pytest.mark.timeout(60)

SPEC = app.openapi()

OTHER_USER = uuid4()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


def _assert_declared(
    path: str, method: str, status: int, body: object, model: type[BaseModel]
) -> None:
    """The actual body validates against the named declared schema."""
    responses = SPEC["paths"][path][method]["responses"]
    assert str(status) in responses, f"{method.upper()} {path} does not declare {status}"
    schema = responses[str(status)]["content"]["application/json"]["schema"]
    refs = schema.get("anyOf", [schema])
    names = {ref["$ref"].rsplit("/", 1)[-1] for ref in refs}
    assert model.__name__ in names, f"{method.upper()} {path} {status} declares {names}"
    model.model_validate(body)


async def _seed_foreign_note() -> Note:
    async with Session() as session:
        session.add(User(id=OTHER_USER))
        await session.flush()
        note = Note(
            user_id=OTHER_USER,
            note_type="idea",
            body="someone else's thought",
            tags=[],
        )
        session.add(note)
        await session.commit()
        await session.refresh(note)
        return note


async def test_absent_note_404_is_the_declared_coded_shape() -> None:
    async with _client() as client:
        response = await client.get(f"/api/notes/{uuid4()}")
        assert response.status_code == 404
        _assert_declared("/api/notes/{note_id}", "get", 404, response.json(), NoteNotFoundBody)


async def test_foreign_note_404_is_the_declared_coded_shape() -> None:
    foreign = await _seed_foreign_note()
    async with _client() as client:
        deleted = await client.delete(f"/api/notes/{foreign.id}")
        assert deleted.status_code == 404
        _assert_declared("/api/notes/{note_id}", "delete", 404, deleted.json(), NoteNotFoundBody)


async def test_blank_body_422_is_the_declared_sentence_shape() -> None:
    async with _client() as client:
        response = await client.post("/api/notes", json={"body": "   "})
        assert response.status_code == 422
        _assert_declared("/api/notes", "post", 422, response.json(), NotesErrorRead)


async def test_unknown_type_422_is_the_declared_framework_shape() -> None:
    async with _client() as client:
        response = await client.post("/api/notes", json={"body": "a thought", "note_type": "bogus"})
        assert response.status_code == 422
        _assert_declared("/api/notes", "post", 422, response.json(), NotesValidationBody)


async def test_null_body_patch_422_is_the_declared_sentence_shape() -> None:
    async with _client() as client:
        created = await client.post("/api/notes", json={"body": "a thought"})
        assert created.status_code == 201
        response = await client.patch(f"/api/notes/{created.json()['id']}", json={"body": None})
        assert response.status_code == 422
        _assert_declared("/api/notes/{note_id}", "patch", 422, response.json(), NotesErrorRead)
