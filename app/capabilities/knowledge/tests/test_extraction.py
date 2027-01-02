"""Entity extraction: the first job on the lane, from enqueue to suggestions.

The request only enqueues (D14) — the provider call happens in the worker's
handler, on the handler's own transaction. A malformed model answer fails the
job loudly and writes nothing: no half-written review queue.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable  # noqa: TC003
from dataclasses import replace
from itertools import pairwise
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text, update
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.api.main import app
from app.capabilities.knowledge.audit_booking import book_audited_call
from app.capabilities.knowledge.parsing import parse_entities
from app.capabilities.knowledge.repository import EntityRepository, EntitySuggestionRepository
from app.capabilities.knowledge.tests.attempts import bookings as bookings
from app.capabilities.knowledge.tests.attempts import check_structured_attempts
from app.capabilities.knowledge.usage_snapshot import RunUsageAccumulator
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.canon import EffectiveCanonRepository, EffectiveEntity
from app.kernel.contracts.models import Chapter, Entity, EntitySuggestion, Novel, Scene, User
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.llm.contract import (
    DONE,
    CompletionEvent,
    CompletionRequest,
    Delta,
    TextProvider,
    Usage,
)
from app.kernel.llm.execution.policy import RETRY_POLICY
from app.kernel.llm.models import LLMProvider, ProviderProfile
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.llm.structured import AuditedCall
from app.kernel.testing.attempts import BookingSpy, ScriptedAnswers, account
from app.kernel.testing.attempts import pinned_booking_day as pinned_booking_day

pytestmark = pytest.mark.timeout(60)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.capabilities.knowledge.extraction import AnalysisPlan, TextSpan
    from app.kernel.llm.catalog import ModelInfo
    from app.kernel.llm.execution.policy import AttemptObserver

OTHER_USER = UUID("00000000-0000-0000-0000-000000000002")

CHAPTER_BODY = (
    "Mira betrat das alte Haus am See. Der Leuchtturm schwieg, und Nebel zog über das Dorf."
)

STALE_PLAN_REASON = "proposal-stale"


def rows(statement: str) -> list[tuple[Any, ...]]:
    """The suite database's rows for one statement (committed truth)."""
    from app.capabilities.knowledge.tests.conftest import DATABASE
    from app.kernel.testing import db_rows

    return db_rows.rows(DATABASE, statement)


def _client() -> AsyncClient:
    """Create an HTTP client that drives the real application through ASGI."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


def _resolved(
    provider: TextProvider,
    *,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    resolved_output_tokens: int = 4_096,
) -> ResolvedProvider:
    """The fake resolution the handler sees, with optional profile limits."""
    return ResolvedProvider(
        provider=provider,
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
        resolved_output_tokens=resolved_output_tokens,
    )


def _resolving(
    provider: TextProvider,
    *,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    resolved_output_tokens: int = 4_096,
) -> Callable[[AsyncSession, UUID, str], Awaitable[ResolvedProvider]]:
    """A resolve_provider stand-in that always serves the scripted provider."""
    resolved = _resolved(
        provider,
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        resolved_output_tokens=resolved_output_tokens,
    )

    async def resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return resolved

    return resolve


PRICED_BASE_URL = "https://api.vendor.example/v1"
LOCAL_BASE_URL = "http://127.0.0.1:11434/v1"


def _model_info(*, input_price: float | None = 3.0, output_price: float | None = 15.0) -> ModelInfo:
    """A catalog entry with the test prices, shaped like the vendored snapshot."""
    from app.kernel.llm.catalog import ModelInfo

    return ModelInfo(
        context_window=100_000,
        max_output_tokens=4_096,
        input_price_per_mtok=input_price,
        output_price_per_mtok=output_price,
        supports_json_schema=True,
        supports_tools=True,
        supports_vision=False,
    )


def _priced_resolved(
    provider: TextProvider,
    *,
    info: ModelInfo | None = None,
    unknown_model: bool = False,
    base_url: str = PRICED_BASE_URL,
    kind: str = "openai-chat",
    model: str = "acme/turbo-3",
    context_window: int = 100_000,
) -> ResolvedProvider:
    """A remote catalog-backed resolution; ``unknown_model`` reaches no catalog tier."""
    resolved_info = None if unknown_model else (info if info is not None else _model_info())
    return ResolvedProvider(
        provider=provider,
        profile_id=None,
        kind=kind,
        model=model,
        context_window=context_window,
        max_output_tokens=4_096,
        temperature=None,
        request_timeout=None,
        base_url=base_url,
        api_key=None,
        info=resolved_info,
        resolved_output_tokens=4_096,
    )


async def _extraction_plan_for(
    chapter_id: str,
    resolved: ResolvedProvider,
    *,
    prompt_version: str | None = None,
    prose_override: str | None = None,
) -> tuple[AnalysisPlan, list[str]]:
    """Build the extraction plan and each call's rendered prompt for a chapter."""
    from app.capabilities.knowledge.extraction import build_extraction_plan
    from app.capabilities.knowledge.prompts import EXTRACTION_KEY, extraction_variables
    from app.capabilities.knowledge.prose import prose_by_chapter
    from app.kernel.prompts import prompt_fingerprint, prompt_sources, render

    async with Session() as session:
        chapter = await session.get(Chapter, UUID(chapter_id))
        assert chapter is not None
        prose = (
            prose_override
            if prose_override is not None
            else (await prose_by_chapter(session, LOCAL_USER_ID, [chapter.id])).get(chapter.id, "")
        )
        novel = await EffectiveCanonRepository(session, LOCAL_USER_ID).owned_novel(chapter.novel_id)
        series_id = novel.series_id if novel is not None else None
        prompt_map = await prompt_sources(
            session, LOCAL_USER_ID, EXTRACTION_KEY, chapter.novel_id, series_id=series_id
        )
        version = (
            prompt_version
            if prompt_version is not None
            else await prompt_fingerprint(
                session,
                LOCAL_USER_ID,
                EXTRACTION_KEY,
                chapter.novel_id,
                series_id=series_id,
                sources=prompt_map,
            )
        )
        plan = await build_extraction_plan(
            session,
            LOCAL_USER_ID,
            chapter,
            prose,
            resolved,
            series_id=series_id,
            prompt_map=prompt_map,
            prompt_version=version,
        )
        prompts = [
            await render(
                session,
                LOCAL_USER_ID,
                EXTRACTION_KEY,
                extraction_variables(
                    chapter_title=chapter.title,
                    body=prose[segment.start : segment.end],
                ),
                novel_id=chapter.novel_id,
                series_id=series_id,
                source=prompt_map[EXTRACTION_KEY],
                sources=prompt_map,
            )
            for segment in plan.segments
        ]
        return plan, prompts


async def _confirm_extraction_plan(
    job_id: str, chapter_id: str, resolved: ResolvedProvider
) -> None:
    """Store the current plan's digest and call count in the job payload.

    Task 2 moves this confirmation into the enqueue request; until then the
    handler's revalidation is exercised by writing the digest the preview
    would have produced.
    """
    from app.kernel.jobs import Job

    plan, _prompts = await _extraction_plan_for(chapter_id, resolved)
    async with Session() as session:
        job = await session.get(Job, UUID(job_id))
        assert job is not None
        job.payload = {
            **job.payload,
            "plan_digest": plan.plan_digest,
            "planned_calls": plan.planned_calls,
        }
        await session.commit()


async def _chapter(client: AsyncClient, title: str = "Der Nebel") -> tuple[str, str]:
    """A novel with one written chapter, both the caller's own."""
    novel = await client.post("/api/writing/novels", json={"title": title})
    chapter = await client.post(
        f"/api/writing/novels/{novel.json()['id']}/chapters", json={"title": "Ankunft"}
    )
    chapter_id = chapter.json()["id"]
    # The prose lives on a scene now (W4 §5): the chapter is the shell.
    await client.post(f"/api/writing/chapters/{chapter_id}/scenes", json={"body": CHAPTER_BODY})
    return novel.json()["id"], chapter_id


async def _run_lane_once() -> bool:
    """One claim of the lane, the way the api app's task would run it."""
    from app.capabilities.knowledge.jobs import handlers
    from app.kernel.jobs.worker import Worker

    return await Worker(Session, handlers).run_once()


async def _extraction_preview(
    client: AsyncClient, novel_id: str, chapter_id: str
) -> dict[str, Any]:
    """The read-only extraction preview, asserting the contract's 200."""
    response = await client.get(
        f"/api/knowledge/extraction/{novel_id}/plan", params={"chapter_id": chapter_id}
    )
    assert response.status_code == 200, response.text
    preview: dict[str, Any] = response.json()
    return preview


async def _enqueue_extraction(
    client: AsyncClient,
    novel_id: str,
    chapter_id: str,
    *,
    plan_digest: str | None = None,
    send_digest: bool = True,
) -> str:
    """Enqueue one extraction run, asserting the contract's 202.

    Every test expecting the 202 goes through here, so a refusal is caught as
    the wrong status where it happens — not later as a KeyError on a body
    that never carried a job id. The request confirms the preview's digest
    the way the dock does; a multi-call plan refuses without it.
    """
    digest = plan_digest
    if digest is None and send_digest:
        digest = (await _extraction_preview(client, novel_id, chapter_id))["plan_digest"]
    body: dict[str, object] = {"chapter_id": chapter_id}
    if digest is not None:
        body["plan_digest"] = digest
    response = await client.post(f"/api/knowledge/extraction/{novel_id}", json=body)
    assert response.status_code == 202, response.text
    return response.json()["job_id"]


class _GarbageProvider:
    """A provider whose answer is not JSON: the malformed-answer path.

    It sits exactly where the real one does — behind the provider boundary —
    so everything below the boundary runs the real code."""

    def describe(self) -> str:
        """Identify the provider that emits an invalid extraction answer."""
        return "garbage"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Yield non-JSON prose followed by DONE to exercise answer validation."""
        yield Delta(text="sk-SENTINEL-KEY-18 SENTINEL-PROSE-18 — aber kein JSON.")
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _NoEntitiesProvider:
    """A provider whose answer is the empty array: a chapter without entities.

    The prompt promises an empty array is a valid answer; this provider sits
    behind the boundary like the real one, so everything below runs the real
    code."""

    def describe(self) -> str:
        """Identify the provider that reports no extracted entities."""
        return "empty"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Yield a valid empty entity array followed by DONE."""
        yield Delta(text='{"items": []}')
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _RecordingProvider:
    """A provider that answers with a fixed valid array and keeps what it was asked."""

    def __init__(self, answer: str = '{"items": []}') -> None:
        self.answer = answer
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the provider that records its prompts."""
        return "recording"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Record the request and answer with the fixed array."""
        self.requests.append(request)
        yield Delta(text=self.answer)
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


async def _write_body(client: AsyncClient, chapter_id: str, body: str) -> None:
    """Replace a chapter's prose the way the editor does, before enqueueing —
    a scene write now (W4 §5): the chapter's one scene carries the body."""
    scenes = (await client.get(f"/api/writing/chapters/{chapter_id}/scenes")).json()
    response = await client.put(f"/api/writing/scenes/{scenes[0]['id']}", json={"body": body})
    assert response.status_code == 200


