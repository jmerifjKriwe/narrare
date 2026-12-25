"""The built image serves the shell and a sourced chat answer end to end."""

import json
from time import monotonic
from typing import Any
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.chat.e2e.helpers import DATABASE, install_instance
from app.kernel.db.migrate import head_revision
from app.kernel.embeddings.fake import WIDTH as FAKE_EMBEDDING_WIDTH
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.stack import API_URL, ATTACH, WEB_URL, Stack
from app.kernel.testing.streams import event_names
from app.kernel.testing.vendor import chat_vendor

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(120)]


def test_the_image_shell_retrieves_and_streams_a_sourced_answer(
    page: Page, installed: Stack, stack: Stack
) -> None:
    """The image shell, API, database, retrieval, stream and audit row agree."""
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    page.goto(WEB_URL)
    expect(page.locator("#root")).to_be_visible()
    expect(page.locator("main#main")).to_be_visible()
    assert errors == []

    if ATTACH:
        assert stack.api is None
        assert stack.web is None

    token = uuid4().hex[:8]
    title = f"Quelle-{token}.md"
    passage = f"Der Leuchtturmwärter zählte {token} Boote im Hafen."
    question = f"Wo zählte der Leuchtturmwärter die {token} Boote?"

    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        if ATTACH:
            shell = client.get("/")
            assert shell.status_code == 200
            assert "/assets/" in shell.text
            assert "/main.tsx" not in shell.text

        openapi = client.get("/openapi.json")
        assert openapi.status_code == 200
        assert openapi.headers["content-type"].startswith("application/json")

        assert client.get("/api/settings/driver").json() == {
            "kind": "fake",
            "fakeAllowed": True,
        }

        upload = client.post(
            "/api/knowledge/documents",
            files={"file": (title, passage.encode("utf-8"), "text/plain")},
        )
        assert upload.status_code == 201
        document: dict[str, Any] = upload.json()
        assert set(document) == {"id", "title", "created_at", "byte_size", "chunk_count", "stale"}
        assert document["title"] == title
        assert document["byte_size"] == len(passage.encode("utf-8"))
        assert document["chunk_count"] == 1
        document_id = str(document["id"])

    assert rows(
        DATABASE,
        "SELECT version_num FROM alembic_version",
    ) == [(head_revision(),)]
    assert rows(
        DATABASE,
        "SELECT title, embedding_width, byte_size FROM documents WHERE id = :id",
        {"id": document_id},
    ) == [(title, FAKE_EMBEDDING_WIDTH, len(passage.encode("utf-8")))]
    chunk_id = rows(
        DATABASE,
        "SELECT id::text FROM chunks WHERE document_id = :id",
        {"id": document_id},
    )[0][0]
    assert rows(
        DATABASE,
        "SELECT document_id::text, position, text FROM chunks WHERE id = :id",
        {"id": chunk_id},
    ) == [(document_id, 0, passage)]

    wire: dict[str, object] = page.evaluate(
        """async (question) => {
          const response = await fetch("/api/chat/ask", {
            method: "POST",
            headers: {"content-type": "application/json", "accept": "text/event-stream"},
            body: JSON.stringify({question}),
          });
          return {
            status: response.status,
            contentType: response.headers.get("content-type") ?? "",
            body: await response.text(),
          };
        }""",
        question,
    )
    assert wire["status"] == 200
    content_type = wire["contentType"]
    assert isinstance(content_type, str)
    assert content_type.startswith("text/event-stream")
    body = wire["body"]
    assert isinstance(body, str)

    frames = [
        json.loads(line[len("data: ") :]) for line in body.splitlines() if line.startswith("data: ")
    ]
    sources = frames[0]["sources"]
    assert {"chunk_id": chunk_id, "document_title": title, "text": passage} in sources
    answer_text = sources[0]["text"]
    deltas = [frame["delta"] for frame in frames if "delta" in frame]
    assert len(deltas) >= 2
    assert "".join(deltas) == answer_text
    assert "event: done\ndata: {}\n\n" in body
    assert "error" not in event_names(body)

    # audited_stream books before _events yields DONE_FRAME; the body is complete here.
    calls, error_count = rows(
        DATABASE,
        "SELECT COALESCE(SUM(calls), 0), COALESCE(SUM(errors), 0)"
        " FROM llm_usage_daily WHERE task_key = 'chat.ask'",
    )[0]
    assert calls >= 1
    assert error_count == 0
    assert errors == []
    assert_accessible(page)


