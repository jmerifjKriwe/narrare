"""Unit tests for the coded 422 response from the free chat stream."""

import json

import pytest
from pydantic import ValidationError

from app.capabilities.chat.schemas import FreeChatRefusalBody


@pytest.mark.parametrize("code", ["mode-unknown", "no-context"])
def test_free_chat_refusal_round_trips_wire_body(code: str) -> None:
    payload = {"detail": {"code": code, "detail": "The session cannot stream a reply."}}

    refusal = FreeChatRefusalBody.model_validate_json(json.dumps(payload))

    assert refusal.model_dump(mode="json") == payload


@pytest.mark.parametrize(
    ("payload", "location"),
    [
        pytest.param(
            {"detail": {"code": "entity-type-required", "detail": "Choose a type."}},
            ("detail", "code"),
            id="code-from-session-open",
        ),
        pytest.param(
            {"detail": {"detail": "No prior turn."}},
            ("detail", "code"),
            id="missing-code",
        ),
        pytest.param(
            {"detail": {"code": "no-context"}},
            ("detail", "detail"),
            id="missing-message",
        ),
        pytest.param(
            {"detail": {"code": "no-context", "detail": 42}},
            ("detail", "detail"),
            id="non-string-message",
        ),
        pytest.param(
            {"code": "no-context", "detail": "No prior turn."},
            ("detail",),
            id="flattened-body",
        ),
        pytest.param(
            {"detail": [{"loc": ["body", "text"], "msg": "Field required", "type": "missing"}]},
            ("detail",),
            id="framework-validation-list",
        ),
    ],
)
def test_free_chat_refusal_rejects_invalid_wire_body(
    payload: dict[str, object], location: tuple[str, ...]
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        FreeChatRefusalBody.model_validate(payload)

    assert [error["loc"] for error in exc_info.value.errors()] == [location]
