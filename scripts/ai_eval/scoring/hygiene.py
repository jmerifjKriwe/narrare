"""Only the portable adapter can supply json_valid, via extra_scores."""

from ..contract import METRICS, REWRITE, CaseFacts
from . import Score


def score(raw: str | None, *, outcome: str) -> Score:
    # The answer length row is shared across all tasks, including unchanged rewrites.
    rule = METRICS["answer_chars"].value_for(REWRITE, outcome, CaseFacts(), {})
    length = len(raw) if raw is not None and rule is not None else None
    return Score({"answer_chars": length, "json_valid": None}, [])
