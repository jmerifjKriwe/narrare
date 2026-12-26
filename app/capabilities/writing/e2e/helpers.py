"""Helpers for the writing E2E: the API steps the tests seed the shelf through.

``DATABASE`` is defined here once; the tests import it and the API helpers
from this module. The helpers drive the same HTTP surface the browser uses —
real API, real Postgres, never a database insert.
"""

import time
from typing import TYPE_CHECKING, Any

import httpx

from app.kernel.db import testsupport
from app.kernel.testing.stack import API_URL, WEB_URL

if TYPE_CHECKING:
    from collections.abc import Callable

DATABASE = testsupport.test_database("narrare_v2_writing_e2e")


def _await_stored_body(scene_id: str, predicate: Callable[[str], bool], timeout: float) -> str:
    deadline = time.monotonic() + timeout
    body = ""
    while time.monotonic() < deadline:
        with httpx.Client(base_url=API_URL, timeout=30.0) as client:
            response = client.get(f"/api/writing/scenes/{scene_id}")
        response.raise_for_status()
        body = str(response.json()["body"])
        if predicate(body):
            return body
        time.sleep(0.05)
    return body


def await_stored_body(scene_id: str, expected: str, *, timeout: float = 10.0) -> None:
    """Wait for the scene's row to read ``expected`` — the overwrite is a
    write in flight, and the conflict bar can close a breath before a separate
    API read observes the commit (the writing E2E race of 2026-12-01). Polls
    the row; the last body is raised when the timeout runs out, so a write that
    never lands still fails the test."""
    body = _await_stored_body(scene_id, lambda stored: stored == expected, timeout)
    if body != expected:
        raise AssertionError(f"scene {scene_id} body stayed {body!r}, expected {expected!r}")


def await_stored_body_containing(scene_id: str, needle: str, *, timeout: float = 10.0) -> None:
    """Wait for the scene's row to contain ``needle`` — the drop tests' form
    of `await_stored_body`, for a body whose exact text the flattened paste
    decides and the report, not the row, spells. Same poll, same failure: the
    last body is raised when the timeout runs out."""
    body = _await_stored_body(scene_id, lambda stored: needle in stored, timeout)
    if needle not in body:
        raise AssertionError(
            f"scene {scene_id} body stayed {body!r}, expected it to contain {needle!r}"
        )


# The blank path's known answers — the wizard's step-1 defaults and one of
# each settings vocabulary, so the installed instance is a real, complete one.
SETUP_ANSWERS: dict[str, Any] = {
    "novel_title": "Das Atelier-Buch",
    "genre": "Literarische Belletristik",
    "target_words": 65000,
    "author_typology": "plantser",
    "dramatic_form": "three-act",
    "ai_role": "lektor",
    "canon_strictness": 3,
}


def _client() -> httpx.Client:
    """One client per call against this worker's stack — nothing to leak."""
    return httpx.Client(base_url=API_URL, timeout=30.0)


def complete_setup() -> dict[str, Any]:
    """The one POST that installs the instance; return the provisioning facts."""
    with _client() as client:
        # Task 7's exactly-one contract: the seeding states the no-AI way
        # forward, then switches it off — restoring the pre-3b state (flag
        # false, no provider) every suite family assumes. A suite wanting
        # the disabled state PATCHes true itself.
        response = client.post("/api/setup", json={**SETUP_ANSWERS, "ai_disabled": True})
        response.raise_for_status()
        switched = client.patch("/api/settings", json={"locale": None, "ai_disabled": False})
        switched.raise_for_status()
    result: dict[str, Any] = response.json()
    assert result["novel_title"] == SETUP_ANSWERS["novel_title"]
    return result


def delete_novel(novel_id: str) -> None:
    with _client() as client:
        response = client.delete(f"/api/writing/novels/{novel_id}")
    response.raise_for_status()


