"""The pure paragraph diff behind proposals (contract 2.2, design section 5.2).

Canonical text in, hunk list out: the base passage and the proposed passage
are cut into paragraph units and diffed with :class:`difflib.SequenceMatcher`;
every changed region becomes one hunk whose offsets address the *base*
passage, so an accept can re-derive the passage from the stored base plus
the accepted set, applied bottom-up (:func:`apply_hunks`), in any order.

Paragraph unit: a run of text up to the next blank line. The blank-line
separator (two or more newlines) rides at the *head* of the following unit
— the first unit carries none — so every hunk is independently applicable:
accepting an insertion appends its separator with its paragraph, deleting a
paragraph deletes its separator with it, and the composed result of any
accepted set is exact. A single newline inside a paragraph (a hard break, a
list item line) stays inside its unit: the hunk is the paragraph, not the
line.

This module is pure — no kernel import, no database — and lives in writing
until a second capability consumes it (ADR-105's two-consumer rule; the
kernel move is a relocation, not a redesign, design section 11).

Context anchors: each hunk carries the base segment it replaces as ``quote``
(empty for a pure insertion) plus ``prefix``/``suffix`` — the 32 characters
either side in the base passage, the ``EvidenceSpan`` context width — so a
later re-anchor seam can say *ambiguous* honestly instead of guessing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

CONTEXT_CHARACTERS = 32
"""The anchor context width either side of a hunk, the ``EvidenceSpan`` width."""

_SEPARATOR = re.compile(r"\n\n+")


@dataclass(frozen=True)
class HunkSpec:
    """One changed region: where it sits in the base, what replaces it, its anchor."""

    ordinal: int
    base_start: int
    base_end: int
    replacement: str
    quote: str
    prefix: str
    suffix: str


@dataclass(frozen=True)
class _Unit:
    start: int
    end: int
    text: str


def _units(text: str) -> list[_Unit]:
    """The paragraph units of ``text`` with their offsets; the join is ``text``.

    Splitting on the blank-line runs and re-attaching each separator to the
    content that follows it (the first unit keeps whatever precedes the
    first separator, usually nothing at the head): concatenating the unit
    texts reproduces the input byte for byte, which is what makes every
    hunk independently applicable.
    """
    if not text:
        return []
    parts = _SEPARATOR.split(text)
    separators = _SEPARATOR.findall(text)
    units: list[_Unit] = []
    pos = 0
    # parts[0] is the head before the first separator; each later part rides
    # behind its separator. A trailing separator yields a final empty part,
    # which becomes a separator-only unit — a paragraph the proposed text
    # ends with is still a change worth a hunk.
    contents = [parts[0], *parts[1:]]
    for index, content in enumerate(contents):
        head = separators[index - 1] if index else ""
        unit_text = head + content
        units.append(_Unit(start=pos, end=pos + len(unit_text), text=unit_text))
        pos += len(unit_text)
    return units


def paragraph_hunks(base: str, proposed: str) -> list[HunkSpec]:
    """The hunks that turn ``base`` into ``proposed``, in review order.

    A same-length replace pairs paragraphs by position (one hunk per pair);
    a region whose paragraph count changed stays one hunk. Identical input
    yields no hunks — the caller stores no proposal for an
    empty diff and reports the generation as unchanged. Insertions carry
    ``base_start == base_end`` at the insertion point and an empty quote;
    deletions carry an empty replacement. Everything is offset into
    ``base``; the proposed text is treated as opaque canonical text and
    never re-parsed, so its markers survive byte-exact (design R2).
    """
    base_units = _units(base)
    proposed_units = _units(proposed)
    matcher = SequenceMatcher(
        a=[unit.text for unit in base_units],
        b=[unit.text for unit in proposed_units],
        autojunk=False,
    )
    hunks: list[HunkSpec] = []

    def emit(base_start: int, base_end: int, replacement: str) -> None:
        hunks.append(
            HunkSpec(
                ordinal=len(hunks),
                base_start=base_start,
                base_end=base_end,
                replacement=replacement,
                quote=base[base_start:base_end],
                prefix=base[max(0, base_start - CONTEXT_CHARACTERS) : base_start],
                suffix=base[base_end : base_end + CONTEXT_CHARACTERS],
            )
        )

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        # A same-length replace pairs its paragraphs by position: each pair
        # is its own hunk, so a rewrite that touches every paragraph still
        # reviews paragraph by paragraph. A region whose paragraph count
        # changed (insertions/deletions mixed in) stays one hunk — pairing
        # across a count change would invent correspondences.
        if tag == "replace" and (i2 - i1) == (j2 - j1):
            for offset in range(i2 - i1):
                base_unit = base_units[i1 + offset]
                proposed_unit = proposed_units[j1 + offset]
                if base_unit.text == proposed_unit.text:
                    # A coincidental alignment paired identical paragraphs:
                    # no change, no hunk.
                    continue
                emit(base_unit.start, base_unit.end, proposed_unit.text)
            continue
        if i1 < i2:
            base_start = base_units[i1].start
            base_end = base_units[i2 - 1].end
        elif i1 < len(base_units):
            base_start = base_end = base_units[i1].start
        else:
            base_start = base_end = len(base)
        emit(base_start, base_end, "".join(unit.text for unit in proposed_units[j1:j2]))
    return hunks


def apply_hunks(text: str, replacements: Iterable[tuple[int, int, str]]) -> str:
    """``text`` with the given ``(start, end, replacement)`` regions swapped in.

    Applied bottom-up — descending ``start`` — so every region's offsets
    keep addressing the original text while later (lower) regions are still
    untouched. This is the derivation every accept runs over the stored
    base passage with its full accepted set (design R1).
    """
    result = text
    ordered: Sequence[tuple[int, int, str]] = sorted(
        replacements, key=lambda region: (region[0], region[1]), reverse=True
    )
    for start, end, replacement in ordered:
        result = result[:start] + replacement + result[end:]
    return result
