"""Shared scoring primitives for adapter-normalized answers."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, NamedTuple

from ..contract import METRICS, MetricValue
from ..dataset import Unit, case_facts
from ..dataset import norm as norm

if TYPE_CHECKING:
    from collections.abc import Sequence

type Row = dict[str, Any]
type Values = dict[str, float | int | None]


class Score(NamedTuple):
    scores: Values
    hints: list[str]


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def finish(task: str, reference: Row, outcome: str, values: Values, hints: list[str]) -> Score:
    """Resolve all fixed and derived values from the same rows the validator uses."""
    facts = case_facts(Unit("", "", "", task, {"reference": reference}))
    for key, spec in METRICS.items():
        if task not in spec.tasks or key in ("answer_chars", "json_valid"):
            continue
        expected = spec.value_for(task, outcome, facts, values)
        if not isinstance(expected, MetricValue):
            values[key] = expected
    return Score(values, hints)


def assignment(options: list[list[int]]) -> dict[int, int]:
    """Maximize one-to-one matches by moving earlier matches to available alternatives."""
    owners: dict[int, int] = {}

    def place(item: int, visited: set[int]) -> bool:
        for ref in options[item]:
            if ref in visited:
                continue
            visited.add(ref)
            if ref not in owners or place(owners[ref], visited):
                owners[ref] = item
                return True
        return False

    for item in range(len(options)):
        place(item, set())
    return {item: ref for ref, item in owners.items()}


def contains_term(text: str, terms: Sequence[str]) -> bool:
    folded = norm(text)
    return any(re.search(rf"(?<!\w){re.escape(norm(term))}(?!\w)", folded) for term in terms)
