"""The built image serves the shell and a sourced chat answer end to end."""

import json
from typing import Any
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.chat.e2e.helpers import DATABASE
from app.kernel.db.migrate import head_revision
from app.kernel.embeddings.fake import WIDTH as FAKE_EMBEDDING_WIDTH
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.stack import API_URL, ATTACH, WEB_URL, Stack
from app.kernel.testing.streams import event_names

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

    # audited_stream commits before _events yields DONE_FRAME; the body is complete here.
    status, response_text = rows(
        DATABASE,
        "SELECT status, response_text FROM llm_calls "
        "WHERE task_key = 'chat.ask' ORDER BY created_at DESC LIMIT 1",
    )[0]
    assert status == "ok"
    assert response_text == answer_text
    assert errors == []
    assert_accessible(page)
