"""The consistency check: the second job kind, from enqueue to findings.

Mirrors the extraction suite's shape: the request only enqueues (D14), the
worker's handler reads every chapter plus the accepted canon, prompts the
provider, and files its findings as reviewable rows on one terminal commit.
The review contract mirrors the suggestion queue's end to end — pending is
the queue, acknowledge and dismiss consume exactly once, and a re-run stacks
nothing behind a pending row.
"""

import asyncio
from dataclasses import replace
from itertools import pairwise
from json import dumps
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.api.main import app
from app.capabilities.knowledge.parsing import parse_findings
from app.capabilities.knowledge.prompts import CONSISTENCY_KEY
from app.capabilities.knowledge.tests.attempts import bookings as bookings
from app.capabilities.knowledge.tests.attempts import check_structured_attempts
from app.capabilities.knowledge.tests.conftest import DATABASE
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import Novel
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.errors import ErrorCode, NotConfiguredError
from app.kernel.llm.contract import (
    DONE,
    CompletionEvent,
    CompletionRequest,
    Delta,
    TextProvider,
)
from app.kernel.llm.execution.policy import RETRY_POLICY
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.testing import db_rows
from app.kernel.testing.attempts import BookingSpy, ScriptedAnswers
from app.kernel.testing.attempts import pinned_booking_day as pinned_booking_day

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Mapping

    from app.capabilities.knowledge.extraction import AnalysisPlan
    from app.kernel.llm.catalog import ModelInfo
    from app.kernel.llm.execution.policy import AttemptObserver

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()

STALE_PLAN_REASON = "proposal-stale"

# Chapter titles without numbers, on purpose: the fake's passage assembly
# carries every chapter heading after the first marker inside a passage, and a
# numbered title ("Kapitel 2") is a label without a state verb, so it no longer
# feeds the derivation a (word, number) pair of its own. The bodies steer the
# derivation; the titles stay inert.
CHAPTER_TITLES = ("Ankunft", "Später", "Danach", "Ende")

# Two chapters that disagree about Mira's age: the check's bread and butter.
# The texts steer the fake provider's derivation — a state verb binds a
# capitalized subject to a number, and two different numbers across the
# chapters are the contradiction.
CONTRADICTING_BODIES = (
    "Mira ist 34 Jahre alt und kennt das Dorf.",
    "Später steht geschrieben: Mira ist 37 und will fort.",
)
# Two names, two contradictions each: enough findings for a review round.
TWO_NAMES_BODIES = (
    "Mira ist 34, und Tom ist 30.",
    "Mira ist 37, und Tom ist 33.",
)
# Chapters that agree: the empty array is the honest answer.
AGREEING_BODIES = (
    "Mira ist 34, wie am Anfang.",
    "Mira ist 34, unverändert.",
)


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


def _resolving_as(
    resolved: ResolvedProvider,
) -> Callable[[AsyncSession, UUID, str], Awaitable[ResolvedProvider]]:
    """A resolve_provider stand-in that always serves the given resolution."""

    async def resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        return resolved

    return resolve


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


async def _consistency_plan_for(
    novel_id: str,
    resolved: ResolvedProvider,
    *,
    canon_override: tuple[tuple[str, str, str], ...] | None = None,
    prompt_version: str | None = None,
) -> tuple[AnalysisPlan, list[str]]:
    """Build the consistency plan and each call's rendered prompt for a novel."""
    from sqlalchemy import select

    from app.capabilities.knowledge.consistency import build_consistency_plan
    from app.capabilities.knowledge.prompts import CONSISTENCY_KEY, consistency_variables
    from app.capabilities.knowledge.prose import prose_by_chapter
    from app.kernel.canon import EffectiveCanonRepository
    from app.kernel.contracts.models import Chapter, Novel
    from app.kernel.prompts import prompt_fingerprint, prompt_sources, render

    novel_uuid = UUID(novel_id)
    async with Session() as session:
        novel = await session.get(Novel, novel_uuid)
        assert novel is not None
        chapters = (
            await session.scalars(
                select(Chapter)
                .where(Chapter.novel_id == novel_uuid, Chapter.user_id == LOCAL_USER_ID)
                .order_by(Chapter.position)
            )
        ).all()
        prose = await prose_by_chapter(session, LOCAL_USER_ID, [chapter.id for chapter in chapters])
        if canon_override is None:
            effective = await EffectiveCanonRepository(session, LOCAL_USER_ID).list_for_novel(
                novel_uuid
            )
            canon = [(item.entity.name, item.entity.type, item.scope) for item in effective]
        else:
            canon = list(canon_override)
        prompt_map = await prompt_sources(
            session, LOCAL_USER_ID, CONSISTENCY_KEY, novel_uuid, series_id=novel.series_id
        )
        version = (
            prompt_version
            if prompt_version is not None
            else await prompt_fingerprint(
                session,
                LOCAL_USER_ID,
                CONSISTENCY_KEY,
                novel_uuid,
                series_id=novel.series_id,
                sources=prompt_map,
            )
        )
        plan = await build_consistency_plan(
            session,
            LOCAL_USER_ID,
            novel,
            chapters,
            prose,
            canon,
            resolved,
            prompt_map=prompt_map,
            prompt_version=version,
        )
        prompts: list[str] = []
        for call_index in range(plan.planned_calls):
            call_segments = [segment for segment in plan.segments if segment.call == call_index]
            prompts.append(
                await render(
                    session,
                    LOCAL_USER_ID,
                    CONSISTENCY_KEY,
                    consistency_variables(
                        entities=canon,
                        chapters=[
                            (
                                segment.title,
                                prose.get(segment.chapter_id, "")[segment.start : segment.end],
                            )
                            for segment in call_segments
                        ],
                    ),
                    novel_id=novel_uuid,
                    source=prompt_map[CONSISTENCY_KEY],
                    sources=prompt_map,
                )
            )
        return plan, prompts


async def _confirm_consistency_plan(job_id: str, novel_id: str, resolved: ResolvedProvider) -> None:
    """Store the current plan's digest and call count in the job payload.

    Task 2 moves this confirmation into the enqueue request; until then the
    handler's revalidation is exercised by writing the digest the preview
    would have produced.
    """
    from app.kernel.jobs import Job

    plan, _prompts = await _consistency_plan_for(novel_id, resolved)
    async with Session() as session:
        job = await session.get(Job, UUID(job_id))
        assert job is not None
        job.payload = {
            **job.payload,
            "plan_digest": plan.plan_digest,
            "planned_calls": plan.planned_calls,
        }
        await session.commit()


async def _novel_with_chapters(
    client: AsyncClient, bodies: tuple[str, ...], title: str = "Der Nebel"
) -> str:
    """A novel with one written chapter per body, all the caller's own."""
    novel = await client.post("/api/writing/novels", json={"title": title})
    novel_id = novel.json()["id"]
    for position, body in enumerate(bodies):
        chapter = await client.post(
            f"/api/writing/novels/{novel_id}/chapters",
            # The modulo only guards a fifth chapter nobody wrote; duplicates
            # are harmless — titles carry no uniqueness.
            json={"title": CHAPTER_TITLES[position % len(CHAPTER_TITLES)]},
        )
        chapter_id = chapter.json()["id"]
        # The prose lives on a scene now (W4 §5): one scene per chapter body.
        await client.post(f"/api/writing/chapters/{chapter_id}/scenes", json={"body": body})
    return novel_id


async def _rewrite_bodies(client: AsyncClient, novel_id: str, bodies: tuple[str, ...]) -> None:
    """Replace every chapter's prose in order, the way the editor does — a scene write."""
    listed = await client.get(f"/api/writing/novels/{novel_id}/chapters")
    assert listed.status_code == 200, listed.text
    for chapter, body in zip(listed.json(), bodies, strict=True):
        scenes = (await client.get(f"/api/writing/chapters/{chapter['id']}/scenes")).json()
        response = await client.put(f"/api/writing/scenes/{scenes[0]['id']}", json={"body": body})
        assert response.status_code == 200, response.text


async def _run_lane_once() -> bool:
    """One claim of the lane, the way the api app's task would run it."""
    from app.capabilities.knowledge.jobs import handlers
    from app.kernel.jobs.worker import Worker

    return await Worker(Session, handlers).run_once()


async def _consistency_preview(client: AsyncClient, novel_id: str) -> dict[str, Any]:
    """The read-only consistency preview, asserting the contract's 200."""
    response = await client.get(f"/api/knowledge/consistency/{novel_id}/plan")
    assert response.status_code == 200, response.text
    preview: dict[str, Any] = response.json()
    return preview


async def _enqueue_check(client: AsyncClient, novel_id: str, *, send_digest: bool = True) -> str:
    """Enqueue one consistency run, asserting the contract's 202.

    Every test expecting the 202 goes through here, so a refusal is caught
    as the wrong status where it happens — not later as a KeyError on a
    body that never carried a job id. The request confirms the preview's
    digest the way the dock does; a multi-call plan refuses without it.
    """
    body: dict[str, object] | None = None
    if send_digest:
        body = {"plan_digest": (await _consistency_preview(client, novel_id))["plan_digest"]}
    response = await client.post(f"/api/knowledge/consistency/{novel_id}", json=body)
    assert response.status_code == 202, response.text
    return response.json()["job_id"]


async def _pending_findings(client: AsyncClient, novel_id: str) -> list[dict[str, object]]:
    """Fetch the novel review queue and require a successful response."""
    listed = await client.get(f"/api/knowledge/novels/{novel_id}/findings")
    assert listed.status_code == 200
    return listed.json()


def rows(statement: str, params: dict[str, Any] | None = None) -> list[tuple[Any, ...]]:
    """The suite database's rows for one statement, as tuples.

    :func:`app.kernel.testing.db_rows.rows` over this suite's own database —
    the assertions read the committed truth, never the handler's session.
    """
    return db_rows.rows(DATABASE, statement, params)


def evidence_of(finding: dict[str, object]) -> list[dict[str, object]]:
    """The finding read's evidence list, as the JSON the API sent it."""
    return cast("list[dict[str, object]]", finding["evidence"])


def _stored_run_id() -> str:
    """The one run row's id, as the job's outcome names it — the value the
    every-outcome assertion pins against the database's own truth."""
    [(run_id,)] = rows("SELECT id FROM analysis_runs")
    return str(run_id)


def _assert_consistency_coverage(
    result: dict[str, Any], novel_id: str, bodies: tuple[str, ...]
) -> list[dict[str, Any]]:
    """The outcome's segments cover every chapter's prose gap-free in call order."""
    segments = cast("list[dict[str, Any]]", result["segments"])
    chapter_rows = rows(
        "SELECT id, position, title FROM chapters WHERE novel_id = :novel_id ORDER BY position",
        {"novel_id": UUID(novel_id)},
    )
    assert len(chapter_rows) == len(bodies)
    expected = {
        str(chapter_id): (position, title, body)
        for (chapter_id, position, title), body in zip(chapter_rows, bodies, strict=True)
    }
    assert {segment["chapter_id"] for segment in segments} == set(expected)
    by_chapter: dict[str, list[dict[str, Any]]] = {chapter_id: [] for chapter_id in expected}
    for segment in segments:
        by_chapter[segment["chapter_id"]].append(segment)
    for chapter_id, (position, title, body) in expected.items():
        spans = by_chapter[chapter_id]
        assert spans
        assert spans[0]["start"] == 0
        for previous, current in pairwise(spans):
            assert previous["end"] == current["start"]
        assert spans[-1]["end"] == len(body)
        assert "".join(body[s["start"] : s["end"]] for s in spans) == body
        assert all((s["position"], s["title"]) == (position, title) for s in spans)
    order = {chapter_id: position for chapter_id, (position, _, _) in expected.items()}
    positions = [order[segment["chapter_id"]] for segment in segments]
    assert positions == sorted(positions)
    expected_calls = cast("int", result["calls"])
    if segments:
        assert sorted({segment["call"] for segment in segments}) == list(range(expected_calls))
    else:
        assert expected_calls == 0
    return segments