class _SequenceProvider:
    """A provider that answers each call from a script, recording its prompts."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the provider that reads its answers from a script."""
        return "sequence"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Record the request and answer with the next scripted entity array."""
        self.requests.append(request)
        yield Delta(text=self.answers.pop(0))
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _FailingSecondCallProvider:
    """A provider that succeeds on a call and fails on the one after it."""

    def __init__(self) -> None:
        self.calls = 0
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the provider that fails every second call."""
        return "failing-second"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Answer with an empty array on odd calls and raise on even calls."""
        self.calls += 1
        self.requests.append(request)
        if self.calls % 2 == 0:
            raise RuntimeError("provider failed on the second call")
        yield Delta(text='{"items": []}')
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


def _assert_extraction_coverage(
    result: dict[str, Any], body: str, requests: list[CompletionRequest]
) -> list[dict[str, Any]]:
    """The outcome's segments cover the body gap-free in as many calls as requests."""
    raw_segments = result["segments"]
    assert isinstance(raw_segments, list)
    segments = cast("list[dict[str, Any]]", raw_segments)
    assert result["calls"] == len(requests) == len(segments)
    assert segments[0]["start"] == 0
    for previous, current in pairwise(segments):
        assert previous["end"] == current["start"]
    assert segments[-1]["end"] == len(body)
    assert [segment["call"] for segment in segments] == list(range(len(segments)))
    assert "".join(body[s["start"] : s["end"]] for s in segments) == body
    return segments


