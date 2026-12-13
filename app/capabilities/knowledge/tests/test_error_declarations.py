"""Declared-vs-sent error shapes on the knowledge routes (#1305)."""

from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

import app.kernel.llm.resolution as resolution
from app.api.main import app
from app.capabilities.knowledge.schemas import (
    EmbeddingNotConfiguredBody,
    EntityInvalidRefusalBody,
    KeyUnavailableBody,
    KnowledgeErrorRead,
    KnowledgeValidationBody,
    NovelNotFoundBody,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import (
    Chapter,
    Entity,
    EntityRelation,
    EntitySuggestion,
    Novel,
)
from app.kernel.db.session import Session
from app.kernel.embeddings.models import EmbeddingProfile
from app.kernel.embeddings.provision import activate as activate_generation
from app.kernel.embeddings.provision import create_profile
from app.kernel.llm.repositories import (
    AssignmentRepository,
    ProfileRepository,
    ProviderRepository,
)
from app.kernel.secrets import KeyUnavailableError

if TYPE_CHECKING:
    from pydantic import BaseModel

pytestmark = pytest.mark.timeout(60)

SPEC = app.openapi()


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


async def _seed_novel_with_entities(*names: str) -> tuple[Novel, list[Entity]]:
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Test Novel")
        session.add(novel)
        await session.flush()
        entities = [
            Entity(user_id=LOCAL_USER_ID, novel_id=novel.id, name=name, type="character")
            for name in names
        ]
        session.add_all(entities)
        await session.commit()
        return novel, entities


async def test_reembed_409_union_variants_are_the_declared_shapes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /api/knowledge/reembed 409 variants match the declared union."""
    path = "/api/knowledge/reembed"
    async with _client() as client:
        nothing_stale = await client.post(path)

        monkeypatch.delenv("NARRE_EMBEDDING_PROVIDER", raising=False)
        not_configured = await client.post(path)

    assert nothing_stale.status_code == 409, nothing_stale.text
    assert nothing_stale.json()["detail"] == "nothing to re-embed"
    _assert_declared(path, "post", 409, nothing_stale.json(), KnowledgeErrorRead)

    assert not_configured.status_code == 409, not_configured.text
    assert not_configured.json()["detail"]["code"] == "embedding-not-configured"
    _assert_declared(path, "post", 409, not_configured.json(), EmbeddingNotConfiguredBody)

    # ai-disabled variant
    async with Session() as session:
        await session.execute(
            text("UPDATE users SET ai_disabled = true WHERE id = :uid"),
            {"uid": LOCAL_USER_ID},
        )
        await session.commit()
    async with _client() as client:
        ai_disabled = await client.post(path)

    assert ai_disabled.status_code == 409, ai_disabled.text
    assert ai_disabled.json()["detail"]["code"] == "ai-disabled"
    _assert_declared(path, "post", 409, ai_disabled.json(), EmbeddingNotConfiguredBody)

    # setup-required sentence variant
    async with Session() as session:
        await session.execute(text("DELETE FROM users"))
        await session.commit()
    async with _client() as client:
        setup_required = await client.post(path)

    assert setup_required.status_code == 409, setup_required.text
    assert setup_required.json()["detail"] == "setup required"
    _assert_declared(path, "post", 409, setup_required.json(), KnowledgeErrorRead)


async def test_entity_create_404_is_the_declared_coded_shape() -> None:
    """POST /api/knowledge/entities 404 on an unknown novel matches NovelNotFoundBody."""
    async with _client() as client:
        response = await client.post(
            "/api/knowledge/entities",
            json={"novel_id": str(uuid4()), "name": "Mira", "type": "character"},
        )

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == {"code": "not-found", "detail": "novel not found"}
    _assert_declared("/api/knowledge/entities", "post", 404, response.json(), NovelNotFoundBody)


async def test_entity_patch_and_delete_errors_are_the_declared_shapes() -> None:
    """PATCH and DELETE /api/knowledge/entities/{entity_id} 404 and 422 union match."""
    _, [mira] = await _seed_novel_with_entities("Mira")
    path = "/api/knowledge/entities/{entity_id}"

    async with _client() as client:
        patch_404 = await client.patch(f"/api/knowledge/entities/{uuid4()}", json={"name": "Gone"})
        patch_422_coded = await client.patch(
            f"/api/knowledge/entities/{mira.id}", json={"name": "   "}
        )
        patch_422_framework = await client.patch(
            f"/api/knowledge/entities/{mira.id}", json={"tags": "not-a-list"}
        )
        delete_404 = await client.delete(f"/api/knowledge/entities/{uuid4()}")

    assert patch_404.status_code == 404, patch_404.text
    assert patch_404.json()["detail"] == "entity not found"
    _assert_declared(path, "patch", 404, patch_404.json(), KnowledgeErrorRead)

    assert patch_422_coded.status_code == 422, patch_422_coded.text
    assert patch_422_coded.json()["detail"]["code"] == "entity-invalid"
    assert patch_422_coded.json()["detail"]["field"] == "name"
    _assert_declared(path, "patch", 422, patch_422_coded.json(), EntityInvalidRefusalBody)

    assert patch_422_framework.status_code == 422, patch_422_framework.text
    _assert_declared(path, "patch", 422, patch_422_framework.json(), KnowledgeValidationBody)

    assert delete_404.status_code == 404, delete_404.text
    assert delete_404.json()["detail"] == "entity not found"
    _assert_declared(path, "delete", 404, delete_404.json(), KnowledgeErrorRead)


async def test_entity_merge_errors_are_the_declared_shapes() -> None:
    """POST /api/knowledge/entities/{entity_id}/merge 404 and 422 union match."""
    _, [mira] = await _seed_novel_with_entities("Mira")
    _, [other] = await _seed_novel_with_entities("Other")
    path = "/api/knowledge/entities/{entity_id}/merge"

    async with _client() as client:
        missing = await client.post(
            f"/api/knowledge/entities/{uuid4()}/merge", json={"target_id": str(mira.id)}
        )
        self_merge = await client.post(
            f"/api/knowledge/entities/{mira.id}/merge", json={"target_id": str(mira.id)}
        )
        cross_novel = await client.post(
            f"/api/knowledge/entities/{mira.id}/merge", json={"target_id": str(other.id)}
        )
        malformed = await client.post(
            f"/api/knowledge/entities/{mira.id}/merge", json={"target_id": "not-a-uuid"}
        )

    assert missing.status_code == 404, missing.text
    assert missing.json()["detail"] == "entity not found"
    _assert_declared(path, "post", 404, missing.json(), KnowledgeErrorRead)

    assert self_merge.status_code == 422, self_merge.text
    assert self_merge.json()["detail"] == "an entity cannot merge into itself"
    _assert_declared(path, "post", 422, self_merge.json(), KnowledgeErrorRead)

    assert cross_novel.status_code == 422, cross_novel.text
    assert cross_novel.json()["detail"] == "an entity cannot merge into another novel's entity"
    _assert_declared(path, "post", 422, cross_novel.json(), KnowledgeErrorRead)

    assert malformed.status_code == 422, malformed.text
    _assert_declared(path, "post", 422, malformed.json(), KnowledgeValidationBody)


async def test_novel_list_decision_and_delete_404s_are_the_declared_shapes() -> None:
    """Novel list doors, decision doors, consistency and document DELETE 404s match."""
    missing = uuid4()
    async with _client() as client:
        cases = [
            (
                "/api/knowledge/novels/{novel_id}/entities",
                "get",
                await client.get(f"/api/knowledge/novels/{missing}/entities"),
            ),
            (
                "/api/knowledge/novels/{novel_id}/suggestions",
                "get",
                await client.get(f"/api/knowledge/novels/{missing}/suggestions"),
            ),
            (
                "/api/knowledge/novels/{novel_id}/findings",
                "get",
                await client.get(f"/api/knowledge/novels/{missing}/findings"),
            ),
            (
                "/api/knowledge/novels/{novel_id}/relations",
                "get",
                await client.get(f"/api/knowledge/novels/{missing}/relations"),
            ),
            (
                "/api/knowledge/suggestions/{suggestion_id}/accept",
                "post",
                await client.post(f"/api/knowledge/suggestions/{missing}/accept"),
            ),
            (
                "/api/knowledge/suggestions/{suggestion_id}/discard",
                "post",
                await client.post(f"/api/knowledge/suggestions/{missing}/discard"),
            ),
            (
                "/api/knowledge/consistency/{novel_id}",
                "post",
                await client.post(f"/api/knowledge/consistency/{missing}"),
            ),
            (
                "/api/knowledge/findings/{finding_id}/acknowledge",
                "post",
                await client.post(f"/api/knowledge/findings/{missing}/acknowledge"),
            ),
            (
                "/api/knowledge/findings/{finding_id}/dismiss",
                "post",
                await client.post(f"/api/knowledge/findings/{missing}/dismiss"),
            ),
            (
                "/api/knowledge/documents/{document_id}",
                "delete",
                await client.delete(f"/api/knowledge/documents/{missing}"),
            ),
        ]

    for spec_path, method, response in cases:
        assert response.status_code == 404, (method, spec_path, response.text)
        assert isinstance(response.json()["detail"], str)
        _assert_declared(spec_path, method, 404, response.json(), KnowledgeErrorRead)


async def test_suggestion_discard_409_is_the_declared_shape() -> None:
    """POST /api/knowledge/suggestions/{suggestion_id}/discard 409 matches KnowledgeErrorRead."""
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Discard Novel")
        session.add(novel)
        await session.flush()
        chapter = Chapter(user_id=LOCAL_USER_ID, novel_id=novel.id, title="Ch 1", position=0)
        session.add(chapter)
        await session.flush()
        suggestion = EntitySuggestion(
            user_id=LOCAL_USER_ID,
            novel_id=novel.id,
            chapter_id=chapter.id,
            name="Mira",
            type="character",
            description="Already discarded.",
            status="discarded",
        )
        session.add(suggestion)
        await session.commit()

    async with _client() as client:
        response = await client.post(f"/api/knowledge/suggestions/{suggestion.id}/discard")

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "suggestion already reviewed"
    _assert_declared(
        "/api/knowledge/suggestions/{suggestion_id}/discard",
        "post",
        409,
        response.json(),
        KnowledgeErrorRead,
    )


async def test_relation_routes_404_and_422_unions_are_the_declared_shapes() -> None:
    """Relation GET/POST/PATCH/DELETE 404s and POST/PATCH 422 unions match."""
    _, [mira, haus] = await _seed_novel_with_entities("Mira", "Haus")
    async with Session() as session:
        edge = EntityRelation(
            user_id=LOCAL_USER_ID,
            from_entity_id=mira.id,
            to_entity_id=haus.id,
            relation_type="lebt_in",
        )
        session.add(edge)
        await session.commit()

    missing = uuid4()
    async with _client() as client:
        get_404 = await client.get(f"/api/knowledge/entities/{missing}/relations")
        post_404 = await client.post(
            f"/api/knowledge/entities/{missing}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "kennt"},
        )
        post_422_coded = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": str(haus.id), "relation_type": "   "},
        )
        post_422_framework = await client.post(
            f"/api/knowledge/entities/{mira.id}/relations",
            json={"to_entity_id": "not-a-uuid", "relation_type": "kennt"},
        )
        patch_404 = await client.patch(f"/api/knowledge/relations/{missing}", json={"note": "Gone"})
        patch_422_coded = await client.patch(
            f"/api/knowledge/relations/{edge.id}", json={"relation_type": "   "}
        )
        patch_422_framework = await client.patch(
            f"/api/knowledge/relations/{edge.id}", json={"relation_type": 123}
        )
        delete_404 = await client.delete(f"/api/knowledge/relations/{missing}")

    assert get_404.status_code == 404, get_404.text
    _assert_declared(
        "/api/knowledge/entities/{entity_id}/relations",
        "get",
        404,
        get_404.json(),
        KnowledgeErrorRead,
    )

    assert post_404.status_code == 404, post_404.text
    _assert_declared(
        "/api/knowledge/entities/{entity_id}/relations",
        "post",
        404,
        post_404.json(),
        KnowledgeErrorRead,
    )
    assert post_422_coded.status_code == 422, post_422_coded.text
    assert post_422_coded.json()["detail"]["code"] == "entity-invalid"
    _assert_declared(
        "/api/knowledge/entities/{entity_id}/relations",
        "post",
        422,
        post_422_coded.json(),
        EntityInvalidRefusalBody,
    )
    assert post_422_framework.status_code == 422, post_422_framework.text
    _assert_declared(
        "/api/knowledge/entities/{entity_id}/relations",
        "post",
        422,
        post_422_framework.json(),
        KnowledgeValidationBody,
    )

    assert patch_404.status_code == 404, patch_404.text
    _assert_declared(
        "/api/knowledge/relations/{relation_id}",
        "patch",
        404,
        patch_404.json(),
        KnowledgeErrorRead,
    )
    assert patch_422_coded.status_code == 422, patch_422_coded.text
    assert patch_422_coded.json()["detail"]["code"] == "entity-invalid"
    _assert_declared(
        "/api/knowledge/relations/{relation_id}",
        "patch",
        422,
        patch_422_coded.json(),
        EntityInvalidRefusalBody,
    )
    assert patch_422_framework.status_code == 422, patch_422_framework.text
    _assert_declared(
        "/api/knowledge/relations/{relation_id}",
        "patch",
        422,
        patch_422_framework.json(),
        KnowledgeValidationBody,
    )

    assert delete_404.status_code == 404, delete_404.text
    _assert_declared(
        "/api/knowledge/relations/{relation_id}",
        "delete",
        404,
        delete_404.json(),
        KnowledgeErrorRead,
    )


async def test_extraction_404_and_503_are_the_declared_shapes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /api/knowledge/extraction/{novel_id} 404 and 503 match declared schemas."""
    path = "/api/knowledge/extraction/{novel_id}"
    async with _client() as client:
        missing = await client.post(
            f"/api/knowledge/extraction/{uuid4()}", json={"chapter_id": str(uuid4())}
        )

    assert missing.status_code == 404, missing.text
    assert missing.json()["detail"] == "novel or chapter not found"
    _assert_declared(path, "post", 404, missing.json(), KnowledgeErrorRead)

    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Extract Novel")
        session.add(novel)
        await session.flush()
        chapter = Chapter(user_id=LOCAL_USER_ID, novel_id=novel.id, title="Ch 1", position=0)
        session.add(chapter)
        provider = await ProviderRepository(session, LOCAL_USER_ID).create(
            name="Broken", kind="openai-chat", base_url="https://api.vendor.example/v1"
        )
        profile = await ProfileRepository(session, LOCAL_USER_ID).create(
            name="Broken model", provider_id=provider.id, model="acme/turbo-3"
        )
        await AssignmentRepository(session, LOCAL_USER_ID).set(
            "knowledge.extract-entities", profile.id
        )
        await session.commit()

    def lost_key(profile_id: UUID, column: str) -> str:
        raise KeyUnavailableError(f"the key of provider {profile_id}")

    monkeypatch.setattr(resolution, "load_key", lost_key)
    async with _client() as client:
        lost = await client.post(
            f"/api/knowledge/extraction/{novel.id}", json={"chapter_id": str(chapter.id)}
        )

    assert lost.status_code == 503, lost.text
    assert lost.json()["detail"]["code"] == "key-unavailable"
    _assert_declared(path, "post", 503, lost.json(), KeyUnavailableBody)


async def test_reembed_lost_key_503_is_the_declared_shape() -> None:
    """POST /api/knowledge/reembed dependency 503 (lost key) matches KeyUnavailableBody."""
    async with Session() as session:
        profile = await create_profile(
            session,
            LOCAL_USER_ID,
            {
                "name": "Wolke",
                "kind": "openai-compatible",
                "model": "test-model",
                "base_url": "https://remote.example/v1",
                "api_key": "not-a-fernet-token",
            },
        )
        await session.commit()
    async with Session() as session:
        row = await session.get(EmbeddingProfile, profile.id)
        assert row is not None
        await activate_generation(session, LOCAL_USER_ID, row)
        await session.commit()

    async with _client() as client:
        response = await client.post("/api/knowledge/reembed")

    assert response.status_code == 503, response.text
    assert response.json()["detail"]["code"] == "key-unavailable"
    _assert_declared("/api/knowledge/reembed", "post", 503, response.json(), KeyUnavailableBody)
