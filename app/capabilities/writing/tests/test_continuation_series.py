"""Cross-volume continuation context (Contract 2.6 Task 4, Decision 5 = A).

``writing.continuation`` reads the kernel's effective canon: series canon
mentioned in the scene tail rides in the referenced-entities slice, a volume
overlay replaces the base canon it shadows for its own volume only, and
earlier volumes' blurbs ride a bounded prior-volumes block inside the
recent-chapters slice (at most 30% of it) — deterministic text, no
LLM-generated summary. Standalone novels keep today's prompt shape.
"""

from typing import Any
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.capabilities.writing.prompts import PredecessorScene, continuation_prompt
from app.capabilities.writing.service import WritingService
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.context import ContextBudgets
from app.kernel.contracts.models import Novel
from app.kernel.db.session import Session
from app.kernel.prompts.registry import PromptRenderError

pytestmark = pytest.mark.timeout(120)

VOL1_BLURB = "Der erste Band endet am Hafen."
VOL3_BLURB = "Der dritte Band beginnt im Krieg."


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


async def _series_with_volumes(client: AsyncClient, count: int = 3) -> dict[str, object]:
    """One series and ``count`` numbered volumes, through the APIs."""
    series = await client.post("/api/writing/series", json={"title": "Echo"})
    assert series.status_code == 201, series.text
    ids: dict[str, object] = {"series_id": series.json()["id"]}
    for number in range(1, count + 1):
        novel = await client.post("/api/writing/novels", json={"title": f"Band {number}"})
        assert novel.status_code == 201, novel.text
        novel_id = novel.json()["id"]
        linked = await client.patch(
            f"/api/writing/novels/{novel_id}",
            json={"series_id": ids["series_id"], "series_volume": number},
        )
        assert linked.status_code == 200, linked.text
        ids[f"vol{number}_id"] = novel_id
    return ids


async def _scene_with_body(client: AsyncClient, novel_id: object, body: str) -> str:
    chapter = await client.post(
        f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ankunft"}
    )
    assert chapter.status_code == 201, chapter.text
    scene = await client.post(
        f"/api/writing/chapters/{chapter.json()['id']}/scenes", json={"body": body}
    )
    assert scene.status_code == 201, scene.text
    return str(scene.json()["id"])


async def _create_canon(
    client: AsyncClient, series_id: object, name: str, content: str
) -> dict[str, Any]:
    created = await client.post(
        f"/api/knowledge/series/{series_id}/entities",
        json={"name": name, "type": "character", "content": content},
    )
    assert created.status_code == 201, created.text
    return created.json()


async def _prompt_for(scene_id: str) -> str:
    async with Session() as session:
        return await WritingService(session, LOCAL_USER_ID).continuation_prompt(UUID(scene_id))


async def test_continuation_prompt_includes_series_canon_mentioned_in_tail() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client, count=2)
        await _create_canon(client, ids["series_id"], "Serienheld", "Kanon der Serie.")
        local = await client.post(
            "/api/knowledge/entities",
            json={
                "novel_id": ids["vol2_id"],
                "name": "Begleiter",
                "type": "character",
                "content": "Nur Band zwei.",
            },
        )
        assert local.status_code == 201, local.text
        scene_id = await _scene_with_body(
            client, ids["vol2_id"], "Serienheld blickt mit Begleiter auf den See."
        )

    prompt = await _prompt_for(scene_id)
    assert "### Serienheld (character · Series Canon)\nKanon der Serie." in prompt
    assert "### Begleiter (character)\nNur Band zwei." in prompt
    assert "Begleiter (character · Series Canon)" not in prompt


async def test_continuation_prompt_uses_volume_overlay_instead_of_base_canon() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client, count=2)
        canon = await _create_canon(client, ids["series_id"], "Heldin", "Ursprungskanon-Text.")
        overlay = await client.post(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities/{canon['id']}/override",
            json={"content": "Bandzwei-Fassung-Text."},
        )
        assert overlay.status_code == 201, overlay.text
        vol1_scene = await _scene_with_body(client, ids["vol1_id"], "Heldin steht am Tor.")
        vol2_scene = await _scene_with_body(client, ids["vol2_id"], "Heldin steht am Tor.")

    vol2_prompt = await _prompt_for(vol2_scene)
    assert "Bandzwei-Fassung-Text." in vol2_prompt
    assert "Ursprungskanon-Text." not in vol2_prompt

    vol1_prompt = await _prompt_for(vol1_scene)
    assert "Ursprungskanon-Text." in vol1_prompt
    assert "Bandzwei-Fassung-Text." not in vol1_prompt


