"""The runs read (contract 2.1, Task 1): one query reads a run — its stored
outcome, findings references, source metadata and its one usage record,
derived from the `llm_calls` audit (design section 6.3).

Seeded through the evidence writer the check itself uses, plus audit rows
written directly where a figure's presence/absence is the point under
test. The wire assertions pin the D6 payload rule: no source text, no
prompt or response text anywhere in a runs payload.
"""

from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.api.main import app
from app.capabilities.knowledge.evidence import (
    PromptIdentity,
    SceneSource,
    finish_run,
    materialise_scenes,
    start_run,
)
from app.capabilities.knowledge.prompts import CONSISTENCY_KEY
from app.capabilities.knowledge.repository import usage_for_run
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import ConsistencyFinding, Novel, User
from app.kernel.db.session import Session
from app.kernel.jobs.models import Job
from app.kernel.llm.fake import FakeProvider
from app.kernel.llm.models import LlmCall
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.prompts import prompt_fingerprint

pytestmark = pytest.mark.timeout(60)

OTHER_USER = uuid4()


def _client() -> AsyncClient:
    """Create an HTTP client that drives the real application through ASGI."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


def _resolved() -> ResolvedProvider:
    return ResolvedProvider(
        provider=FakeProvider(),
        profile_id=None,
        kind="fake",
        model="fake",
        context_window=None,
        max_output_tokens=None,
        temperature=0.2,
        request_timeout=30.0,
        base_url="http://localhost:11434",
        api_key="sk-test",
        output_profile="balanced",
        resolved_output_tokens=4096,
    )


async def _seed_run(
    session: AsyncSession,
    *,
    user_id: UUID = LOCAL_USER_ID,
    novel: Novel | None = None,
    with_job: bool = True,
    ghost_job: bool = False,
    provider: bool = True,
    analysis: str = CONSISTENCY_KEY,
) -> tuple[Novel, UUID, UUID | None]:
    """One run over two materialised scene versions, committed with its
    outcome. Returns (novel, run_id, job_id)."""
    if novel is None:
        novel = Novel(user_id=user_id, title="Buch")
        session.add(novel)
        await session.flush()
    job: Job | None = None
    if ghost_job:
        job_id: UUID | None = uuid4()
    elif with_job:
        job = Job(user_id=user_id, kind="check-consistency", payload={})
        session.add(job)
        await session.flush()
        job_id = job.id
    else:
        job_id = None
    versions = await materialise_scenes(
        session,
        user_id,
        [
            SceneSource(novel.id, uuid4(), "Mira ist 34."),
            SceneSource(novel.id, uuid4(), "Mira ist 37."),
        ],
    )
    ghost = Job(user_id=user_id, kind="check-consistency", payload={}) if ghost_job else None
    if ghost is not None:
        ghost.id = uuid4()
        job = ghost
        job_id = job.id
    run = await start_run(
        session,
        user_id,
        job=job,
        analysis=analysis,
        novel_id=novel.id,
        versions=versions,
        prompt=(
            PromptIdentity(
                analysis,
                await prompt_fingerprint(session, user_id, analysis, novel.id),
            )
            if provider
            else None
        ),
        schema={"type": "object"},
        resolved=_resolved() if provider else None,
    )
    if ghost_job:
        # The run names a job row that was never persisted: status reads null.
        run.job_id = uuid4()
    await finish_run(session, run, {"findings": 0, "run_id": str(run.id)})
    await session.commit()
    return novel, run.id, job_id if not ghost_job else run.job_id


async def _call(
    session: AsyncSession,
    *,
    user_id: UUID = LOCAL_USER_ID,
    run_id: UUID | None,
    job_id: UUID | None,
    status: str = "ok",
    error_code: str | None = None,
    input_tokens: int | None = 100,
    output_tokens: int | None = 50,
    cost_usd: float | None = 0.25,
    latency_ms: int = 10,
) -> None:
    session.add(
        LlmCall(
            user_id=user_id,
            novel_id=None,
            profile_id=None,
            job_id=job_id,
            run_id=run_id,
            task_key=CONSISTENCY_KEY,
            prompt_key=CONSISTENCY_KEY,
            provider_kind="fake",
            model="fake",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            status=status,
            error_code=error_code,
            prompt_text="SECRET PROMPT",
            response_text="SECRET ANSWER",
        )
    )
    await session.commit()


async def test_detail_reads_one_run_with_its_usage_record() -> None:
    async with Session() as session:
        novel, run_id, job_id = await _seed_run(session)
        finding = ConsistencyFinding(
            user_id=LOCAL_USER_ID,
            novel_id=novel.id,
            summary="Mira widerspricht sich",
            detail=None,
            status="pending",
            run_id=run_id,
        )
        session.add(finding)
        await session.commit()
        finding_id = finding.id
        await _call(session, run_id=run_id, job_id=job_id)
        await _call(
            session,
            run_id=run_id,
            job_id=job_id,
            status="error",
            error_code="extraction-failed",
            input_tokens=None,
            output_tokens=None,
            cost_usd=None,
            latency_ms=5,
        )
    async with _client() as client:
        listed = await client.get(f"/api/knowledge/novels/{novel.id}/runs")
        detail = await client.get(f"/api/knowledge/runs/{run_id}")
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()] == [str(run_id)]
    # The seeded job never ran through the lane, so it stands queued.
    assert listed.json()[0]["status"] == "queued"
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["analysis"] == CONSISTENCY_KEY
    assert body["prompt_key"] == CONSISTENCY_KEY
    assert len(body["prompt_version"]) == 64
    assert body["findings_count"] == 1
    assert body["findings"] == [
        {"id": str(finding_id), "summary": "Mira widerspricht sich", "status": "pending"}
    ]
    assert body["sources_count"] == 2 and len(body["sources"]) == 2
    assert all(
        set(source) == {"scene_id", "content_hash", "char_count"} for source in body["sources"]
    )
    assert all(len(source["content_hash"]) == 64 for source in body["sources"])
    # One usage record: two calls, one recorded failure; tokens and cost are
    # NULL because the failed call reported neither (unknown is not zero).
    assert body["usage"] == {
        "calls": 2,
        "errors": 1,
        "input_tokens": None,
        "output_tokens": None,
        "cost_usd": None,
        "latency_ms": 15,
    }
    assert len(body["calls"]) == 2
    assert all("prompt_text" not in call and "response_text" not in call for call in body["calls"])
    failed = next(call for call in body["calls"] if call["status"] == "error")
    assert failed["error_code"] == "extraction-failed" and failed["prompt_key"] == CONSISTENCY_KEY


async def test_mixed_job_and_run_calls_count_once() -> None:
    """A both-ids call and a job-only call beside it: the section 6.3
    predicate counts each exactly once — no double count, no drop. A call
    of another user naming the same run/job never counts, and a row
    recorded ok-but-coded counts as an error (each arm pinned alone)."""
    async with Session() as session:
        session.add(User(id=OTHER_USER))
        await session.commit()
        _novel, run_id, job_id = await _seed_run(session)
        assert job_id is not None
        await _call(session, run_id=run_id, job_id=job_id, cost_usd=0.5)
        await _call(session, run_id=None, job_id=job_id, cost_usd=0.25, latency_ms=7)
        await _call(
            session,
            user_id=OTHER_USER,
            run_id=run_id,
            job_id=job_id,
            cost_usd=9.99,
            latency_ms=100,
        )
        await _call(
            session,
            run_id=run_id,
            job_id=None,
            status="ok",
            error_code="extraction-failed",
            cost_usd=0.25,
            latency_ms=3,
        )
    async with _client() as client:
        detail = await client.get(f"/api/knowledge/runs/{run_id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["usage"] == {
        "calls": 3,
        "errors": 1,
        "input_tokens": 300,
        "output_tokens": 150,
        "cost_usd": 1.0,
        "latency_ms": 20,
    }


async def test_deterministic_run_reads_a_zero_call_record_and_ghost_job_reads_null_status() -> None:
    async with Session() as session:
        _novel, run_id, _job_id = await _seed_run(session, provider=False, with_job=False)
        _novel2, ghost_id, ghost_job = await _seed_run(session, novel=_novel, ghost_job=True)
        assert ghost_job is not None
    async with _client() as client:
        detail = await client.get(f"/api/knowledge/runs/{run_id}")
        ghost = await client.get(f"/api/knowledge/runs/{ghost_id}")
        listed = await client.get(f"/api/knowledge/novels/{_novel.id}/runs")
        over = await client.get(f"/api/knowledge/novels/{_novel.id}/runs", params={"limit": 201})
        under = await client.get(f"/api/knowledge/novels/{_novel.id}/runs", params={"limit": 0})
    assert detail.json()["provider_kind"] is None
    assert detail.json()["prompt_key"] is None
    assert detail.json()["status"] is None
    assert detail.json()["usage"] == {
        "calls": 0,
        "errors": 0,
        "input_tokens": None,
        "output_tokens": None,
        "cost_usd": None,
        "latency_ms": None,
    }
    assert ghost.json()["status"] is None
    ghost_in_list = next(row for row in listed.json() if row["id"] == str(ghost_id))
    assert ghost_in_list["status"] is None
    assert over.status_code == 422
    assert under.status_code == 422


async def test_list_is_newest_first_capped_and_filterable() -> None:
    async with Session() as session:
        novel, _first_id, _ = await _seed_run(session)
        _n, second_id, _ = await _seed_run(session, novel=novel)
        _n, third_id, _ = await _seed_run(
            session, novel=novel, analysis="knowledge.extract-entities"
        )
    async with _client() as client:
        capped = await client.get(f"/api/knowledge/novels/{novel.id}/runs", params={"limit": 2})
        filtered = await client.get(
            f"/api/knowledge/novels/{novel.id}/runs",
            params={"analysis": "knowledge.extract-entities"},
        )
    assert capped.status_code == 200
    # Newest first, exactly: the cap drops the oldest run, never a newer one.
    assert [row["id"] for row in capped.json()] == [str(third_id), str(second_id)]
    assert [row["id"] for row in filtered.json()] == [str(third_id)]


async def test_foreign_and_absent_read_as_404() -> None:
    async with Session() as session:
        session.add(User(id=OTHER_USER))
        await session.commit()
        novel, run_id, _job_id = await _seed_run(session, user_id=OTHER_USER)
    async with _client() as client:
        by_novel = await client.get(f"/api/knowledge/novels/{novel.id}/runs")
        by_run = await client.get(f"/api/knowledge/runs/{run_id}")
        absent = await client.get(f"/api/knowledge/runs/{uuid4()}")
        absent_novel = await client.get(f"/api/knowledge/novels/{uuid4()}/runs")
    assert by_novel.status_code == 404 and by_novel.json() == {"detail": "novel not found"}
    assert by_run.status_code == 404 and by_run.json() == {"detail": "run not found"}
    assert absent.status_code == 404
    assert absent_novel.status_code == 404


async def test_usage_aggregation_strict_default_and_known_sums_on_the_same_rows() -> None:
    """The 2.8 parameterization: default strict keeps section 6.3 exactly (any
    NULL figure nulls it); strict=False sums the known values (O2), NULL only
    when no call reported the figure."""
    async with Session() as session:
        _novel, run_id, job_id = await _seed_run(session)
        await _call(session, run_id=run_id, job_id=job_id)
        await _call(
            session,
            run_id=run_id,
            job_id=job_id,
            status="error",
            error_code="extraction-failed",
            input_tokens=None,
            output_tokens=None,
            cost_usd=None,
            latency_ms=5,
        )
        _n, null_run_id, null_job_id = await _seed_run(session, novel=_novel)
        await _call(
            session,
            run_id=null_run_id,
            job_id=null_job_id,
            status="error",
            error_code="extraction-failed",
            input_tokens=None,
            output_tokens=None,
            cost_usd=None,
            latency_ms=7,
        )
        strict = await usage_for_run(session, LOCAL_USER_ID, run_id, job_id)
        known = await usage_for_run(session, LOCAL_USER_ID, run_id, job_id, strict=False)
        known_null = await usage_for_run(
            session, LOCAL_USER_ID, null_run_id, null_job_id, strict=False
        )
    assert (strict.calls, strict.errors, strict.latency_ms) == (2, 1, 15)
    assert strict.input_tokens is None
    assert strict.output_tokens is None
    assert strict.cost_usd is None
    assert (known.calls, known.errors, known.latency_ms) == (2, 1, 15)
    assert known.input_tokens == 100
    assert known.output_tokens == 50
    assert known.cost_usd == pytest.approx(0.25)
    assert known_null.calls == 1
    assert known_null.input_tokens is None
    assert known_null.output_tokens is None
    assert known_null.cost_usd is None
    assert known_null.latency_ms == 7


async def test_usage_facts_cost_coverage_counts_in_both_readings() -> None:
    """Verify priced/unpriced coverage counts are factual in both readings
    (F2): a mixed run, a fully priced run and a fully unpriced run each
    carry the same counts strict or not; only the cost sum changes."""
    async with Session() as session:
        novel, mixed_id, mixed_job = await _seed_run(session)
        await _call(session, run_id=mixed_id, job_id=mixed_job, cost_usd=0.25)
        await _call(session, run_id=mixed_id, job_id=mixed_job, cost_usd=None)
        _n, priced_id, priced_job = await _seed_run(session, novel=novel)
        await _call(session, run_id=priced_id, job_id=priced_job, cost_usd=0.25)
        await _call(session, run_id=priced_id, job_id=priced_job, cost_usd=0.5)
        _n, unpriced_id, unpriced_job = await _seed_run(session, novel=novel)
        await _call(session, run_id=unpriced_id, job_id=unpriced_job, cost_usd=None)
        await _call(session, run_id=unpriced_id, job_id=unpriced_job, cost_usd=None)
        mixed_strict = await usage_for_run(session, LOCAL_USER_ID, mixed_id, mixed_job)
        mixed_known = await usage_for_run(session, LOCAL_USER_ID, mixed_id, mixed_job, strict=False)
        priced_strict = await usage_for_run(session, LOCAL_USER_ID, priced_id, priced_job)
        priced_known = await usage_for_run(
            session, LOCAL_USER_ID, priced_id, priced_job, strict=False
        )
        unpriced_strict = await usage_for_run(session, LOCAL_USER_ID, unpriced_id, unpriced_job)
        unpriced_known = await usage_for_run(
            session, LOCAL_USER_ID, unpriced_id, unpriced_job, strict=False
        )
    # (a) Mixed: strict nulls the cost sum; known sums the priced row.
    # The coverage counts are the same factual figures in both readings.
    assert mixed_known.cost_usd == pytest.approx(0.25)
    assert (mixed_known.priced_calls, mixed_known.unpriced_calls) == (1, 1)
    assert mixed_strict.cost_usd is None
    assert (mixed_strict.priced_calls, mixed_strict.unpriced_calls) == (1, 1)
    # (b) Fully priced: no unpriced calls and the same cost either way.
    assert priced_known.cost_usd == pytest.approx(0.75)
    assert priced_strict.cost_usd == pytest.approx(0.75)
    assert (priced_known.priced_calls, priced_known.unpriced_calls) == (2, 0)
    assert (priced_strict.priced_calls, priced_strict.unpriced_calls) == (2, 0)
    # (c) Fully unpriced: no priced calls, every call unpriced, cost NULL.
    assert unpriced_known.calls == 2
    assert unpriced_known.cost_usd is None
    assert unpriced_strict.cost_usd is None
    assert (unpriced_known.priced_calls, unpriced_known.unpriced_calls) == (0, unpriced_known.calls)
    assert (unpriced_strict.priced_calls, unpriced_strict.unpriced_calls) == (
        0,
        unpriced_strict.calls,
    )