@pytest.mark.parametrize("length", [19_999, 20_000, 20_001])
async def test_a_body_over_the_profile_budget_is_covered_in_segments(
    monkeypatch: pytest.MonkeyPatch, length: int
) -> None:
    """19 999 / 20 000 / 20 001 characters split at the profile budget, never cut."""
    provider = _RecordingProvider()
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    body = "x" * length
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        await _confirm_extraction_plan(job_id, chapter_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    run_id = done["result"].pop("run_id")
    assert run_id
    assert done["result"]["suggestions"] == 0
    segments = _assert_extraction_coverage(done["result"], body, provider.requests)
    assert len(segments) >= 2
    assert all(request.max_tokens == 4_096 for request in provider.requests)
    # The run records the scene as read whole: one version carrying the full
    # stored body, one link.
    assert rows("SELECT count(*) FROM source_versions") == [(1,)]
    assert rows("SELECT count(*) FROM run_sources") == [(1,)]
    assert rows("SELECT char_count FROM source_versions") == [(length,)]


async def test_a_marker_beyond_the_old_bound_reaches_the_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A marker after the old 20 000 bound reaches the provider completely."""
    provider = _RecordingProvider()
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    marker = "MARKER-BEYOND-THE-OLD-BOUND"
    body = "Anfang. " + "x" * 20_000 + marker
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        await _confirm_extraction_plan(job_id, chapter_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    done["result"].pop("run_id")
    segments = _assert_extraction_coverage(done["result"], body, provider.requests)
    assert len(segments) >= 2
    assert marker in provider.requests[-1].messages[0].content
    assert marker not in provider.requests[0].messages[0].content


async def test_the_profile_budget_counts_characters_not_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Multi-byte prose, one oversized paragraph, is split by code points."""
    provider = _RecordingProvider()
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    body = "é" * 10_000 + "😀" * 10_000
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        await _confirm_extraction_plan(job_id, chapter_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    done["result"].pop("run_id")
    segments = _assert_extraction_coverage(done["result"], body, provider.requests)
    assert len(segments) >= 2
    assert "".join(body[s["start"] : s["end"]] for s in segments).count("é") == 10_000
    assert "".join(body[s["start"] : s["end"]] for s in segments).count("😀") == 10_000


async def test_a_small_profile_limit_splits_a_body_into_more_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A small context window leaves less text room and still covers everything."""
    provider = _RecordingProvider()
    resolved = _resolved(
        provider,
        context_window=2048,
        max_output_tokens=1024,
        resolved_output_tokens=1024,
    )
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider",
        _resolving(
            provider,
            context_window=2048,
            max_output_tokens=1024,
            resolved_output_tokens=1024,
        ),
    )
    body = "x" * 6_000
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        await _confirm_extraction_plan(job_id, chapter_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    done["result"].pop("run_id")
    segments = _assert_extraction_coverage(done["result"], body, provider.requests)
    assert len(segments) >= 2
    assert all(request.max_tokens == 1_024 for request in provider.requests)


async def test_entities_from_all_segments_are_merged_and_filed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Entities of every call are collected in order and filed together."""
    provider = _SequenceProvider(
        [
            '{"items": [{"name": "Mira", "type": "character",'
            ' "description": "Die Heldin.", "relations": []}]}',
            '{"items": [{"name": "Haus", "type": "location",'
            ' "description": "Das Haus.", "relations": []}]}',
        ]
    )
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    body = "x" * 20_000
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        await _confirm_extraction_plan(job_id, chapter_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        pending = (await client.get(f"/api/knowledge/novels/{novel_id}/suggestions")).json()

    done["result"].pop("run_id")
    _assert_extraction_coverage(done["result"], body, provider.requests)
    assert done["result"]["suggestions"] == 2
    assert [suggestion["name"] for suggestion in pending] == ["Mira", "Haus"]


async def test_a_terminal_second_call_failure_writes_a_partial_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The retry's second attempt failing leaves one partial failed run, no suggestions."""
    provider = _FailingSecondCallProvider()
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    body = "x" * 20_000
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        await _confirm_extraction_plan(job_id, chapter_id, resolved)
        assert await _run_lane_once() is True
        assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
        assert await _run_lane_once() is True
        job = (await client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "failed"
    assert job["result"] is None
    assert rows("SELECT count(*) FROM entity_suggestions") == [(0,)]
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    [(run_id, outcome)] = rows("SELECT id, outcome FROM analysis_runs")
    assert outcome["run_id"] == str(run_id)
    assert outcome["partial"] is True
    assert outcome["failed_call"] == 1
    assert outcome["completed_calls"] == 1
    assert outcome["planned_calls"] == 2
    assert outcome["suggestions"] == 0
    assert len(outcome["segments"]) == 2
    assert rows("SELECT usage_calls, usage_errors FROM analysis_runs") == [(2, 1)]
    assert rows("SELECT char_count FROM source_versions") == [(len(body),)]


async def test_a_progress_report_failure_is_not_recorded_as_a_partial_call_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing report after the last completed call is not a provider failure.

    Progress is advisory; its failure must not write a partial run that names
    a completed call as failed.
    """
    from app.kernel.jobs.worker import Worker

    provider = _RecordingProvider()
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )

    async def failing_report(self: Worker, job: object, value: int) -> None:
        if value == 100:
            raise RuntimeError("progress write failed")

    monkeypatch.setattr(Worker, "_report_progress", failing_report)

    body = "x" * 20_000
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        await _confirm_extraction_plan(job_id, chapter_id, resolved)
        assert await _run_lane_once() is True
        assert await _run_lane_once() is True
        job = (await client.get(f"/api/jobs/{job_id}")).json()

    assert job["status"] == "failed"
    assert job["result"] is None
    assert job["error"] == "RuntimeError"
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT count(*) FROM entity_suggestions") == [(0,)]


async def test_a_stale_or_missing_digest_refuses_multi_call_extraction_before_any_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A multi-call payload whose digest differs fails deterministically, zero calls."""
    from app.kernel.jobs import Job

    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    body = "x" * 20_000
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        async with Session() as session:
            job = await session.get(Job, UUID(job_id))
            assert job is not None
            job.payload = {**job.payload, "plan_digest": "stale-digest"}
            await session.commit()
        assert await _run_lane_once() is True
        job_response = (await client.get(f"/api/jobs/{job_id}")).json()

    assert job_response["status"] == "failed"
    assert job_response["error"] == STALE_PLAN_REASON
    assert provider.requests == []
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT count(*) FROM source_versions") == [(0,)]
    assert rows("SELECT count(*) FROM llm_usage_daily") == [(0,)]


async def test_an_impossible_profile_budget_fails_deterministically_before_calling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A profile whose output fills the window refuses with no provider call."""
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider",
        _resolving(
            provider,
            context_window=2048,
            max_output_tokens=2048,
            resolved_output_tokens=2048,
        ),
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        assert await _run_lane_once() is True
        job = (await client.get(f"/api/jobs/{job_id}")).json()

    assert job["status"] == "failed"
    assert "context window" in (job["error"] or "")
    assert provider.requests == []
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT count(*) FROM llm_usage_daily") == [(0,)]


async def test_extraction_reads_a_chapters_scenes_joined_in_position_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The knowledge seam mirrors the export's (W4 §5): a chapter's prose is its
    scenes joined in position order with one blank line — ``_prose_by_chapter``.
    Two scenes inserted OUT of position order reach the provider as Erste then
    Zweite, byte-for-byte behind the source marker: the join's seam and ordering
    pinned on the knowledge side, as the interchange suite pins the export's.
    """
    from app.kernel.llm import SOURCE_PREFIX

    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        # Replace the wrap's one scene with two, inserted out of position order:
        # the join walks position, not insertion or creation order.
        async with Session() as session:
            await session.execute(delete(Scene).where(Scene.chapter_id == UUID(chapter_id)))
            session.add_all(
                [
                    Scene(
                        user_id=LOCAL_USER_ID,
                        chapter_id=UUID(chapter_id),
                        position=2,
                        title="",
                        body="Zweite Szene.",
                    ),
                    Scene(
                        user_id=LOCAL_USER_ID,
                        chapter_id=UUID(chapter_id),
                        position=1,
                        title="",
                        body="Erste Szene.",
                    ),
                ]
            )
            await session.commit()
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "done"

    sent = provider.requests[0].messages[0].content
    assert f"{SOURCE_PREFIX}Erste Szene.\n\nZweite Szene." in sent
    assert f"{SOURCE_PREFIX}Zweite Szene.\n\nErste Szene." not in sent


async def test_extraction_receives_the_plain_projection_not_storage_markers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Spec §8: the prompt reads the plain projection, not canonical Markdown.

    A list body would otherwise teach the model that ``- `` and ``**`` belong
    in the prose it returns; the projection strips the block and inline
    markers and keeps the words.
    """

    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, "- **eins**\n- zwei")
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "done"

    sent = provider.requests[0].messages[0].content
    assert "eins\nzwei" in sent
    assert "- eins" not in sent
    assert "- zwei" not in sent
    assert "**eins**" not in sent


async def test_extraction_enqueues_then_the_worker_files_suggestions() -> None:
    """Verify queued extraction commits suggestions, completed progress, and a successful audit."""
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)

        # The request only enqueued: the row sits queued until the lane claims it.
        status = await client.get(f"/api/jobs/{job_id}")
        assert status.status_code == 200
        assert status.json()["status"] == "queued"
        assert status.json()["kind"] == "extract-entities"

        assert await _run_lane_once() is True

        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "done"
        # The cross-layer scale pin: progress is a 0-100 integer because the
        # UI's JobStatus divides it by 100 for its percent — a done job sits
        # at the top of that scale, never outside it.
        assert 0 <= done["progress"] <= 100
        assert done["progress"] == 100
        _run_id = done["result"].pop("run_id")
        assert done["result"] == {
            "suggestions": 7,
            "calls": 1,
            "segments": [
                {
                    "chapter_id": chapter_id,
                    "start": 0,
                    "end": len(CHAPTER_BODY),
                    "call": 0,
                }
            ],
        }
        assert done["error"] is None

        pending = await client.get(f"/api/knowledge/novels/{novel_id}/suggestions")
        assert pending.status_code == 200
        suggestions = pending.json()
        # The fake derives every distinct capitalized name the passage
        # offers, to the vocabulary's ceiling of eight — seven here, one
        # per type in the vocabulary's order.
        assert [suggestion["name"] for suggestion in suggestions] == [
            "Mira",
            "Haus",
            "See",
            "Der",
            "Leuchtturm",
            "Nebel",
            "Dorf",
        ]
        assert [suggestion["type"] for suggestion in suggestions] == [
            "character",
            "location",
            "faction",
            "object",
            "system",
            "timeline",
            "event",
        ]
        # the fake's derivation: entity i proposes related_to to entity (i+1),
        # the last wrapping to the first — deterministic off the same names.
        # The read shape names the pair target_name and relation_type.
        assert [suggestion["relations"] for suggestion in suggestions] == [
            [{"target_name": "Haus", "relation_type": "related_to"}],
            [{"target_name": "See", "relation_type": "related_to"}],
            [{"target_name": "Der", "relation_type": "related_to"}],
            [{"target_name": "Leuchtturm", "relation_type": "related_to"}],
            [{"target_name": "Nebel", "relation_type": "related_to"}],
            [{"target_name": "Dorf", "relation_type": "related_to"}],
            [{"target_name": "Mira", "relation_type": "related_to"}],
        ]
        assert all(suggestion["status"] == "pending" for suggestion in suggestions)

        # The anonymous bucket (plan section 3.4): task, provider kind, model,
        # tokens, status counts, cost — never a book or prompt link.
        async with Session() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT task_key, provider_kind, model, calls, errors, input_tokens,"
                        " output_tokens, cost_usd, priced_calls FROM llm_usage_daily"
                    )
                )
            ).one()
        assert row.task_key == "knowledge.extract-entities"
        assert row.provider_kind == "fake"
        assert row.model == "fake"
        assert row.input_tokens > 0
        assert row.output_tokens > 0
        assert (row.calls, row.errors) == (1, 0)
        # The fake kind is free by the truth table (design D4): 0.0, not unknown.
        assert row.cost_usd == 0.0
        assert row.priced_calls == 1


async def test_a_malformed_answer_fails_the_job_but_books_all_four_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify invalid output exhausts retries, leaving suggestions and entities
    empty, a partial failed run, and every provider attempt — four — audited."""

    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(_GarbageProvider())
    )

    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)

        # The failure earns exactly one re-run (MAX_ATTEMPTS = 2), then fails.
        assert await _run_lane_once() is True
        assert await _run_lane_once() is True
        assert await _run_lane_once() is False  # nothing queued anymore

        job_response = await client.get(f"/api/jobs/{job_id}")
        job = job_response.json()
        assert job["status"] == "failed"
        assert job["error"] is not None
        assert "JSON" in job["error"] or "json" in job["error"]
        assert "sk-SENTINEL-KEY-18" not in job_response.text
        assert "SENTINEL-PROSE-18" not in job_response.text
        assert job["result"] is None

    async with Session() as session:
        suggestions = await session.scalar(text("SELECT count(*) FROM entity_suggestions"))
        entities = await session.scalar(text("SELECT count(*) FROM entities"))
        key_count = await session.scalar(text("SELECT count(*) FROM llm_attempt_keys"))
        distinct_ids = await session.scalar(
            text("SELECT count(DISTINCT attempt_id) FROM llm_attempt_keys")
        )
        bucket = (
            await session.execute(
                text(
                    "SELECT calls, errors, input_tokens_unknown, output_tokens_unknown"
                    " FROM llm_usage_daily WHERE task_key = 'knowledge.extract-entities'"
                )
            )
        ).one()
    assert suggestions == 0
    assert entities == 0
    assert key_count == 4
    assert distinct_ids == 4
    assert (bucket.calls, bucket.errors) == (4, 4)
    assert (bucket.input_tokens_unknown, bucket.output_tokens_unknown) == (4, 4)
    async with Session() as session:
        runs = await session.scalar(text("SELECT count(*) FROM analysis_runs"))
        versions = await session.scalar(text("SELECT count(*) FROM source_versions"))
    assert runs == 1  # the terminal failure writes the partial failed run
    assert versions == 1
    [(run_id, outcome)] = rows("SELECT id, outcome FROM analysis_runs")
    assert outcome == {
        "partial": True,
        "failed_call": 0,
        "completed_calls": 0,
        "planned_calls": 1,
        "suggestions": 0,
        "segments": [
            {
                "chapter_id": chapter_id,
                "start": 0,
                "end": len(CHAPTER_BODY),
                "call": 0,
            }
        ],
        "run_id": str(run_id),
    }
    assert rows("SELECT usage_calls, usage_errors FROM analysis_runs") == [(2, 2)]


async def test_an_empty_entity_array_is_a_valid_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify an empty provider array completes with zero suggestions."""
    # The prompt promises "an empty array is a valid answer": no entities is
    # a done job with an honest zero, not a failure and not a silent skip.

    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(_NoEntitiesProvider())
    )

    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)

        assert await _run_lane_once() is True

        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "done"
        _run_id = done["result"].pop("run_id")
        assert done["result"] == {
            "suggestions": 0,
            "calls": 1,
            "segments": [
                {
                    "chapter_id": chapter_id,
                    "start": 0,
                    "end": len(CHAPTER_BODY),
                    "call": 0,
                }
            ],
        }
        assert done["error"] is None

    async with Session() as session:
        suggestions = await session.scalar(text("SELECT count(*) FROM entity_suggestions"))
    assert suggestions == 0


async def test_extraction_refuses_a_chapter_that_is_not_the_novels() -> None:
    """Verify mismatched and unknown chapter IDs return HTTP 404 without enqueueing jobs."""
    async with _client() as client:
        novel_id, _ = await _chapter(client, title="Erster Roman")
        _, other_chapter_id = await _chapter(client, title="Zweiter Roman")

        wrong_novel = await client.post(
            f"/api/knowledge/extraction/{novel_id}", json={"chapter_id": other_chapter_id}
        )
        assert wrong_novel.status_code == 404

        unknown = await client.post(
            f"/api/knowledge/extraction/{novel_id}",
            json={"chapter_id": "00000000-0000-0000-0000-0000000000ff"},
        )
        assert unknown.status_code == 404

    async with Session() as session:
        jobs_count = await session.scalar(text("SELECT count(*) FROM jobs"))
    assert jobs_count == 0  # a refusal enqueues nothing


async def test_the_parse_refuses_answers_that_are_not_the_contracted_shape() -> None:
    """Verify entity parsing rejects invalid shapes, types, and names over the column limit."""
    from app.capabilities.knowledge.jobs import MalformedAnswerError, parse_entities

    good = (
        '{"items": [{"name": "Mira", "type": "character",'
        ' "description": "Die Erzählerin.", "relations": []}]}'
    )
    [entity] = parse_entities(good)
    assert entity.name == "Mira"
    assert entity.type == "character"
    assert entity.description == "Die Erzählerin."
    assert entity.relations == []

    with pytest.raises(MalformedAnswerError) as refused:
        parse_entities("sk-SENTINEL-KEY-18 SENTINEL-PROSE-18")
    assert "sk-SENTINEL-KEY-18" not in str(refused.value)
    with pytest.raises(MalformedAnswerError) as not_json:
        parse_entities("REJECTED ANSWER MARKER — aber kein JSON.")
    assert "REJECTED ANSWER MARKER" not in str(not_json.value)
    with pytest.raises(MalformedAnswerError):
        parse_entities('{"name": "Mira", "type": "character"}')  # no items array
    with pytest.raises(MalformedAnswerError):
        parse_entities('[{"name": "Mira"}]')  # a bare array: not a legal root
    with pytest.raises(MalformedAnswerError):
        parse_entities(
            '{"items": [{"type": "character", "description": "Namenslos.", "relations": []}]}'
        )  # no name
    with pytest.raises(MalformedAnswerError):
        parse_entities(
            '{"items": [{"name": "Mira", "type": "idea", "description": "?", "relations": []}]}'
        )  # no such type
    with pytest.raises(MalformedAnswerError):
        parse_entities('{"items": ["Mira"]}')  # a string, not an object

    # The name column is String(200): a name of exactly that width parses,
    # and a longer one is refused on the contract path — not by the database,
    # whose verdict would arrive as a DataError after the fact.
    [widest] = parse_entities(
        f'{{"items": [{{"name": "{"N" * 200}", "type": "character", "relations": []}}]}}'
    )
    assert widest.name == "N" * 200
    with pytest.raises(MalformedAnswerError) as refused:
        parse_entities(
            f'{{"items": [{{"name": "{"N" * 201}", "type": "character", "relations": []}}]}}'
        )
    # The refusal carries the name's true length: the repr clips the shown
    # item at 200 characters, so the count is what keeps an over-long name
    # diagnosable — 201 is a boundary slip, 2000 is a broken prompt.
    assert "an item's name is 201 characters" in str(refused.value)
    assert "N" * 20 not in str(refused.value)


async def test_the_parse_reads_relations_and_refuses_their_malformed_forms() -> None:
    """Every item carries its relations: proposals parse into (target, type)
    pairs, and a missing or malformed one is a loud refusal — nothing is
    skipped silently, a bad answer fails the job."""
    from app.capabilities.knowledge.jobs import MalformedAnswerError, parse_entities
    from app.capabilities.knowledge.prompts import ParsedRelation

    good = (
        '{"items": [{"name": "Mira", "type": "character", "description": null,'
        ' "relations": [{"target": "Haus", "type": "bewohnt"}, {"target": "See", "type": "mag"}]}]}'
    )
    [entity] = parse_entities(good)
    assert entity.relations == [ParsedRelation("Haus", "bewohnt"), ParsedRelation("See", "mag")]

    # the boundary is inclusive: the name column's 200 for the target, the
    # relation column's 80 for the type
    [widest] = parse_entities(
        '{"items": [{"name": "Mira", "type": "character", "description": null,'
        f' "relations": [{{"target": "{"T" * 200}", "type": "{"R" * 80}"}}]}}]}}'
    )
    assert widest.relations == [ParsedRelation("T" * 200, "R" * 80)]

    def _item(relations: object) -> str:
        """One well-formed item whose relations array is replaced."""
        return json.dumps(
            {
                "items": [
                    {
                        "name": "Mira",
                        "type": "character",
                        "description": None,
                        "relations": relations,
                    }
                ]
            }
        )

    with pytest.raises(MalformedAnswerError):
        parse_entities(
            '{"items": [{"name": "Mira", "type": "character", "description": null}]}'
        )  # no relations at all
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item("keine"))  # not an array
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item(["Haus"]))  # a proposal is an object, not a string
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item([{"type": "bewohnt"}]))  # no target
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item([{"target": "", "type": "bewohnt"}]))  # a blank target
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item([{"target": "   ", "type": "bewohnt"}]))  # whitespace only
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item([{"target": 5, "type": "bewohnt"}]))  # not a string
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item([{"target": "Haus"}]))  # no type
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item([{"target": "Haus", "type": ""}]))  # a blank type
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item([{"target": "Haus", "type": "   "}]))
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item([{"target": "Haus", "type": 7}]))  # not a string
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item([{"target": "T" * 201, "type": "bewohnt"}]))  # over the target width
    with pytest.raises(MalformedAnswerError):
        parse_entities(_item([{"target": "Haus", "type": "R" * 81}]))  # over the type width


async def test_a_rerun_stacks_nothing_and_a_consumed_row_files_fresh() -> None:
    """The dedupe ruling: only a pending row blocks, and it blocks its own key.

    A re-run — the outage retry's shape, a second job on the same chapter
    after the first settled — skips a parsed entity whose (chapter, name,
    type) is already pending, so the queue answers with one card set. The
    skip reads only pending rows, which is the asymmetry: accept consumes
    the row, and the same re-run is then allowed to ask again — the
    consumed key files fresh.
    """
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)

        await _enqueue_extraction(client, novel_id, chapter_id)
        assert await _run_lane_once() is True
        # The re-run on the same chapter: seven parsed entities, all seven
        # already pending — none of them files a second row.
        await _enqueue_extraction(client, novel_id, chapter_id)
        assert await _run_lane_once() is True

        first = (await client.get(f"/api/knowledge/novels/{novel_id}/suggestions")).json()
        assert [row["name"] for row in first] == [
            "Mira",
            "Haus",
            "See",
            "Der",
            "Leuchtturm",
            "Nebel",
            "Dorf",
        ]

        # The asymmetry's proof: accept consumes Mira's row, so the re-run
        # files her fresh — a new pending row, not the consumed one back.
        accepted = await client.post(f"/api/knowledge/suggestions/{first[0]['id']}/accept")
        assert accepted.status_code == 200

        await _enqueue_extraction(client, novel_id, chapter_id)
        assert await _run_lane_once() is True

        # The fresh Mira row files after the seven that were pending (the
        # six that never left plus her fresh one), so the queue's created_at
        # order answers the six first — the pin is the set, not the sequence.
        after = (await client.get(f"/api/knowledge/novels/{novel_id}/suggestions")).json()
        assert sorted(row["name"] for row in after) == sorted(
            ["Mira", "Haus", "See", "Der", "Leuchtturm", "Nebel", "Dorf"]
        )
        assert first[0]["id"] not in [row["id"] for row in after]  # fresh, not resurrected


async def test_another_users_job_is_not_visible() -> None:
    """Verify the jobs API hides a job belonging to another user."""
    from app.kernel.jobs import enqueue

    await seed_user(OTHER_USER)
    async with Session() as session:
        other_job = await enqueue(session, OTHER_USER, "extract-entities", {"chapter_id": "x"})
        await session.commit()

    async with _client() as client:
        response = await client.get(f"/api/jobs/{other_job.id}")
    assert response.status_code == 404


# --- Accept's resolution (D8) -----------------------------------------------
#
# The proposals ride the suggestion; accept places every one whose target
# resolves — trimmed, case-insensitive exact match on names and aliases —
# and answers with the ones it could not place, never a silent drop. The
# tests seed the canon and the pending suggestions through the models: the
# parse and the fake's derivation are pinned above, these pin the placing.


async def _seed_canon(*rows: tuple[str, list[str]]) -> tuple[UUID, list[Entity]]:
    """A novel with canon entities of (name, aliases), through the repository.

    The repository is the one writer of search_text, so the seeds carry the
    derived column the same way accepted births do."""
    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Die Auflösung")
        session.add(novel)
        await session.flush()
        repository = EntityRepository(session, LOCAL_USER_ID)
        created = [
            await repository.create(novel.id, name, "character", "", aliases, [])
            for name, aliases in rows
        ]
        await session.commit()
        return novel.id, created


async def _pending_proposal(
    novel_id: UUID, name: str, relations: list[dict[str, str]]
) -> EntitySuggestion:
    """A pending suggestion carrying proposals, beside its own chapter."""
    async with Session() as session:
        # One number per chapter is the table's rule now (#521); this fixture
        # gives each proposal its own chapter in the novel, so it appends.
        taken = await session.scalar(
            text("SELECT coalesce(max(position) + 1, 0) FROM chapters WHERE novel_id = :n"),
            {"n": novel_id},
        )
        chapter = Chapter(
            user_id=LOCAL_USER_ID, novel_id=novel_id, title="Ankunft", position=int(taken or 0)
        )
        session.add(chapter)
        await session.flush()
        suggestion = EntitySuggestion(
            user_id=LOCAL_USER_ID,
            novel_id=novel_id,
            chapter_id=chapter.id,
            name=name,
            type="location",
            description=f"{name} appears in the chapter.",
            relations=relations,
            status="pending",
        )
        session.add(suggestion)
        await session.commit()
        return suggestion


async def test_an_accept_resolves_proposals_by_name_and_by_alias() -> None:
    """D8's resolution: trimmed, case-insensitive exact match on names and
    aliases — '  mira  ' finds Mira, an alias in any case finds its row."""
    novel_id, [mira, haus] = await _seed_canon(("Mira", []), ("Haus", ["The House"]))
    suggestion = await _pending_proposal(
        novel_id,
        "Leuchtturm",
        [
            {"target": "  mira  ", "type": "bewohnt"},
            {"target": "the house", "type": "steht_in"},
        ],
    )
    async with _client() as client:
        accepted = await client.post(f"/api/knowledge/suggestions/{suggestion.id}/accept")
        assert accepted.status_code == 200
        body = accepted.json()
        assert body["entity"]["name"] == "Leuchtturm"
        assert body["skipped_relations"] == []  # both proposals placed

        edges = (
            await client.get(f"/api/knowledge/entities/{body['entity']['id']}/relations")
        ).json()
        assert sorted((edge["to_entity_id"], edge["relation_type"]) for edge in edges) == sorted(
            [(str(mira.id), "bewohnt"), (str(haus.id), "steht_in")]
        )


async def test_an_ambiguous_target_is_skipped_with_its_note() -> None:
    """Two entities sharing the target's alias make the proposal ambiguous:
    it skips with its note — no guessed attach — while an unambiguous one
    on the same suggestion still places."""
    novel_id, [mira, _verena] = await _seed_canon(("Mira", ["Käthe"]), ("Verena", ["Käthe"]))
    suggestion = await _pending_proposal(
        novel_id,
        "Leuchtturm",
        [
            {"target": "Käthe", "type": "kennt"},
            {"target": "Mira", "type": "mag"},
        ],
    )
    async with _client() as client:
        accepted = await client.post(f"/api/knowledge/suggestions/{suggestion.id}/accept")
        assert accepted.status_code == 200
        body = accepted.json()
        assert body["skipped_relations"] == [{"target_name": "Käthe", "relation_type": "kennt"}]

        edges = (
            await client.get(f"/api/knowledge/entities/{body['entity']['id']}/relations")
        ).json()
        # zero edges for the skipped pair; the resolvable one placed
        assert [(edge["to_entity_id"], edge["relation_type"]) for edge in edges] == [
            (str(mira.id), "mag")
        ]


async def test_an_absent_target_is_skipped_with_its_note() -> None:
    """A target the novel does not name skips visibly: the note rides the
    response, and no edge is created for it."""
    novel_id, _rows = await _seed_canon(("Mira", []))
    suggestion = await _pending_proposal(
        novel_id, "Leuchtturm", [{"target": "Nebel", "type": "kennt"}]
    )
    async with _client() as client:
        accepted = await client.post(f"/api/knowledge/suggestions/{suggestion.id}/accept")
        assert accepted.status_code == 200
        body = accepted.json()
        assert body["skipped_relations"] == [{"target_name": "Nebel", "relation_type": "kennt"}]
        assert (
            await client.get(f"/api/knowledge/entities/{body['entity']['id']}/relations")
        ).json() == []


async def test_accept_order_decides_a_pending_target() -> None:
    """Resolution sees existing entities only: a target still pending in the
    queue skips, and the same pair places once the target's own accept has
    made it real — the queue's order is the resolution's."""
    novel_id, _rows = await _seed_canon()
    haus = await _pending_proposal(novel_id, "Haus", [{"target": "Mira", "type": "steht_in"}])
    mira = await _pending_proposal(novel_id, "Mira", [{"target": "Haus", "type": "bewohnt"}])
    async with _client() as client:
        first = await client.post(f"/api/knowledge/suggestions/{haus.id}/accept")
        assert first.status_code == 200
        body = first.json()
        assert body["skipped_relations"] == [
            {"target_name": "Mira", "relation_type": "steht_in"}
        ]  # Mira is still pending
        assert (
            await client.get(f"/api/knowledge/entities/{body['entity']['id']}/relations")
        ).json() == []

        second = await client.post(f"/api/knowledge/suggestions/{mira.id}/accept")
        assert second.status_code == 200
        second_body = second.json()
        assert second_body["skipped_relations"] == []  # Haus exists by now
        edges = (
            await client.get(f"/api/knowledge/entities/{second_body['entity']['id']}/relations")
        ).json()
        assert [(edge["to_entity_id"], edge["relation_type"]) for edge in edges] == [
            (str(body["entity"]["id"]), "bewohnt")
        ]


async def test_a_repeated_proposal_files_one_edge() -> None:
    """One answer proposing the same (target, type) twice folds into one
    edge: the look-before-write answers the second proposal, and the
    repository's unique constraint backs the fold — the queue's wording
    never becomes a second relation."""
    novel_id, [mira] = await _seed_canon(("Mira", []))
    suggestion = await _pending_proposal(
        novel_id,
        "Leuchtturm",
        [
            {"target": "Mira", "type": "mag"},
            {"target": "Mira", "type": "mag"},
        ],
    )
    async with _client() as client:
        accepted = await client.post(f"/api/knowledge/suggestions/{suggestion.id}/accept")
        assert accepted.status_code == 200
        body = accepted.json()
        assert body["skipped_relations"] == []  # the fold is not a skip

        edges = (
            await client.get(f"/api/knowledge/entities/{body['entity']['id']}/relations")
        ).json()
        assert [(edge["to_entity_id"], edge["relation_type"]) for edge in edges] == [
            (str(mira.id), "mag")
        ]


async def test_a_target_deleted_in_the_race_skips_with_its_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The edge insert's race backstop: a target deleted between the
    candidate read and the write fails the edge's foreign key — that one
    proposal skips with its note (absence semantics, D8), while the entity
    and the other edges still land. The savepoint keeps the transaction
    alive, so one vanished target costs one skip, not the accept."""
    novel_id, [mira, haus] = await _seed_canon(("Mira", []), ("Haus", []))
    suggestion = await _pending_proposal(
        novel_id,
        "Leuchtturm",
        [
            {"target": "Haus", "type": "bewohnt"},
            {"target": "Mira", "type": "mag"},
        ],
    )

    # The candidate read site is the kernel effective-canon resolver
    # since Contract 2.6 (a proposal may target series canon): the race
    # hooks that read now, in the same window, deletions included.
    original_list = EffectiveCanonRepository.list_for_novel

    async def racing_list(
        self: EffectiveCanonRepository,
        listed_novel_id: UUID,
        *,
        include_overridden: bool = False,
    ) -> list[EffectiveEntity]:
        rows = await original_list(self, listed_novel_id, include_overridden=include_overridden)
        # The concurrent writer deletes Haus after this request's read —
        # the same window a merge or a delete racing the accept opens.
        async with Session() as other:
            victim = await other.get(Entity, haus.id)
            if victim is not None:
                await other.delete(victim)
                await other.commit()
        return list(rows)

    monkeypatch.setattr(EffectiveCanonRepository, "list_for_novel", racing_list)
    async with _client() as client:
        accepted = await client.post(f"/api/knowledge/suggestions/{suggestion.id}/accept")
        assert accepted.status_code == 200  # not a 500: the race is an answer
        body = accepted.json()
        assert body["entity"]["name"] == "Leuchtturm"  # the entity still lands
        assert body["skipped_relations"] == [{"target_name": "Haus", "relation_type": "bewohnt"}]

        # The surviving proposal comes after the failed one on purpose: the
        # savepoint's rollback must not end the placing, so a `break` after
        # the vanished target's insert would fail this pin — the next
        # proposal still lands its edge.
        edges = (
            await client.get(f"/api/knowledge/entities/{body['entity']['id']}/relations")
        ).json()
        assert [(edge["to_entity_id"], edge["relation_type"]) for edge in edges] == [
            (str(mira.id), "mag")
        ]


async def test_enqueueing_an_extraction_without_a_provider_answers_409_and_creates_no_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The enqueue refuses before the lane: a job that cannot run never lands."""
    import app.kernel.llm.resolution as resolution

    async def missing(session: AsyncSession, user_id: UUID, task_key: str) -> None:
        return None

    monkeypatch.setattr(resolution, "resolve_provider", missing)
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        response = await client.post(
            f"/api/knowledge/extraction/{novel_id}", json={"chapter_id": chapter_id}
        )

    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "llm-not-configured"}
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM jobs")) == 0


async def test_an_extraction_runner_without_a_provider_fails_the_job_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A provider removed between enqueue and run is the race guard: the job
    ends failed, and its recorded failure carries the code the lane renders."""

    async def missing(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        raise NotConfiguredError(ErrorCode.LLM_NOT_CONFIGURED)

    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        monkeypatch.setattr("app.capabilities.knowledge.extraction.require_provider", missing)
        # The failure earns one re-run (MAX_ATTEMPTS = 2), then fails.
        assert await _run_lane_once() is True
        assert await _run_lane_once() is True
        job = (await client.get(f"/api/jobs/{job_id}")).json()

    assert job["status"] == "failed"
    assert job["error"] == "llm-not-configured"
    assert job["result"] is None


async def test_enqueueing_an_extraction_whose_key_is_lost_answers_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A row the cascade picks whose key tier cannot produce the key is the
    named 503, not a 500 — and still no job lands."""
    import app.kernel.llm.resolution as resolution
    from app.kernel.llm.repositories import (
        AssignmentRepository,
        ProfileRepository,
        ProviderRepository,
    )
    from app.kernel.secrets import KeyUnavailableError

    async with Session() as session:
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
        novel_id, chapter_id = await _chapter(client)
        response = await client.post(
            f"/api/knowledge/extraction/{novel_id}", json={"chapter_id": chapter_id}
        )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "key-unavailable"
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM jobs")) == 0


class _FlakyProvider:
    """Garbage on the first pass, a valid empty array on the retry."""

    def __init__(self) -> None:
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the flaky double."""
        return "flaky"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Fail to parse once, then answer the empty array."""
        self.requests.append(request)
        if len(self.requests) == 1:
            yield Delta(text="kein JSON")
        else:
            yield Delta(text='{"items": []}')
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


async def test_extraction_records_a_uniform_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Contract 2.1: the extraction records the run the check records —
    input versions, prompt identity, and the audit naming job, run and
    prompt key; the stored result is readable through the runs read."""
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        # A second scene: the run links every scene the job read.
        await client.post(
            f"/api/writing/chapters/{chapter_id}/scenes", json={"body": "Kavic wartet."}
        )
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        run_id_value = done["result"].pop("run_id")
        detail = await client.get(f"/api/knowledge/runs/{run_id_value}")
    combined_body = f"{CHAPTER_BODY}\n\nKavic wartet."
    assert done["result"] == {
        "suggestions": 0,
        "calls": 1,
        "segments": [
            {
                "chapter_id": chapter_id,
                "start": 0,
                "end": len(combined_body),
                "call": 0,
            }
        ],
    }
    [(analysis, prompt_key, plen, slen, kind, model)] = rows(
        "SELECT analysis, prompt_key, length(prompt_version), length(schema_version),"
        " provider_kind, model FROM analysis_runs"
    )
    assert (analysis, prompt_key, kind) == (
        "knowledge.extract-entities",
        "knowledge.extract-entities",
        "fake",
    )
    assert plen == 64 and slen == 64
    assert kind == "fake" and model == "fake"
    assert rows("SELECT count(*) FROM run_sources") == [(2,)]
    # No evidence is created for extraction suggestions (design section 6.2).
    assert rows("SELECT count(*) FROM evidence_spans") == [(0,)]
    assert rows("SELECT count(*) FROM finding_evidence") == [(0,)]
    assert rows("SELECT task_key, provider_kind, model, calls, errors FROM llm_usage_daily") == [
        ("knowledge.extract-entities", "fake", "fake", 1, 0)
    ]
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["analysis"] == "knowledge.extract-entities"
    assert body["findings"] == [] and body["findings_count"] == 0
    assert body["outcome"]["suggestions"] == 0
    assert body["usage"]["calls"] == 1 and body["usage"]["errors"] == 0
    assert body["sources_count"] == 2


async def test_a_rerun_after_a_dead_outcome_write_makes_no_second_provider_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The terminal commit landed, the lane's outcome write died: the
    re-run finds the extraction run, returns its outcome, and asks no
    second provider pass (evidence design section 9.1)."""
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        assert await _run_lane_once() is True
        first = (await client.get(f"/api/jobs/{job_id}")).json()["result"]

    async with Session() as session:
        await session.execute(
            text("UPDATE jobs SET status = 'queued', result = NULL WHERE id = :id"),
            {"id": UUID(job_id)},
        )
        await session.commit()

    assert await _run_lane_once() is True
    assert len(provider.requests) == 1
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    assert rows("SELECT calls FROM llm_usage_daily") == [(1,)]
    async with _client() as client:
        done = (await client.get(f"/api/jobs/{job_id}")).json()
    assert done["result"] == first


async def test_an_ai_switch_flipped_after_enqueue_writes_no_run() -> None:
    """AI off between enqueue and run is terminal (JobFailed): the job
    fails naming the switch, and no run, version or audit row lands."""
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
    async with Session() as session:
        user = await session.get(User, LOCAL_USER_ID)
        assert user is not None
        user.ai_disabled = True
        await session.commit()
    assert await _run_lane_once() is True
    async with _client() as client:
        job = (await client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "failed"
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT count(*) FROM source_versions") == [(0,)]
    assert rows("SELECT count(*) FROM llm_usage_daily") == [(0,)]


async def test_a_malformed_first_attempt_is_a_recorded_error_beside_the_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each attempt audits its own outcome: the malformed first pass is a
    recorded error (`extraction-failed`), the good retry beside it — the
    run's usage record reads errors=1 (contract 2.1, design section 8)."""
    provider = _FlakyProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
    assert done["status"] == "done"
    assert rows("SELECT calls, errors FROM llm_usage_daily") == [(2, 1)]


# --- Pure segmentation (finding 14) -----------------------------------------


def _assert_segmentation(text: str, budget: int, spans: list[TextSpan]) -> None:
    """The segmentation invariants: contiguous, gap-free, bounded and lossless."""
    assert spans
    assert spans[0].start == 0
    for previous, current in pairwise(spans):
        assert previous.end == current.start
    assert spans[-1].end == len(text)
    for span in spans:
        assert span.start < span.end or (len(text) == 0 and span.start == span.end)
        assert span.end - span.start <= budget
    assert "".join(text[span.start : span.end] for span in spans) == text


def test_segment_text_packs_paragraphs_gap_free() -> None:
    """Paragraphs pack in reading order at their blank-line seams."""
    from app.capabilities.knowledge.extraction import segment_text

    text = "First paragraph.\n\nSecond paragraph here.\n\nThird."
    generous = segment_text(text, len(text))
    _assert_segmentation(text, len(text), generous)
    assert len(generous) == 1
    assert generous[0].start == 0 and generous[0].end == len(text)

    tight = segment_text(text, 24)
    _assert_segmentation(text, 24, tight)
    assert len(tight) > 1
    # The seam is respected: no span cuts into a paragraph's own words.
    for span in tight:
        assert (
            span.start == 0
            or text[span.start] in ("\n", "\r")
            or text[span.start - 1]
            in (
                "\n",
                "\r",
            )
        )


def test_segment_text_counts_code_points_not_bytes() -> None:
    """é and 😀 are one character each; splits never break a code point."""
    from app.capabilities.knowledge.extraction import segment_text

    text = "é" * 12 + "\n\n" + "😀" * 12
    spans = segment_text(text, 15)
    _assert_segmentation(text, 15, spans)
    assert "".join(text[span.start : span.end] for span in spans).count("😀") == 12


def test_segment_text_treats_crlf_paragraphs_as_blank_line_seams() -> None:
    """Windows line endings split at the same paragraph seam and reconstruct."""
    from app.capabilities.knowledge.extraction import segment_text

    text = "Erste Zeile.\r\n\r\nZweite Zeile.\r\n\r\nDritte."
    spans = segment_text(text, 20)
    _assert_segmentation(text, 20, spans)
    assert len(spans) > 1


def test_segment_text_splits_one_oversized_paragraph_by_budget() -> None:
    """A single paragraph over the budget is cut at exact code-point offsets."""
    from app.capabilities.knowledge.extraction import TextSpan, segment_text

    text = "a" * 25
    assert segment_text(text, 10) == [
        TextSpan(0, 10),
        TextSpan(10, 20),
        TextSpan(20, 25),
    ]


def test_segment_text_empty_text_is_one_empty_span() -> None:
    """Empty prose keeps one call with the whole empty body."""
    from app.capabilities.knowledge.extraction import TextSpan, segment_text

    assert segment_text("", 10) == [TextSpan(0, 0)]


@pytest.mark.parametrize("budget", [0, -1])
def test_segment_text_refuses_a_non_positive_budget(budget: int) -> None:
    """No positive budget means no safe segment."""
    from app.capabilities.knowledge.extraction import segment_text

    with pytest.raises(ValueError):
        segment_text("some prose", budget)


async def test_a_committed_partial_run_is_not_returned_as_success_after_requeue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A requeued job whose committed run is partial fails deterministically."""
    from app.capabilities.knowledge.models import AnalysisRun

    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    partial: dict[str, object] = {
        "partial": True,
        "failed_call": 0,
        "completed_calls": 0,
        "planned_calls": 1,
        "suggestions": 0,
        "segments": [],
        "run_id": "partial-run",
    }
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        async with Session() as session:
            run = AnalysisRun(
                user_id=LOCAL_USER_ID,
                job_id=UUID(job_id),
                novel_id=UUID(novel_id),
                analysis="knowledge.extract-entities",
                outcome=partial,
            )
            session.add(run)
            await session.commit()
            existing_id = run.id
        assert await _run_lane_once() is True
        job = (await client.get(f"/api/jobs/{job_id}")).json()

    assert job["status"] == "failed"
    assert "partially" in (job["error"] or "")
    assert job["result"] is None
    assert provider.requests == []
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    [(stored_id, stored_outcome)] = rows("SELECT id, outcome FROM analysis_runs")
    assert stored_id == existing_id
    assert stored_outcome == partial
    assert rows("SELECT count(*) FROM llm_usage_daily") == [(0,)]


async def test_build_extraction_plan_pins_metadata_and_fake_cost() -> None:
    """The plan's public metadata carries the retry frame and fake cost 0.0."""
    from app.capabilities.knowledge.prompts import EXTRACTION_KEY

    async with _client() as client:
        _novel_id, chapter_id = await _chapter(client)
    provider = _RecordingProvider()
    plan, prompts = await _extraction_plan_for(chapter_id, _resolved(provider))

    assert plan.analysis == EXTRACTION_KEY
    assert plan.planned_calls == 1 == len(plan.segments) == len(prompts)
    assert plan.max_calls == plan.planned_calls * 4 == 4
    assert plan.answer_retries == 1
    assert plan.job_attempts == 2
    assert plan.estimated_cost_usd == 0.0
    assert plan.segments[0].chapter_id == UUID(chapter_id)
    assert plan.segments[0].start == 0
    assert plan.segments[0].end == len(CHAPTER_BODY)


async def test_build_extraction_plan_estimates_cost_from_catalog_prices() -> None:
    """A priced model's cost sums compute_cost over every planned call."""
    import math

    from app.kernel.context import CHARS_PER_TOKEN
    from app.kernel.llm.catalog import compute_cost

    provider = _RecordingProvider()
    async with _client() as client:
        _novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, "x" * 20_000)
    resolved = _priced_resolved(provider, context_window=8_192)
    plan, prompts = await _extraction_plan_for(chapter_id, resolved)

    assert plan.planned_calls == len(prompts) == 2
    assert plan.max_calls == plan.planned_calls * 4 == 8
    assert plan.answer_retries == 1
    assert plan.job_attempts == 2
    costs = [
        compute_cost(
            resolved.info,
            input_tokens=math.ceil(len(prompt) / CHARS_PER_TOKEN),
            output_tokens=resolved.resolved_output_tokens,
            base_url=resolved.base_url,
            kind=resolved.kind,
        )
        for prompt in prompts
    ]
    assert all(cost is not None for cost in costs)
    expected = round(sum(cost for cost in costs if cost is not None), 6)
    assert expected > 0
    assert plan.estimated_cost_usd == expected


@pytest.mark.parametrize("case", ["unknown_model", "unknown_price", "local", "fake"])
async def test_build_extraction_plan_cost_unknown_and_free_cases(case: str) -> None:
    """Unknown price gives None; local and fake give 0.0."""
    provider = _RecordingProvider()
    async with _client() as client:
        _novel_id, chapter_id = await _chapter(client)
    if case == "unknown_model":
        resolved = _priced_resolved(provider, unknown_model=True, model="unknown/model")
        expected: float | None = None
    elif case == "unknown_price":
        resolved = _priced_resolved(provider, info=_model_info(input_price=None))
        expected = None
    elif case == "local":
        resolved = _priced_resolved(provider, base_url=LOCAL_BASE_URL)
        expected = 0.0
    else:
        resolved = _resolved(provider)
        expected = 0.0
    plan, _prompts = await _extraction_plan_for(chapter_id, resolved)
    assert plan.estimated_cost_usd == expected


def test_analysis_plan_digest_is_canonical_json_sha256() -> None:
    """The digest is canonical sorted JSON SHA-256, independent of insertion order."""
    import hashlib
    import json

    from app.capabilities.knowledge.extraction import analysis_plan_digest

    payload: dict[str, object] = {
        "b": 1,
        "a": {"z": [2, 3], "y": "é"},
        "calls": 2,
    }
    reordered: dict[str, object] = {
        "calls": 2,
        "a": {"y": "é", "z": [2, 3]},
        "b": 1,
    }
    expected = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
            "utf-8"
        )
    ).hexdigest()
    digest = analysis_plan_digest(payload)
    assert digest == expected
    assert analysis_plan_digest(reordered) == digest
    assert len(digest) == 64
    changed = dict(payload)
    changed["calls"] = 3
    assert analysis_plan_digest(changed) != digest