def _assert_consistency_outcome(
    result: dict[str, Any],
    novel_id: str,
    bodies: tuple[str, ...],
    *,
    findings: int,
    calls: int,
    unresolved_quotes: int = 0,
    deduplicated_quotes: int = 0,
) -> list[dict[str, Any]]:
    """The complete success outcome shape: no legacy keys, gap-free segments."""
    assert set(result) == {
        "findings",
        "run_id",
        "unresolved_quotes",
        "deduplicated_quotes",
        "calls",
        "segments",
    }
    assert result["findings"] == findings
    assert result["run_id"] == _stored_run_id()
    assert result["unresolved_quotes"] == unresolved_quotes
    assert result["deduplicated_quotes"] == deduplicated_quotes
    assert result["calls"] == calls
    return _assert_consistency_coverage(result, novel_id, bodies)


class _GarbageProvider:
    """A provider whose answer is not JSON: the malformed-answer path.

    It sits exactly where the real one does — behind the provider boundary —
    so everything below the boundary runs the real code."""

    def describe(self) -> str:
        """Identify the provider that emits an invalid consistency answer."""
        return "garbage"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Yield non-JSON prose followed by DONE to exercise answer validation."""
        yield Delta(text="Die Kapitel stimmen überein — aber kein JSON.")
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


async def test_the_prompts_declare_their_purpose_and_answer_shape() -> None:
    """Verify purpose, object-root answers, source passages, and accepted canon."""
    from app.capabilities.knowledge.prompts import consistency_prompt, extraction_prompt
    from app.kernel.llm import PURPOSE_PREFIX

    extraction = extraction_prompt(chapter_title="Ankunft", body="Mira kam.")
    assert extraction.startswith(f"{PURPOSE_PREFIX}extract-entities\n")
    assert "SOURCE: Mira kam." in extraction
    # the relations ask rides the answer shape: per entity, a target and a type
    assert '"relations": [{"target": string, "type": string}]' in extraction
    # The opening names no narrowing subset — the eight-type list is the ask,
    # and the relation examples come from the Fahrplan §4.2 vocabulary
    # ("lives_in" is not in it).
    from app.kernel.contracts.models import ENTITY_TYPES

    assert "characters, the places and the things" not in extraction
    for entity_type in ENTITY_TYPES:
        assert entity_type in extraction
    for relation in ("related_to", "member_of", "located_in"):
        assert f'"{relation}"' in extraction
    assert "lives_in" not in extraction

    check = consistency_prompt(
        entities=[("Mira", "character")],
        chapters=[("Ankunft", "Mira ist 34."), ("Später", "Mira ist 37.")],
    )
    assert check.startswith(f"{PURPOSE_PREFIX}check-consistency\n")
    for prompt in (extraction, check):
        assert 'Answer with a JSON object containing an "items" array' in prompt
        assert '{"items": []}' in prompt
    # The quotes ask rides the answer shape (PR 2): per finding, its readings
    # verbatim, each in its own {"quote": string} entry.
    assert '{"summary": string, "detail": string, "quotes": [{"quote": string}]}' in check
    assert "Mira (character)" in check  # the accepted canon grounds the check
    assert "Chapter: Ankunft\nText:\nSOURCE: Mira ist 34." in check
    assert "Chapter: Später\nText:\nSOURCE: Mira ist 37." in check

    empty_grounding = consistency_prompt(entities=[], chapters=[("Ankunft", "Mira ist 34.")])
    assert "None accepted yet." in empty_grounding


def test_the_parse_refuses_answers_that_are_not_the_contracted_shape() -> None:
    """Verify finding parsing accepts valid arrays and rejects malformed or oversized fields."""
    from app.capabilities.knowledge.jobs import MalformedAnswerError, parse_findings

    good = (
        '{"items": [{"summary": "Mira: 34 vs. 37", "detail": "Die Kapitel widersprechen sich."}]}'
    )
    [finding] = parse_findings(good)
    assert finding.summary == "Mira: 34 vs. 37"
    assert finding.detail == "Die Kapitel widersprechen sich."

    [bare] = parse_findings('{"items": [{"summary": "Nur eine Zeile"}]}')  # detail is nullable
    assert bare.detail is None

    assert parse_findings('{"items": []}') == []  # empty is a valid answer

    with pytest.raises(MalformedAnswerError) as not_json:
        parse_findings("REJECTED ANSWER MARKER — aber kein JSON.")
    assert "REJECTED ANSWER MARKER" not in str(not_json.value)
    with pytest.raises(MalformedAnswerError):
        parse_findings('{"summary": "Mira"}')  # no items array
    with pytest.raises(MalformedAnswerError):
        parse_findings('[{"summary": "Mira"}]')  # a bare array: not a legal root
    with pytest.raises(MalformedAnswerError):
        parse_findings('{"items": [{"detail": "ohne summary"}]}')  # no summary
    with pytest.raises(MalformedAnswerError):
        parse_findings('{"items": [{"summary": "   "}]}')  # blank is no summary
    with pytest.raises(MalformedAnswerError):
        parse_findings('{"items": ["Mira"]}')  # a string, not an object
    with pytest.raises(MalformedAnswerError):
        parse_findings('{"items": [{"summary": "Mira", "detail": 5}]}')  # detail: a string

    # The summary column is String(200): a summary of exactly that width
    # parses, and a longer one is refused on the contract path — not by the
    # database, whose verdict would arrive as a DataError after the fact.
    [widest] = parse_findings(f'{{"items": [{{"summary": "{"S" * 200}"}}]}}')
    assert widest.summary == "S" * 200
    with pytest.raises(MalformedAnswerError) as refused:
        parse_findings(f'{{"items": [{{"summary": "{"S" * 201}"}}]}}')
    # The refusal carries the summary's true length, the way the entity
    # parse's does: the repr clips the shown item, so the count is what
    # keeps an over-long summary diagnosable.
    assert "an item's summary is 201 characters" in str(refused.value)
    assert "S" * 20 not in str(refused.value)


def test_an_answer_without_quotes_files_its_finding() -> None:
    """No ``quotes`` key: the finding files with no evidence offered."""
    from app.capabilities.knowledge.jobs import parse_findings

    [finding] = parse_findings('{"items": [{"summary": "Mira: 34 vs. 37", "detail": "x"}]}')
    assert finding.quotes == () and finding.dropped_quotes == 0


def test_a_malformed_quote_is_dropped_and_counted_not_the_finding() -> None:
    """A blank, a non-string and an over-long quote drop themselves — the
    finding keeps its valid quote and carries the drop count."""
    from app.capabilities.knowledge.jobs import parse_findings

    answer = dumps(
        {
            "items": [
                {
                    "summary": "S",
                    "detail": None,
                    "quotes": [
                        {"quote": ""},
                        {"quote": 5},
                        {"quote": "x" * 2_001},
                        {"quote": "Mira ist 34"},
                    ],
                }
            ]
        }
    )
    [finding] = parse_findings(answer)
    assert finding.quotes == ("Mira ist 34",) and finding.dropped_quotes == 3


def test_quotes_that_are_not_a_list_offer_no_evidence() -> None:
    """A ``quotes`` value of any other shape offers no evidence and counts
    nothing — the finding files bare."""
    from app.capabilities.knowledge.jobs import parse_findings

    [finding] = parse_findings('{"items": [{"summary": "S", "detail": null, "quotes": "Mira"}]}')
    assert finding.quotes == () and finding.dropped_quotes == 0


def test_an_identical_quote_twice_is_one_quote() -> None:
    """A repeated identical offer adds no information: the first occurrence
    is the quote — the repeat is neither a drop nor a second span, compared
    as-is, no folding."""
    from app.capabilities.knowledge.jobs import parse_findings

    answer = dumps(
        {
            "items": [
                {
                    "summary": "S",
                    "detail": None,
                    "quotes": [{"quote": "Mira ist 34"}, {"quote": "Mira ist 34"}],
                }
            ]
        }
    )
    [finding] = parse_findings(answer)
    assert finding.quotes == ("Mira ist 34",) and finding.dropped_quotes == 0


async def test_the_check_enqueues_a_job_and_refuses_what_is_not_the_callers() -> None:
    """Verify only an owned novel can enqueue a check or expose its findings."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)

        # The request only enqueued: the row sits queued until the lane claims it.
        status = await client.get(f"/api/jobs/{job_id}")
        assert status.status_code == 200
        assert status.json()["status"] == "queued"
        assert status.json()["kind"] == "check-consistency"

        unknown = await client.post(
            "/api/knowledge/consistency/00000000-0000-0000-0000-0000000000ff"
        )
        assert unknown.status_code == 404

    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign = Novel(user_id=OTHER_USER, title="Fremder Roman")
        session.add(foreign)
        await session.commit()

    async with _client() as client:
        foreign_response = await client.post(f"/api/knowledge/consistency/{foreign.id}")
        assert foreign_response.status_code == 404
        foreign_findings = await client.get(f"/api/knowledge/novels/{foreign.id}/findings")
        assert foreign_findings.status_code == 404

    async with Session() as session:
        enqueued = await session.scalar(text("SELECT count(*) FROM jobs"))
    assert enqueued == 1  # the refusals enqueued nothing


async def test_the_worker_files_one_pending_finding_per_contradiction() -> None:
    """Verify a completed check records progress, a pending finding, and its audit together."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)

        assert await _run_lane_once() is True

        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "done"
        assert done["progress"] == 100
        _assert_consistency_outcome(
            done["result"], novel_id, CONTRADICTING_BODIES, findings=1, calls=1
        )
        assert done["error"] is None

        findings = await _pending_findings(client, novel_id)
        assert len(findings) == 1
        [finding] = findings
        assert finding["novel_id"] == novel_id
        assert finding["summary"] == "Mira: 34 vs. 37"
        assert finding["detail"] == '"Mira ist 34" vs. "Mira ist 37"'
        assert finding["status"] == "pending"

        # The anonymous bucket (plan section 3.4): task, provider kind, model,
        # tokens and status counts; the run row keeps the run/prompt links.
        async with Session() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT task_key, provider_kind, model, calls, errors, input_tokens,"
                        " output_tokens, cost_usd, priced_calls FROM llm_usage_daily"
                    )
                )
            ).one()
        assert row.task_key == "knowledge.check-consistency"
        assert row.provider_kind == "fake"
        assert row.model == "fake"
        assert row.input_tokens > 0
        assert row.output_tokens > 0
        assert (row.calls, row.errors) == (1, 0)
        # The fake kind is free by the truth table (design D4): 0.0, not unknown.
        assert row.cost_usd == 0.0
        assert row.priced_calls == 1
        [(stored_prompt_key,)] = rows("SELECT prompt_key FROM analysis_runs")
        assert stored_prompt_key == "knowledge.check-consistency"


async def test_a_check_records_its_run_its_input_versions_and_its_audit_links() -> None:
    """The check writes the run row, its input links and the audit's links.

    One job, one run: the run names the job that drove it, the prompt key it
    asked under and the three fingerprints (prompt, schema, configuration) at
    64 hex characters each; `run_sources` carries one link per read scene; the
    audit row names the job, the run and the prompt key (design §9.2)."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True

    [run_row] = rows(
        "SELECT id, job_id, provider_kind, prompt_key, prompt_version, schema_version,"
        " model_config_hash, model_revision FROM analysis_runs"
    )
    _run_id, run_job, kind, prompt_key = run_row[:4]
    prompt_version, schema_version, config_hash, revision = run_row[4:]
    assert str(run_job) == job_id and kind == "fake" and prompt_key == "knowledge.check-consistency"
    assert revision is None
    assert all(len(value) == 64 for value in (prompt_version, schema_version, config_hash))
    assert rows("SELECT count(*) FROM run_sources") == [(2,)]
    assert rows(
        "SELECT task_key, provider_kind, model, calls, errors FROM llm_usage_daily"
        " WHERE task_key = 'knowledge.check-consistency'"
    ) == [("knowledge.check-consistency", "fake", "fake", 1, 0)]


