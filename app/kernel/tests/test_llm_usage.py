"""The anonymous usage summary (contract 2.8): totals, by-task and by-model
aggregates over `llm_usage_daily`, user-scoped, period-filtered.

Seeded by direct bucket rows: figures are what's under test, no provider runs.
Cost semantics are O2's settled reading: recorded sums over priced buckets,
coverage counts beside them, NULL only when nothing known reported — a
priced-at-zero row is a real zero. The period window is UTC-day granular.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.api.main import app as real_app
from app.kernel.auth import current_user_id
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.llm.catalog import ModelInfo
from app.kernel.llm.models import LlmUsageDaily
from app.kernel.llm.resolution import ResolvedProvider
from app.kernel.llm.router import router as llm_router
from app.kernel.llm.usage import (
    AttemptUsage,
    RunUsageAccumulator,
    RunUsageSnapshot,
    attempt_cost,
    summarise,
)

USER_A = uuid4()
USER_B = uuid4()


@pytest.fixture
async def users(empty_tables: None) -> None:
    await seed_user(USER_A)
    await seed_user(USER_B)


async def _bucket(
    session: AsyncSession,
    *,
    user_id: UUID = USER_A,
    task_key: str = "writing.continuation",
    provider_kind: str = "fake",
    model: str = "fake",
    day: Any = None,
    calls: int = 1,
    errors: int = 0,
    input_tokens: int = 0,
    input_tokens_unknown: int = 0,
    output_tokens: int = 0,
    output_tokens_unknown: int = 0,
    cost_usd: float = 0.0,
    priced_calls: int = 0,
) -> None:
    session.add(
        LlmUsageDaily(
            user_id=user_id,
            day=day or datetime.now(UTC).date(),
            task_key=task_key,
            provider_kind=provider_kind,
            model=model,
            calls=calls,
            errors=errors,
            input_tokens=input_tokens,
            input_tokens_unknown=input_tokens_unknown,
            output_tokens=output_tokens,
            output_tokens_unknown=output_tokens_unknown,
            cost_usd=cost_usd,
            priced_calls=priced_calls,
        )
    )
    await session.commit()


@pytest.mark.usefixtures("users")
async def test_summary_totals_and_by_task_sum_recorded_cost_with_coverage() -> None:
    async with Session() as session:
        await _bucket(
            session,
            calls=3,
            errors=1,
            input_tokens=31_000,
            input_tokens_unknown=1,
            output_tokens=20_500,
            output_tokens_unknown=1,
            cost_usd=0.6,
            priced_calls=2,
        )
        await _bucket(
            session,
            task_key="chat.ask",
            input_tokens=30_000,
            output_tokens=20_000,
            cost_usd=0.3,
            priced_calls=1,
        )
        summary = await summarise(session, USER_A, days=30)

    assert summary.period_days == 30
    assert summary.totals.calls == 4
    assert summary.totals.errors == 1
    assert summary.totals.input_tokens == 61_000
    assert summary.totals.output_tokens == 40_500
    assert summary.totals.cost_usd == 0.9
    assert summary.totals.priced_calls == 3
    assert summary.totals.unpriced_calls == 1

    busiest = summary.by_task[0]
    assert busiest.task_key == "writing.continuation"
    assert busiest.calls == 3
    assert busiest.errors == 1
    assert busiest.input_tokens == 31_000
    assert busiest.cost_usd == pytest.approx(0.6)
    assert busiest.priced_calls == 2
    assert busiest.unpriced_calls == 1
    assert sum(group.calls for group in summary.by_task) == summary.totals.calls
    assert sum(group.calls for group in summary.by_model) == summary.totals.calls
    assert sum(group.priced_calls for group in summary.by_model) == summary.totals.priced_calls
    assert sum(group.unpriced_calls for group in summary.by_model) == summary.totals.unpriced_calls
    if summary.totals.cost_usd is not None:
        assert sum(group.cost_usd or 0 for group in summary.by_model) == pytest.approx(
            summary.totals.cost_usd
        )


@pytest.mark.usefixtures("users")
async def test_summary_all_null_tokens_group_is_null_not_zero() -> None:
    async with Session() as session:
        await _bucket(
            session,
            task_key="chat.ask",
            calls=2,
            errors=2,
            input_tokens_unknown=2,
            output_tokens_unknown=2,
            priced_calls=0,
        )
        summary = await summarise(session, USER_A, days=30)

    (group,) = summary.by_task
    assert group.input_tokens is None
    assert group.output_tokens is None
    assert group.cost_usd is None
    assert group.unpriced_calls == group.calls
    assert summary.totals.input_tokens is None
    assert summary.totals.cost_usd is None


@pytest.mark.usefixtures("users")
async def test_unknown_and_zero_stay_distinguishable() -> None:
    async with Session() as session:
        await _bucket(
            session,
            task_key="zero.tokens",
            calls=1,
            input_tokens=0,
            input_tokens_unknown=0,
            output_tokens=0,
            output_tokens_unknown=0,
            cost_usd=0.0,
            priced_calls=1,
        )
        await _bucket(
            session,
            task_key="all.unknown",
            calls=1,
            input_tokens_unknown=1,
            output_tokens_unknown=1,
            priced_calls=0,
        )
        summary = await summarise(session, USER_A, days=30)

    groups = {group.task_key: group for group in summary.by_task}
    zero = groups["zero.tokens"]
    assert zero.input_tokens == 0
    assert zero.output_tokens == 0
    assert zero.cost_usd == 0.0
    assert zero.priced_calls == 1
    unknown = groups["all.unknown"]
    assert unknown.input_tokens is None
    assert unknown.output_tokens is None
    assert unknown.cost_usd is None
    assert unknown.unpriced_calls == 1


@pytest.mark.usefixtures("users")
async def test_summary_never_counts_another_user() -> None:
    async with Session() as session:
        await _bucket(
            session, input_tokens=10_000, output_tokens=5_000, cost_usd=0.2, priced_calls=1
        )
        await _bucket(
            session,
            user_id=USER_B,
            task_key="chat.ask",
            input_tokens=99_000,
            output_tokens=99_000,
            cost_usd=9.99,
            priced_calls=1,
        )
        summary = await summarise(session, USER_A, days=30)

    assert summary.totals.calls == 1
    assert summary.totals.cost_usd == pytest.approx(0.2)
    assert [group.task_key for group in summary.by_task] == ["writing.continuation"]


@pytest.mark.usefixtures("users")
async def test_summary_periods_use_utc_day_window_with_cutoff_day_included() -> None:
    today = datetime.now(UTC).date()
    async with Session() as session:
        await _bucket(
            session,
            day=today - timedelta(days=3),
            input_tokens=100,
            output_tokens=50,
            cost_usd=0.1,
            priced_calls=1,
        )
        await _bucket(
            session,
            day=today - timedelta(days=7),
            input_tokens=100,
            output_tokens=50,
            cost_usd=0.1,
            priced_calls=1,
        )
        await _bucket(
            session,
            day=today - timedelta(days=8),
            input_tokens=200,
            output_tokens=60,
            cost_usd=0.2,
            priced_calls=1,
        )

        week = await summarise(session, USER_A, days=7)
        ninety = await summarise(session, USER_A, days=90)
        everything = await summarise(session, USER_A, days=0)

    assert week.totals.calls == 2
    assert [group.calls for group in week.by_task] == [2]
    assert ninety.totals.calls == 3
    assert everything.totals.calls == 3
    assert everything.period_days == 0


@pytest.mark.usefixtures("users")
async def test_summary_empty_period_answers_null_figures_and_zero_calls() -> None:
    today = datetime.now(UTC).date()
    async with Session() as session:
        await _bucket(session, day=today - timedelta(days=40))
        week = await summarise(session, USER_A, days=7)

    assert week.by_task == []
    assert week.by_model == []
    assert week.totals.calls == 0
    assert week.totals.input_tokens is None
    assert week.totals.cost_usd is None


def test_summary_rejects_unknown_days() -> None:
    app = FastAPI()
    app.include_router(llm_router)
    app.dependency_overrides[current_user_id] = lambda: USER_A
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/llm-calls/summary", params={"days": 31})
    assert response.status_code == 422


@pytest.mark.usefixtures("users")
async def test_summary_route_answers_a_valid_period_through_the_real_app() -> None:
    async with Session() as session:
        await _bucket(session, input_tokens=100, output_tokens=50, cost_usd=0.1, priced_calls=1)
    real_app.dependency_overrides[current_user_id] = lambda: USER_A
    try:
        transport = ASGITransport(app=real_app)
        async with AsyncClient(transport=transport, base_url="http://localhost") as client:
            response = await client.get("/api/llm-calls/summary", params={"days": 30})
    finally:
        real_app.dependency_overrides.pop(current_user_id, None)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["period_days"] == 30
    assert body["totals"]["calls"] == 1
    assert body["totals"]["cost_usd"] == 0.1
    assert "prompt" not in response.text and "response_text" not in response.text


@pytest.mark.usefixtures("users")
async def test_summary_groups_order_calls_desc_then_task_key_asc() -> None:
    async with Session() as session:
        await _bucket(session, task_key="b.task", calls=2)
        await _bucket(session, task_key="a.task", calls=2)
        await _bucket(session, task_key="z.task", calls=3)
        summary = await summarise(session, USER_A, days=30)

    assert [(group.task_key, group.calls) for group in summary.by_task] == [
        ("z.task", 3),
        ("a.task", 2),
        ("b.task", 2),
    ]


@pytest.mark.usefixtures("users")
async def test_summary_by_model_groups_and_never_counts_another_user() -> None:
    async with Session() as session:
        await _bucket(
            session,
            model="model-alpha",
            provider_kind="fake",
            calls=2,
            input_tokens=300,
            output_tokens=110,
            cost_usd=0.3,
            priced_calls=2,
        )
        await _bucket(
            session,
            model="model-beta",
            provider_kind="openai",
            calls=1,
            errors=1,
            input_tokens=1_000,
            output_tokens=500,
            priced_calls=0,
        )
        await _bucket(
            session,
            user_id=USER_B,
            model="model-alpha",
            provider_kind="fake",
            input_tokens=99_000,
            output_tokens=99_000,
            cost_usd=9.99,
            priced_calls=1,
        )
        summary = await summarise(session, USER_A, days=30)

    assert [(group.model, group.provider_kind) for group in summary.by_model] == [
        ("model-alpha", "fake"),
        ("model-beta", "openai"),
    ]
    alpha, beta = summary.by_model
    assert alpha.calls == 2
    assert alpha.errors == 0
    assert alpha.input_tokens == 300
    assert alpha.output_tokens == 110
    assert alpha.cost_usd == pytest.approx(0.3)
    assert alpha.priced_calls == 2
    assert alpha.unpriced_calls == 0
    assert beta.calls == 1
    assert beta.errors == 1
    assert beta.input_tokens == 1_000
    assert beta.output_tokens == 500
    assert beta.cost_usd is None
    assert beta.priced_calls == 0
    assert beta.unpriced_calls == 1
    assert sum(group.calls for group in summary.by_model) == summary.totals.calls == 3
    assert summary.totals.errors == 1
    assert sum(group.priced_calls for group in summary.by_model) == summary.totals.priced_calls
    assert sum(group.unpriced_calls for group in summary.by_model) == summary.totals.unpriced_calls


@pytest.mark.usefixtures("users")
async def test_summary_by_model_orders_calls_desc_then_model_then_provider_asc() -> None:
    async with Session() as session:
        await _bucket(session, model="same-model", provider_kind="zeta")
        await _bucket(session, model="same-model", provider_kind="alpha")
        await _bucket(session, model="a-model", provider_kind="zeta")
        await _bucket(session, model="z-model", provider_kind="zeta", calls=2)
        summary = await summarise(session, USER_A, days=30)

    assert [(group.model, group.provider_kind, group.calls) for group in summary.by_model] == [
        ("z-model", "zeta", 2),
        ("a-model", "zeta", 1),
        ("same-model", "alpha", 1),
        ("same-model", "zeta", 1),
    ]


ACME = ModelInfo(
    context_window=100_000,
    max_output_tokens=4_096,
    input_price_per_mtok=3.0,
    output_price_per_mtok=15.0,
    supports_json_schema=True,
    supports_tools=True,
    supports_vision=False,
)


def _resolved(
    *,
    kind: str = "openai-chat",
    model: str = "acme/turbo-3",
    base_url: str = "https://api.vendor.example/v1",
    info: ModelInfo | None = ACME,
) -> ResolvedProvider:
    return ResolvedProvider(
        provider=None,  # type: ignore[arg-type]
        profile_id=None,
        kind=kind,
        model=model,
        context_window=None,
        max_output_tokens=None,
        temperature=None,
        request_timeout=None,
        base_url=base_url,
        api_key=None,
        info=info,
    )


def test_attempt_cost_uses_the_catalog_truth_table() -> None:
    assert attempt_cost(_resolved(), 1_000, 2_000) == pytest.approx(0.033)
    assert attempt_cost(_resolved(kind="fake", info=None), 1_000, 2_000) == 0.0
    assert attempt_cost(_resolved(base_url="http://127.0.0.1:11434/v1"), 1_000, 2_000) == 0.0
    assert attempt_cost(_resolved(info=None), 1_000, 2_000) is None
    assert attempt_cost(_resolved(), None, 2_000) is None


def test_run_usage_accumulator_sums_strictly_and_counts_failures() -> None:
    empty = RunUsageAccumulator().snapshot()
    assert empty == RunUsageSnapshot(
        calls=0,
        errors=0,
        input_tokens=None,
        output_tokens=None,
        cost_usd=None,
        latency_ms=None,
    )

    accumulator = RunUsageAccumulator()
    accumulator.add(
        AttemptUsage(
            input_tokens=100,
            output_tokens=50,
            cost_usd=0.25,
            latency_ms=10,
            failed=False,
        )
    )
    accumulator.add(
        AttemptUsage(
            input_tokens=200,
            output_tokens=60,
            cost_usd=0.5,
            latency_ms=7,
            failed=True,
        )
    )
    snapshot = accumulator.snapshot()
    assert snapshot == RunUsageSnapshot(
        calls=2,
        errors=1,
        input_tokens=300,
        output_tokens=110,
        cost_usd=0.75,
        latency_ms=17,
    )

    strict = RunUsageAccumulator()
    strict.add(
        AttemptUsage(input_tokens=None, output_tokens=10, cost_usd=None, latency_ms=5, failed=False)
    )
    assert strict.snapshot() == RunUsageSnapshot(
        calls=1,
        errors=0,
        input_tokens=None,
        output_tokens=10,
        cost_usd=None,
        latency_ms=5,
    )
