"""Knowledge's strict analysis-run usage accumulator and snapshot types.

Extraction and consistency accumulate the attempts of one committing
execution here and hand the snapshot to :func:`finish_run`. The policy is
knowledge-specific: token and cost sums are strict, NULL when any counted
attempt did not report the figure or when there were no calls. The shared
pricing helper stays in the kernel (``app.kernel.llm.usage.attempt_cost``), the
way the anonymous daily bucket does.
"""

from dataclasses import dataclass

from app.kernel.llm.contract import MAX_TOKEN_COUNT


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
        if attempt.input_tokens is None or self._input_sum + attempt.input_tokens > MAX_TOKEN_COUNT:
            self._input_known = False
        else:
            self._input_sum += attempt.input_tokens
        if (
            attempt.output_tokens is None
            or self._output_sum + attempt.output_tokens > MAX_TOKEN_COUNT
        ):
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