async def test_the_finding_read_carries_its_run() -> None:
    """The findings read answers the run's id — the value the database holds."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        findings = await _pending_findings(client, novel_id)
    [finding] = findings
    [(stored_run_id,)] = rows("SELECT run_id FROM consistency_findings")
    assert finding["run_id"] == str(stored_run_id)


async def test_a_finding_filed_before_the_wave_reads_a_null_run() -> None:
    """Spec §10.3's legacy marker: a row filed before the wave keeps its
    ``run_id`` NULL — nothing is backfilled, and the read names the absence
    with an empty evidence list, the composed shape of no evidence."""
    from app.kernel.contracts.models import ConsistencyFinding

    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Vor der Welle")
        session.add(novel)
        await session.flush()
        session.add(
            ConsistencyFinding(
                user_id=LOCAL_USER_ID,
                novel_id=novel.id,
                summary="Die alte Inkonsistenz",
                status="pending",
            )
        )
        await session.commit()
        novel_id = str(novel.id)

    findings = []
    async with _client() as client:
        findings = await _pending_findings(client, novel_id)
    [finding] = findings
    assert finding["summary"] == "Die alte Inkonsistenz"
    assert finding["run_id"] is None
    assert finding["evidence"] == []


async def test_a_rerun_after_a_dead_outcome_write_makes_one_run_and_one_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The terminal commit landed, the lane's outcome write died: the re-run
    finds the run, returns its outcome, and makes no second provider pass
    (design §9.1) — one run, one call, one finding set."""

    provider = _ScriptedProvider((_findings_json("Mira: 34 vs. 37"),))
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True

    # The handler's commit landed; the lane's outcome write died. Requeue the
    # row the way the stale sweep would and run the lane again.
    async with Session() as session:
        await session.execute(
            text("UPDATE jobs SET status = 'queued', result = NULL WHERE id = :id"),
            {"id": UUID(job_id)},
        )
        await session.commit()

    assert await _run_lane_once() is True
    assert len(provider.requests) == 1
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    assert rows("SELECT count(*) FROM consistency_findings") == [(1,)]
    async with _client() as client:
        done = (await client.get(f"/api/jobs/{job_id}")).json()
    _assert_consistency_outcome(done["result"], novel_id, CONTRADICTING_BODIES, findings=1, calls=1)


async def test_a_malformed_first_pass_is_a_recorded_error_beside_the_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each pass audits its own outcome (contract 2.1, design section 8):
    the malformed first pass is a recorded `extraction-failed` error, the
    good retry beside it — the run's usage record reads errors=1."""
    provider = _ScriptedProvider(("kein JSON", _findings_json("Mira: 34 vs. 37")))
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        run_id = done["result"]["run_id"]
        detail = await client.get(f"/api/knowledge/runs/{run_id}")
    assert done["status"] == "done"
    assert done["result"]["findings"] == 1
    assert rows("SELECT calls, errors FROM llm_usage_daily") == [(2, 1)]
    assert [request.max_tokens for request in provider.requests] == [4_096, 4_096]
    assert detail.json()["usage"]["calls"] == 2
    assert detail.json()["usage"]["errors"] == 1


async def test_an_agreeing_novel_checks_to_an_empty_queue() -> None:
    """Verify consistent chapters complete successfully without pending findings."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, AGREEING_BODIES)
        job_id = await _enqueue_check(client, novel_id)

        assert await _run_lane_once() is True

        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "done"
        _assert_consistency_outcome(done["result"], novel_id, AGREEING_BODIES, findings=0, calls=1)
        assert await _pending_findings(client, novel_id) == []


async def test_a_novel_without_chapters_checks_to_an_empty_queue() -> None:
    """Verify a novel with no chapters completes with zero findings."""
    # No chapters is no contradiction: the check is a done job with an honest
    # zero, not a failure — the empty array is a valid answer.
    async with _client() as client:
        novel = await client.post("/api/writing/novels", json={"title": "Leer"})
        novel_id = novel.json()["id"]
        job_id = await _enqueue_check(client, novel_id)

        assert await _run_lane_once() is True

        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "done"
        _assert_consistency_outcome(done["result"], novel_id, (), findings=0, calls=0)
        assert await _pending_findings(client, novel_id) == []


async def test_an_empty_novel_without_a_request_digest_saves_a_zero_call_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ())
        preview = await _consistency_preview(client, novel_id)
        assert (preview["planned_calls"], preview["max_calls"]) == (0, 0)
        refused = await client.post(
            f"/api/knowledge/consistency/{novel_id}",
            json={"plan_digest": "another-plan"},
        )
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "proposal-stale"
        assert rows("SELECT count(*) FROM jobs") == [(0,)]

        job_id = await _enqueue_check(client, novel_id, send_digest=False)
        assert rows("SELECT payload FROM jobs") == [
            (
                {
                    "novel_id": novel_id,
                    "planned_calls": 0,
                    "plan_digest": preview["plan_digest"],
                },
            )
        ]
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "done"
        _assert_consistency_outcome(done["result"], novel_id, (), findings=0, calls=0)

    assert provider.requests == []
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    assert rows("SELECT count(*) FROM run_sources") == [(0,)]
    assert rows("SELECT count(*) FROM llm_usage_daily") == [(0,)]


async def test_an_empty_novels_saved_plan_never_authorizes_later_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ())
        job_id = await _enqueue_check(client, novel_id, send_digest=False)
        original = rows("SELECT payload FROM jobs")
        chapter = await client.post(
            f"/api/writing/novels/{novel_id}/chapters",
            json={"title": "Ankunft"},
        )
        assert chapter.status_code == 201, chapter.text
        scene = await client.post(
            f"/api/writing/chapters/{chapter.json()['id']}/scenes",
            json={"body": AGREEING_BODIES[0]},
        )
        assert scene.status_code == 201, scene.text
        assert (await _consistency_preview(client, novel_id))["planned_calls"] == 1

        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        assert done["status"] == "failed"
        assert done["error"] == STALE_PLAN_REASON
        assert await _run_lane_once() is False

    assert provider.requests == []
    assert rows("SELECT payload FROM jobs") == original
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT count(*) FROM llm_usage_daily") == [(0,)]


async def test_a_malformed_answer_fails_the_job_but_books_all_four_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify invalid provider output exhausts retries, leaving findings empty,
    a partial failed run, and every provider attempt — four — audited."""

    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(_GarbageProvider())
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)

        # The failure earns exactly one re-run (MAX_ATTEMPTS = 2), then fails.
        assert await _run_lane_once() is True
        assert await _run_lane_once() is True
        assert await _run_lane_once() is False  # nothing queued anymore

        job = (await client.get(f"/api/jobs/{job_id}")).json()
        assert job["status"] == "failed"
        assert job["error"] is not None
        assert "JSON" in job["error"] or "json" in job["error"]
        assert job["result"] is None

    async with Session() as session:
        findings = await session.scalar(text("SELECT count(*) FROM consistency_findings"))
        key_count = await session.scalar(text("SELECT count(*) FROM llm_attempt_keys"))
        distinct_ids = await session.scalar(
            text("SELECT count(DISTINCT attempt_id) FROM llm_attempt_keys")
        )
        runs = await session.scalar(text("SELECT count(*) FROM analysis_runs"))
        bucket = (
            await session.execute(
                text(
                    "SELECT calls, errors, input_tokens_unknown, output_tokens_unknown"
                    " FROM llm_usage_daily WHERE task_key = 'knowledge.check-consistency'"
                )
            )
        ).one()
    assert findings == 0
    assert runs == 1  # the terminal failure writes the partial failed run
    assert key_count == 4
    assert distinct_ids == 4
    assert (bucket.calls, bucket.errors) == (4, 4)
    assert (bucket.input_tokens_unknown, bucket.output_tokens_unknown) == (4, 4)
    [(run_id, outcome)] = rows("SELECT id, outcome FROM analysis_runs")
    chapter_rows = rows(
        "SELECT id, position, title FROM chapters WHERE novel_id = :novel_id ORDER BY position",
        {"novel_id": UUID(novel_id)},
    )
    expected_segments = [
        {
            "chapter_id": str(chapter_id),
            "position": position,
            "title": title,
            "start": 0,
            "end": len(body),
            "call": 0,
        }
        for (chapter_id, position, title), body in zip(
            chapter_rows, CONTRADICTING_BODIES, strict=True
        )
    ]
    assert outcome == {
        "partial": True,
        "failed_call": 0,
        "completed_calls": 0,
        "planned_calls": 1,
        "findings": 0,
        "segments": expected_segments,
        "run_id": str(run_id),
    }
    assert rows("SELECT count(*) FROM run_sources") == [(2,)]
    assert rows("SELECT usage_calls, usage_errors FROM analysis_runs") == [(2, 2)]


async def test_a_rerun_stacks_nothing_and_a_consumed_finding_files_fresh() -> None:
    """The dedupe ruling: only a pending row blocks, and it blocks its own summary.

    A re-run — the outage retry's shape, a second check after the first
    settled — skips a parsed finding whose summary is already pending, so the
    queue answers with one finding. The skip reads only pending rows, which
    is the asymmetry: acknowledge consumes the row, and the same re-run is
    then allowed to file it again — the writer's decision reopens a summary.
    """
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)

        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        # The re-run on the same novel: the same contradiction parsed, its
        # summary already pending — no second row behind the first.
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True

        first = await _pending_findings(client, novel_id)
        assert [finding["summary"] for finding in first] == ["Mira: 34 vs. 37"]

        # The asymmetry's proof: acknowledging consumes the row, so the
        # re-run files the same summary fresh — a new pending row, not the
        # consumed one back.
        acknowledged = await client.post(f"/api/knowledge/findings/{first[0]['id']}/acknowledge")
        assert acknowledged.status_code == 200

        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True

        after = await _pending_findings(client, novel_id)
        assert [finding["summary"] for finding in after] == ["Mira: 34 vs. 37"]
        assert first[0]["id"] not in [finding["id"] for finding in after]  # fresh, not resurrected
        consumed = (
            await client.get(f"/api/knowledge/novels/{novel_id}/findings?status=acknowledged")
        ).json()
        assert [row["id"] for row in consumed] == [first[0]["id"]]