def _assign_chat_to_standin(
    base_url: str, *, request_timeout: float | None = None
) -> tuple[str, str]:
    """Point chat.ask at the local stand-in, keeping a fake default for other tasks."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        models = client.get("/api/settings/models")
        models.raise_for_status()
        if not models.json():
            fake_provider = client.post(
                "/api/settings/providers", json={"name": "E2E Fake", "kind": "fake"}
            )
            assert fake_provider.status_code == 201, fake_provider.text
            fake_model = client.post(
                "/api/settings/models",
                json={
                    "name": "E2E Fake Default",
                    "provider_id": fake_provider.json()["id"],
                    "model": "fake",
                },
            )
            assert fake_model.status_code == 201, fake_model.text
        standin = client.post(
            "/api/settings/providers",
            json={
                "name": "E2E Stand-in",
                "kind": "openai-chat",
                "base_url": base_url,
                "api_key": "sk-e2e-standin",
            },
        )
        assert standin.status_code == 201, standin.text
        payload: dict[str, object] = {
            "name": "E2E Stand-in Model",
            "provider_id": standin.json()["id"],
            "model": "vendor-max",
        }
        if request_timeout is not None:
            payload["request_timeout"] = request_timeout
        model = client.post("/api/settings/models", json=payload)
        assert model.status_code == 201, model.text
        assigned = client.put(
            "/api/settings/assignments/chat.ask",
            json={"profile_id": model.json()["id"]},
        )
        assert assigned.status_code == 200, assigned.text
        return str(model.json()["id"]), str(standin.json()["id"])


def _drop_standin(model_id: str, provider_id: str) -> None:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        cleared = client.put("/api/settings/assignments/chat.ask", json={"profile_id": None})
        assert cleared.status_code == 200, cleared.text
        deleted_model = client.delete(f"/api/settings/models/{model_id}")
        assert deleted_model.status_code == 204, deleted_model.text
        deleted_provider = client.delete(f"/api/settings/providers/{provider_id}")
        assert deleted_provider.status_code == 204, deleted_provider.text


def _ask_with_passage(question: str, passage: str, token: str) -> httpx.Response:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        upload = client.post(
            "/api/knowledge/documents",
            files={"file": (f"Standin-{token}.md", passage.encode(), "text/plain")},
        )
        assert upload.status_code == 201, upload.text
        return client.post("/api/chat/ask", json={"question": question})


def _standin_audit() -> tuple[int, int]:
    calls, errors = rows(
        DATABASE,
        "SELECT COALESCE(SUM(calls), 0), COALESCE(SUM(errors), 0)"
        " FROM llm_usage_daily WHERE task_key = 'chat.ask'",
    )[0]
    return int(calls), int(errors)


def _profile_error_code(model_id: str) -> str | None:
    return rows(
        DATABASE,
        "SELECT last_error_code FROM provider_profiles WHERE id = :id",
        {"id": model_id},
    )[0][0]


@pytest.mark.skipif(ATTACH, reason="the local stand-in vendor needs a spawned stack")
def test_a_markerless_local_stream_keeps_its_partial_and_fails_coded(
    stack: Stack,
) -> None:
    """A stand-in closing without [DONE] streams its deltas, then provider-error; no done."""
    install_instance()
    token = uuid4().hex[:8]
    passage = f"Der Leuchtturmwaerter zaehlte {token} Boote im Hafen."
    question = f"Wo zaehlte der Leuchtturmwaerter die {token} Boote?"
    prose = "Der Nebel hob sich langsam ueber den See."
    with chat_vendor() as vendor:
        vendor.omit_done_marker()
        vendor.set_answer(prose)
        model_id, provider_id = _assign_chat_to_standin(vendor.base_url)
        try:
            before_calls, before_errors = _standin_audit()
            response = _ask_with_passage(question, passage, token)
            assert response.status_code == 200, response.text
            body = response.text
            frames = [
                json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")
            ]
            assert "".join(frame["delta"] for frame in frames if "delta" in frame) == prose
            assert "event: done\ndata: {}\n\n" not in body
            assert event_names(body)[-1] == "error"
            assert body.endswith(
                'event: error\ndata: {"code": "provider-error",'
                ' "detail": "the provider stream ended before its completion marker"}\n\n'
            )
            calls, errors = _standin_audit()
            assert (calls - before_calls, errors - before_errors) == (1, 1)
            assert _profile_error_code(model_id) == "provider-error"
        finally:
            _drop_standin(model_id, provider_id)


@pytest.mark.skipif(ATTACH, reason="the local stand-in vendor needs a spawned stack")
def test_an_endless_standin_stream_times_out_coded_without_done(
    stack: Stack,
) -> None:
    """An endless stand-in is bounded by request_timeout: coded error, no done, booked once."""
    install_instance()
    token = uuid4().hex[:8]
    passage = f"Der Leuchtturmwaerter zaehlte {token} Boote im Hafen."
    question = f"Wo zaehlte der Leuchtturmwaerter die {token} Boote?"
    budget = 0.5
    with chat_vendor() as vendor:
        vendor.stream_endlessly(interval=0.03)
        model_id, provider_id = _assign_chat_to_standin(vendor.base_url, request_timeout=budget)
        try:
            before_calls, before_errors = _standin_audit()
            started = monotonic()
            response = _ask_with_passage(question, passage, token)
            elapsed = monotonic() - started
            assert response.status_code == 200, response.text
            assert vendor.client_closed.wait(timeout=3.0)
            body = response.text
            assert "event: done\ndata: {}\n\n" not in body
            assert event_names(body)[-1] == "error"
            assert body.endswith(
                'event: error\ndata: {"code": "provider-error",'
                ' "detail": "the provider call timed out (time budget exceeded)"}\n\n'
            )
            assert budget * 0.75 <= elapsed < budget + 5.0
            calls, errors = _standin_audit()
            assert (calls - before_calls, errors - before_errors) == (1, 1)
            assert _profile_error_code(model_id) == "provider-error"
        finally:
            _drop_standin(model_id, provider_id)
