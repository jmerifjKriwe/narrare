"""The llm_calls usage summary (contract 2.8): totals, by-task and by-model
aggregates over the audit, user-scoped, period-filtered.

Seeded by direct rows (the ``test_llm_audit`` pattern): figures are what's
under test, no provider runs. Cost semantics are O2's settled reading:
recorded sums over priced rows, coverage counts beside them, NULL only
when nothing known reported — a priced-at-zero row is a real zero.
"""

from datetime import UTC, datetime, timedelta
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
from app.kernel.llm.models import ERROR, OK, LlmCall
from app.kernel.llm.router import router as llm_router
from app.kernel.llm.usage import summarise

USER_A = uuid4()
USER_B = uuid4()


@pytest.fixture
async def users(empty_tables: None) -> None:
    """The two users the scoped rows need: the key reaches users."""
    await seed_user(USER_A)
    await seed_user(USER_B)


async def _call(
    session: AsyncSession,
    *,
    user_id: UUID = USER_A,
    task_key: str = "writing.continuation",
    status: str = OK,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cost_usd: float | None = None,
    age_days: int = 0,
    model: str = "fake",
    provider_kind: str = "fake",
) -> None:
    """One direct audit row at the given age, committed inside the helper."""
    session.add(
        LlmCall(
            user_id=user_id,
            task_key=task_key,
            prompt_key=None,
            provider_kind=provider_kind,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            latency_ms=1,
            status=status,
            error=None,
            error_code=None,
            prompt_text="SECRET PROMPT",
            response_text="SECRET ANSWER",
            created_at=datetime.now(UTC) - timedelta(days=age_days),
        )
    )
    await session.commit()


@pytest.mark.usefixtures("users")
async def test_summary_totals_and_by_task_sum_recorded_cost_with_coverage() -> None:
    """Verify totals and the busiest group sum priced rows with coverage counts."""
    async with Session() as session:
        await _call(session, input_tokens=30_000, output_tokens=20_000, cost_usd=0.6)
        await _call(session, status=ERROR)
        await _call(session, input_tokens=1_000, output_tokens=500, cost_usd=0.0)
        await _call(
            session, task_key="chat.ask", input_tokens=30_000, output_tokens=20_000, cost_usd=0.3
        )
        summary = await summarise(session, USER_A, days=30)

    assert summary.period_days == 30
    assert summary.totals.calls == 4
    assert summary.totals.errors == 1
    assert summary.totals.input_tokens == 61_000
    assert summary.totals.output_tokens == 40_500
    # Exact, not approx: totals round to the catalog's 6 decimals, so a
    # 0.6 + 0.3 payload can never carry 0.8999999999999999.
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
    # Same-snapshot cross-grouping invariants (F1): by-model partitions
    # the same rows as the totals, including coverage and cost.
    assert sum(group.calls for group in summary.by_model) == summary.totals.calls
    assert sum(group.priced_calls for group in summary.by_model) == summary.totals.priced_calls
    assert sum(group.unpriced_calls for group in summary.by_model) == summary.totals.unpriced_calls
    if summary.totals.cost_usd is not None:
        assert sum(group.cost_usd or 0 for group in summary.by_model) == pytest.approx(
            summary.totals.cost_usd
        )


@pytest.mark.usefixtures("users")
async def test_summary_all_null_tokens_group_is_null_not_zero() -> None:
    """Verify a group with no reported figure reads NULL, never an invented zero."""
    async with Session() as session:
        await _call(session, task_key="chat.ask", status=ERROR)
        await _call(session, task_key="chat.ask", status=ERROR)
        summary = await summarise(session, USER_A, days=30)

    (group,) = summary.by_task
    assert group.input_tokens is None
    assert group.output_tokens is None
    assert group.cost_usd is None
    assert group.unpriced_calls == group.calls
    assert summary.totals.input_tokens is None
    assert summary.totals.cost_usd is None


@pytest.mark.usefixtures("users")
async def test_summary_never_counts_another_user() -> None:
    """Verify a second user's priced row appears in no total and no group."""
    async with Session() as session:
        await _call(session, input_tokens=10_000, output_tokens=5_000, cost_usd=0.2)
        await _call(
            session,
            user_id=USER_B,
            task_key="chat.ask",
            input_tokens=99_000,
            output_tokens=99_000,
            cost_usd=9.99,
        )
        summary = await summarise(session, USER_A, days=30)

    assert summary.totals.calls == 1
    assert summary.totals.cost_usd == pytest.approx(0.2)
    assert [group.task_key for group in summary.by_task] == ["writing.continuation"]


@pytest.mark.usefixtures("users")
async def test_summary_periods_and_empty() -> None:
    """Verify the period windows: 7 days excludes both aged rows, 90 and all include."""
    async with Session() as session:
        await _call(session, input_tokens=100, output_tokens=50, cost_usd=0.1, age_days=8)
        await _call(session, input_tokens=200, output_tokens=60, cost_usd=0.2, age_days=40)

        week = await summarise(session, USER_A, days=7)
        quarter = await summarise(session, USER_A, days=90)
        everything = await summarise(session, USER_A, days=0)

    assert week.by_task == []
    assert week.by_model == []
    assert week.totals.calls == 0
    assert week.totals.input_tokens is None
    assert week.totals.cost_usd is None
    assert quarter.totals.calls == 2
    assert everything.totals.calls == 2
    assert everything.period_days == 0


