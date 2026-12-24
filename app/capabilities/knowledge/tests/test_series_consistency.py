"""Series-aware consistency checks (Contract 2.6 Task 4).

``knowledge.check-consistency`` grounds on the kernel's effective canon:
volume entities and non-shadowed series canon, labelled by scope, capped
deterministically so a large series never overflows the body bound. The run
record is unchanged (Rules 6-7): ``AnalysisRun`` fingerprints,
``SourceVersion`` inputs, findings and their ``EvidenceSpan`` rows. The live
preview assembly grounds on the same effective canon as the job.
"""

from typing import TYPE_CHECKING, Any
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.main import app
from app.capabilities.knowledge.prompts import BODY_LIMIT, CANON_GROUNDING_LIMIT, cap_grounding
from app.capabilities.knowledge.tests.conftest import DATABASE
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.prompts.registry import LiveTestContext
from app.kernel.testing import db_rows

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.kernel.llm.contract import CompletionEvent, CompletionRequest

pytestmark = pytest.mark.timeout(120)

CONTRADICTING_BODIES = (
    "Mira ist 34 Jahre alt und kennt das Dorf.",
    "Später steht geschrieben: Mira ist 37 und will fort.",
)


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


def rows(statement: str) -> list[tuple[Any, ...]]:
    return db_rows.rows(DATABASE, statement)


async def _series_with_volumes(client: AsyncClient) -> dict[str, str]:
    series = await client.post("/api/writing/series", json={"title": "Echo"})
    assert series.status_code == 201, series.text
    series_id = str(series.json()["id"])
    vol1 = await client.post("/api/writing/novels", json={"title": "Band Eins"})
    vol2 = await client.post("/api/writing/novels", json={"title": "Band Zwei"})
    vol1_id, vol2_id = str(vol1.json()["id"]), str(vol2.json()["id"])
    for novel_id, number in ((vol1_id, 1), (vol2_id, 2)):
        linked = await client.patch(
            f"/api/writing/novels/{novel_id}",
            json={"series_id": series_id, "series_volume": number},
        )
        assert linked.status_code == 200, linked.text
    return {"series_id": series_id, "vol1_id": vol1_id, "vol2_id": vol2_id}


async def _create_canon(client: AsyncClient, series_id: str, name: str) -> dict[str, object]:
    created = await client.post(
        f"/api/knowledge/series/{series_id}/entities",
        json={"name": name, "type": "character", "content": "Kanon."},
    )
    assert created.status_code == 201, created.text
    return created.json()  # type: ignore[return-value]


async def _create_volume_entity(client: AsyncClient, novel_id: str, name: str) -> dict[str, object]:
    created = await client.post(
        "/api/knowledge/entities",
        json={"novel_id": novel_id, "name": name, "type": "character", "content": "Bandtext."},
    )
    assert created.status_code == 201, created.text
    return created.json()  # type: ignore[return-value]


async def _novel_chapters(client: AsyncClient, novel_id: str, bodies: tuple[str, ...]) -> None:
    titles = ("Ankunft", "Später")
    for position, body in enumerate(bodies):
        chapter = await client.post(
            f"/api/writing/novels/{novel_id}/chapters",
            json={"title": titles[position % len(titles)]},
        )
        assert chapter.status_code == 201, chapter.text
        scene = await client.post(
            f"/api/writing/chapters/{chapter.json()['id']}/scenes", json={"body": body}
        )
        assert scene.status_code == 201, scene.text


async def _run_lane_once() -> bool:
    from app.capabilities.knowledge.jobs import handlers
    from app.kernel.jobs.worker import Worker

    return await Worker(Session, handlers).run_once()


async def _enqueue_and_run(client: AsyncClient, novel_id: str) -> dict[str, Any]:
    enqueued = await client.post(f"/api/knowledge/consistency/{novel_id}")
    assert enqueued.status_code == 202, enqueued.text
    job_id = str(enqueued.json()["job_id"])
    assert await _run_lane_once() is True
    done = (await client.get(f"/api/jobs/{job_id}")).json()
    assert done["status"] == "done", done
    return done