# Captured from the two-pass planner at c6ec845b79264815ae491c7a7931c470dcd35608,
# using the bundled prompt fingerprint, the fixed chapters below, and no overrides.
PRE_C_DIGEST_PAYLOAD: dict[str, object] = {
    "analysis": "knowledge.extract-entities",
    "base_url": None,
    "calls": 2,
    "chapters": [
        {
            "id": "11111111-1111-4111-8111-111111111111",
            "position": 0,
            "prose_sha256": "42e8bc96b8eec8c4e5d503483ba0cb843ce95243c8ca8575ffc69cd25d12c61c",
            "title": "Ankunft",
        }
    ],
    "context_window": None,
    "kind": "fake",
    "model": "fake",
    "output_tokens": 4096,
    "prompt_version": "d0759f61278a4aede5f72de981342d67e48744f1645067dc23f932a4afae328b",
    "segments": [
        {
            "call": 0,
            "chapter_id": "11111111-1111-4111-8111-111111111111",
            "end": 13225,
            "position": 0,
            "start": 0,
            "title": "Ankunft",
        },
        {
            "call": 1,
            "chapter_id": "11111111-1111-4111-8111-111111111111",
            "end": 20000,
            "position": 0,
            "start": 13225,
            "title": "Ankunft",
        },
    ],
}
PRE_C_DIGEST = "68fcc51b0674720af6e8a868e9cabbd5445680a9df8bf173ed75697ad4ce80fb"
PRE_C_NOVEL_ID = UUID("22222222-2222-4222-8222-222222222222")
PRE_C_CHAPTER_ID = UUID("11111111-1111-4111-8111-111111111111")


