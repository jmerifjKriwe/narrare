"""Descriptive comparisons of validated local evaluation records."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from math import comb
from random import Random
from statistics import fmean, quantiles
from typing import TYPE_CHECKING, cast

from .contract import LEAF_PATHS, METRICS, canonical_json, condition_fields

if TYPE_CHECKING:
    from .contract import CaseResult, RunRecord

MIN_PAIRS_FOR_INTERVAL = 10
_NOTICE = (
    "Descriptive figures on few independent cases; they support no claim "
    "of a difference or of equivalence."
)


@dataclass(frozen=True)
class Aggregate:
    mean: float | None
    n_defined: int
    n_error: int
    defined: bool


@dataclass(frozen=True)
class Pair:
    text_id: str
    a: Aggregate
    b: Aggregate
    difference: float | None


@dataclass(frozen=True)
class Interval:
    low: float
    high: float
    exploratory: bool = field(default=True, init=False)


@dataclass(frozen=True)
class Summary:
    """Differences always report b minus a; only sign counts orient defect counts."""

    pairs: list[Pair]
    n_pairs_evaluable: int
    n_pairs_blocked_by_error: int
    n_cases: int
    mean_difference: float | None
    lowest_difference: float | None
    highest_difference: float | None
    better: int
    equal: int
    worse: int
    errors_a: int
    errors_b: int
    sign_probability: float | None
    interval: Interval | None
    interval_reason: str | None


@dataclass(frozen=True)
class Comparison:
    n_cases: int
    metrics: dict[str, dict[str, Summary]]
    notice: str = field(default=_NOTICE, init=False)


def _public(record: RunRecord) -> bool:
    return "public_key" in record or "compatibility_key" not in record


def _leaves(record: RunRecord) -> dict[str, bytes]:
    """Condition groups are flat; lists such as dataset.languages are one value."""
    leaves: dict[str, bytes] = {}
    for group, value in condition_fields(record).items():
        if isinstance(value, dict):
            for key, leaf in cast("dict[str, object]", value).items():
                leaves[f"{group}.{key}"] = canonical_json(leaf)
        else:
            leaves[group] = canonical_json(value)
    return leaves


def _groups(record: RunRecord) -> dict[tuple[str, str], list[CaseResult]]:
    groups: dict[tuple[str, str], list[CaseResult]] = defaultdict(list)
    for case in record["cases"]:
        groups[case["text_id"], case["lang"]].append(case)
    for cases in groups.values():
        if (
            len(cases) != record["repetitions"]
            or len({case["repetition"] for case in cases}) != len(cases)
            or len({case["case_id"] for case in cases}) != 1
        ):
            raise ValueError("cases.repetition")
    return groups


def _coverage(record: RunRecord) -> set[tuple[str, str, str, int]]:
    return {
        (case["text_id"], case["lang"], case["case_id"], case["repetition"])
        for case in record["cases"]
    }


def check_comparable(a: RunRecord, b: RunRecord, *, allow: tuple[str, ...]) -> list[str]:
    if _public(a) or _public(b):
        return ["public_record"]
    left, right = _leaves(a), _leaves(b)
    permitted = set(LEAF_PATHS).intersection(allow)
    problems = sorted(
        path
        for path in (left.keys() | right.keys()) - permitted
        if left.get(path) != right.get(path)
    )
    try:
        _groups(a)
        _groups(b)
    except ValueError:
        problems.append("cases.repetition")
    else:
        if _coverage(a) != _coverage(b):
            problems.append("cases.repetition")
    return problems


def _aggregate(cases: list[CaseResult], metric: str) -> Aggregate:
    success = metric == "task_success"
    error_defined = not success and METRICS[metric].error is not None
    errors = 0
    values: list[float] = []
    for case in cases:
        if case["outcome"] == "error":
            errors += 1
            if success:
                values.append(0)
                continue
        value = case["task_success"] if success else case["scores"].get(metric)
        if value is not None:
            values.append(value)
        elif success:
            raise ValueError("cases.task_success")
    return Aggregate(
        fmean(values) if values else None,
        len(values),
        errors,
        bool(values) and (success or errors == 0 or error_defined),
    )


def aggregate(record: RunRecord, metric: str) -> dict[tuple[str, str], Aggregate]:
    if _public(record):
        raise ValueError("public_record")
    if metric not in METRICS or record["task"] not in METRICS[metric].tasks:
        raise ValueError("metric")
    groups = _groups(record)
    return {key: _aggregate(cases, metric) for key, cases in groups.items()}


def _sign_probability(better: int, worse: int) -> float:
    """Exact two-sided binomial tail, conditional on non-ties."""
    n = better + worse
    tail = sum(comb(n, k) for k in range(min(better, worse) + 1))
    return min(1.0, 2 * tail / 2**n)


def bootstrap_interval(values: list[float]) -> Interval | None:
    """Central 95% percentile bootstrap of a mean over independent cases."""
    n = len(values)
    if n < MIN_PAIRS_FOR_INTERVAL:
        return None
    rng = Random(0)  # noqa: S311 - reproducible resampling only
    means = (fmean(rng.choices(values, k=n)) for _ in range(2000))
    cuts = quantiles(means, n=40, method="inclusive")
    return Interval(cuts[0], cuts[-1])


# For measures without an inherent quality direction (e.g. answer length),
# the sign counts describe increases and decreases only.
_LOWER_IS_BETTER = {
    "type_mismatches",
    "duplicate_suggestions",
    "false_alarms_control",
    "unmatched_findings",
    "duplicate_findings",
    "quote_pairs_without_claim",
    "canonical_delta_chars",
}


def _summary(metric: str, pairs: list[Pair]) -> Summary:
    differences = [pair.difference for pair in pairs if pair.difference is not None]
    better = sum(value > 0 for value in differences)
    worse = sum(value < 0 for value in differences)
    if metric in _LOWER_IS_BETTER:
        better, worse = worse, better
    interval = bootstrap_interval(differences)
    return Summary(
        pairs=pairs,
        n_pairs_evaluable=len(differences),
        n_pairs_blocked_by_error=sum(
            pair.difference is None and (pair.a.n_error > 0 or pair.b.n_error > 0) for pair in pairs
        ),
        n_cases=len(pairs),
        mean_difference=fmean(differences) if differences else None,
        lowest_difference=min(differences, default=None),
        highest_difference=max(differences, default=None),
        better=better,
        equal=len(differences) - better - worse,
        worse=worse,
        errors_a=sum(pair.a.n_error for pair in pairs),
        errors_b=sum(pair.b.n_error for pair in pairs),
        sign_probability=_sign_probability(better, worse) if differences else None,
        interval=interval,
        interval_reason="too_few_independent_pairs" if interval is None else None,
    )


def compare(a: RunRecord, b: RunRecord, *, allow: tuple[str, ...]) -> Comparison:
    problems = check_comparable(a, b, allow=allow)
    if problems:
        raise ValueError(", ".join(problems))
    metrics: dict[str, dict[str, Summary]] = {}
    for metric, spec in METRICS.items():
        if a["task"] not in spec.tasks:
            continue
        left, right = aggregate(a, metric), aggregate(b, metric)
        languages: dict[str, list[Pair]] = defaultdict(list)
        for text_id, lang in sorted(left):
            x, y = left[text_id, lang], right[text_id, lang]
            difference = None
            if x.defined and y.defined and x.mean is not None and y.mean is not None:
                difference = y.mean - x.mean
            languages[lang].append(Pair(text_id, x, y, difference))
        metrics[metric] = {lang: _summary(metric, pairs) for lang, pairs in languages.items()}
    return Comparison(len({case["text_id"] for case in a["cases"]}), metrics)