class _RecordingFakeProvider(FakeProvider):
    """The fake provider that keeps every request prompt for assertions."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionEvent]:
        self.requests.append(request)
        async for event in super().stream(request):
            yield event


def _resolving(provider: _RecordingFakeProvider) -> Any:
    async def resolve(session: Any, user_id: Any, task_key: str) -> ResolvedProvider:
        return ResolvedProvider(
            provider=provider,
            profile_id=None,
            kind="fake",
            model="fake",
            context_window=None,
            max_output_tokens=None,
            temperature=None,
            request_timeout=None,
            base_url=None,
            api_key=None,
        )

    return resolve


def _audit_prompt(provider: _RecordingFakeProvider) -> str:
    return "\n".join(
        message.content for request in provider.requests for message in request.messages
    )


async def test_consistency_job_grounds_on_effective_series_canon_and_records_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _RecordingFakeProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        ids = await _series_with_volumes(client)
        await _create_canon(client, ids["series_id"], "Zephyr")
        mira = await _create_canon(client, ids["series_id"], "Mira")
        overlay = await client.post(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities/{mira['id']}/override",
            json={"content": "Bandzwei-Fassung."},
        )
        assert overlay.status_code == 201, overlay.text
        await _create_volume_entity(client, ids["vol2_id"], "Kavic")
        await _novel_chapters(client, ids["vol2_id"], CONTRADICTING_BODIES)
        done = await _enqueue_and_run(client, ids["vol2_id"])

    prompt = _audit_prompt(provider)
    assert "[Series Canon] Zephyr (character)" in prompt
    assert "[Volume] Mira (character)" in prompt
    assert "[Volume] Kavic (character)" in prompt
    assert "[Series Canon] Mira" not in prompt
    assert prompt.count("Mira (character)") == 1

    [(prompt_version, schema_version)] = rows(
        "SELECT prompt_version, schema_version FROM analysis_runs"
    )
    assert len(prompt_version) == 64 and len(schema_version) == 64
    assert rows("SELECT count(*) FROM source_versions") == [(2,)]
    assert rows("SELECT count(*) FROM run_sources") == [(2,)]
    assert done["result"]["findings"] == 1
    assert rows("SELECT count(*) FROM evidence_spans") >= [(1,)]
    assert rows("SELECT count(*) FROM finding_evidence") >= [(1,)]

    async with Session() as session:
        findings_count = await session.scalar(text("SELECT count(*) FROM consistency_findings"))
    assert findings_count == 1


async def test_consistency_job_caps_large_series_canon_deterministically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _RecordingFakeProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    ranked = cap_grounding(
        [
            ("Amy", "character", "series"),
            ("Zed Held", "character", "series"),
            ("Vol", "character", "volume"),
        ],
        "Zed Held kommt heute.",
    )
    assert [name for name, _, _ in ranked] == ["Vol", "Zed Held", "Amy"]

    async with _client() as client:
        ids = await _series_with_volumes(client)
        mentioned = "Serienkanon mit langem Namen Nummer 59"
        for number in range(60):
            await _create_canon(
                client, ids["series_id"], f"Serienkanon mit langem Namen Nummer {number:02d}"
            )
        await _create_volume_entity(client, ids["vol2_id"], "Mira")
        bodies = (
            CONTRADICTING_BODIES[0] + f" {mentioned} wartet.",
            CONTRADICTING_BODIES[1],
        )
        await _novel_chapters(client, ids["vol2_id"], bodies)
        await _enqueue_and_run(client, ids["vol2_id"])

    prompt = _audit_prompt(provider)
    grounding = prompt.split("as grounding:\n", 1)[1].split("\n\nChapter:", 1)[0]
    assert len(grounding) <= CANON_GROUNDING_LIMIT
    assert len(grounding) <= BODY_LIMIT
    assert "[Volume] Mira (character)" in grounding
    assert mentioned in grounding


async def test_live_consistency_preview_includes_series_canon() -> None:
    async with _client() as client:
        ids = await _series_with_volumes(client)
        await _create_canon(client, ids["series_id"], "Zephyr")
        mira = await _create_canon(client, ids["series_id"], "Mira")
        overlay = await client.post(
            f"/api/knowledge/novels/{ids['vol2_id']}/entities/{mira['id']}/override",
            json={"content": "Bandzwei-Fassung."},
        )
        assert overlay.status_code == 201, overlay.text
        await _novel_chapters(client, ids["vol2_id"], ("Mira ist 34.",))

    from app.capabilities.knowledge.prompts import CONSISTENCY_KEY
    from app.kernel.prompts import get_registry

    resolved = ResolvedProvider(
        provider=FakeProvider(),
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )
    assemble = get_registry().spec(CONSISTENCY_KEY).assemble
    assert assemble is not None
    async with Session() as session:
        assembled = await assemble(
            LiveTestContext(
                session=session,
                user_id=LOCAL_USER_ID,
                novel_id=UUID(ids["vol2_id"]),
                source=None,
                resolved=resolved,
                embeddings=None,
            )
        )

    assert "[Series Canon] Zephyr (character)" in assembled.prompt
    assert "[Volume] Mira (character)" in assembled.prompt
    assert "[Series Canon] Mira" not in assembled.prompt


def test_cap_grounding_keeps_mentioned_volume_entity_at_the_cap_boundary() -> None:
    """Mentioned volume entities outrank unmentioned ones (fix round 1): at a
    cap that holds one line, the volume entity the batch mentions rides
    first even though the caller listed it last."""
    ranked = cap_grounding(
        [("Amy Band", "character", "volume"), ("Zed Band", "character", "volume")],
        "Zed Band kommt heute.",
        limit=len("[Volume] Zed Band (character)"),
    )
    assert [name for name, _, _ in ranked] == ["Zed Band"]


async def test_live_previews_resolve_the_series_tier_like_the_jobs() -> None:
    """Contract 2.6 fix round: live assemblies align with production.

    The consistency and extraction live previews render at the novel's

    series scope (unconditionally, as their jobs do): a series override

    is the entry the chain picks, and an include inside a carried draft

    resolves its frame at the series tier too - never at series_id=None

    while the job that runs for real rides the series.

    """
    from app.capabilities.knowledge.prompts import CONSISTENCY_KEY, EXTRACTION_KEY
    from app.kernel.prompts import get_registry
    from app.kernel.prompts.models import PromptTemplateRepository

    async with _client() as client:
        ids = await _series_with_volumes(client)
        await _novel_chapters(client, ids["vol2_id"], ("Mira ist 34.",))
        async with Session() as session:
            repo = PromptTemplateRepository(session, LOCAL_USER_ID)
            series_id = UUID(ids["series_id"])
            await repo.save(
                CONSISTENCY_KEY,
                "SERIENCHECK {{ purpose_line }} {{ grounding }} {{ chapters }}",
                None,
                series_id=series_id,
            )
            await repo.save(
                EXTRACTION_KEY,
                "SERIENEXTRAKT {{ purpose_line }} {{ chapter_title }} {{ sources }}",
                None,
                series_id=series_id,
            )
            await session.commit()

    resolved = ResolvedProvider(
        provider=FakeProvider(),
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )

    async def assemble(key: str, source: str | None) -> str:
        spec = get_registry().spec(key)
        assert spec.assemble is not None
        async with Session() as session:
            assembled = await spec.assemble(
                LiveTestContext(
                    session=session,
                    user_id=LOCAL_USER_ID,
                    novel_id=UUID(ids["vol2_id"]),
                    source=source,
                    resolved=resolved,
                    embeddings=None,
                )
            )
        return assembled.prompt

    consistency = await assemble(CONSISTENCY_KEY, None)
    assert "SERIENCHECK" in consistency
    assert "PURPOSE: check-consistency" in consistency
    extraction = await assemble(EXTRACTION_KEY, None)
    assert "SERIENEXTRAKT" in extraction
    assert "PURPOSE: extract-entities" in extraction
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            EXTRACTION_KEY, "SERIENRAHMEN", None, series_id=UUID(ids["series_id"])
        )
        await session.commit()
    with_include = await assemble(
        CONSISTENCY_KEY, "ENTRY {% include 'knowledge.extract-entities' %}"
    )
    assert "ENTRY" in with_include
    assert "SERIENRAHMEN" in with_include


async def test_series_prompt_override_is_covered_by_the_run_fingerprint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule 7 end to end (Contract 2.6 Task 5): a series-level override of
    ``knowledge.check-consistency`` is the prompt the run asked under —
    the recorded ``prompt_version`` is the fingerprint computed with the
    series context, and the audited provider prompt carries the series
    text. A series-less walk fingerprints differently."""
    from app.capabilities.knowledge.prompts import CONSISTENCY_KEY
    from app.kernel.prompts import get_registry, prompt_fingerprint
    from app.kernel.prompts.models import PromptTemplateRepository

    provider = _RecordingFakeProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        ids = await _series_with_volumes(client)
        await _novel_chapters(client, ids["vol2_id"], CONTRADICTING_BODIES)
        bundled = get_registry().spec(CONSISTENCY_KEY).template
        async with Session() as session:
            await PromptTemplateRepository(session, LOCAL_USER_ID).save(
                CONSISTENCY_KEY,
                "SERIENCHECK\n" + bundled,
                None,
                series_id=UUID(ids["series_id"]),
            )
            await session.commit()
        await _enqueue_and_run(client, ids["vol2_id"])

    assert "SERIENCHECK" in _audit_prompt(provider)
    [(prompt_version,)] = rows("SELECT prompt_version FROM analysis_runs")
    async with Session() as session:
        with_series = await prompt_fingerprint(
            session,
            LOCAL_USER_ID,
            CONSISTENCY_KEY,
            UUID(ids["vol2_id"]),
            series_id=UUID(ids["series_id"]),
        )
        without_series = await prompt_fingerprint(
            session, LOCAL_USER_ID, CONSISTENCY_KEY, UUID(ids["vol2_id"])
        )
    assert prompt_version == with_series
    assert prompt_version != without_series