async def test_pre_c_queued_plan_keeps_its_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    """Adopt a historical two-pass row, then execute it with its retry already spent."""
    from app.capabilities.knowledge import extraction
    from app.capabilities.knowledge.jobs import KIND
    from app.kernel.jobs import Job

    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    monkeypatch.setattr(extraction, "require_provider", _resolving(provider))
    captured: list[dict[str, object]] = []
    original = extraction.analysis_plan_digest

    def capture(payload: Mapping[str, object]) -> str:
        captured.append(dict(payload))
        return original(payload)

    monkeypatch.setattr(extraction, "analysis_plan_digest", capture)
    job_id = UUID("44444444-4444-4444-8444-444444444444")
    payload = {
        "novel_id": str(PRE_C_NOVEL_ID),
        "chapter_id": str(PRE_C_CHAPTER_ID),
        "plan_digest": PRE_C_DIGEST,
        "planned_calls": 2,
    }
    async with Session() as session:
        session.add(Novel(id=PRE_C_NOVEL_ID, user_id=LOCAL_USER_ID, title="Das Signal"))
        await session.flush()
        session.add(
            Chapter(
                id=PRE_C_CHAPTER_ID,
                user_id=LOCAL_USER_ID,
                novel_id=PRE_C_NOVEL_ID,
                title="Ankunft",
                position=0,
            )
        )
        await session.flush()
        session.add(
            Scene(
                user_id=LOCAL_USER_ID,
                chapter_id=PRE_C_CHAPTER_ID,
                position=0,
                body="x" * 20_000,
            )
        )
        session.add(
            Job(
                id=job_id,
                user_id=LOCAL_USER_ID,
                kind=KIND,
                status="queued",
                retry_count=1,
                payload=payload,
                error="first attempt did not finish",
            )
        )
        await session.commit()

    novel_id = str(PRE_C_NOVEL_ID)
    async with _client() as client:
        chapter_id = str(PRE_C_CHAPTER_ID)
        preview = await _extraction_preview(client, novel_id, chapter_id)
        assert captured == [PRE_C_DIGEST_PAYLOAD]
        assert preview["plan_digest"] == PRE_C_DIGEST
        assert (preview["planned_calls"], preview["max_calls"]) == (2, 8)
        assert (preview["answer_retries"], preview["job_attempts"]) == (1, 2)
        response = await client.post(
            f"/api/knowledge/extraction/{novel_id}",
            json={"chapter_id": chapter_id, "plan_digest": PRE_C_DIGEST},
        )
        assert response.status_code == 202, response.text
        assert response.json()["job_id"] == str(job_id)
        assert rows("SELECT id, payload, retry_count, status FROM jobs") == [
            (job_id, payload, 1, "queued"),
        ]
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "done"
        assert done["error"] is None
        assert done["result"]["calls"] == 2
        assert [segment["call"] for segment in done["result"]["segments"]] == [0, 1]
        assert rows("SELECT id, payload, retry_count, status FROM jobs") == [
            (job_id, payload, 1, "done"),
        ]
        assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
        assert len(provider.requests) == 2

        # A committed outcome still answers a replay, even if the payload
        # can no longer be verified. No plan is built or sent again.
        async with Session() as session:
            stored = await session.get(Job, job_id)
            assert stored is not None
            stored.status = "queued"
            stored.payload = {}
            await session.commit()
        assert await _run_lane_once() is True
        replayed = (await client.get(f"/api/jobs/{job_id}")).json()
        assert replayed["status"] == "done"
        assert replayed["result"] == done["result"]

    assert captured == [PRE_C_DIGEST_PAYLOAD] * 3
    assert len(provider.requests) == 2
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]


