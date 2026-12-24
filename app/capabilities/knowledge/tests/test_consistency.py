"""The consistency check: the second job kind, from enqueue to findings.

Mirrors the extraction suite's shape: the request only enqueues (D14), the
worker's handler reads every chapter plus the accepted canon, prompts the
provider, and files its findings as reviewable rows on one terminal commit.
The review contract mirrors the suggestion queue's end to end — pending is
the queue, acknowledge and dismiss consume exactly once, and a re-run stacks
nothing behind a pending row.
"""

import asyncio
from json import dumps
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.api.main import app
from app.capabilities.knowledge.prompts import CONSISTENCY_KEY
from app.capabilities.knowledge.tests.conftest import DATABASE
from app.kernel.contracts.models import Novel
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.llm.contract import (
    DONE,
    CompletionEvent,
    CompletionRequest,
    Delta,
    TextProvider,
)
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.testing import db_rows

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()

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


def _resolving(
    provider: TextProvider,
) -> Callable[[AsyncSession, UUID, str], Awaitable[ResolvedProvider]]:
    """A resolve_provider stand-in that always serves the scripted provider."""

    async def resolve(session: AsyncSession, user_id: UUID, task_key: str) -> ResolvedProvider:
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


async def _run_lane_once() -> bool:
    """One claim of the lane, the way the api app's task would run it."""
    from app.capabilities.knowledge.jobs import handlers
    from app.kernel.jobs.worker import Worker

    return await Worker(Session, handlers).run_once()


async def _enqueue_check(client: AsyncClient, novel_id: str) -> str:
    """Enqueue one consistency run, asserting the contract's 202.

    Every test expecting the 202 goes through here, so a refusal is caught
    as the wrong status where it happens — not later as a KeyError on a
    body that never carried a job id.
    """
    response = await client.post(f"/api/knowledge/consistency/{novel_id}")
    assert response.status_code == 202
    return response.json()["job_id"]


async def _pending_findings(client: AsyncClient, novel_id: str) -> list[dict[str, object]]:
    """Fetch the novel review queue and require a successful response."""
    listed = await client.get(f"/api/knowledge/novels/{novel_id}/findings")
    assert listed.status_code == 200
    return listed.json()


def rows(statement: str) -> list[tuple[Any, ...]]:
    """The suite database's rows for one statement, as tuples.

    :func:`app.kernel.testing.db_rows.rows` over this suite's own database —
    the assertions read the committed truth, never the handler's session.
    """
    return db_rows.rows(DATABASE, statement)


def evidence_of(finding: dict[str, object]) -> list[dict[str, object]]:
    """The finding read's evidence list, as the JSON the API sent it."""
    return cast("list[dict[str, object]]", finding["evidence"])


def _stored_run_id() -> str:
    """The one run row's id, as the job's outcome names it — the value the
    every-outcome assertion pins against the database's own truth."""
    [(run_id,)] = rows("SELECT id FROM analysis_runs")
    return str(run_id)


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

    async def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionEvent]:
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

    with pytest.raises(MalformedAnswerError):
        parse_findings("Die Kapitel stimmen überein — aber kein JSON.")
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
        assert done["result"] == {
            "findings": 1,
            "skipped_chapters": [],
            "run_id": _stored_run_id(),
            "unresolved_quotes": 0,
            "deduplicated_quotes": 0,
        }
        assert done["error"] is None

        findings = await _pending_findings(client, novel_id)
        assert len(findings) == 1
        [finding] = findings
        assert finding["novel_id"] == novel_id
        assert finding["summary"] == "Mira: 34 vs. 37"
        assert finding["detail"] == '"Mira ist 34" vs. "Mira ist 37"'
        assert finding["status"] == "pending"

        # The audit row (plan §3.4): the call itself is recorded on the
        # handler's own commit — task, novel, tokens, status, NULL cost (D5).
        # PR 1 adds the run's links: the job the lane drove, the run row the
        # call rode, and the prompt key the ask carried.
        async with Session() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT task_key, novel_id, provider_kind, model, input_tokens,"
                        " output_tokens, status, cost_usd, job_id, run_id, prompt_key"
                        " FROM llm_calls"
                    )
                )
            ).one()
        assert row.task_key == "knowledge.check-consistency"
        assert str(row.novel_id) == novel_id
        assert row.provider_kind == "fake"
        assert row.model == "fake"
        assert row.input_tokens > 0
        assert row.output_tokens > 0
        assert row.status == "ok"
        # The fake kind is free by the truth table (design D4): 0.0, not unknown.
        assert row.cost_usd == 0.0
        assert str(row.job_id) == job_id
        assert row.prompt_key == "knowledge.check-consistency"
        # The link names the run the database holds — a value, no FK.
        [(stored_run_id,)] = rows("SELECT id FROM analysis_runs")
        assert str(row.run_id) == str(stored_run_id)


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
    run_id, run_job, kind, prompt_key = run_row[:4]
    prompt_version, schema_version, config_hash, revision = run_row[4:]
    assert str(run_job) == job_id and kind == "fake" and prompt_key == "knowledge.check-consistency"
    assert revision is None
    assert all(len(value) == 64 for value in (prompt_version, schema_version, config_hash))
    assert rows("SELECT count(*) FROM run_sources") == [(2,)]
    [(audit_job, audit_run, audit_key)] = rows("SELECT job_id, run_id, prompt_key FROM llm_calls")
    assert (str(audit_job), str(audit_run), audit_key) == (
        job_id,
        str(run_id),
        "knowledge.check-consistency",
    )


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
    from app.kernel.auth import LOCAL_USER_ID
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
    assert done["result"] == {
        "findings": 1,
        "skipped_chapters": [],
        "run_id": _stored_run_id(),
        "unresolved_quotes": 0,
        "deduplicated_quotes": 0,
    }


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
    assert rows("SELECT status, error_code FROM llm_calls ORDER BY created_at") == [
        ("error", "extraction-failed"),
        ("ok", None),
    ]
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
        assert done["result"] == {
            "findings": 0,
            "skipped_chapters": [],
            "run_id": _stored_run_id(),
            "unresolved_quotes": 0,
            "deduplicated_quotes": 0,
        }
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
        assert done["result"] == {
            "findings": 0,
            "skipped_chapters": [],
            "run_id": _stored_run_id(),
            "unresolved_quotes": 0,
            "deduplicated_quotes": 0,
        }
        assert await _pending_findings(client, novel_id) == []