def test_summary_rejects_unknown_days() -> None:
    """Verify an unknown period answers 422 before any session work."""
    app = FastAPI()
    app.include_router(llm_router)
    app.dependency_overrides[current_user_id] = lambda: USER_A
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/llm-calls/summary", params={"days": 31})
    assert response.status_code == 422


@pytest.mark.usefixtures("users")
async def test_summary_route_answers_a_valid_period_through_the_real_app() -> None:
    """Verify the wire path: a valid period answers 200 with the caller's
    totals (the query string arrives as text; the route coerces it)."""
    async with Session() as session:
        await _call(session, input_tokens=100, output_tokens=50, cost_usd=0.1)
    real_app.dependency_overrides[current_user_id] = lambda: USER_A
    try:
        transport = ASGITransport(app=real_app)
        async with AsyncClient(transport=transport, base_url="http://localhost") as client:
            response = await client.get("/api/llm-calls/summary", params={"days": 30})
    finally:
        real_app.dependency_overrides.pop(current_user_id, None)
    assert response.status_code == 200, response.text
    # The seeded rows carry prompt/response texts; neither ever leaves
    # the audit through this read.
    assert "SECRET PROMPT" not in response.text
    assert "SECRET ANSWER" not in response.text
    body = response.json()
    assert body["period_days"] == 30
    assert body["totals"]["calls"] == 1
    assert body["totals"]["cost_usd"] == 0.1


@pytest.mark.usefixtures("users")
async def test_summary_groups_order_calls_desc_then_task_key_asc() -> None:
    """Verify the ordering tiebreak: equal-call groups sort by task key asc,
    below the busiest group (calls DESC first)."""
    async with Session() as session:
        await _call(session, task_key="b.task", input_tokens=10, output_tokens=5, cost_usd=0.1)
        await _call(session, task_key="b.task", input_tokens=10, output_tokens=5, cost_usd=0.1)
        await _call(session, task_key="a.task", input_tokens=10, output_tokens=5, cost_usd=0.1)
        await _call(session, task_key="a.task", input_tokens=10, output_tokens=5, cost_usd=0.1)
        await _call(session, task_key="z.task", input_tokens=10, output_tokens=5, cost_usd=0.1)
        await _call(session, task_key="z.task", input_tokens=10, output_tokens=5, cost_usd=0.1)
        await _call(session, task_key="z.task", input_tokens=10, output_tokens=5, cost_usd=0.1)
        summary = await summarise(session, USER_A, days=30)

    assert [(group.task_key, group.calls) for group in summary.by_task] == [
        ("z.task", 3),
        ("a.task", 2),
        ("b.task", 2),
    ]


@pytest.mark.usefixtures("users")
async def test_summary_by_model_groups_and_never_counts_another_user() -> None:
    """Verify the per-model groups: two models under one task carry exact
    calls/cost/coverage, the other user's row on the same model string is
    absent, and the model groups sum to the totals' calls."""
    async with Session() as session:
        await _call(
            session,
            model="model-alpha",
            provider_kind="fake",
            input_tokens=100,
            output_tokens=50,
            cost_usd=0.1,
        )
        await _call(
            session,
            model="model-alpha",
            provider_kind="fake",
            input_tokens=200,
            output_tokens=60,
            cost_usd=0.2,
        )
        await _call(
            session,
            model="model-beta",
            provider_kind="openai",
            status=ERROR,
            input_tokens=1_000,
            output_tokens=500,
            cost_usd=None,
        )
        await _call(
            session,
            user_id=USER_B,
            model="model-alpha",
            provider_kind="fake",
            input_tokens=99_000,
            output_tokens=99_000,
            cost_usd=9.99,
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
    # Cross-grouping invariants on the same response: the by-model groups
    # partition the same one-statement snapshot as the totals/by-task
    # groups, including priced/unpriced coverage (F1).
    assert sum(group.priced_calls for group in summary.by_model) == summary.totals.priced_calls
    assert sum(group.unpriced_calls for group in summary.by_model) == summary.totals.unpriced_calls
    if summary.totals.cost_usd is not None:
        assert sum(group.cost_usd or 0 for group in summary.by_model) == pytest.approx(
            summary.totals.cost_usd
        )


@pytest.mark.usefixtures("users")
async def test_summary_by_model_orders_calls_desc_then_model_then_provider_asc() -> None:
    """Verify the by-model ordering tiebreaks: equal-call groups sort by
    model asc, then provider kind asc, below the busiest group."""
    async with Session() as session:
        await _call(
            session, model="same-model", provider_kind="zeta", cost_usd=0.1, input_tokens=10
        )
        await _call(
            session, model="same-model", provider_kind="alpha", cost_usd=0.1, input_tokens=10
        )
        await _call(session, model="a-model", provider_kind="zeta", cost_usd=0.1, input_tokens=10)
        await _call(session, model="z-model", provider_kind="zeta", cost_usd=0.1, input_tokens=10)
        await _call(session, model="z-model", provider_kind="zeta", cost_usd=0.1, input_tokens=10)
        summary = await summarise(session, USER_A, days=30)

    assert [(group.model, group.provider_kind, group.calls) for group in summary.by_model] == [
        ("z-model", "zeta", 2),
        ("a-model", "zeta", 1),
        ("same-model", "alpha", 1),
        ("same-model", "zeta", 1),
    ]