@pytest.mark.parametrize(
    "change",
    [
        "shrunk-scope",
        "missing-binding",
        "malformed-digest",
        "boolean-count",
        "floating-count",
        "different-count",
        "changed-url",
    ],
)
async def test_an_unverifiable_extraction_plan_fails_without_sending(
    change: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.kernel.jobs import Job

    provider = _RecordingProvider()
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    worker_resolver = "app.capabilities.knowledge.extraction.require_provider"
    monkeypatch.setattr(worker_resolver, _resolving_resolved(resolved))
    lookups = 0

    async def missing_provider(
        session: AsyncSession,
        user_id: UUID,
        task_key: str,
    ) -> ResolvedProvider:
        nonlocal lookups
        lookups += 1
        raise NotConfiguredError(ErrorCode.LLM_NOT_CONFIGURED)

    async with _client() as client:
        if change == "shrunk-scope":
            novel_id, chapter_id = await _chapter(client)
            await _write_body(client, chapter_id, "x" * 20_000)
        else:
            novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        if change == "shrunk-scope":
            await _write_body(client, chapter_id, CHAPTER_BODY)
        if change == "changed-url":
            moved = replace(resolved, base_url="https://moved.example.invalid/v1")
            monkeypatch.setattr(worker_resolver, _resolving_resolved(moved))

        async with Session() as session:
            job = await session.get(Job, UUID(job_id))
            assert job is not None
            payload = dict(job.payload)
            if change == "missing-binding":
                del payload["plan_digest"]
                del payload["planned_calls"]
            elif change == "malformed-digest":
                payload["plan_digest"] = "not-a-digest"
            elif change == "boolean-count":
                payload["planned_calls"] = True
            elif change == "floating-count":
                payload["planned_calls"] = 1.0
            elif change == "different-count":
                payload["planned_calls"] = 2
            # Assignment can suppress the UPDATE when Python considers
            # two JSON values equal (1, True, 1.0). Persist the raw shape.
            await session.execute(update(Job).where(Job.id == job.id).values(payload=payload))
            await session.commit()
        [(stored_payload,)] = rows("SELECT payload FROM jobs")
        assert stored_payload == payload
        if "planned_calls" in payload:
            assert type(stored_payload["planned_calls"]) is type(payload["planned_calls"])
        if change in {"missing-binding", "malformed-digest", "boolean-count", "floating-count"}:
            monkeypatch.setattr(worker_resolver, missing_provider)

        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "failed"
        assert done["error"] == STALE_PLAN_REASON
        assert done["result"] is None
        assert await _run_lane_once() is False

    assert lookups == 0
    assert provider.requests == []
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT id, payload, retry_count FROM jobs") == [(UUID(job_id), payload, 1)]


async def test_the_extraction_plan_reads_the_retry_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The plan's retry frame follows the policy — exercised in isolation here.

    The ceiling is derived, never hardcoded: under a test-only policy with two
    answer retries the one-call plan carries two answer retries and six calls
    at most. No policy input enters the digest: the plan's digest is the same
    under both policies. Production keeps the defaults pinned above.
    """
    from app.capabilities.knowledge import extraction

    async with _client() as client:
        _novel_id, chapter_id = await _chapter(client)
    resolved = _resolved(_RecordingProvider())
    base, _prompts = await _extraction_plan_for(chapter_id, resolved)
    monkeypatch.setattr(extraction, "RETRY_POLICY", replace(RETRY_POLICY, output_retries=2))
    plan, _prompts = await _extraction_plan_for(chapter_id, resolved)
    assert plan.answer_retries == 2
    assert plan.job_attempts == RETRY_POLICY.job_attempts == 2
    assert plan.max_calls == plan.planned_calls * 3 * 2 == 6
    assert plan.plan_digest == base.plan_digest


async def test_build_extraction_plan_digest_tracks_scope_facts() -> None:
    """Prose, prompt version, model and limits each move the plan digest."""
    provider = _RecordingProvider()
    async with _client() as client:
        _novel_id, chapter_id = await _chapter(client)
    base_resolved = _resolved(provider)
    base, _prompts = await _extraction_plan_for(chapter_id, base_resolved)
    same, _prompts = await _extraction_plan_for(chapter_id, base_resolved)
    assert base.plan_digest == same.plan_digest
    assert len(base.plan_digest) == 64

    changed_prose, _prompts = await _extraction_plan_for(
        chapter_id, base_resolved, prose_override=CHAPTER_BODY + " Extra."
    )
    assert changed_prose.plan_digest != base.plan_digest
    changed_prompt, _prompts = await _extraction_plan_for(
        chapter_id, base_resolved, prompt_version="other-prompt-version"
    )
    assert changed_prompt.plan_digest != base.plan_digest
    changed_model, _prompts = await _extraction_plan_for(
        chapter_id, _priced_resolved(provider, model="other/model")
    )
    assert changed_model.plan_digest != base.plan_digest
    changed_limits, _prompts = await _extraction_plan_for(
        chapter_id, _resolved(provider, context_window=16_384)
    )
    assert changed_limits.plan_digest != base.plan_digest


async def test_extraction_preview_plans_one_call_without_provider_call_or_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The preview reads the plan: one call, exact span, fake cost 0.0, no write."""
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        preview = await _extraction_preview(client, novel_id, chapter_id)

    assert preview["analysis"] == "knowledge.extract-entities"
    assert preview["planned_calls"] == 1
    assert preview["max_calls"] == preview["planned_calls"] * 4 == 4
    assert preview["answer_retries"] == 1
    assert preview["job_attempts"] == 2
    assert preview["estimated_cost_usd"] == 0.0
    assert len(preview["plan_digest"]) == 64
    [segment] = preview["segments"]
    assert segment == {
        "chapter_id": chapter_id,
        "position": 0,
        "title": "Ankunft",
        "start": 0,
        "end": len(CHAPTER_BODY),
        "chars": len(CHAPTER_BODY),
        "call": 0,
    }
    assert provider.requests == []
    assert rows("SELECT count(*) FROM jobs") == [(0,)]
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT count(*) FROM llm_usage_daily") == [(0,)]


async def test_extraction_preview_splits_a_long_multibyte_chapter_gap_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A chapter past the old 20 000 bound plans calls covering it gap-free."""
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    marker = "MARKER-BEYOND-THE-OLD-BOUND"
    body = "Anfang. " + "é" * 10_000 + "😀" * 10_000 + marker
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        preview = await _extraction_preview(client, novel_id, chapter_id)

    planned = preview["planned_calls"]
    segments = preview["segments"]
    assert planned >= 2
    assert preview["max_calls"] == planned * 4
    assert len(segments) == planned
    assert segments[0]["start"] == 0
    assert segments[-1]["end"] == len(body)
    for index, segment in enumerate(segments):
        assert segment["call"] == index
        assert segment["chars"] == segment["end"] - segment["start"]
        assert body[segment["start"] : segment["end"]]
        if index:
            assert segments[index - 1]["end"] == segment["start"]
    assert "".join(body[s["start"] : s["end"]] for s in segments) == body
    assert marker in body[segments[-1]["start"] : segments[-1]["end"]]
    assert provider.requests == []


async def test_extraction_preview_reports_unknown_cost_and_refuses_impossible_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unpriced remote model answers null; a zero-room profile refuses 409."""
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider",
        _resolving(provider),
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        monkeypatch.setattr(
            "app.capabilities.knowledge.enqueues.require_provider",
            _resolving_resolved(_priced_resolved(provider, base_url=LOCAL_BASE_URL)),
        )
        local = await _extraction_preview(client, novel_id, chapter_id)
        assert local["estimated_cost_usd"] == 0.0

        monkeypatch.setattr(
            "app.capabilities.knowledge.enqueues.require_provider",
            _resolving_resolved(_resolved_unknown_cost(provider)),
        )
        unknown = await _extraction_preview(client, novel_id, chapter_id)
        assert unknown["estimated_cost_usd"] is None

        monkeypatch.setattr(
            "app.capabilities.knowledge.enqueues.require_provider",
            _resolving_resolved(_resolved_tiny_room(provider)),
        )
        refused = await client.get(
            f"/api/knowledge/extraction/{novel_id}/plan", params={"chapter_id": chapter_id}
        )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "budget-refused"
    assert refused.json()["detail"]["detail"]
    assert provider.requests == []


def _resolving_resolved(
    resolved: ResolvedProvider,
) -> Callable[[AsyncSession, UUID, str], Awaitable[ResolvedProvider]]:
    """A resolve_provider stand-in that always serves the given resolution."""

    async def resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return resolved

    return resolve


def _resolved_unknown_cost(provider: TextProvider) -> ResolvedProvider:
    return ResolvedProvider(
        provider=provider,
        profile_id=None,
        kind="openai-chat",
        model="unknown/model",
        context_window=100_000,
        max_output_tokens=4_096,
        temperature=None,
        request_timeout=None,
        base_url=PRICED_BASE_URL,
        api_key=None,
        info=None,
        resolved_output_tokens=4_096,
    )


def _resolved_tiny_room(provider: TextProvider) -> ResolvedProvider:
    return ResolvedProvider(
        provider=provider,
        profile_id=None,
        kind="openai-chat",
        model="acme/turbo-3",
        context_window=1_040,
        max_output_tokens=1_024,
        temperature=None,
        request_timeout=None,
        base_url=PRICED_BASE_URL,
        api_key=None,
        info=None,
        resolved_output_tokens=1_024,
    )


async def test_extraction_preview_answers_404_for_absent_or_foreign_novel_and_chapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ownership and absence are one scoped 404, never a leak or plan."""
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign = Novel(user_id=OTHER_USER, title="Fremder Roman")
        session.add(foreign)
        await session.flush()
        foreign_chapter = Chapter(
            user_id=OTHER_USER, novel_id=foreign.id, title="Fremd", position=0
        )
        session.add(foreign_chapter)
        await session.commit()
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        cases = [
            (str(uuid4()), chapter_id),
            (novel_id, str(uuid4())),
            (str(foreign.id), chapter_id),
            (novel_id, str(foreign_chapter.id)),
        ]
        responses = [
            await client.get(
                f"/api/knowledge/extraction/{novel}/plan", params={"chapter_id": chapter}
            )
            for novel, chapter in cases
        ]
    assert [response.status_code for response in responses] == [404, 404, 404, 404]
    assert provider.requests == []


async def test_enqueue_extraction_refuses_missing_or_stale_digest_for_multi_call_plans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A multi-call enqueue needs the current digest; nothing lands without it."""
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, "x" * 20_000)
        preview = await _extraction_preview(client, novel_id, chapter_id)
        assert preview["planned_calls"] >= 2
        missing = await client.post(
            f"/api/knowledge/extraction/{novel_id}", json={"chapter_id": chapter_id}
        )
        stale = await client.post(
            f"/api/knowledge/extraction/{novel_id}",
            json={"chapter_id": chapter_id, "plan_digest": "stale-digest"},
        )
        assert rows("SELECT count(*) FROM jobs") == [(0,)]
        accepted = await client.post(
            f"/api/knowledge/extraction/{novel_id}",
            json={"chapter_id": chapter_id, "plan_digest": preview["plan_digest"]},
        )
        assert rows("SELECT count(*) FROM jobs") == [(1,)]

    for refused in (missing, stale):
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["code"] == "proposal-stale"
    assert accepted.status_code == 202
    [(payload,)] = rows("SELECT payload FROM jobs")
    assert payload["plan_digest"] == preview["plan_digest"]
    assert payload["planned_calls"] == preview["planned_calls"]
    assert provider.requests == []