async def test_an_empty_novel_still_leaves_one_run() -> None:
    """One job, one run, for the first zero-pass shape: the run is written
    before the group loop, so even a novel without chapters leaves its run
    row — with no sources (nothing was read) and no calls (nothing was asked)."""
    async with _client() as client:
        novel = await client.post("/api/writing/novels", json={"title": "Leer"})
        novel_id = novel.json()["id"]
        await _enqueue_check(client, novel_id)

        assert await _run_lane_once() is True

    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    assert rows("SELECT count(*) FROM run_sources") == [(0,)]
    assert rows("SELECT count(*) FROM llm_calls") == [(0,)]


async def test_a_malformed_answer_fails_the_job_but_books_all_four_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify invalid provider output exhausts retries, leaving findings empty
    while every provider attempt — four in all — stays in the audit."""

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
        calls = await session.scalar(text("SELECT count(*) FROM llm_calls"))
        distinct_ids = await session.scalar(text("SELECT count(DISTINCT id) FROM llm_calls"))
        runs = await session.scalar(text("SELECT count(*) FROM analysis_runs"))
        booked = (
            await session.execute(
                text("SELECT status, error_code, input_tokens, output_tokens FROM llm_calls")
            )
        ).all()
    assert findings == 0
    assert runs == 0
    # MAX_ATTEMPTS = 2 x two structured attempts each: every attempt has its
    # own durable row, and unknown consumption stays NULL.
    assert calls == 4
    assert distinct_ids == 4
    assert {(row.status, row.error_code) for row in booked} == {("error", "extraction-failed")}
    assert all(row.input_tokens is None and row.output_tokens is None for row in booked)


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

    async def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionEvent]:
        """Record the request and answer with the next scripted finding array."""
        self.requests.append(request)
        yield Delta(text=self.answers.pop(0))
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

    async def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionEvent]:
        """Record the request; before the first answer, save the override."""
        from app.kernel.auth import LOCAL_USER_ID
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


async def test_a_novel_beyond_the_bound_is_checked_in_groups(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two chapters that cannot share a pass become two calls and one merge."""

    provider = _ScriptedProvider((_findings_json("Mira altert"), _findings_json("Tom altert")))
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ("x" * 12_000, "y" * 12_000))
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        findings = await _pending_findings(client, novel_id)

    assert len(provider.requests) == 2
    assert done["status"] == "done"
    assert done["result"] == {
        "findings": 2,
        "skipped_chapters": [],
        "run_id": _stored_run_id(),
        "unresolved_quotes": 0,
        "deduplicated_quotes": 0,
    }
    assert [finding["summary"] for finding in findings] == ["Mira altert", "Tom altert"]


async def test_the_same_summary_from_two_groups_is_filed_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A contradiction both passes report is one card, not two."""

    provider = _ScriptedProvider((_findings_json("Mira altert"), _findings_json("Mira altert")))
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ("x" * 12_000, "y" * 12_000))
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()
        findings = await _pending_findings(client, novel_id)

    assert done["result"] == {
        "findings": 1,
        "skipped_chapters": [],
        "run_id": _stored_run_id(),
        "unresolved_quotes": 0,
        "deduplicated_quotes": 0,
    }
    assert len(findings) == 1


async def test_an_oversized_chapter_is_skipped_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The chapter over the bound never reaches the provider and is named."""

    provider = _ScriptedProvider((_findings_json(),))
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ("x" * 20_001, "Mira ist 34."))
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    assert len(provider.requests) == 1
    assert "x" * 20_001 not in provider.requests[0].messages[0].content
    assert done["result"] == {
        "findings": 0,
        "skipped_chapters": [{"position": 0, "title": "Ankunft"}],
        "run_id": _stored_run_id(),
        "unresolved_quotes": 0,
        "deduplicated_quotes": 0,
    }


