"""Knowledge's strict run-usage accumulator: sums known figures strictly."""

from app.capabilities.knowledge.usage_snapshot import (
    AttemptUsage,
    RunUsageAccumulator,
    RunUsageSnapshot,
)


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
