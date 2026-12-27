"""The scene write's pure comparisons as tables of the answers before the seam (25b).

A body write's compare-and-swap and its daily-words delta are decided without a
database: a carried stamp refuses the write when it differs from the stored
prose's stamp, and only when a body is written; the delta is the subtraction of
two word counts, zero when no body was written -- what ``scene_compare`` owns
since the rebuild. The two tables carry what ``scenes.py`` answered inline on
2026-12-26 at narrare/main bdedafc1f for each input, as literals -- evaluated from
the lifted source expressions of ``update_scene``, ``recovery_apply_scene`` and
``restore_scene_version`` and pasted, never derived in the test. The rows are
only the cases the two functions map; the conflict face, the SQL word count and
the branchings that guard them stay in the service and in its own tests. No
fixture and no database: the module runs under ``pytest --noconftest``.
"""

from collections.abc import Sequence  # noqa: TC003
from typing import Any

import pytest
from pytest import ParameterSet

from app.capabilities.writing.scene_compare import stamp_moved, word_delta

ALPHA = "Alpha scene text."
BRAVO = "Bravo replaces the alpha text."
UNICODE = "Überraschung am Meer.\nZweite Zeile."
# The stamps of ALPHA, BRAVO, the empty body and UNICODE: each that text's SHA-256.
ALPHA_STAMP = "2cb9d5138e4cdb902b5ea36b3c6b5035944f73cbc1456836eb6e28192315a0fa"
BRAVO_STAMP = "12a762fb24147fc364e67acd8778f491070d6f996c298422ef298608c9b504f6"
EMPTY_STAMP = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
UNICODE_STAMP = "d708826d3dbe978e34c129795c4610ba11c90c1ce3448b713f07432817944ba9"

# case, expected, old_body, body_written, today's refused
STAMPS: list[tuple[str, str | None, str, bool, bool]] = [
    ("no-stamp-is-the-overwrite", None, ALPHA, True, False),
    ("stored-stamp-passes", ALPHA_STAMP, ALPHA, True, False),
    ("moved-stamp-refuses", BRAVO_STAMP, ALPHA, True, True),
    # update_scene alone: a title- or label-only edit carries the stamp, never refused.
    ("metadata-write-ignores-the-stamp", BRAVO_STAMP, ALPHA, False, False),
    ("empty-stamp-refuses", "", ALPHA, True, True),
    ("empty-body-stored-stamp-passes", EMPTY_STAMP, "", True, False),
    ("empty-body-moved-stamp-refuses", ALPHA_STAMP, "", True, True),
    ("non-ascii-body-stored-stamp-passes", UNICODE_STAMP, UNICODE, True, False),
]
# case, the repository's counts [old, new] (None: no body was written), today's delta
DELTAS: list[tuple[str, list[int] | None, int]] = [
    ("bodies-written-positive", [3, 5], 2),
    ("bodies-written-negative", [5, 3], -2),
    ("same-count-is-zero", [4, 4], 0),
    ("no-body-written", None, 0),
]


def _named(rows: Sequence[tuple[Any, ...]]) -> list[ParameterSet]:
    """One parameter set per row, named by the row's first column."""
    return [pytest.param(*row[1:], id=row[0]) for row in rows]


@pytest.mark.parametrize(("expected", "old_body", "body_written", "refused"), _named(STAMPS))
def test_stamp_moved(
    expected: str | None, old_body: str, body_written: bool, refused: bool
) -> None:
    """A carried stamp refuses a body write alone, and only when it moved."""
    assert stamp_moved(expected, old_body, body_written=body_written) is refused


@pytest.mark.parametrize(("counts", "delta"), _named(DELTAS))
def test_word_delta(counts: list[int] | None, delta: int) -> None:
    """The delta is the subtraction of the two counts, zero without a body write."""
    assert word_delta(counts) == delta