async def test_single_call_extraction_enqueues_without_body_digest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fresh one-call plan enqueues without a digest; its computed binding is persisted."""
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        preview = await _extraction_preview(client, novel_id, chapter_id)
        response = await client.post(
            f"/api/knowledge/extraction/{novel_id}", json={"chapter_id": chapter_id}
        )
    assert response.status_code == 202
    [(payload,)] = rows("SELECT payload FROM jobs")
    assert payload["plan_digest"] == preview["plan_digest"]
    assert len(payload["plan_digest"]) == 64
    assert payload["planned_calls"] == 1
    assert provider.requests == []


async def test_a_stale_digest_is_refused_after_the_plan_shrank_to_one_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A digest given for a two-call plan is refused once the plan is one call.

    The rule holds at any pass count: a confirmation the author gave for
    another scope never starts this one. Nothing lands; only the fresh
    one-call plan enqueues, without a digest.
    """
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, "x" * 20_000)
        first = await _extraction_preview(client, novel_id, chapter_id)
        assert first["planned_calls"] >= 2
        await _write_body(client, chapter_id, CHAPTER_BODY)
        shrunk = await _extraction_preview(client, novel_id, chapter_id)
        assert shrunk["planned_calls"] == 1
        stale = await client.post(
            f"/api/knowledge/extraction/{novel_id}",
            json={"chapter_id": chapter_id, "plan_digest": first["plan_digest"]},
        )
        assert rows("SELECT count(*) FROM jobs") == [(0,)]
        fresh = await client.post(
            f"/api/knowledge/extraction/{novel_id}", json={"chapter_id": chapter_id}
        )

    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "proposal-stale"
    assert fresh.status_code == 202
    [(payload,)] = rows("SELECT payload FROM jobs")
    assert payload["plan_digest"] == shrunk["plan_digest"]
    assert payload["planned_calls"] == 1
    assert provider.requests == []