def create_novel(
    title: str,
    *,
    genre: str | None = None,
    blurb: str | None = None,
    target_words: int | None = None,
) -> dict[str, Any]:
    """Seed one book through the writing API — the shelf's own create door."""
    body: dict[str, Any] = {"title": title}
    if genre is not None:
        body["genre"] = genre
    if blurb is not None:
        body["blurb"] = blurb
    if target_words is not None:
        body["target_words"] = target_words
    with _client() as client:
        response = client.post("/api/writing/novels", json=body)
    response.raise_for_status()
    novel: dict[str, Any] = response.json()
    return novel


def patch_novel(novel_id: str, **fields: Any) -> dict[str, Any]:
    """Correct a seeded book (status, archive stamp) — only carried fields change."""
    with _client() as client:
        response = client.patch(f"/api/writing/novels/{novel_id}", json=fields)
    response.raise_for_status()
    novel: dict[str, Any] = response.json()
    return novel


def create_chapter(novel_id: str, title: str = "") -> dict[str, Any]:
    with _client() as client:
        response = client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": title})
    response.raise_for_status()
    chapter: dict[str, Any] = response.json()
    return chapter


def write_scene(
    chapter_id: str,
    body: str,
    *,
    title: str | None = None,
    setting: str | None = None,
    story_time: str | None = None,
) -> dict[str, Any]:
    """The prose write that feeds the activity ledger — the seam's trigger.
    Prose lives on a scene now (W4 §5): the chapter is the shell, so the write
    lands a scene under it, and the scene create feeds today's ledger. The
    workspace read legs (Task 11) seed the scene's own metadata through the
    same door — only carried fields join the body."""
    payload: dict[str, Any] = {"body": body}
    if title is not None:
        payload["title"] = title
    if setting is not None:
        payload["setting"] = setting
    if story_time is not None:
        payload["story_time"] = story_time
    with _client() as client:
        response = client.post(f"/api/writing/chapters/{chapter_id}/scenes", json=payload)
    response.raise_for_status()
    scene: dict[str, Any] = response.json()
    return scene


def patch_scene(scene_id: str, **fields: Any) -> dict[str, Any]:
    """Correct a seeded scene (W4 Task 11's read legs): only carried fields
    change — a body touch advances updated_at, the last-edited rule's source."""
    with _client() as client:
        response = client.put(f"/api/writing/scenes/{scene_id}", json=fields)
    response.raise_for_status()
    scene: dict[str, Any] = response.json()
    return scene


def delete_scene(scene_id: str) -> None:
    """Remove a scene through the real API (the workspace's own delete
    door's command): 204 on success, 404 for an absent or unowned one."""
    with _client() as client:
        response = client.delete(f"/api/writing/scenes/{scene_id}")
    response.raise_for_status()


def continue_scene(scene_id: str) -> httpx.Response:
    """Stream a scene continuation through the real stack — the SSE door (W4 §5).

    The fake provider answers deterministically, so the response carries the
    whole frame sequence (data deltas, then done or error). The response is
    returned read: status, headers and text survive the client's close. The
    request is bare — no body at all."""
    with _client() as client:
        return client.post(f"/api/writing/scenes/{scene_id}/continue")


def get_novel(novel_id: str) -> dict[str, Any]:
    with _client() as client:
        response = client.get(f"/api/writing/novels/{novel_id}")
    response.raise_for_status()
    novel: dict[str, Any] = response.json()
    return novel


def get_activity(days: int | None = None) -> dict[str, Any]:
    with _client() as client:
        params = {"days": days} if days is not None else None
        response = client.get("/api/writing/activity", params=params)
    response.raise_for_status()
    activity: dict[str, Any] = response.json()
    return activity


def scene_ids(chapter_id: str) -> list[str]:
    """The stored scene order — the server's truth, read through the API."""
    with _client() as client:
        response = client.get(f"/api/writing/chapters/{chapter_id}/scenes")
    response.raise_for_status()
    return [scene["id"] for scene in response.json()]


def chapter_ids(novel_id: str) -> list[str]:
    """The stored chapter order — the server's truth, read through the API."""
    with _client() as client:
        response = client.get(f"/api/writing/novels/{novel_id}/chapters")
    response.raise_for_status()
    return [chapter["id"] for chapter in response.json()]