async def test_acknowledge_and_dismiss_consume_exactly_once() -> None:
    """Verify either review verdict consumes a finding and repeated verdicts return HTTP 409."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, TWO_NAMES_BODIES)
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True

        findings = await _pending_findings(client, novel_id)
        assert [finding["summary"] for finding in findings] == [
            "Mira: 34 vs. 37",
            "Tom: 30 vs. 33",
        ]

        acknowledged = await client.post(f"/api/knowledge/findings/{findings[0]['id']}/acknowledge")
        assert acknowledged.status_code == 200
        assert acknowledged.json()["status"] == "acknowledged"

        dismissed = await client.post(f"/api/knowledge/findings/{findings[1]['id']}/dismiss")
        assert dismissed.status_code == 200
        assert dismissed.json()["status"] == "dismissed"

        # Review is exactly-once: every second verdict on a consumed row is a 409,
        # whichever way the first one went.
        for path in (
            f"/api/knowledge/findings/{findings[0]['id']}/acknowledge",
            f"/api/knowledge/findings/{findings[0]['id']}/dismiss",
            f"/api/knowledge/findings/{findings[1]['id']}/dismiss",
            f"/api/knowledge/findings/{findings[1]['id']}/acknowledge",
        ):
            second = await client.post(path)
            assert second.status_code == 409

        assert await _pending_findings(client, novel_id) == []
        listed_acknowledged = (
            await client.get(f"/api/knowledge/novels/{novel_id}/findings?status=acknowledged")
        ).json()
        listed_dismissed = (
            await client.get(f"/api/knowledge/novels/{novel_id}/findings?status=dismissed")
        ).json()
        assert [row["id"] for row in listed_acknowledged] == [findings[0]["id"]]
        assert [row["id"] for row in listed_dismissed] == [findings[1]["id"]]


async def test_two_concurrent_acknowledges_leave_one_winner() -> None:
    """Verify concurrent acknowledgements yield one success and one conflict."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        [finding] = await _pending_findings(client, novel_id)
        acknowledge_path = f"/api/knowledge/findings/{finding['id']}/acknowledge"

    async def _acknowledge() -> Response:
        """Submit an acknowledgement using an independent client for the concurrency test."""
        async with _client() as own:
            return await own.post(acknowledge_path)

    # Two requests in flight at once: the row-level transition must serialize
    # them — one winner, one 409, one consumed row.
    first, second = await asyncio.gather(_acknowledge(), _acknowledge())
    assert sorted([first.status_code, second.status_code]) == [200, 409]

    async with _client() as client:
        assert await _pending_findings(client, novel_id) == []
        consumed = (
            await client.get(f"/api/knowledge/novels/{novel_id}/findings?status=acknowledged")
        ).json()
    assert len(consumed) == 1


async def test_acknowledge_and_dismiss_race_for_one_finding() -> None:
    """Verify opposing concurrent verdicts consume one finding exactly once."""
    # The stronger race: both verdicts on the same row at once. Whichever
    # wins, the row is consumed exactly once — the loser reads a consumed
    # status under the winner's commit, not a second verdict's ground.
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        [finding] = await _pending_findings(client, novel_id)
        acknowledge = f"/api/knowledge/findings/{finding['id']}/acknowledge"
        dismiss = f"/api/knowledge/findings/{finding['id']}/dismiss"

    async def _post(path: str) -> Response:
        """Submit one competing review verdict through an independent client."""
        async with _client() as own:
            return await own.post(path)

    winner, loser = await asyncio.gather(_post(acknowledge), _post(dismiss))
    assert sorted([winner.status_code, loser.status_code]) == [200, 409]

    async with _client() as client:
        assert await _pending_findings(client, novel_id) == []
        acknowledged = (
            await client.get(f"/api/knowledge/novels/{novel_id}/findings?status=acknowledged")
        ).json()
        dismissed = (
            await client.get(f"/api/knowledge/novels/{novel_id}/findings?status=dismissed")
        ).json()
    # Exactly one verdict landed; which one is the race's, not the contract's.
    assert len(acknowledged) + len(dismissed) == 1


async def test_another_users_finding_cannot_be_reviewed() -> None:
    """Verify foreign and nonexistent findings return HTTP 404 without changing rows."""
    from app.kernel.contracts.models import ConsistencyFinding

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True  # my rows exist: scoping must not blur

    await seed_user(OTHER_USER)
    async with Session() as session:
        novel = Novel(user_id=OTHER_USER, title="Fremder Roman")
        session.add(novel)
        await session.flush()
        theirs = ConsistencyFinding(
            user_id=OTHER_USER,
            novel_id=novel.id,
            summary="Mira: 34 vs. 37",
            status="pending",
        )
        session.add(theirs)
        await session.commit()

    async with _client() as client:
        for path in (
            f"/api/knowledge/findings/{theirs.id}/acknowledge",
            f"/api/knowledge/findings/{theirs.id}/dismiss",
        ):
            response = await client.post(path)
            assert response.status_code == 404

        unknown = await client.post(
            "/api/knowledge/findings/00000000-0000-0000-0000-0000000000ff/acknowledge"
        )
        assert unknown.status_code == 404

    async with Session() as session:
        row = await session.get(ConsistencyFinding, theirs.id)
    assert row is not None
    assert row.status == "pending"  # the refusals consumed nothing


class _ScriptedProvider:
    """A provider that answers each call from a script and records the prompt."""

    def __init__(self, answers: tuple[str, ...]) -> None:
        self.answers = list(answers)
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the provider that reads its answers from a script."""
        return "scripted"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Record the request and answer with the next scripted finding array."""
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
        """Answer with an empty finding array on odd calls and raise on even calls."""
        self.calls += 1
        self.requests.append(request)
        if self.calls % 2 == 0:
            raise RuntimeError("provider failed on the second call")
        yield Delta(text='{"items": []}')
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


def _findings_json(*summaries: str) -> str:
    """A provider answer carrying one finding per summary, at the object root."""
    return dumps(
        {"items": [{"summary": summary, "detail": "34 gegen 37"} for summary in summaries]}
    )


class _MidrunSaveProvider:
    """A provider whose first answer saves a novel-scope override first.

    The save rides its own session and its own transaction — exactly what a
    concurrent tab saving an override looks like to the lane: it lands
    between the first group's render and the second's."""

    def __init__(self, answers: tuple[str, ...], novel_id: UUID) -> None:
        self.answers = list(answers)
        self.novel_id = novel_id
        self.requests: list[CompletionRequest] = []
        self.saved = False

    def describe(self) -> str:
        """Identify the provider that saves an override mid-run."""
        return "scripted"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Record the request; before the first answer, save the override."""
        from app.kernel.prompts.models import PromptTemplateRepository

        self.requests.append(request)
        if not self.saved:
            self.saved = True
            async with Session() as session:
                await PromptTemplateRepository(session, LOCAL_USER_ID).save(
                    CONSISTENCY_KEY,
                    "Midrun override {{ purpose_line }} {{ grounding }} {{ chapters }}",
                    self.novel_id,
                )
                await session.commit()
        yield Delta(text=self.answers.pop(0))
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


async def test_a_novel_beyond_the_profile_budget_is_checked_in_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two chapters beyond the profile budget split into four calls and merge."""
    bodies = ("x" * 12_000, "y" * 12_000)
    provider = _ScriptedProvider(
        (
            _findings_json("Mira altert"),
            _findings_json(),
            _findings_json("Tom altert"),
            _findings_json(),
        )
    )
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies)
        job_id = await _enqueue_check(client, novel_id)
        await _confirm_consistency_plan(job_id, novel_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        findings = await _pending_findings(client, novel_id)

    assert len(provider.requests) == 4
    assert done["status"] == "done"
    _assert_consistency_outcome(done["result"], novel_id, bodies, findings=2, calls=4)
    assert [finding["summary"] for finding in findings] == ["Mira altert", "Tom altert"]


async def test_the_same_summary_from_two_calls_is_filed_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A contradiction both calls report is one card, not two."""
    bodies = ("x" * 11_000, "y" * 11_000)
    provider = _ScriptedProvider((_findings_json("Mira altert"), _findings_json("Mira altert")))
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies)
        job_id = await _enqueue_check(client, novel_id)
        await _confirm_consistency_plan(job_id, novel_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        findings = await _pending_findings(client, novel_id)

    _assert_consistency_outcome(done["result"], novel_id, bodies, findings=1, calls=2)
    assert len(findings) == 1


async def test_an_oversized_chapter_is_checked_across_calls_not_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A chapter over the old bound is covered across calls, its marker reaching the provider."""
    bodies = ("x" * 20_000 + "MARKER-CHECK", "Mira ist 34.")
    marker = "MARKER-CHECK"
    provider = _ScriptedProvider((_findings_json(), _findings_json("Mira altert")))
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies)
        job_id = await _enqueue_check(client, novel_id)
        await _confirm_consistency_plan(job_id, novel_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    assert len(provider.requests) == 2
    assert marker in provider.requests[-1].messages[0].content
    assert marker not in provider.requests[0].messages[0].content
    _assert_consistency_outcome(done["result"], novel_id, bodies, findings=1, calls=2)


async def test_a_marker_behind_the_old_bound_reaches_the_consistency_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A marker after 20 000 characters reaches the provider in the later slice."""
    marker = "MARKER-BEYOND-THE-OLD-BOUND"
    bodies = ("Anfang. " + "x" * 20_000 + marker, "Mira ist 34.")
    provider = _ScriptedProvider((_findings_json(), _findings_json()))
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies)
        job_id = await _enqueue_check(client, novel_id)
        await _confirm_consistency_plan(job_id, novel_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    assert marker in provider.requests[-1].messages[0].content
    assert marker not in provider.requests[0].messages[0].content
    _assert_consistency_outcome(done["result"], novel_id, bodies, findings=0, calls=2)


async def test_a_novel_of_only_long_chapters_makes_calls_and_covers_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Long chapters are never skipped: every slice is read and covered gap-free."""
    bodies = ("x" * 20_001, "y" * 20_001)
    provider = _ScriptedProvider(
        (_findings_json(), _findings_json(), _findings_json(), _findings_json())
    )
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies)
        job_id = await _enqueue_check(client, novel_id)
        await _confirm_consistency_plan(job_id, novel_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    assert len(provider.requests) == 4
    assert done["status"] == "done"
    _assert_consistency_outcome(done["result"], novel_id, bodies, findings=0, calls=4)
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    assert rows("SELECT count(*) FROM run_sources") == [(2,)]
    assert rows("SELECT calls FROM llm_usage_daily") == [(4,)]


async def test_a_novel_of_only_long_chapters_leaves_one_run_and_no_missing_slices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No chapter is skipped or duplicated: the one run references both scenes."""
    bodies = ("x" * 20_001, "y" * 20_001)
    provider = _ScriptedProvider(
        (_findings_json(), _findings_json(), _findings_json(), _findings_json())
    )
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies)
        job_id = await _enqueue_check(client, novel_id)
        await _confirm_consistency_plan(job_id, novel_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    assert done["status"] == "done"
    segments = _assert_consistency_outcome(done["result"], novel_id, bodies, findings=0, calls=4)
    assert len(segments) == 4
    chapter_ids = [
        str(row[0])
        for row in rows(
            "SELECT id FROM chapters WHERE novel_id = :novel_id",
            {"novel_id": UUID(novel_id)},
        )
    ]
    assert len(chapter_ids) == 2
    for chapter_id in chapter_ids:
        assert sum(1 for segment in segments if segment["chapter_id"] == chapter_id) == 2
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    assert rows("SELECT count(*) FROM run_sources") == [(2,)]
    assert rows("SELECT calls FROM llm_usage_daily") == [(4,)]


async def test_a_terminal_second_call_failure_writes_a_partial_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The retry's second attempt failing leaves one partial failed run, no findings."""
    bodies = ("x" * 11_000, "y" * 11_000)
    provider = _FailingSecondCallProvider()
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies)
        job_id = await _enqueue_check(client, novel_id)
        await _confirm_consistency_plan(job_id, novel_id, resolved)
        assert await _run_lane_once() is True
        assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
        assert await _run_lane_once() is True
        job = (await client.get(f"/api/jobs/{job_id}")).json()

    assert job["status"] == "failed"
    assert job["result"] is None
    assert rows("SELECT count(*) FROM consistency_findings") == [(0,)]
    assert rows("SELECT count(*) FROM evidence_spans") == [(0,)]
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    assert rows("SELECT count(*) FROM run_sources") == [(2,)]
    assert rows("SELECT count(*) FROM source_versions") == [(2,)]
    [(run_id, outcome)] = rows("SELECT id, outcome FROM analysis_runs")
    assert set(outcome) == {
        "partial",
        "failed_call",
        "completed_calls",
        "planned_calls",
        "findings",
        "segments",
        "run_id",
    }
    assert outcome["run_id"] == str(run_id)
    assert outcome["partial"] is True
    assert outcome["failed_call"] == 1
    assert outcome["completed_calls"] == 1
    assert outcome["planned_calls"] == 2
    assert outcome["findings"] == 0
    _assert_consistency_coverage({"calls": 2, "segments": outcome["segments"]}, novel_id, bodies)
    assert rows("SELECT usage_calls, usage_errors FROM analysis_runs") == [(2, 1)]


