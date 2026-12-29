"""Localize evidence pairs. Lexical signals never establish a contradiction."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..contract import CONSISTENCY
from . import Row, Score, Values, assignment, contains_term, finish, norm, ratio

if TYPE_CHECKING:
    from collections.abc import Sequence

type Span = tuple[int, int, int]


def _spans(quote: str, sources: list[str]) -> list[Span]:
    spans: list[Span] = []
    text = norm(quote)
    if not text:
        return spans
    for index, source in enumerate(sources):
        start = source.find(text)
        while start >= 0:
            spans.append((index, start, start + len(text)))
            start = source.find(text, start + 1)
    return spans


def _locates(quotes: list[list[Span]], pair: list[list[Span]]) -> bool:
    # Each side needs a different predicted quote, even when both spans overlap.
    sides = [
        {
            i
            for i, spans in enumerate(quotes)
            if any(
                src == other and start < right and left < end
                for src, start, end in spans
                for other, left, right in expected
            )
        }
        for expected in pair
    ]
    return bool(sides[0] and sides[1] and len(sides[0] | sides[1]) >= 2)


def locate(
    items: Sequence[Row], reference: Row, sources: Sequence[str]
) -> tuple[dict[int, int], list[list[int]], int, int]:
    """Share the exact evidence matching between the scorer and the private check."""
    bodies = list(map(norm, sources))
    refs: list[Row] = reference["findings"]
    pairs = [[_spans(q, bodies) for q in ref["quotes"]] for ref in refs]
    valid = total = 0
    options: list[list[int]] = []
    for item in items:
        evidence: list[list[Span]] = []
        for entry in item["quotes"]:
            total += 1
            quote = norm(entry["quote"])
            if len(quote) >= 12 and (spans := _spans(quote, bodies)):
                valid += 1
                evidence.append(spans)
        options.append([i for i, pair in enumerate(pairs) if _locates(evidence, pair)])

    return assignment(options), options, valid, total


def score(
    items: Sequence[Row] | None, reference: Row, sources: Sequence[str], *, outcome: str
) -> Score:
    if outcome != "ok" or not items:
        return finish(CONSISTENCY, reference, "abstain" if outcome == "ok" else outcome, {}, [])

    refs: list[Row] = reference["findings"]
    matches, options, valid, total = locate(items, reference, sources)
    hints: list[str] = []
    hits = 0
    for i, ref in matches.items():
        terms = refs[ref]["match_terms"]
        if any(contains_term(items[i].get(field) or "", terms) for field in ("summary", "detail")):
            hits += 1
            hints.append("claim_term_hit")
        else:
            hints.append("quote_pair_without_claim")
    control = reference.get("expect_abstain", False)
    located = len(matches)
    values: Values = {
        "passages_located_rate": ratio(located, len(refs)),
        "false_alarms_control": len(items) if control else 0,
        "unmatched_findings": 0 if control else options.count([]),
        "duplicate_findings": sum(map(bool, options)) - located,
        "claim_term_hits": hits,
        "quote_pairs_without_claim": located - hits,
        "evidence_valid_rate": ratio(valid, total),
    }
    return finish(CONSISTENCY, reference, outcome, values, hints)
