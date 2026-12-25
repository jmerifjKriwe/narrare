"""Helpers for the knowledge E2E: the API steps the tests seed the canon through.

``DATABASE`` is defined here once; the tests import it and the API helpers
from this module. The helpers drive the same HTTP surface the browser uses —
real API, real Postgres, never a database insert.
"""

from typing import Any

import httpx

from app.kernel.db import testsupport
from app.kernel.testing.jobs import wait_for_job
from app.kernel.testing.stack import API_URL

DATABASE = testsupport.test_database("narrare_v2_knowledge_e2e")

# The shell's first paint waits for the settings row and its catalog, so a cold
# stack can legitimately take longer than expect()'s five seconds. The boot's
# named wait stands meanwhile; a navigation waits for the page behind it.
BOOT_TIMEOUT = 15_000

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


def api_client() -> httpx.Client:
    """The public client handle the generation leg's tests drive directly."""
    return _client()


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


def create_novel(title: str) -> dict[str, Any]:
    """Seed one book through the writing API — the shelf's own create door."""
    with _client() as client:
        response = client.post("/api/writing/novels", json={"title": title})
    response.raise_for_status()
    novel: dict[str, Any] = response.json()
    return novel


def create_chapter(novel_id: str, title: str = "") -> dict[str, Any]:
    with _client() as client:
        response = client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": title})
    response.raise_for_status()
    chapter: dict[str, Any] = response.json()
    return chapter


def write_scene(chapter_id: str, body: str, *, title: str | None = None) -> dict[str, Any]:
    """The prose write the extraction and the check read: the chapter's prose
    lives on its scenes (W4 §5), joined in position order by the jobs."""
    payload: dict[str, Any] = {"body": body}
    if title is not None:
        payload["title"] = title
    with _client() as client:
        response = client.post(f"/api/writing/chapters/{chapter_id}/scenes", json=payload)
    response.raise_for_status()
    scene: dict[str, Any] = response.json()
    return scene


def update_scene(scene_id: str, body: str, expected_version: str) -> dict[str, Any]:
    """The autosave's own door: PUT the new body with the read's
    ``body_version`` as the compare-and-swap stamp, and return the new read —
    whose ``body_version`` is the next write's stamp."""
    with _client() as client:
        response = client.put(
            f"/api/writing/scenes/{scene_id}",
            json={"body": body, "expected_version": expected_version},
        )
    response.raise_for_status()
    scene: dict[str, Any] = response.json()
    return scene


def delete_scene(scene_id: str) -> None:
    """The scene's delete door — the writer's own way a reading vanishes."""
    with _client() as client:
        response = client.delete(f"/api/writing/scenes/{scene_id}")
    response.raise_for_status()


def set_theme(theme: str) -> None:
    """The settings row's theme — the shell adopts it at boot (dark face)."""
    with _client() as client:
        response = client.patch("/api/settings/theme", json={"theme": theme})
    response.raise_for_status()


def upload_document(name: str, text: str) -> dict[str, Any]:
    """Ingest one text document through the real multipart door — the same
    ``file`` field the sources page's picker sends."""
    with _client() as client:
        response = client.post(
            "/api/knowledge/documents",
            files={"file": (name, text.encode("utf-8"), "text/plain")},
        )
    response.raise_for_status()
    document: dict[str, Any] = response.json()
    return document


def enqueue_extraction(novel_id: str, chapter_id: str) -> str:
    """Queue the chapter's extraction and return the job id (202, the lane)."""
    with _client() as client:
        response = client.post(
            f"/api/knowledge/extraction/{novel_id}", json={"chapter_id": chapter_id}
        )
    assert response.status_code == 202
    return str(response.json()["job_id"])


def enqueue_consistency(novel_id: str) -> str:
    """Queue the whole-novel check and return the job id."""
    with _client() as client:
        response = client.post(f"/api/knowledge/consistency/{novel_id}")
    assert response.status_code == 202
    return str(response.json()["job_id"])


def list_suggestions(novel_id: str) -> list[dict[str, Any]]:
    with _client() as client:
        response = client.get(f"/api/knowledge/novels/{novel_id}/suggestions")
    response.raise_for_status()
    suggestions: list[dict[str, Any]] = response.json()
    return suggestions


def accept_suggestion(suggestion_id: str) -> dict[str, Any]:
    with _client() as client:
        response = client.post(f"/api/knowledge/suggestions/{suggestion_id}/accept")
    response.raise_for_status()
    accepted: dict[str, Any] = response.json()
    return accepted


def list_entities(novel_id: str) -> list[dict[str, Any]]:
    with _client() as client:
        response = client.get(f"/api/knowledge/novels/{novel_id}/entities")
    response.raise_for_status()
    entities: list[dict[str, Any]] = response.json()
    return entities


def list_relations(novel_id: str) -> list[dict[str, Any]]:
    with _client() as client:
        response = client.get(f"/api/knowledge/novels/{novel_id}/relations")
    response.raise_for_status()
    relations: list[dict[str, Any]] = response.json()
    return relations


def patch_relation(relation_id: str, **fields: Any) -> dict[str, Any]:
    """Correct a seeded edge (type, note) — only carried fields change."""
    with _client() as client:
        response = client.patch(f"/api/knowledge/relations/{relation_id}", json=fields)
    response.raise_for_status()
    relation: dict[str, Any] = response.json()
    return relation


def create_entity(
    novel_id: str, *, name: str, entity_type: str, content: str = ""
) -> dict[str, Any]:
    """Create one entity by hand through the product's own create door."""
    with _client() as client:
        response = client.post(
            "/api/knowledge/entities",
            json={"novel_id": novel_id, "name": name, "type": entity_type, "content": content},
        )
    response.raise_for_status()
    entity: dict[str, Any] = response.json()
    return entity


def add_relation(
    entity_id: str, to_entity_id: str, relation_type: str, note: str | None = None
) -> dict[str, Any]:
    """Create one directed edge through the entity's own relation door."""
    with _client() as client:
        response = client.post(
            f"/api/knowledge/entities/{entity_id}/relations",
            json={"to_entity_id": to_entity_id, "relation_type": relation_type, "note": note},
        )
    response.raise_for_status()
    relation: dict[str, Any] = response.json()
    return relation


def seed_canon(
    novel_id: str, chapter_id: str, *, accept_order: list[str] | None = None
) -> list[dict[str, Any]]:
    """Extraction → accept, through the real API: the canon the graph and the
    dossiers browse. The fake derives the proposals from the chapter's prose;
    the accept order steers which proposed relations land (a proposal whose
    target is still pending skips, D8) — the default is the queue's own order.
    Returns the entities, oldest first (the accept order)."""
    job_id = enqueue_extraction(novel_id, chapter_id)
    with _client() as client:
        job = wait_for_job(client, job_id)
    assert job["status"] == "done", job
    suggestions = list_suggestions(novel_id)
    if accept_order is not None:
        rank = {name: index for index, name in enumerate(accept_order)}
        suggestions = sorted(suggestions, key=lambda row: rank[row["name"]])
    for suggestion in suggestions:
        accept_suggestion(str(suggestion["id"]))
    return list_entities(novel_id)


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