async def test_a_novel_of_only_oversized_chapters_makes_no_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing to check is done, not a failure: no call, every name skipped."""

    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ("x" * 20_001, "y" * 20_001))
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    assert provider.requests == []
    assert done["status"] == "done"
    assert done["result"] == {
        "findings": 0,
        "skipped_chapters": [
            {"position": 0, "title": "Ankunft"},
            {"position": 1, "title": "Später"},
        ],
        "run_id": _stored_run_id(),
        "unresolved_quotes": 0,
        "deduplicated_quotes": 0,
    }


async def test_a_novel_of_only_skipped_chapters_still_leaves_one_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second zero-pass shape pins the same one-run rule: every chapter
    over the bound is done with the same skipped result, one run row, zero
    versions and zero calls — nothing skipped is ever referenced."""

    provider = _ScriptedProvider(())
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )

    async with _client() as client:
        novel_id = await _novel_with_chapters(client, ("x" * 20_001, "y" * 20_001))
        job_id = await _enqueue_check(client, novel_id)
        assert await _run_lane_once() is True
        done = (await client.get(f"/api/jobs/{job_id}")).json()

    assert provider.requests == []
    assert done["status"] == "done"
    assert done["result"] == {
        "findings": 0,
        "skipped_chapters": [
            {"position": 0, "title": "Ankunft"},
            {"position": 1, "title": "Später"},
        ],
        "run_id": _stored_run_id(),
        "unresolved_quotes": 0,
        "deduplicated_quotes": 0,
    }
    assert rows("SELECT count(*) FROM analysis_runs") == [(1,)]
    assert rows("SELECT count(*) FROM run_sources") == [(0,)]
    assert rows("SELECT count(*) FROM llm_calls") == [(0,)]


async def test_an_override_saved_midrun_moves_neither_the_prompts_nor_the_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One run, one prompt snapshot: the override a concurrent save lands
    between the groups moves neither the sent prompts nor the recorded
    ``prompt_version``. Two identical chapters pack into two groups whose
    renders differ by nothing but the snapshot's source — so byte-identical
    prompts are the pin (design §9.3: the fingerprint is the recorded
    prompt's identity, and the renders read the same snapshot it hashed)."""
    from app.kernel.auth import LOCAL_USER_ID
    from app.kernel.prompts import prompt_fingerprint, prompt_sources

    async with _client() as client:
        novel = await client.post("/api/writing/novels", json={"title": "Zwei gleiche"})
        novel_id = novel.json()["id"]
        # Two chapters over half the bound: two groups, and — same title, same
        # body — two renders that differ by nothing but the prompt source.
        for _ in range(2):
            chapter = await client.post(
                f"/api/writing/novels/{novel_id}/chapters", json={"title": "Gleich"}
            )
            await client.post(
                f"/api/writing/chapters/{chapter.json()['id']}/scenes",
                json={"body": "x" * 12_000},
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
    monkeypatch.setattr(
        "app.capabilities.knowledge.consistency.require_provider", _resolving(provider)
    )
    async with _client() as client:
        job_id = await _enqueue_check(client, novel_id)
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
    from app.kernel.errors import ErrorCode, NotConfiguredError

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
    from app.kernel.auth import LOCAL_USER_ID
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
    assert done["result"] == {
        "findings": 1,
        "skipped_chapters": [],
        "run_id": _stored_run_id(),
        "unresolved_quotes": 3,
        "deduplicated_quotes": 0,
    }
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
    assert done["result"] == {
        "findings": 1,
        "skipped_chapters": [],
        "run_id": _stored_run_id(),
        "unresolved_quotes": 0,
        "deduplicated_quotes": 0,
    }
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
    from app.kernel.auth import LOCAL_USER_ID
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
    assert done["result"] == {
        "findings": 1,
        "skipped_chapters": [],
        "run_id": _stored_run_id(),
        "unresolved_quotes": 0,
        "deduplicated_quotes": 0,
    }
    [finding] = findings
    assert finding["summary"] == "Mira: 34 vs. 37"
    assert finding["evidence"] == []


async def test_create_many_returns_the_rows_it_filed() -> None:
    """The repository answers the rows it wrote, in input order — a summary
    already pending files nothing and the second call answers ``()``."""
    from app.capabilities.knowledge.models import AnalysisRun
    from app.capabilities.knowledge.prompts import ParsedFinding
    from app.capabilities.knowledge.repository import ConsistencyFindingRepository
    from app.kernel.auth import LOCAL_USER_ID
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