async def test_a_changed_scope_cannot_replace_a_queued_extractions_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A queued job keeps its confirmation: a differing digest is refused, never
    written over it.

    The author confirmed one plan; a later request for the same chapter carries
    another. Answering the queued job's id would pretend the fresh plan was
    accepted while the row still holds the old binding, so the request is
    refused with the lane's busy answer naming the queued job, the payload and
    the job id stay as they were, and no second job lands. The stale queued
    job then fails at the worker before any provider call.
    """
    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    body = "b" * 20_000
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, "a" * 20_000)
        first = await _extraction_preview(client, novel_id, chapter_id)
        assert first["planned_calls"] >= 2
        accepted = await client.post(
            f"/api/knowledge/extraction/{novel_id}",
            json={"chapter_id": chapter_id, "plan_digest": first["plan_digest"]},
        )
        assert accepted.status_code == 202
        first_job_id = accepted.json()["job_id"]
        await _write_body(client, chapter_id, body)
        fresh = await _extraction_preview(client, novel_id, chapter_id)
        assert fresh["plan_digest"] != first["plan_digest"]
        refused = await client.post(
            f"/api/knowledge/extraction/{novel_id}",
            json={"chapter_id": chapter_id, "plan_digest": fresh["plan_digest"]},
        )
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"] == {"code": "job-lane-busy", "job_id": first_job_id}
        [(stored_id, payload)] = rows("SELECT CAST(id AS text), payload FROM jobs")
        assert stored_id == first_job_id
        assert payload["plan_digest"] == first["plan_digest"]
        assert payload["planned_calls"] == first["planned_calls"]
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{first_job_id}")).json()

    assert done["status"] == "failed"
    assert done["error"] == STALE_PLAN_REASON
    assert done["result"] is None
    assert provider.requests == []
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]


async def test_a_repeated_source_override_is_budgeted_against_the_rendered_prompt() -> None:
    """An override that renders the source twice plans and prices the real prompt."""
    import math

    from app.capabilities.knowledge.prompts import EXTRACTION_KEY
    from app.kernel.context import CHARS_PER_TOKEN, input_char_budget
    from app.kernel.llm.catalog import compute_cost
    from app.kernel.prompts.models import PromptTemplateRepository

    provider = _RecordingProvider()
    resolved = _priced_resolved(provider)
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
    override = (
        "{{ purpose_line }}\n"
        "Extract entities.\n"
        "Chapter: {{ chapter_title }}\n"
        "{{ sources }}\n"
        "Once more:\n"
        "{{ sources }}\n"
    )
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            EXTRACTION_KEY, override, UUID(novel_id)
        )
        await session.commit()
    plan, prompts = await _extraction_plan_for(chapter_id, resolved)

    assert plan.planned_calls == len(prompts) == 1
    assert prompts[0].count(CHAPTER_BODY) == 2
    budget = input_char_budget(
        context_window=resolved.context_window,
        max_output_tokens=resolved.resolved_output_tokens,
        model=resolved.model,
    )
    assert len(prompts[0]) <= budget
    cost = compute_cost(
        resolved.info,
        input_tokens=math.ceil(len(prompts[0]) / CHARS_PER_TOKEN),
        output_tokens=resolved.resolved_output_tokens,
        base_url=resolved.base_url,
        kind=resolved.kind,
    )
    assert cost is not None
    assert plan.estimated_cost_usd == round(cost, 6)


async def test_a_repeated_source_override_refuses_a_prompt_over_the_input_room(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A duplicated source variable cannot smuggle a rendered prompt past the budget."""
    from app.capabilities.knowledge.prompts import EXTRACTION_KEY
    from app.kernel.prompts.models import PromptTemplateRepository

    provider = _RecordingProvider()
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    override = (
        "{{ purpose_line }}\n"
        "Extract entities.\n"
        "Chapter: {{ chapter_title }}\n"
        "{{ sources }}\n"
        "Again:\n"
        "{{ sources }}\n"
    )
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, "x" * 20_000)
        async with Session() as session:
            await PromptTemplateRepository(session, LOCAL_USER_ID).save(
                EXTRACTION_KEY, override, UUID(novel_id)
            )
            await session.commit()
        preview = await client.get(
            f"/api/knowledge/extraction/{novel_id}/plan", params={"chapter_id": chapter_id}
        )
        enqueue = await client.post(
            f"/api/knowledge/extraction/{novel_id}", json={"chapter_id": chapter_id}
        )

    for refused in (preview, enqueue):
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["code"] == "budget-refused"
    assert rows("SELECT count(*) FROM jobs") == [(0,)]
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT count(*) FROM llm_usage_daily") == [(0,)]
    assert provider.requests == []


async def test_a_malformed_retry_fits_the_input_room_for_a_full_budget_segment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bounded correction message stays inside the room reserved for it."""
    from app.kernel.context import input_char_budget

    provider = _FlakyProvider()
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    body = "x" * 20_000
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        await _confirm_extraction_plan(job_id, chapter_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    assert done["status"] == "done"
    assert len(provider.requests) >= 2
    retry = provider.requests[1]
    assert len(retry.messages) == 2
    budget = input_char_budget(
        context_window=resolved.context_window,
        max_output_tokens=resolved.resolved_output_tokens,
    )
    assert len(retry.messages[0].content) + len(retry.messages[1].content) <= budget


async def test_duplicate_entities_across_segments_count_only_filed_suggestions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two segments naming the same entity file one row and report one suggestion."""
    answer = (
        '{"items": [{"name": "Mira", "type": "character",'
        ' "description": "Die Heldin.", "relations": []}]}'
    )
    provider = _SequenceProvider([answer, answer])
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    body = "x" * 20_000
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        await _write_body(client, chapter_id, body)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        await _confirm_extraction_plan(job_id, chapter_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        pending = (await client.get(f"/api/knowledge/novels/{novel_id}/suggestions")).json()

    assert len(provider.requests) >= 2
    assert done["status"] == "done"
    assert done["result"]["suggestions"] == 1
    assert [suggestion["name"] for suggestion in pending] == ["Mira"]


async def test_a_cancelled_structured_attempt_books_provider_error_and_marks_profile() -> None:
    """Knowledge's booking maps structured cancellation to provider-error."""
    provider_id, profile_id = uuid4(), uuid4()
    async with Session() as session:
        session.add(
            LLMProvider(
                id=provider_id,
                user_id=LOCAL_USER_ID,
                name="provider",
                kind="fake",
                base_url=None,
                api_key="",
            )
        )
        await session.flush()
        session.add(
            ProviderProfile(
                id=profile_id,
                user_id=LOCAL_USER_ID,
                name="model",
                provider_id=provider_id,
                model="fake",
            )
        )
        await session.commit()
    resolved = ResolvedProvider(
        provider=_NoEntitiesProvider(),
        profile_id=profile_id,
        kind="fake",
        model="fake",
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=None,
        api_key=None,
    )
    accumulator = RunUsageAccumulator()
    call = AuditedCall(
        attempt_id=uuid4(),
        latency_ms=5,
        usage=None,
        failure=asyncio.CancelledError(),
    )
    await book_audited_call(
        call,
        resolved,
        user_id=LOCAL_USER_ID,
        task_key="knowledge.extract-entities",
        accumulator=accumulator,
    )
    assert accumulator.snapshot().errors == 1
    async with Session() as session:
        profile = await session.get(ProviderProfile, profile_id)
        assert profile is not None
        assert profile.last_error_code == "provider-error"
        assert profile.last_error_at is not None
    assert rows("SELECT calls, errors FROM llm_usage_daily") == [(1, 1)]


@pytest.mark.usefixtures("pinned_booking_day")
async def test_structured_attempt_counts_only_proven_sends(bookings: BookingSpy) -> None:
    """Check extraction attempts under the task's own parser and booking key."""
    await check_structured_attempts(
        task_key="knowledge.extract-entities",
        parse=parse_entities,
        resolve=_resolved,
        malformed=ScriptedAnswers("kein JSON", '{"items": []}'),
        spy=bookings,
    )


@pytest.mark.usefixtures("pinned_booking_day")
async def test_four_attempts_with_a_domain_rollback_stay_four(
    bookings: BookingSpy,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real extraction worker on the database: each job attempt gets one
    malformed and one corrective answer, and the first job attempt's transaction
    rolls back after its bookings. Four requests, four distinct keys and a
    four-call delta survive the rollback: a booking never rides on the domain
    transaction."""

    provider = ScriptedAnswers(*("kein JSON", '{"items": []}') * 2)
    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    real_create_many = EntitySuggestionRepository.create_many
    writes = 0

    async def create_many_once(self: EntitySuggestionRepository, *args: Any, **kwargs: Any) -> int:
        """The first job attempt's write fails after its bookings: its transaction rolls back."""
        nonlocal writes
        writes += 1
        if writes == 1:
            raise RuntimeError("synthetic write failure after the bookings")
        return int(await real_create_many(self, *args, **kwargs))

    monkeypatch.setattr(EntitySuggestionRepository, "create_many", create_many_once)
    before = await account(LOCAL_USER_ID, task_key="knowledge.extract-entities")
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)

        assert await _run_lane_once() is True  # job attempt 1: booked twice, then rolled back
        assert await _run_lane_once() is True  # job attempt 2: booked twice, and it lands
        assert await _run_lane_once() is False  # nothing queued anymore
        done = (await client.get(f"/api/jobs/{job_id}")).json()
    assert done["status"] == "done"
    assert writes == 2
    assert len(provider.requests) == 4
    after = await account(LOCAL_USER_ID, task_key="knowledge.extract-entities")
    ids = bookings.ids
    assert len(ids) == len(set(ids)) == 4
    assert after.keys - before.keys == set(ids)
    assert after.usage_since(before) == (4, 2, 0, 0, 4, 4)


@pytest.mark.usefixtures("pinned_booking_day")
async def test_an_absurd_usage_books_once_without_a_second_dispatch(
    bookings: BookingSpy,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Absurd reported counts book as unknown: one dispatch, one booking, empty snapshot."""

    class _AbsurdUsageAnswers(ScriptedAnswers):
        async def stream(
            self, request: CompletionRequest, *, observer: AttemptObserver | None = None
        ) -> AsyncIterator[CompletionEvent]:
            self.requests.append(request)
            self.observers.append(observer)
            yield Delta(text='{"items": []}')
            yield Usage(input_tokens=10**400, output_tokens=2**63)
            yield DONE

    provider = _AbsurdUsageAnswers('{"items": []}')

    monkeypatch.setattr(
        "app.capabilities.knowledge.extraction.require_provider", _resolving(provider)
    )
    key = {"task_key": "knowledge.extract-entities"}
    before = await account(LOCAL_USER_ID, **key)
    async with _client() as client:
        novel_id, chapter_id = await _chapter(client)
        job_id = await _enqueue_extraction(client, novel_id, chapter_id)
        assert await _run_lane_once() is True
        assert await _run_lane_once() is False  # nothing queued: no retry dispatch
        done = (await client.get(f"/api/jobs/{job_id}")).json()
    assert done["status"] == "done"
    assert len(provider.requests) == 1
    after = await account(LOCAL_USER_ID, **key)
    ids = bookings.ids
    assert len(ids) == 1
    assert after.keys - before.keys == set(ids)
    assert after.usage_since(before) == (1, 0, 0, 0, 1, 1)
    assert rows(
        "SELECT usage_input_tokens, usage_output_tokens, usage_cost_usd FROM analysis_runs"
    ) == [(None, None, 0.0)]
