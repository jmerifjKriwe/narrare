"""Score proposed slots only; the conversation requires editorial review."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..contract import INTERVIEW
from ..dataset import content_groups
from . import Row, Score, contains_term, finish, norm, ratio
from .entities import relations

if TYPE_CHECKING:
    from collections.abc import Sequence


def _set_f1(actual: Sequence[str], expected: Sequence[str]) -> float | None:
    left, right = set(map(norm, actual)), set(map(norm, expected))
    return ratio(2 * len(left & right), len(left) + len(right))


def score(answer: Row | None, reference: Row, *, outcome: str) -> Score:
    hints = ["editorial_reply_and_suggestion"]
    proposal = answer or {}
    name = proposal.get("name") or ""
    content = proposal.get("content") or ""
    aliases: list[str] = proposal.get("aliases") or []
    tags: list[str] = proposal.get("tags") or []
    links: list[Row] = proposal.get("relations") or []
    if outcome == "ok" and not (links or any(s.strip() for s in (name, content, *aliases, *tags))):
        outcome = "abstain"
    if outcome != "ok":
        if outcome == "abstain":
            hints.append("no_proposal")
        return finish(INTERVIEW, reference, outcome, {}, hints)

    values = relations([(0, link) for link in links], [reference], hints)
    correct = norm(name) in {norm(reference["name"]), *map(norm, reference["aliases"])}
    groups = content_groups(reference.get("content_terms"))
    hints.append("lexical_content_coverage")
    values.update(
        name_correct=int(correct),
        aliases_f1=_set_f1(aliases, reference["aliases"]),
        tags_f1=_set_f1(tags, reference["tags"]),
        content_term_coverage=sum(contains_term(content, group) for group in groups) / len(groups),
        task_success=int(correct and not links and not reference["relations"]),
    )
    return finish(INTERVIEW, reference, outcome, values, hints)