async def test_continuation_prompt_includes_prior_volume_blurbs_and_excludes_later_volumes() -> (
    None
):
    async with _client() as client:
        ids = await _series_with_volumes(client, count=3)
        for key, blurb in (("vol1_id", VOL1_BLURB), ("vol3_id", VOL3_BLURB)):
            patched = await client.patch(f"/api/writing/novels/{ids[key]}", json={"blurb": blurb})
            assert patched.status_code == 200, patched.text
        scene_id = await _scene_with_body(client, ids["vol2_id"], "Der Weg beginnt.")

        solo = await client.post("/api/writing/novels", json={"title": "Solo"})
        assert solo.status_code == 201, solo.text
        solo_scene = await _scene_with_body(client, solo.json()["id"], "Der Weg beginnt.")

    prompt = await _prompt_for(scene_id)
    assert "Prior volumes:" in prompt
    assert VOL1_BLURB in prompt
    assert VOL3_BLURB not in prompt

    solo_prompt = await _prompt_for(solo_scene)
    assert "Prior volumes:" not in solo_prompt


# fmt: off
async def test_continuation_prompt_handles_50_canon_entities_and_huge_blurbs_without_budget_error(
) -> None:
# fmt: on
    async with _client() as client:
        ids = await _series_with_volumes(client, count=2)
        for number in range(50):
            await _create_canon(
                client,
                ids["series_id"],
                f"Kanonfigur {number:02d}",
                f"Kanontext {number:02d}.",
            )
        scene_id = await _scene_with_body(
            client, ids["vol2_id"], "Kanonfigur 07 und Kanonfigur 42 gehen los."
        )

    # A prior-volume blurb far beyond any slice, written straight at the row:
    # the packer, not the schema, is what must hold the budget here.
    async with Session() as session:
        novel = await session.get(Novel, UUID(str(ids["vol1_id"])))
        assert novel is not None
        novel.blurb = "Riesig. " * 4_000
        await session.commit()

    try:
        prompt = await _prompt_for(scene_id)
    except (PromptRenderError, ValueError) as error:
        raise AssertionError(f"heavy canon/blurb load refused the prompt: {error}") from error

    assert "Kanonfigur 07" in prompt
    assert "Series Canon" in prompt
    # The default allocator's recent-chapters slice is 2_508 characters; the
    # prior-volumes block may take at most 30% of it (752 characters).
    prior_section = "Prior volumes:" + prompt.split("Prior volumes:", 1)[1].split("\n\n", 1)[0]
    assert len(prior_section) <= 752


def test_prior_volumes_pure_builder_cap_leaves_the_majority_for_predecessors() -> None:
    """The pure builder: prior blurbs fill at most 30% of the recent-chapters
    slice; the same-novel predecessors keep the rest and still render."""
    budgets = ContextBudgets(
        immediate_text=4_000, referenced_entities=1_000, recent_chapters=1_000, style_hints=0
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Band Zwei",
        chapter_title="Ankunft",
        body="Der Text beginnt hier.",
        predecessors=[
            PredecessorScene(
                chapter_id=UUID(int=1), chapter_title="Ursprung", body="Fruehere Szene."
            )
        ],
        prior_volumes=[(1, "Band Eins", ("Blurbwort " * 400).strip())],
    )
    prior_section = "Prior volumes:" + prompt.split("Prior volumes:", 1)[1].split("\n\n", 1)[0]
    assert len(prior_section) <= 300
    assert "Fruehere Szene." in prompt


