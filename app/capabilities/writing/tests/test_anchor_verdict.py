"""The passage anchor's pure parts as tables of the answers before the seam (25a).

A comment's passage anchor is computed without a database: the scene text is
projected to its normal form, the quote is resolved in it, and the server cuts
the context it stores 32 characters either side of the hit -- the three steps
``anchors.scene_anchors`` owns since the rebuild. The two tables carry what the
code answered on 2026-12-25, before the seam existed, for each input, as
literals read off the running functions and pasted -- never derived in the
test: the verdict with every kind the service distinguishes (resolved, ambiguous
with its surviving candidates, not found, the refused blank quote) and the
stored cut at its boundaries. No fixture and no database: the module runs under
``pytest --noconftest``.
"""

from collections.abc import Sequence  # noqa: TC003
from typing import Any

import pytest
from pytest import ParameterSet

from app.capabilities.writing.anchors import scene_anchors
from app.kernel.evidence import Ambiguous, NotFound, Resolved

type Answer = tuple[str, int, int] | tuple[str, tuple[tuple[int, int], ...]] | tuple[str] | str
type Anchor = tuple[int, int, str, str, str]

SENTENCE = "Alpha bravo charlie delta echo."
TWO_HITS = "Alpha bravo charlie. Delta bravo echo."
PARAS = "Anfang bravo charlie.\n\nEnde delta echo."
ACROSS = "charlie. Ende"
D31 = "0123456789012345678901234567890"
ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
TAIL32 = "FGHIJKLMNOPQRSTUVWXYZ0123456789 "
LISTED = "# Titel\n\n- Alpha\n  bravo\n"
MARKED = "Alpha *bravo* charlie delta echo foxtrot golf hotel india."
LONG = "Mira sagt: „Hallo.“ Und geht weiter, weit weg von hier."
HALLO = "„Hallo.“"
DOUBLE = "Eins bravo  charlie."

VERDICTS: list[tuple[str, str, str, str | None, str | None, Answer]] = [
    # case, text, quote, prefix, suffix, today's answer
    ("unique-hit", SENTENCE, "bravo", None, None, ("resolved", 6, 11)),
    ("marker-stripped", "Alpha *bravo* charlie.", "bravo", None, None, ("resolved", 6, 11)),
    ("marker-spanning", "Alpha *bravo charlie*.", "bravo charlie", None, None, ("resolved", 6, 19)),
    ("paragraph-break-as-space", PARAS, ACROSS, None, None, ("resolved", 13, 27)),
    ("double-space", DOUBLE, "bravo charlie", None, None, ("resolved", 5, 19)),
    ("nbsp-folded", "Alpha\xa0bravo charlie.", "Alpha bravo", None, None, ("resolved", 0, 11)),
    ("two-hits-no-context", TWO_HITS, "bravo", None, None, ("ambiguous", ((6, 11), (27, 32)))),
    ("two-hits-prefix-decides", TWO_HITS, "bravo", "Delta ", None, ("resolved", 27, 32)),
    ("two-hits-suffix-decides", TWO_HITS, "bravo", None, " charlie", ("resolved", 6, 11)),
    ("two-hits-context-fits-neither", TWO_HITS, "bravo", "XXX", "YYY", ("ambiguous", ())),
    ("one-hit-ignores-context", "Alpha bravo charlie.", "bravo", "XXX", "YYY", ("resolved", 6, 11)),
    ("case-is-not-folded", "Alpha bravo charlie.", "Bravo", None, None, ("not found",)),
    ("absent", "Alpha bravo charlie.", "ghost", None, None, ("not found",)),
    ("non-ascii", LONG, HALLO, None, None, ("resolved", 11, 19)),
    ("block-markers", LISTED, "Alpha bravo", None, None, ("resolved", 7, 18)),
    ("blank-quote-refused", "Alpha bravo charlie.", " ", None, None, "blank quote refused"),
]

CUTS: list[tuple[str, str, str, Anchor]] = [
    # case, text, quote, today's (start_n, end_n, quote, prefix, suffix)
    ("start-under-32", SENTENCE, "bravo", (6, 11, "bravo", "Alpha ", " charlie delta echo.")),
    ("start-at-32", D31 + " bravo charlie.", "bravo", (32, 37, "bravo", D31 + " ", " charlie.")),
    ("start-over-32", ALNUM + " bravo charlie.", "bravo", (37, 42, "bravo", TAIL32, " charlie.")),
    ("quote-at-start", SENTENCE, "Alpha", (0, 5, "Alpha", "", " bravo charlie delta echo.")),
    ("quote-at-end", SENTENCE, "echo.", (26, 31, "echo.", "Alpha bravo charlie delta ", "")),
    ("suffix-at-32", "Alpha bravo " + D31, "bravo", (6, 11, "bravo", "Alpha ", " " + D31)),
    ("paragraphs", PARAS, "Ende", (23, 27, "Ende", "Anfang bravo charlie.\n\n", " delta echo.")),
    ("non-ascii", LONG, HALLO, (11, 19, HALLO, "Mira sagt: ", " Und geht weiter, weit weg von h")),
    ("markers", MARKED, "bravo", (6, 11, "bravo", "Alpha ", " charlie delta echo foxtrot golf")),
    ("whitespace-stays", DOUBLE, "bravo charlie", (5, 19, "bravo  charlie", "Eins ", ".")),
    ("across-break", PARAS, ACROSS, (13, 27, "charlie.\n\nEnde", "Anfang bravo ", " delta echo.")),
]


def _named(rows: Sequence[tuple[Any, ...]]) -> list[ParameterSet]:
    """One parameter set per row, named by the row's first column."""
    return [pytest.param(*row[1:], id=row[0]) for row in rows]


def _answer(text: str, quote: str, prefix: str | None, suffix: str | None) -> Answer:
    """The seam's answer, as the service asks it at every anchor site."""
    anchors = scene_anchors(text)
    try:
        verdict = anchors.resolve(quote, prefix, suffix)
    except ValueError:
        return "blank quote refused"
    if isinstance(verdict, Resolved):
        return ("resolved", verdict.start_n, verdict.end_n)
    if isinstance(verdict, Ambiguous):
        return ("ambiguous", verdict.hits)
    assert isinstance(verdict, NotFound)
    return ("not found",)


def _stored_anchor(text: str, quote: str) -> Anchor:
    """The stored anchor of a unique hit: its offsets and the seam's own cut."""
    anchors = scene_anchors(text)
    verdict = anchors.resolve(quote)
    assert isinstance(verdict, Resolved)
    context = anchors.context(verdict)
    return (verdict.start_n, verdict.end_n, context.quote, context.prefix, context.suffix)


@pytest.mark.parametrize(("text", "quote", "prefix", "suffix", "expected"), _named(VERDICTS))
def test_anchor_verdict(
    text: str, quote: str, prefix: str | None, suffix: str | None, expected: Answer
) -> None:
    assert _answer(text, quote, prefix, suffix) == expected


@pytest.mark.parametrize(("text", "quote", "expected"), _named(CUTS))
def test_stored_anchor(text: str, quote: str, expected: Anchor) -> None:
    assert _stored_anchor(text, quote) == expected
