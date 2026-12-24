"""The anonymous model-usage summary (contract 2.8) and run-usage helpers.

``summarise`` reads ``llm_usage_daily``: totals, per-task groups and per-model
groups for a selectable period, UTC-day granular. Recorded sums are read over
the buckets that reported a figure, with unknown/priced coverage counters
beside every sum and NULL — never zero — when nothing known reported. A
priced-at-zero bucket (fake/local) sums to a real ``0.0`` with
``unpriced_calls == 0``. The query selects measure columns only; no prompt,
response or book fact exists in the table to leave through this read.

``AttemptUsage``, ``RunUsageAccumulator``, ``RunUsageSnapshot`` and
``attempt_cost`` are the kernel helpers knowledge handlers use to write a
run's aggregated usage snapshot once, under the same truth table as the bucket
writer.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID  # noqa: TC003

from pydantic import BaseModel
from sqlalchemy import func, select, tuple_

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.kernel.llm.resolution import ResolvedProvider

from app.kernel.llm.catalog import compute_cost
from app.kernel.llm.models import LlmUsageDaily

UsageDays = Literal[0, 7, 30, 90]
"""The selectable periods: 0 means all time."""


@dataclass(frozen=True)
class AttemptUsage:
    """One booked attempt's usage facts for a run snapshot accumulator."""

    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    latency_ms: int
    failed: bool


@dataclass(frozen=True)
class RunUsageSnapshot:
    """One run's aggregated usage written onto ``analysis_runs``.

    Token and cost sums are strict: NULL when any counted attempt did not
    report the figure, or when there were no calls. A deterministic run
    reads ``calls=0, errors=0`` with every sum NULL.
    """

    calls: int
    errors: int
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    latency_ms: int | None


class RunUsageAccumulator:
    """Accumulate attempts in memory and produce one strict snapshot."""

    def __init__(self) -> None:
        self._calls = 0
        self._errors = 0
        self._input_known = True
        self._input_sum = 0
        self._output_known = True
        self._output_sum = 0
        self._cost_known = True
        self._cost_sum = 0.0
        self._latency_sum = 0

    def add(self, attempt: AttemptUsage) -> None:
        self._calls += 1
        if attempt.failed:
            self._errors += 1
        if attempt.input_tokens is None:
            self._input_known = False
        else:
            self._input_sum += attempt.input_tokens
        if attempt.output_tokens is None:
            self._output_known = False
        else:
            self._output_sum += attempt.output_tokens
        if attempt.cost_usd is None:
            self._cost_known = False
        else:
            self._cost_sum += attempt.cost_usd
        self._latency_sum += attempt.latency_ms

    def snapshot(self) -> RunUsageSnapshot:
        if self._calls == 0:
            return RunUsageSnapshot(
                calls=0,
                errors=0,
                input_tokens=None,
                output_tokens=None,
                cost_usd=None,
                latency_ms=None,
            )
        return RunUsageSnapshot(
            calls=self._calls,
            errors=self._errors,
            input_tokens=self._input_sum if self._input_known else None,
            output_tokens=self._output_sum if self._output_known else None,
            cost_usd=self._cost_sum if self._cost_known else None,
            latency_ms=self._latency_sum,
        )


def attempt_cost(
    resolved: ResolvedProvider, input_tokens: int | None, output_tokens: int | None
) -> float | None:
    """One attempt's catalog cost from the same truth table as the bucket."""
    return compute_cost(
        resolved.info,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        base_url=resolved.base_url,
        kind=resolved.kind,
    )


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
    holds likewise.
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


def _figures(
    calls: Any,
    errors: Any,
    input_sum: Any,
    input_unknown: Any,
    output_sum: Any,
    output_unknown: Any,
    cost_sum: Any,
    priced: Any,
) -> UsageTotals:
    """Apply the bucket read rule: NULL only when nothing known reported."""
    call_count = int(calls)
    error_count = int(errors)
    priced_calls = int(priced)
    input_unknown_count = int(input_unknown)
    output_unknown_count = int(output_unknown)
    input_tokens = (
        None if call_count == 0 or input_unknown_count >= call_count else int(input_sum or 0)
    )
    output_tokens = (
        None if call_count == 0 or output_unknown_count >= call_count else int(output_sum or 0)
    )
    cost_usd = None if priced_calls == 0 else float(cost_sum or 0.0)
    return UsageTotals(
        calls=call_count,
        errors=error_count,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        priced_calls=priced_calls,
        unpriced_calls=call_count - priced_calls,
    )


async def summarise(session: AsyncSession, user_id: UUID, *, days: UsageDays) -> UsageSummary:
    """The requesting user's anonymous usage totals and grouped rows.

    ``days=0`` is all time; otherwise the window is UTC-day granular and
    includes every bucket with ``day >= (now(UTC) - timedelta(days=days)).date()``
    (the cutoff day is included whole). Both groupings come from the one
    statement (``GROUP BY GROUPING SETS``), so they partition the same
    snapshot. Groups order busiest first, then by their key, sorted in Python.
    """
    cutoff = None if days == 0 else (datetime.now(UTC) - timedelta(days=days)).date()
    statement = select(
        LlmUsageDaily.task_key,
        LlmUsageDaily.model,
        LlmUsageDaily.provider_kind,
        func.grouping(LlmUsageDaily.task_key).label("task_grouping"),
        func.grouping(LlmUsageDaily.model).label("model_grouping"),
        func.sum(LlmUsageDaily.calls).label("calls"),
        func.sum(LlmUsageDaily.errors).label("errors"),
        func.sum(LlmUsageDaily.input_tokens).label("input_tokens"),
        func.sum(LlmUsageDaily.input_tokens_unknown).label("input_tokens_unknown"),
        func.sum(LlmUsageDaily.output_tokens).label("output_tokens"),
        func.sum(LlmUsageDaily.output_tokens_unknown).label("output_tokens_unknown"),
        func.sum(LlmUsageDaily.cost_usd).label("cost_usd"),
        func.sum(LlmUsageDaily.priced_calls).label("priced_calls"),
    ).where(LlmUsageDaily.user_id == user_id)
    if cutoff is not None:
        statement = statement.where(LlmUsageDaily.day >= cutoff)
    statement = statement.group_by(
        func.grouping_sets(
            tuple_(LlmUsageDaily.task_key),
            tuple_(LlmUsageDaily.model, LlmUsageDaily.provider_kind),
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
        input_tokens_unknown,
        output_tokens,
        output_tokens_unknown,
        cost_usd,
        priced_calls,
    ) in rows:
        figures = _figures(
            calls,
            errors,
            input_tokens,
            input_tokens_unknown,
            output_tokens,
            output_tokens_unknown,
            cost_usd,
            priced_calls,
        )
        if int(task_grouping) == 0:
            by_task.append(TaskUsage(task_key=task_key, **figures.model_dump()))
        elif int(model_grouping) == 0:
            by_model.append(
                ModelUsage(
                    model=model,
                    provider_kind=provider_kind,
                    **figures.model_dump(),
                )
            )
    by_task.sort(key=lambda group: (-group.calls, group.task_key))
    by_model.sort(key=lambda group: (-group.calls, group.model, group.provider_kind))
    return UsageSummary(
        period_days=days, totals=_totals(by_task), by_task=by_task, by_model=by_model
    )