async def test_a_progress_report_failure_is_not_recorded_as_a_partial_call_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing report after the last completed call is not a provider failure.

    Progress is advisory; its failure must not write a partial run that names
    a completed call as failed.
    """
    from app.kernel.jobs.worker import Worker

    bodies = ("x" * 11_000, "y" * 11_000)
    provider = _ScriptedProvider((_findings_json(),) * 4)
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async def failing_report(self: Worker, job: object, value: int) -> None:
        if value == 100:
            raise RuntimeError("progress write failed")

    monkeypatch.setattr(Worker, "_report_progress", failing_report)

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies)
        job_id = await _enqueue_check(client, novel_id)
        await _confirm_consistency_plan(job_id, novel_id, resolved)
        assert await _run_lane_once() is True
        assert await _run_lane_once() is True
        job = (await client.get(f"/api/jobs/{job_id}")).json()

    assert job["status"] == "failed"
    assert job["result"] is None
    assert job["error"] == "RuntimeError"
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT count(*) FROM consistency_findings") == [(0,)]


async def test_a_stale_digest_refuses_multi_call_consistency_before_any_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A multi-call payload whose digest differs fails deterministically, zero calls."""
    from app.kernel.jobs import Job

    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ("x" * 11_000, "y" * 11_000))
        job_id = await _enqueue_check(client, novel_id)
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
    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider",
        _resolving(
            provider,
            context_window=2048,
            max_output_tokens=2048,
            resolved_output_tokens=2048,
        ),
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, AGREEING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        job = (await client.get(f"/api/jobs/{job_id}")).json()

    assert job["status"] == "failed"
    assert "context window" in (job["error"] or "")
    assert provider.requests == []
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT count(*) FROM llm_usage_daily") == [(0,)]


