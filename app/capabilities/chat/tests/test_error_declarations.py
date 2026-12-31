"""Declared-vs-sent error shapes on the chat session routes (#1305)."""

from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.capabilities.chat.schemas import (
    FreeChatRefusalBody,
    InterviewOpenRefusalBody,
    InterviewValidationBody,
    SessionNotFoundBody,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel
from app.kernel.db.session import Session

if TYPE_CHECKING:
    from pydantic import BaseModel

pytestmark = pytest.mark.timeout(60)

MODE = "knowledge.entity"
SPEC = app.openapi()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _seed_novel() -> Novel:
    """A novels row straight through the session — the row's shape, not a flow."""
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="The Fog", genre="Mystery")
        session.add(novel)
        await session.commit()
        return novel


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


async def test_open_session_coded_422s_are_the_declared_shapes() -> None:
    """POST /api/chat/sessions coded 422 refusals match InterviewOpenRefusalBody."""
    novel_id = str(uuid4())
    cases = (
        (
            {"mode": "writing.chat", "novel_id": novel_id, "entity_type": "character"},
            "mode-unknown",
        ),
        ({"mode": MODE, "novel_id": novel_id}, "entity-type-required"),
        (
            {"mode": MODE, "novel_id": novel_id, "entity_type": "dragon"},
            "entity-type-unknown",
        ),
    )
    async with _client() as client:
        for body, code in cases:
            response = await client.post("/api/chat/sessions", json=body)
            assert response.status_code == 422, (code, response.text)
            assert response.json()["detail"]["code"] == code
            _assert_declared(
                "/api/chat/sessions", "post", 422, response.json(), InterviewOpenRefusalBody
            )


async def test_open_session_malformed_body_422_is_the_declared_shape() -> None:
    """POST /api/chat/sessions framework 422 matches InterviewValidationBody."""
    async with _client() as client:
        response = await client.post("/api/chat/sessions", json={})

    assert response.status_code == 422, response.text
    _assert_declared("/api/chat/sessions", "post", 422, response.json(), InterviewValidationBody)
    for item in response.json()["detail"]:
        assert set(item) <= {"loc", "msg", "type", "input", "ctx"}
        assert "input" in item


async def test_stream_turn_coded_422s_are_the_declared_shapes() -> None:
    """POST /api/chat/sessions/{id}/turns/stream coded 422s match FreeChatRefusalBody."""
    novel = await _seed_novel()
    async with _client() as client:
        interview = await client.post(
            "/api/chat/sessions",
            json={
                "mode": MODE,
                "novel_id": str(novel.id),
                "entity_type": "character",
            },
        )
        free = await client.post(
            "/api/chat/sessions", json={"mode": "chat.free", "novel_id": str(novel.id)}
        )
        assert interview.status_code == 201, interview.text
        assert free.status_code == 201, free.text
        cases = (
            (interview.json()["id"], {"text": "hello"}, "mode-unknown"),
            (free.json()["id"], {"regenerate": True}, "no-context"),
        )
        for session_id, payload, code in cases:
            response = await client.post(
                f"/api/chat/sessions/{session_id}/turns/stream", json=payload
            )
            assert response.status_code == 422, (code, response.text)
            body = response.json()
            assert set(body) == {"detail"}
            assert set(body["detail"]) == {"code", "detail"}
            assert body["detail"]["code"] == code
            _assert_declared(
                "/api/chat/sessions/{session_id}/turns/stream",
                "post",
                422,
                body,
                FreeChatRefusalBody,
            )


async def test_stream_turn_malformed_body_422_is_the_declared_shape() -> None:
    """POST /turns/stream framework 422 still matches InterviewValidationBody."""
    novel = await _seed_novel()
    async with _client() as client:
        opened = await client.post(
            "/api/chat/sessions", json={"mode": "chat.free", "novel_id": str(novel.id)}
        )
        assert opened.status_code == 201, opened.text
        response = await client.post(
            f"/api/chat/sessions/{opened.json()['id']}/turns/stream", json={}
        )

    assert response.status_code == 422, response.text
    _assert_declared(
        "/api/chat/sessions/{session_id}/turns/stream",
        "post",
        422,
        response.json(),
        InterviewValidationBody,
    )


async def test_list_sessions_404_is_the_declared_shape() -> None:
    """GET /api/chat/sessions 404 on an absent novel matches SessionNotFoundBody."""
    async with _client() as client:
        response = await client.get("/api/chat/sessions", params={"novel_id": str(uuid4())})

    assert response.status_code == 404, response.text
    assert response.json()["detail"]["code"] == "not-found"
    _assert_declared("/api/chat/sessions", "get", 404, response.json(), SessionNotFoundBody)