def workspace_url(novel_id: str) -> str:
    """The workspace address the browser legs open (the continuation leg's door)."""
    return f"{WEB_URL}/novels/{novel_id}"


def upload_passage(title: str, text: str) -> dict[str, Any]:
    """Seed one corpus passage through the documents door — retrieval's
    corpus for the chat dock leg (the chat app leg's pattern)."""
    with _client() as client:
        response = client.post(
            "/api/knowledge/documents",
            files={"file": (title, text.encode("utf-8"), "text/plain")},
        )
    response.raise_for_status()
    document: dict[str, Any] = response.json()
    return document


def set_ai_disabled(disabled: bool) -> None:
    """The settings switch the failure face rides: the user's own AI gate."""
    _patch_settings(ai_disabled=disabled)


def set_theme(theme: str) -> None:
    """The settings row's theme — the shell adopts it at boot (dark face)."""
    with _client() as client:
        response = client.patch("/api/settings/theme", json={"theme": theme})
    response.raise_for_status()


def _patch_settings(**fields: Any) -> None:
    """The settings PATCH with the stored locale carried along untouched.

    Absent and null are different answers, so the read's own locale rides
    back on every partial write; the carry contract lives here once, so a
    change to it cannot drift a setter (#933's class)."""
    with _client() as client:
        current = client.get("/api/settings")
        current.raise_for_status()
        response = client.patch(
            "/api/settings",
            json={"locale": current.json()["locale"], **fields},
        )
    response.raise_for_status()


def set_daily_goal(words: int | None) -> None:
    """The atelier's daily goal — the settings PATCH the banner's aggregate
    reads (W4 row 25)."""
    _patch_settings(daily_goal_words=words)


def set_locale(locale: str | None) -> None:
    """The stored language — the locale the shell adopts at boot (D17)."""
    _patch_settings(locale=locale)


def set_author_name(name: str | None) -> None:
    """The profile's author name (W4 D9/D22) — the chrome user block's
    label."""
    _patch_settings(author_name=name)


def set_atelier(
    *,
    author_typology: str | None,
    dramatic_form: str | None,
    ai_role: str | None,
    canon_strictness: int | None,
) -> None:
    """The atelier standard's four answers (#905) — the settings PATCH the
    `/settings` section writes, and the explicit source a new book inherits
    from. A carried ``None`` clears an answer."""
    _patch_settings(
        author_typology=author_typology,
        dramatic_form=dramatic_form,
        ai_role=ai_role,
        canon_strictness=canon_strictness,
    )


def read_atelier() -> dict[str, Any]:
    """The atelier standard as the settings read carries it — the source a
    new book inherits from, asked directly (the four answers alone)."""
    with _client() as client:
        response = client.get("/api/settings")
    response.raise_for_status()
    row: dict[str, Any] = response.json()
    return {
        field: row[field]
        for field in ("author_typology", "dramatic_form", "ai_role", "canon_strictness")
    }


def word_body(count: int) -> str:
    """A body of exactly ``count`` words under the shelf's one whitespace
    rule: plain ASCII tokens, single spaces, no leading or trailing gap."""
    return " ".join(f"Silbe{index}" for index in range(count))


def assign_continuation_to_standin(base_url: str) -> None:
    """Point ``writing.continuation`` at the test-owned HTTP stand-in.

    A stored kind-fake default model answers every other task (the E2E fake
    floor unchanged); the exact ``writing.continuation`` assignment selects
    the real OpenAI-shape adapter against the stand-in, whose in-memory
    record is the provider-boundary capture. No prompt is stored in the app.
    """
    with _client() as client:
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
        model = client.post(
            "/api/settings/models",
            json={
                "name": "E2E Stand-in Model",
                "provider_id": standin.json()["id"],
                "model": "vendor-max",
            },
        )
        assert model.status_code == 201, model.text
        assigned = client.put(
            "/api/settings/assignments/writing.continuation",
            json={"profile_id": model.json()["id"]},
        )
        assert assigned.status_code == 200, assigned.text