async def test_an_override_saved_midrun_moves_neither_the_prompts_nor_the_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One run, one prompt snapshot: the override a concurrent save lands
    between the groups moves neither the sent prompts nor the recorded
    ``prompt_version``. Two identical chapters pack into two groups whose
    renders differ by nothing but the snapshot's source — so byte-identical
    prompts are the pin (design §9.3: the fingerprint is the recorded
    prompt's identity, and the renders read the same snapshot it hashed)."""
    from app.kernel.prompts import prompt_fingerprint, prompt_sources

    async with _client() as client:
        novel = await client.post("/api/writing/novels", json={"title": "Zwei gleiche"})
        novel_id = novel.json()["id"]
        # Two chapters over half the profile budget: two calls, and — same
        # title, same body — two renders that differ by nothing but the prompt source.
        for _ in range(2):
            chapter = await client.post(
                f"/api/writing/novels/{novel_id}/chapters", json={"title": "Gleich"}
            )
            await client.post(
                f"/api/writing/chapters/{chapter.json()['id']}/scenes",
                json={"body": "x" * 11_000},
            )

    # The chain before the run: the handler must fingerprint and render
    # exactly these sources, whatever lands mid-run.
    async with Session() as session:
        snapshot = await prompt_sources(session, LOCAL_USER_ID, CONSISTENCY_KEY, UUID(novel_id))
        pre_version = await prompt_fingerprint(
            session, LOCAL_USER_ID, CONSISTENCY_KEY, UUID(novel_id), sources=snapshot
        )

    provider = _MidrunSaveProvider(
        (_findings_json("Mira altert"), _findings_json("Tom altert")), UUID(novel_id)
    )
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        job_id = await _enqueue_check(client, novel_id)
        await _confirm_consistency_plan(job_id, novel_id, resolved)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    assert done["status"] == "done"
    assert len(provider.requests) == 2
    first = provider.requests[0].messages[0].content
    second = provider.requests[1].messages[0].content
    # (a) Both groups rendered the snapshot's source: byte-identical prompts,
    # the override's ink in neither.
    assert first == second
    assert "Midrun override" not in first
    assert "Midrun override" not in second
    # (b) The recorded version is the pre-save snapshot's fingerprint — it did
    # not move, although the chain under it did.
    [(stored_version,)] = rows("SELECT prompt_version FROM analysis_runs")
    assert stored_version == pre_version
    async with Session() as session:
        current = await prompt_fingerprint(session, LOCAL_USER_ID, CONSISTENCY_KEY, UUID(novel_id))
    assert current != pre_version  # the chain moved; the snapshot held the version


async def test_enqueueing_a_consistency_check_without_a_provider_answers_409(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The check's enqueue refuses before the lane, like the extraction's."""
    import app.kernel.llm.resolution as resolution

    async def missing(session: AsyncSession, user_id: UUID, task_key: str) -> None:
        return None

    monkeypatch.setattr(resolution, "resolve_provider", missing)
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, AGREEING_BODIES)
        response = await client.post(f"/api/knowledge/consistency/{novel_id}")

    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "llm-not-configured"}
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM jobs")) == 0


async def test_a_consistency_runner_without_a_provider_fails_the_job_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The runner's own check is the race guard: a job whose provider vanished
    ends failed, and its recorded failure carries the code the lane renders."""

    async def missing(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
        raise NotConfiguredError(ErrorCode.LLM_NOT_CONFIGURED)

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, AGREEING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        monkeypatch.setattr("app.capabilities.knowledge.consistency.require_provider", missing)
        assert await _run_lane_once() is True
        assert await _run_lane_once() is True
        job = (await client.get(f"/api/jobs/{job_id}")).json()

    assert job["status"] == "failed"
    assert job["error"] == "llm-not-configured"
    assert job["result"] is None


async def test_enqueueing_a_consistency_check_whose_key_is_lost_answers_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The check's pre-check resolves a row whose key is gone: the named 503,
    and still no job lands."""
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
            "knowledge.check-consistency", profile.id
        )
        await session.commit()

    def lost_key(profile_id: UUID, column: str) -> str:
        raise KeyUnavailableError(f"the key of provider {profile_id}")

    monkeypatch.setattr(resolution, "load_key", lost_key)
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, AGREEING_BODIES)
        response = await client.post(f"/api/knowledge/consistency/{novel_id}")

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "key-unavailable"
    async with Session() as session:
        assert await session.scalar(text("SELECT count(*) FROM jobs")) == 0


async def test_a_malformed_quote_drops_only_itself_in_the_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The job-level counterpart of the parse pin: three malformed quotes
    drop themselves, the valid one writes its span, the finding files."""

    answer = dumps(
        {
            "items": [
                {
                    "summary": "Mira: 34 vs. 37",
                    "detail": "34 gegen 37",
                    "quotes": [
                        {"quote": ""},
                        {"quote": 5},
                        {"quote": "x" * 2_001},
                        {"quote": "Mira ist 34"},
                    ],
                }
            ]
        }
    )
    provider = _ScriptedProvider((answer,))
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        findings = await _pending_findings(client, novel_id)

    assert done["status"] == "done"
    _assert_consistency_outcome(
        done["result"],
        novel_id,
        CONTRADICTING_BODIES,
        findings=1,
        calls=1,
        unresolved_quotes=3,
    )
    assert len(findings) == 1
    # The valid quote is the one span the run wrote, on the scene that carries it.
    assert rows("SELECT count(*) FROM evidence_spans") == [(1,)]
    [(quote,)] = rows("SELECT quote FROM evidence_spans")
    assert quote == "Mira ist 34"


async def test_the_outcome_carries_the_run_and_both_quote_counters() -> None:
    """The first resolving run: the outcome names its run row and reads both
    counters at zero — every quote became evidence."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        findings = await _pending_findings(client, novel_id)

    assert done["status"] == "done"
    _assert_consistency_outcome(done["result"], novel_id, CONTRADICTING_BODIES, findings=1, calls=1)
    assert len(findings) == 1
    assert rows("SELECT count(*) FROM evidence_spans") == [(2,)]


async def test_the_outcome_counts_deduplicated_quotes_separately() -> None:
    """A second click on a pending finding: nothing filed, nothing spanned,
    and its quotes read as both unresolved (no evidence made) and
    deduplicated (the summary the dedup skipped)."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        findings = await _pending_findings(client, novel_id)

    assert done["result"]["findings"] == 0
    assert done["result"]["unresolved_quotes"] == 2
    assert done["result"]["deduplicated_quotes"] == 2
    assert [finding["summary"] for finding in findings] == ["Mira: 34 vs. 37"]
    assert rows("SELECT count(*) FROM consistency_findings") == [(1,)]
    assert rows("SELECT count(*) FROM evidence_spans") == [(2,)]


async def test_a_skipped_summary_writes_no_span() -> None:
    """The DB truth behind the counters: the second click on the same summary
    leaves ``evidence_spans`` and ``finding_evidence`` at their counts."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        before_spans = rows("SELECT count(*) FROM evidence_spans")
        before_links = rows("SELECT count(*) FROM finding_evidence")
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        after_spans = rows("SELECT count(*) FROM evidence_spans")
        after_links = rows("SELECT count(*) FROM finding_evidence")
    assert after_spans == before_spans == [(2,)]
    assert after_links == before_links == [(2,)]


_PRE_WAVE_CONSISTENCY_TEMPLATE = (
    "{{ purpose_line }}\n"
    "\n"
    "Read the chapters below as one story and find where the text contradicts "
    "itself: an age that changes between chapters, a date or a timeline that "
    "cannot hold, a name that drifts, a fact stated one way and later another. "
    "For each contradiction write a short summary and a detail that quotes the "
    'readings that disagree. Answer with a JSON object containing an "items" '
    'array of objects {"summary": '
    'string, "detail": string} and nothing else: no prose around it, no '
    'commentary. Answer with {"items": []} when the chapters agree.\n'
    "\n"
    "The story's accepted entities, as grounding:\n"
    "{{ grounding }}\n"
    "\n"
    "{{ chapters }}\n"
)


async def test_an_old_override_answer_still_files_its_finding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real old-override proof: a pre-wave override — purpose line,
    grounding and marked chapters kept, no quotes ask — plus a scripted
    answer without ``quotes`` still files its finding, bare, and fails
    nothing."""
    from app.kernel.prompts.models import PromptTemplateRepository

    provider = _ScriptedProvider(
        (_findings_json("Mira: 34 vs. 37"),),  # the old shape: no quotes key
    )
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            CONSISTENCY_KEY, _PRE_WAVE_CONSISTENCY_TEMPLATE, None
        )
        await session.commit()
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        findings = await _pending_findings(client, novel_id)

    assert done["status"] == "done"
    _assert_consistency_outcome(done["result"], novel_id, CONTRADICTING_BODIES, findings=1, calls=1)
    [finding] = findings
    assert finding["summary"] == "Mira: 34 vs. 37"
    assert finding["evidence"] == []


async def test_create_many_returns_the_rows_it_filed() -> None:
    """The repository answers the rows it wrote, in input order — a summary
    already pending files nothing and the second call answers ``()``."""
    from app.capabilities.knowledge.models import AnalysisRun
    from app.capabilities.knowledge.prompts import ParsedFinding
    from app.capabilities.knowledge.repository import ConsistencyFindingRepository
    from app.kernel.contracts.models import ConsistencyFinding

    async with Session() as session:
        novel = Novel(user_id=LOCAL_USER_ID, title="Buch")
        session.add(novel)
        await session.flush()
        run = AnalysisRun(user_id=LOCAL_USER_ID, analysis=CONSISTENCY_KEY, novel_id=novel.id)
        session.add(run)
        await session.flush()
        repository = ConsistencyFindingRepository(session, LOCAL_USER_ID)
        parsed = [ParsedFinding("Mira: 34 vs. 37", None)]
        filed = await repository.create_many(novel.id, parsed, run_id=run.id)
        again = await repository.create_many(novel.id, parsed, run_id=run.id)
        await session.commit()
    assert len(filed) == 1
    assert isinstance(filed[0], ConsistencyFinding)
    assert filed[0].summary == "Mira: 34 vs. 37"
    assert filed[0].run_id == run.id
    assert again == ()


async def test_the_findings_read_carries_the_run_and_the_evidence() -> None:
    """GET after a check: the run's id, and each quote with its scene, its
    source stamp and its re-check verdict."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        findings = await _pending_findings(client, novel_id)

    [finding] = findings
    [(finding_run_id,)] = rows("SELECT run_id FROM consistency_findings")
    assert finding["run_id"] == str(finding_run_id)
    evidence = evidence_of(finding)
    assert [entry["quote"] for entry in evidence] == ["Mira ist 34", "Mira ist 37"]
    stored = {
        row[0]: (str(row[1]), row[2])
        for row in rows(
            "SELECT es.quote, sv.scene_id, sv.content_hash FROM evidence_spans es"
            " JOIN source_versions sv ON es.source_version_id = sv.id"
        )
    }
    for entry in evidence:
        scene_id, content_hash = stored[entry["quote"]]
        assert entry["resolution"] == "current"
        assert entry["scene_id"] == scene_id
        assert entry["source_hash"] == content_hash
        assert isinstance(entry["prefix"], str) and isinstance(entry["suffix"], str)


async def test_a_deleted_scene_reads_stale_from_the_read_model() -> None:
    """A scene gone: the read answers ``stale`` for its spans while the
    stored column still says ``current`` — the derived verdict writes
    nothing."""
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
    async with Session() as session:
        await session.execute(text("DELETE FROM scenes WHERE body LIKE 'Mira ist 34%'"))
        await session.commit()
    async with _client() as client:
        findings = await _pending_findings(client, novel_id)

    [finding] = findings
    resolutions = {entry["quote"]: entry["resolution"] for entry in evidence_of(finding)}
    assert resolutions["Mira ist 34"] == "stale"
    assert resolutions["Mira ist 37"] == "current"
    stored = dict(rows("SELECT quote, resolution FROM evidence_spans"))
    assert stored["Mira ist 34"] == "current"  # the derived state is the read's, not the row's


async def test_another_users_finding_is_the_scoped_absence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The review test's scoping, over the evidence list: a second user's
    finding — and its own span — are absent from this user's reads. My queue
    answers my finding with exactly my two evidence entries."""
    from app.capabilities.knowledge.models import EvidenceSpan, FindingEvidence
    from app.kernel.contracts.models import ConsistencyFinding

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True

    await seed_user(OTHER_USER)
    async with Session() as session:
        novel = Novel(user_id=OTHER_USER, title="Fremder Roman")
        session.add(novel)
        await session.flush()
        theirs = ConsistencyFinding(
            user_id=OTHER_USER,
            novel_id=novel.id,
            summary="Mira: 34 vs. 37",
            status="pending",
        )
        session.add(theirs)
        await session.flush()
        [(my_version_id,)] = rows("SELECT id FROM source_versions LIMIT 1")
        foreign_span = EvidenceSpan(
            user_id=OTHER_USER,
            source_version_id=my_version_id,
            quote="Die fremde Lesung",
            prefix="",
            suffix="",
            start_n=0,
            end_n=11,
            resolution="current",
        )
        session.add(foreign_span)
        await session.flush()
        session.add(
            FindingEvidence(user_id=OTHER_USER, finding_id=theirs.id, span_id=foreign_span.id)
        )
        await session.commit()

    async with _client() as client:
        mine = await _pending_findings(client, novel_id)

    assert [finding["id"] for finding in mine] != [str(theirs.id)]
    [finding] = mine
    quotes = [entry["quote"] for entry in evidence_of(finding)]
    assert quotes == ["Mira ist 34", "Mira ist 37"]  # my spans, and only mine
    assert "Die fremde Lesung" not in quotes
    # Three spans exist (mine two, theirs one) — the read composed only mine.
    assert rows("SELECT count(*) FROM evidence_spans") == [(3,)]


# --- Pure consistency call planning (finding 14) ----------------------------


def _chapter_spans(
    calls: tuple[tuple[tuple[UUID, int, str, int, int], ...], ...],
    chapter_id: UUID,
) -> list[tuple[int, int]]:
    """The spans one chapter received across all calls, in call order."""
    return [
        (start, end)
        for call in calls
        for entry_chapter, _position, _title, start, end in call
        if entry_chapter == chapter_id
    ]


def test_plan_consistency_calls_covers_every_chapter_gap_free() -> None:
    """Every chapter's prose is fully covered; no chapter is skipped."""
    from app.capabilities.knowledge.consistency import plan_consistency_calls
    from app.kernel.context import input_char_budget

    first, second = uuid4(), uuid4()
    prose = {
        first: "Mira ist 34.\n\n" + "Ein Satz. " * 20,
        second: "Mira ist 37.",
    }
    chapters = [(first, 0, "Ankunft"), (second, 1, "Später")]
    calls = plan_consistency_calls(
        chapters,
        prose,
        context_window=None,
        max_output_tokens=None,
        base_overhead_chars=input_char_budget() - 120,
    )
    assert calls
    assert {entry[0] for call in calls for entry in call} == {first, second}
    for chapter_id in (first, second):
        spans = _chapter_spans(calls, chapter_id)
        assert spans
        assert spans[0][0] == 0
        for previous, current in pairwise(spans):
            assert previous[1] == current[0]
        assert spans[-1][1] == len(prose[chapter_id])
        rebuilt = "".join(prose[chapter_id][start:end] for start, end in spans)
        assert rebuilt == prose[chapter_id]


def test_plan_consistency_calls_packs_two_short_chapters_into_one_call() -> None:
    """Consecutive short chapters share one consistency prompt."""
    from app.capabilities.knowledge.consistency import plan_consistency_calls
    from app.kernel.context import input_char_budget

    first, second = uuid4(), uuid4()
    calls = plan_consistency_calls(
        [(first, 0, "Ankunft"), (second, 1, "Später")],
        {first: "Mira ist 34.", second: "Mira ist 37."},
        context_window=None,
        max_output_tokens=None,
        base_overhead_chars=input_char_budget() - 200,
    )
    assert len(calls) == 1
    assert [entry[0] for entry in calls[0]] == [first, second]


def test_plan_consistency_calls_splits_a_long_chapter_in_reading_order() -> None:
    """A long chapter splits across calls and every entry stays in reading order."""
    from app.capabilities.knowledge.consistency import plan_consistency_calls
    from app.kernel.context import input_char_budget

    first, long_chapter, last = uuid4(), uuid4(), uuid4()
    prose = {
        first: "Mira ist 34.",
        long_chapter: "Absatz eins.\n\n" + "Wort " * 80,
        last: "Mira ist 37.",
    }
    calls = plan_consistency_calls(
        [(first, 0, "Ankunft"), (long_chapter, 1, "Mitte"), (last, 2, "Ende")],
        prose,
        context_window=None,
        max_output_tokens=None,
        base_overhead_chars=input_char_budget() - 120,
    )
    order = {first: 0, long_chapter: 1, last: 2}
    seen_positions = [order[entry[0]] for call in calls for entry in call]
    assert seen_positions == sorted(seen_positions)
    assert len(calls) > 1
    long_spans = _chapter_spans(calls, long_chapter)
    assert len(long_spans) > 1
    assert long_spans[0][0] == 0
    assert long_spans[-1][1] == len(prose[long_chapter])
    for previous, current in pairwise(long_spans):
        assert previous[1] == current[0]


def test_plan_consistency_calls_refuses_a_heading_that_consumes_the_budget() -> None:
    """A heading that leaves no user-text room raises instead of skipping."""
    from app.capabilities.knowledge.consistency import plan_consistency_calls
    from app.kernel.context import BudgetImpossibleError, input_char_budget

    chapter_id = uuid4()
    heading = "Chapter: Ankunft\nText:\nSOURCE: "
    with pytest.raises(BudgetImpossibleError):
        plan_consistency_calls(
            [(chapter_id, 0, "Ankunft")],
            {chapter_id: "Mira ist 34."},
            context_window=None,
            max_output_tokens=None,
            base_overhead_chars=input_char_budget() - len(heading),
        )


async def test_a_committed_partial_run_is_not_returned_as_success_after_requeue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A requeued job whose committed run is partial fails deterministically."""
    from app.capabilities.knowledge.models import AnalysisRun

    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    partial: dict[str, object] = {
        "partial": True,
        "failed_call": 0,
        "completed_calls": 0,
        "planned_calls": 1,
        "findings": 0,
        "segments": [],
        "run_id": "partial-run",
    }
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        async with Session() as session:
            run = AnalysisRun(
                user_id=LOCAL_USER_ID,
                job_id=UUID(job_id),
                novel_id=UUID(novel_id),
                analysis=CONSISTENCY_KEY,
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


async def test_build_consistency_plan_pins_metadata_and_fake_cost() -> None:
    """The plan's public metadata carries the retry frame and fake cost 0.0."""
    provider = _ScriptedProvider(())
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
    plan, prompts = await _consistency_plan_for(novel_id, _resolved(provider))

    assert plan.analysis == CONSISTENCY_KEY
    assert plan.planned_calls == 1 == len(prompts)
    assert plan.max_calls == plan.planned_calls * 4 == 4
    assert plan.answer_retries == 1
    assert plan.job_attempts == 2
    assert plan.estimated_cost_usd == 0.0
    assert [segment.position for segment in plan.segments] == [0, 1]
    assert all(segment.call == 0 for segment in plan.segments)


async def test_build_consistency_plan_estimates_cost_from_catalog_prices() -> None:
    """A priced model's cost sums compute_cost over every planned call."""
    import math

    from app.kernel.context import CHARS_PER_TOKEN
    from app.kernel.llm.catalog import compute_cost

    provider = _ScriptedProvider(())
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ("x" * 11_000, "y" * 11_000))
    resolved = _priced_resolved(provider, context_window=8_192)
    plan, prompts = await _consistency_plan_for(novel_id, resolved)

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
async def test_build_consistency_plan_cost_unknown_and_free_cases(case: str) -> None:
    """Unknown price gives None; local and fake give 0.0."""
    provider = _ScriptedProvider(())
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, AGREEING_BODIES)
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
    plan, _prompts = await _consistency_plan_for(novel_id, resolved)
    assert plan.estimated_cost_usd == expected