def test_prior_volumes_do_not_starve_predecessors_when_passages_take_the_recent_slice() -> None:
    """Passages are financed from the recent-chapters slice first: the
    prior-volumes cap reads 30% of what passages left, so the same-novel
    predecessors keep their ≥70% share instead of vanishing (fix round 1)."""
    budgets = ContextBudgets(
        immediate_text=6_000, referenced_entities=1_500, recent_chapters=2_508, style_hints=0
    )
    prompt = continuation_prompt(
        budgets=budgets,
        novel_title="Band Zwei",
        chapter_title="Ankunft",
        body="Der Text beginnt hier.",
        predecessors=[
            PredecessorScene(
                chapter_id=UUID(int=1), chapter_title="Ursprung", body="Fruehere Szene."
            )
        ],
        passages=["Forschungswort " * 120],
        prior_volumes=[(1, "Band Eins", ("Blurbwort " * 400).strip())],
    )
    assert "Prior volumes:" in prompt
    assert "Blurbwort" in prompt
    assert "Previous chapters:" in prompt
    assert "Fruehere Szene." in prompt


async def test_prior_volume_blurbs_repository_returns_earlier_volumes_descending() -> None:
    """The repository seam: earlier numbered volumes with a blurb, newest
    first; later volumes, blank blurbs and strangers' books stay out."""
    async with _client() as client:
        ids = await _series_with_volumes(client, count=3)
        for key, blurb in (
            ("vol1_id", VOL1_BLURB),
            ("vol2_id", "Zweiter Band Inhalt."),
            ("vol3_id", VOL3_BLURB),
        ):
            patched = await client.patch(f"/api/writing/novels/{ids[key]}", json={"blurb": blurb})
            assert patched.status_code == 200, patched.text

    from app.capabilities.writing.repository import NovelRepository

    async with Session() as session:
        repo = NovelRepository(session, LOCAL_USER_ID)
        blurbs = await repo.prior_volume_blurbs(UUID(str(ids["series_id"])), 3)
    assert blurbs == [
        (2, "Band 2", "Zweiter Band Inhalt."),
        (1, "Band 1", VOL1_BLURB),
    ]

async def test_continuation_prompt_uses_series_prompt_override_unless_volume_opted_out() -> None:
    """The series prompt tier rides continuation only while the volume inherits.

    A series-level ``writing.continuation`` override reaches Vol 2's
    rendered prompt; a novel-level override on Vol 2 outranks it; and
    once Vol 2 opts out (``inherit_series_voice = False``) the series
    tier is skipped outright — the render falls to the bundled chain
    exactly as if no series row existed.
    """
    from app.kernel.prompts.models import PromptTemplateRepository

    async with _client() as client:
        ids = await _series_with_volumes(client, count=2)
        scene_id = await _scene_with_body(client, ids["vol2_id"], "Der See liegt still.")
        async with Session() as session:
            repo = PromptTemplateRepository(session, LOCAL_USER_ID)
            await repo.save(
                "writing.continuation",
                "SERIESVOICE {{ novel_title }} {{ tail }}",
                None,
                series_id=UUID(str(ids["series_id"])),
            )
            await session.commit()

    prompt = await _prompt_for(scene_id)
    assert "SERIESVOICE" in prompt

    # The volume's own override outranks the series tier.
    async with Session() as session:
        repo = PromptTemplateRepository(session, LOCAL_USER_ID)
        await repo.save(
            "writing.continuation",
            "VOLUMEVOICE {{ novel_title }} {{ tail }}",
            UUID(str(ids["vol2_id"])),
        )
        await session.commit()
    prompt = await _prompt_for(scene_id)
    assert "VOLUMEVOICE" in prompt
    assert "SERIESVOICE" not in prompt

    # Opting out skips the series tier; the volume override still stands,
    # so clear it and watch the opt-out fall through to bundled.
    async with _client() as client:
        opted = await client.patch(
            f"/api/writing/novels/{ids['vol2_id']}",
            json={"inherit_series_voice": False},
        )
        assert opted.status_code == 200, opted.text
        assert opted.json()["inherit_series_voice"] is False
    async with Session() as session:
        repo = PromptTemplateRepository(session, LOCAL_USER_ID)
        assert await repo.delete("writing.continuation", UUID(str(ids["vol2_id"]))) is True
        await session.commit()
    prompt = await _prompt_for(scene_id)
    assert "SERIESVOICE" not in prompt
