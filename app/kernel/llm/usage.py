"""The model-call usage summary (contract 2.8): one user-scoped aggregate
read over the ``llm_calls`` audit — totals, per-task groups and per-model
groups for a selectable period.

Kernel machinery beside the table it reads, like the jobs lane's read
route: every surface that wants spend history reads the same numbers
here. Semantics are the design's settled O2 reading: recorded sums over
the rows that reported a figure, priced/unpriced coverage counts beside
every sum, and NULL — never zero — when nothing known reported. A
priced-at-zero row (fake/local) sums to a real ``0.0`` with
``unpriced_calls == 0``. The query selects measure columns only; prompt
and response texts never leave the audit through this read.
"""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Literal
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel
from sqlalchemy import func, select, tuple_

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

from app.kernel.db.base import ScopedRepository
from app.kernel.llm.models import ERROR, LlmCall

UsageDays = Literal[0, 7, 30, 90]
"""The selectable periods: 0 means all time."""


class LlmCallRepository(ScopedRepository[LlmCall]):
    """The audit through the narrowed base: every read starts user-scoped."""

    model = LlmCall


class UsageTotals(BaseModel):
    """One aggregate's measures: calls and errors always count; tokens and
    cost are NULL when no counted call reported them."""

    calls: int
    errors: int
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    priced_calls: int
    unpriced_calls: int


class TaskUsage(UsageTotals):
    """One task key's measures, tokens and cost included."""

    task_key: str


class ModelUsage(UsageTotals):
    """One model's measures under one provider kind, tokens and cost included."""

    model: str
    provider_kind: str


class UsageSummary(BaseModel):
    """The summary payload: the period, its totals and the grouped rows.

    Totals are summed in Python from the by-task groups, so
    ``sum(by_task.calls) == totals.calls`` holds by construction. Both
    groupings come from the one statement that reads them, so they
    partition the same snapshot and ``sum(by_model.calls) == totals.calls``
    holds likewise (never by a second read racing a committing call).
    """

    period_days: int
    totals: UsageTotals
    by_task: list[TaskUsage]
    by_model: list[ModelUsage]


def _totals(groups: list[TaskUsage]) -> UsageTotals:
    """Sum the groups into the totals row: a token figure is NULL only
    when every group is NULL; cost is NULL when no call was priced."""
    priced = sum(group.priced_calls for group in groups)
    return UsageTotals(
        calls=sum(group.calls for group in groups),
        errors=sum(group.errors for group in groups),
        input_tokens=(
            None
            if all(group.input_tokens is None for group in groups)
            else sum(group.input_tokens or 0 for group in groups)
        ),
        output_tokens=(
            None
            if all(group.output_tokens is None for group in groups)
            else sum(group.output_tokens or 0 for group in groups)
        ),
        cost_usd=(
            None if priced == 0 else round(sum(group.cost_usd or 0.0 for group in groups), 6)
        ),
        priced_calls=priced,
        unpriced_calls=sum(group.unpriced_calls for group in groups),
    )


async def summarise(session: AsyncSession, user_id: UUID, *, days: UsageDays) -> UsageSummary:
    """The requesting user's audit totals and grouped rows for the period.

    ``days=0`` is all time; otherwise the window opens at
    ``now(UTC) - days``, computed here in Python. Both groupings come
    from the one statement below (``GROUP BY GROUPING SETS ((task_key),
    (model, provider_kind))``), so they partition the same snapshot:
    ``sum(by_model.calls) == totals.calls`` holds for that statement,
    never by a second read racing a call that commits between reads.
    Groups order busiest first, then by their key (task key, or model
    then provider kind), sorted here in Python. Totals stay summed
    from the by-task groups, unchanged by the by-model grouping.
    """
    repository = LlmCallRepository(session, user_id)
    cutoff = None if days == 0 else datetime.now(UTC) - timedelta(days=days)
    statement = select(
        LlmCall.task_key,
        LlmCall.model,
        LlmCall.provider_kind,
        func.grouping(LlmCall.task_key).label("task_grouping"),
        func.grouping(LlmCall.model).label("model_grouping"),
        func.count().label("calls"),
        func.count().filter(LlmCall.status == ERROR).label("errors"),
        func.sum(LlmCall.input_tokens).label("input_tokens"),
        func.sum(LlmCall.output_tokens).label("output_tokens"),
        func.sum(LlmCall.cost_usd).label("cost_usd"),
        func.count(LlmCall.cost_usd).label("priced_calls"),
    ).where(repository.owned())
    if cutoff is not None:
        statement = statement.where(LlmCall.created_at >= cutoff)
    statement = statement.group_by(
        func.grouping_sets(
            tuple_(LlmCall.task_key),
            tuple_(LlmCall.model, LlmCall.provider_kind),
        )
    )
    rows = (await session.execute(statement)).all()
    by_task: list[TaskUsage] = []
    by_model: list[ModelUsage] = []
    for (
        task_key,
        model,
        provider_kind,
        task_grouping,
        model_grouping,
        calls,
        errors,
        input_tokens,
        output_tokens,
        cost_usd,
        priced_calls,
    ) in rows:
        if int(task_grouping) == 0:
            by_task.append(
                TaskUsage(
                    task_key=task_key,
                    calls=int(calls),
                    errors=int(errors),
                    input_tokens=None if input_tokens is None else int(input_tokens),
                    output_tokens=None if output_tokens is None else int(output_tokens),
                    cost_usd=None if cost_usd is None else float(cost_usd),
                    priced_calls=int(priced_calls),
                    unpriced_calls=int(calls) - int(priced_calls),
                )
            )
        elif int(model_grouping) == 0:
            by_model.append(
                ModelUsage(
                    model=model,
                    provider_kind=provider_kind,
                    calls=int(calls),
                    errors=int(errors),
                    input_tokens=None if input_tokens is None else int(input_tokens),
                    output_tokens=None if output_tokens is None else int(output_tokens),
                    cost_usd=None if cost_usd is None else float(cost_usd),
                    priced_calls=int(priced_calls),
                    unpriced_calls=int(calls) - int(priced_calls),
                )
            )
    by_task.sort(key=lambda group: (-group.calls, group.task_key))
    by_model.sort(key=lambda group: (-group.calls, group.model, group.provider_kind))
    return UsageSummary(
        period_days=days, totals=_totals(by_task), by_task=by_task, by_model=by_model
    )