async def test_build_consistency_plan_digest_tracks_scope_facts() -> None:
    """Canon, prompt version, model and limits each move the plan digest."""
    provider = _ScriptedProvider(())
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
    base_resolved = _resolved(provider)
    base, _prompts = await _consistency_plan_for(novel_id, base_resolved)
    same, _prompts = await _consistency_plan_for(novel_id, base_resolved)
    assert base.plan_digest == same.plan_digest
    assert len(base.plan_digest) == 64

    changed_canon, _prompts = await _consistency_plan_for(
        novel_id, base_resolved, canon_override=(("Mira", "character", "volume"),)
    )
    assert changed_canon.plan_digest != base.plan_digest
    changed_prompt, _prompts = await _consistency_plan_for(
        novel_id, base_resolved, prompt_version="other-prompt-version"
    )
    assert changed_prompt.plan_digest != base.plan_digest
    changed_model, _prompts = await _consistency_plan_for(
        novel_id, _priced_resolved(provider, model="other/model")
    )
    assert changed_model.plan_digest != base.plan_digest
    changed_limits, _prompts = await _consistency_plan_for(
        novel_id, _resolved(provider, context_window=16_384)
    )
    assert changed_limits.plan_digest != base.plan_digest


# Captured from the two-pass planner at c6ec845b79264815ae491c7a7931c470dcd35608,
# using the bundled prompt fingerprint, the fixed chapters below, and no overrides.
PRE_C_DIGEST_PAYLOAD: dict[str, object] = {
    "analysis": "knowledge.check-consistency",
    "base_url": None,
    "calls": 2,
    "canon": [],
    "chapters": [
        {
            "id": "11111111-1111-4111-8111-111111111111",
            "position": 0,
            "prose_sha256": "f9328255346975addb4ba9d01c422babe017fdcf043a05e888295d48827df899",
            "title": "Ankunft",
        },
        {
            "id": "33333333-3333-4333-8333-333333333333",
            "position": 1,
            "prose_sha256": "99416dd3ff849c2a64ec66d1e7c493976235c82016276b9b2a8292a35069ceab",
            "title": "Später",
        },
    ],
    "context_window": None,
    "kind": "fake",
    "model": "fake",
    "output_tokens": 4096,
    "prompt_version": "acc396946f9f01267095e9b07467e08b86e24127d070a89d57309621780cea3f",
    "segments": [
        {
            "call": 0,
            "chapter_id": "11111111-1111-4111-8111-111111111111",
            "end": 11000,
            "position": 0,
            "start": 0,
            "title": "Ankunft",
        },
        {
            "call": 1,
            "chapter_id": "33333333-3333-4333-8333-333333333333",
            "end": 11000,
            "position": 1,
            "start": 0,
            "title": "Später",
        },
    ],
}
PRE_C_DIGEST = "7de6730d9889e04fd39ed303be283519e40a0180860c9f70584d8053c0a3f40f"
PRE_C_NOVEL_ID = UUID("22222222-2222-4222-8222-222222222222")
PRE_C_CHAPTER_ID = UUID("11111111-1111-4111-8111-111111111111")


async def test_pre_c_queued_plan_keeps_its_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    """Adopt a historical two-pass row, then execute it with its retry already spent."""
    from app.capabilities.knowledge import consistency
    from app.capabilities.knowledge.jobs import KIND_CHECK
    from app.kernel.contracts.models import Chapter, Scene
    from app.kernel.jobs import Job

    provider = _ScriptedProvider(('{"items": []}', '{"items": []}'))
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    monkeypatch.setattr(consistency, "require_provider", _resolving(provider))
    captured: list[dict[str, object]] = []
    original = consistency.analysis_plan_digest

    def capture(payload: Mapping[str, object]) -> str:
        captured.append(dict(payload))
        return original(payload)

    monkeypatch.setattr(consistency, "analysis_plan_digest", capture)
    job_id = UUID("44444444-4444-4444-8444-444444444444")
    payload = {
        "novel_id": str(PRE_C_NOVEL_ID),
        "plan_digest": PRE_C_DIGEST,
        "planned_calls": 2,
    }
    async with Session() as session:
        session.add(Novel(id=PRE_C_NOVEL_ID, user_id=LOCAL_USER_ID, title="Das Signal"))
        await session.flush()
        chapters = (
            (PRE_C_CHAPTER_ID, "Ankunft", "x" * 11_000),
            (UUID("33333333-3333-4333-8333-333333333333"), "Später", "y" * 11_000),
        )
        for position, (chapter_id, title, _) in enumerate(chapters):
            session.add(
                Chapter(
                    id=chapter_id,
                    user_id=LOCAL_USER_ID,
                    novel_id=PRE_C_NOVEL_ID,
                    title=title,
                    position=position,
                )
            )
        await session.flush()
        for chapter_id, _, body in chapters:
            session.add(Scene(user_id=LOCAL_USER_ID, chapter_id=chapter_id, position=0, body=body))
        session.add(
            Job(
                id=job_id,
                user_id=LOCAL_USER_ID,
                kind=KIND_CHECK,
                status="queued",
                retry_count=1,
                payload=payload,
                error="first attempt did not finish",
            )
        )
        await session.commit()

    novel_id = str(PRE_C_NOVEL_ID)
    async with _client() as client:
        preview = await _consistency_preview(client, novel_id)
        assert captured == [PRE_C_DIGEST_PAYLOAD]
        assert preview["plan_digest"] == PRE_C_DIGEST
        assert (preview["planned_calls"], preview["max_calls"]) == (2, 8)
        assert (preview["answer_retries"], preview["job_attempts"]) == (1, 2)
        response = await client.post(
            f"/api/knowledge/consistency/{novel_id}",
            json={"plan_digest": PRE_C_DIGEST},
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
async def test_an_unverifiable_consistency_plan_fails_without_sending(
    change: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.kernel.jobs import Job

    provider = _ScriptedProvider(('{"items": []}', '{"items": []}'))
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    worker_resolver = "app.capabilities.knowledge.consistency.require_provider"
    monkeypatch.setattr(worker_resolver, _resolving_as(resolved))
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
            novel_id = await _novel_with_chapters(client, ("x" * 11_000, "y" * 11_000))
        else:
            novel_id = await _novel_with_chapters(client, AGREEING_BODIES)
        job_id = await _enqueue_check(client, novel_id)
        if change == "shrunk-scope":
            await _rewrite_bodies(client, novel_id, AGREEING_BODIES)
        if change == "changed-url":
            moved = replace(resolved, base_url="https://moved.example.invalid/v1")
            monkeypatch.setattr(worker_resolver, _resolving_as(moved))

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


async def test_the_consistency_plan_reads_the_retry_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The plan's retry frame follows the policy — exercised in isolation here.

    The ceiling is derived, never hardcoded: under a test-only policy with two
    answer retries the one-call plan carries two answer retries and six calls
    at most. No policy input enters the digest: the plan's digest is the same
    under both policies. Production keeps the defaults pinned above.
    """
    from app.capabilities.knowledge import consistency

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, AGREEING_BODIES)
    resolved = _resolved(_ScriptedProvider(()))
    base, _prompts = await _consistency_plan_for(novel_id, resolved)
    monkeypatch.setattr(consistency, "RETRY_POLICY", replace(RETRY_POLICY, output_retries=2))
    plan, _prompts = await _consistency_plan_for(novel_id, resolved)
    assert plan.answer_retries == 2
    assert plan.job_attempts == RETRY_POLICY.job_attempts == 2
    assert plan.max_calls == plan.planned_calls * 3 * 2 == 6
    assert plan.plan_digest == base.plan_digest


async def test_consistency_preview_plans_one_call_without_provider_call_or_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The preview reads the plan: both chapters, one call, fake cost 0.0, no write."""
    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
        preview = await _consistency_preview(client, novel_id)

    assert preview["analysis"] == CONSISTENCY_KEY
    assert preview["planned_calls"] == 1
    assert preview["max_calls"] == preview["planned_calls"] * 4 == 4
    assert preview["answer_retries"] == 1
    assert preview["job_attempts"] == 2
    assert preview["estimated_cost_usd"] == 0.0
    assert len(preview["plan_digest"]) == 64
    assert [(s["position"], s["title"]) for s in preview["segments"]] == [
        (0, CHAPTER_TITLES[0]),
        (1, CHAPTER_TITLES[1]),
    ]
    _assert_consistency_coverage(
        {"calls": preview["planned_calls"], "segments": preview["segments"]},
        novel_id,
        CONTRADICTING_BODIES,
    )
    assert all(s["chars"] == s["end"] - s["start"] for s in preview["segments"])
    assert provider.requests == []
    assert rows("SELECT count(*) FROM jobs") == [(0,)]
    assert rows("SELECT count(*) FROM analysis_runs") == [(0,)]
    assert rows("SELECT count(*) FROM llm_usage_daily") == [(0,)]


async def test_consistency_preview_covers_long_multibyte_chapters_gap_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Chapters past the old bound plan calls covering every chapter gap-free."""
    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    bodies = (
        "Anfang. " + "é" * 10_000 + "😀" * 10_000 + " MARKER-A",
        "Ende. " + "Mira ist 34. " + "x" * 12_000,
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies)
        preview = await _consistency_preview(client, novel_id)

    planned = preview["planned_calls"]
    assert planned >= 2
    assert preview["max_calls"] == planned * 4
    assert len(preview["segments"]) >= planned
    _assert_consistency_coverage(
        {"calls": planned, "segments": preview["segments"]}, novel_id, bodies
    )
    assert all(s["chars"] == s["end"] - s["start"] for s in preview["segments"])
    assert provider.requests == []


async def test_consistency_preview_reports_unknown_cost_and_refuses_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unpriced model answers null; an impossible budget refuses preview and enqueue."""
    provider = _ScriptedProvider(())
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, AGREEING_BODIES)
        unknown_resolved = _priced_resolved(provider, unknown_model=True, model="unknown/model")

        async def resolve_unknown(
            session: AsyncSession, user_id: UUID, task_key: str
        ) -> ResolvedProvider:
            return unknown_resolved

        monkeypatch.setattr("app.capabilities.knowledge.enqueues.require_provider", resolve_unknown)
        unknown = await _consistency_preview(client, novel_id)
        assert unknown["estimated_cost_usd"] is None

        local_resolved = _priced_resolved(provider, base_url=LOCAL_BASE_URL)

        async def resolve_local(
            session: AsyncSession, user_id: UUID, task_key: str
        ) -> ResolvedProvider:
            return local_resolved

        monkeypatch.setattr("app.capabilities.knowledge.enqueues.require_provider", resolve_local)
        local = await _consistency_preview(client, novel_id)
        assert local["estimated_cost_usd"] == 0.0

        tiny_resolved = _resolved(
            provider,
            context_window=1_040,
            max_output_tokens=1_024,
            resolved_output_tokens=1_024,
        )

        async def resolve_tiny(
            session: AsyncSession, user_id: UUID, task_key: str
        ) -> ResolvedProvider:
            return tiny_resolved

        monkeypatch.setattr("app.capabilities.knowledge.enqueues.require_provider", resolve_tiny)
        refused = await client.get(f"/api/knowledge/consistency/{novel_id}/plan")
        refused_enqueue = await client.post(f"/api/knowledge/consistency/{novel_id}")
    for response in (refused, refused_enqueue):
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "budget-refused"
        assert response.json()["detail"]["detail"]
    assert rows("SELECT count(*) FROM jobs") == [(0,)]
    assert provider.requests == []


async def test_consistency_preview_answers_404_for_absent_or_foreign_novel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ownership and absence are one scoped 404, never a plan."""
    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    await seed_user(OTHER_USER)
    async with Session() as session:
        foreign = Novel(user_id=OTHER_USER, title="Fremder Roman")
        session.add(foreign)
        await session.commit()
    async with _client() as client:
        absent = await client.get(f"/api/knowledge/consistency/{uuid4()}/plan")
        owned_by_other = await client.get(f"/api/knowledge/consistency/{foreign.id}/plan")
    assert absent.status_code == 404
    assert owned_by_other.status_code == 404
    assert provider.requests == []


async def test_enqueue_consistency_refuses_missing_or_stale_digest_for_multi_call_plans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A multi-call enqueue needs the current digest; nothing lands without it."""
    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    bodies = ("x" * 20_000, "Mira ist 34.")
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies)
        preview = await _consistency_preview(client, novel_id)
        assert preview["planned_calls"] >= 2
        missing = await client.post(f"/api/knowledge/consistency/{novel_id}")
        empty_body = await client.post(f"/api/knowledge/consistency/{novel_id}", json={})
        stale = await client.post(
            f"/api/knowledge/consistency/{novel_id}", json={"plan_digest": "stale-digest"}
        )
        assert rows("SELECT count(*) FROM jobs") == [(0,)]
        accepted = await client.post(
            f"/api/knowledge/consistency/{novel_id}",
            json={"plan_digest": preview["plan_digest"]},
        )
        assert rows("SELECT count(*) FROM jobs") == [(1,)]

    for refused in (missing, empty_body, stale):
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["code"] == "proposal-stale"
    assert accepted.status_code == 202
    [(payload,)] = rows("SELECT payload FROM jobs")
    assert payload["plan_digest"] == preview["plan_digest"]
    assert payload["planned_calls"] == preview["planned_calls"]
    assert provider.requests == []


async def test_single_call_consistency_enqueues_without_body_digest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fresh one-call plan enqueues without a digest; its computed binding is persisted."""
    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, AGREEING_BODIES)
        preview = await _consistency_preview(client, novel_id)
        response = await client.post(f"/api/knowledge/consistency/{novel_id}")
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
    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ("x" * 11_000, "y" * 11_000))
        first = await _consistency_preview(client, novel_id)
        assert first["planned_calls"] >= 2
        await _rewrite_bodies(client, novel_id, AGREEING_BODIES)
        shrunk = await _consistency_preview(client, novel_id)
        assert shrunk["planned_calls"] == 1
        stale = await client.post(
            f"/api/knowledge/consistency/{novel_id}", json={"plan_digest": first["plan_digest"]}
        )
        assert rows("SELECT count(*) FROM jobs") == [(0,)]
        fresh = await client.post(f"/api/knowledge/consistency/{novel_id}")

    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"]["code"] == "proposal-stale"
    assert fresh.status_code == 202
    [(payload,)] = rows("SELECT payload FROM jobs")
    assert payload["plan_digest"] == shrunk["plan_digest"]
    assert payload["planned_calls"] == 1
    assert provider.requests == []


async def test_a_changed_scope_cannot_replace_a_queued_checks_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A queued check keeps its confirmation: a differing digest is refused, never
    written over it.

    The author confirmed one plan; a later request carries another. Answering
    the queued job's id would pretend the fresh plan was accepted while the row
    still holds the old binding, so the request is refused with the lane's busy
    answer naming the queued job, the payload and the job id stay as they
    were, and no second job lands. The stale queued job then fails at the
    worker before any provider call.
    """
    provider = _ScriptedProvider(tuple('{"items": []}' for _ in range(10)))
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    bodies = ("x" * 11_000, "y" * 11_000, "z" * 11_000)
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, bodies[:2])
        first = await _consistency_preview(client, novel_id)
        assert first["planned_calls"] >= 2
        accepted = await client.post(
            f"/api/knowledge/consistency/{novel_id}",
            json={"plan_digest": first["plan_digest"]},
        )
        assert accepted.status_code == 202
        first_job_id = accepted.json()["job_id"]
        chapter = await client.post(
            f"/api/writing/novels/{novel_id}/chapters", json={"title": "Danach"}
        )
        await client.post(
            f"/api/writing/chapters/{chapter.json()['id']}/scenes",
            json={"body": bodies[2]},
        )
        fresh = await _consistency_preview(client, novel_id)
        assert fresh["plan_digest"] != first["plan_digest"]
        refused = await client.post(
            f"/api/knowledge/consistency/{novel_id}",
            json={"plan_digest": fresh["plan_digest"]},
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


class _MarkerFindingProvider:
    """A provider whose answer names a finding only when the marker is in the prompt."""

    def __init__(self, marker: str, answer: str) -> None:
        self.marker = marker
        self.answer = answer
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the provider that answers on a marker."""
        return "marker"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Record the request and answer the scripted finding for the marker call."""
        self.requests.append(request)
        prompt = request.messages[0].content
        yield Delta(text=self.answer if self.marker in prompt else '{"items": []}')
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


class _RetryingFindingsProvider:
    """A provider whose first answer is malformed and whose retry succeeds."""

    def __init__(self) -> None:
        self.requests: list[CompletionRequest] = []

    def describe(self) -> str:
        """Identify the retrying double."""
        return "retrying-findings"

    def configuration_problems(self) -> list[str]:
        """Report that this deterministic provider needs no configuration."""
        return []

    async def stream(
        self, request: CompletionRequest, *, observer: AttemptObserver | None = None
    ) -> AsyncIterator[CompletionEvent]:
        """Fail to parse once, then answer every call with an empty finding array."""
        self.requests.append(request)
        if len(self.requests) == 1:
            yield Delta(text="kein JSON")
        else:
            yield Delta(text='{"items": []}')
        yield DONE

    async def list_models(self) -> list[str]:
        """No test exercises discovery through a double."""
        return []


async def _novel_with_scene_bodies(
    client: AsyncClient, bodies: tuple[str, ...]
) -> tuple[str, str, list[str]]:
    """A novel with one chapter whose scenes carry the given stored bodies."""
    from app.kernel.contracts.models import Scene

    novel = await client.post("/api/writing/novels", json={"title": "Der Nebel"})
    novel_id = novel.json()["id"]
    chapter = await client.post(
        f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ankunft"}
    )
    chapter_id = chapter.json()["id"]
    scene_ids: list[str] = []
    async with Session() as session:
        for position, body in enumerate(bodies):
            scene = Scene(
                user_id=LOCAL_USER_ID,
                chapter_id=UUID(chapter_id),
                position=position,
                title="",
                body=body,
            )
            session.add(scene)
            await session.flush()
            scene_ids.append(str(scene.id))
        await session.commit()
    return novel_id, chapter_id, scene_ids


async def test_a_repeated_chapters_override_is_budgeted_against_the_rendered_prompt() -> None:
    """An override that renders the chapters twice plans and prices the real prompt."""
    import math

    from app.kernel.context import CHARS_PER_TOKEN, input_char_budget
    from app.kernel.llm.catalog import compute_cost
    from app.kernel.prompts.models import PromptTemplateRepository

    provider = _ScriptedProvider(())
    resolved = _priced_resolved(provider)
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, CONTRADICTING_BODIES)
    override = "{{ purpose_line }}\n{{ grounding }}\n{{ chapters }}\nOnce more:\n{{ chapters }}\n"
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            CONSISTENCY_KEY, override, UUID(novel_id)
        )
        await session.commit()
    plan, prompts = await _consistency_plan_for(novel_id, resolved)

    assert plan.planned_calls == len(prompts) == 1
    assert prompts[0].count(CONTRADICTING_BODIES[0]) == 2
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


async def test_a_repeated_chapters_override_refuses_a_prompt_over_the_input_room(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A duplicated chapters variable cannot smuggle a rendered prompt past the budget."""
    from app.kernel.prompts.models import PromptTemplateRepository

    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.enqueues.require_provider", _resolving(provider)
    )
    override = "{{ purpose_line }}\n{{ grounding }}\n{{ chapters }}\nAgain:\n{{ chapters }}\n"
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(CONSISTENCY_KEY, override, None)
        await session.commit()
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ("x" * 20_000,))
        preview = await client.get(f"/api/knowledge/consistency/{novel_id}/plan")
        enqueue = await client.post(f"/api/knowledge/consistency/{novel_id}")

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
    from app.kernel.prompts.models import PromptTemplateRepository

    provider = _RetryingFindingsProvider()
    resolved = _resolved(provider)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with Session() as session:
        await PromptTemplateRepository(session, LOCAL_USER_ID).save(
            CONSISTENCY_KEY, "{{ purpose_line }}\n{{ chapters }}", None
        )
        await session.commit()
    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ("x" * 20_000,))
        job_id = await _enqueue_check(client, novel_id)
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


async def test_split_chapter_quote_resolves_only_in_the_producing_segment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A repeated phrase in an earlier scene never captures a later call's finding."""
    first_scene = "Mira ist 34."
    second_scene = "x" * 20_000 + "\n\nMira ist 34. Mira ist 35."
    answer = dumps(
        {
            "items": [
                {
                    "summary": "Mira: 34 vs. 35",
                    "detail": "Mira ist 34 und 35.",
                    "quotes": [{"quote": "Mira ist 34."}, {"quote": "Mira ist 35."}],
                }
            ]
        }
    )
    provider = _MarkerFindingProvider("Mira ist 35.", answer)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, _chapter_id, scene_ids = await _novel_with_scene_bodies(
            client, (first_scene, second_scene)
        )
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        findings = await _pending_findings(client, novel_id)

    assert done["status"] == "done"
    [finding] = findings
    evidence = evidence_of(finding)
    assert {entry["quote"] for entry in evidence} == {"Mira ist 34.", "Mira ist 35."}
    assert all(entry["scene_id"] == scene_ids[1] for entry in evidence)
    stored = {
        row[0]: (str(row[1]), row[2])
        for row in rows(
            "SELECT es.quote, sv.scene_id, es.start_n FROM evidence_spans es"
            " JOIN source_versions sv ON es.source_version_id = sv.id"
        )
    }
    assert stored["Mira ist 34."][0] == scene_ids[1]
    assert stored["Mira ist 34."][1] == second_scene.index("Mira ist 34.")
    assert stored["Mira ist 35."][1] == second_scene.index("Mira ist 35.")


async def test_a_quote_repeated_across_slices_resolves_to_the_producing_occurrence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A repeated phrase resolves at the producing slice's occurrence, not earlier."""
    scene_body = "Mira ist 34.\n\n" + "x" * 20_000 + "\n\nMira ist 34. MARKER-REPEAT"
    answer = dumps(
        {
            "items": [
                {
                    "summary": "Mira: doppelt",
                    "detail": "Mira ist 34.",
                    "quotes": [{"quote": "Mira ist 34."}],
                }
            ]
        }
    )
    provider = _MarkerFindingProvider("MARKER-REPEAT", answer)
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        novel_id, _chapter_id, scene_ids = await _novel_with_scene_bodies(client, (scene_body,))
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        findings = await _pending_findings(client, novel_id)

    assert done["status"] == "done"
    [finding] = findings
    evidence = evidence_of(finding)
    assert [entry["quote"] for entry in evidence] == ["Mira ist 34."]
    assert evidence[0]["scene_id"] == scene_ids[0]
    [(start_n,)] = rows("SELECT start_n FROM evidence_spans")
    assert start_n == scene_body.index("Mira ist 34.", len("Mira ist 34."))


@pytest.mark.usefixtures("pinned_booking_day")
async def test_structured_attempt_counts_only_proven_sends(bookings: BookingSpy) -> None:
    """Check consistency attempts under the task's own parser and booking key."""
    await check_structured_attempts(
        task_key="knowledge.check-consistency",
        parse=parse_findings,
        resolve=_resolved,
        malformed=ScriptedAnswers("kein JSON", _findings_json()),
        spy=bookings,
    )
