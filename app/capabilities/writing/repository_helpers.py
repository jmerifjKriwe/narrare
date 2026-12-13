"""Shared writing-repository helpers, split out of repository.py: the
field-apply helper, scene projection and word-count expression the
novel/chapter/scene repositories compose.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import case, func

# One whitespace class, both sides of the count (R31, fix round 2):
# the trim and the split derive from this one bracket expression, so
# they cannot drift. ``\s`` is the database's ``[[:space:]]`` — wider
# than ASCII, and as wide as the collation makes it; the three near
# spaces a browser counts are pinned by ``chr()`` because the database
# ctype classifies them differently than clients do. The trim strips
# the ends, the split breaks the middle, and the emptiness gate judges
# the trimmed value — never three sets, one. The web client's
# countWords (P12) repeats exactly this class; the two move together.
_WS = "[" + r"\s" + chr(0x00A0) + chr(0x2007) + chr(0x202F) + "]"


_TRIM_PATTERN = f"^{_WS}+|{_WS}+$"


_SPLIT_PATTERN = _WS + "+"


# Canonical scene text carries two block-level syntax forms that are not
# words — a thematic-break line and a list marker — plus one inline mark, the
# emphasis asterisk. The client's countWords reads the parser's projection;
# this strip is the one allowed duplicate and the corpus parity test pins it.
# A marker is a line-leading bullet (``-``/``+``) or ordered (``1.``/``1)``)
# marker, indented for nesting, followed by whitespace or the line's end. The
# parser bounds an ordered marker to 1-9 digits (CommonMark), so a longer
# number line stays prose and is never stripped. The parser never leaves an
# unescaped marker at the start of prose, so a match is always list structure.
_RULE_LINE = r"^[ \t]*---+[ \t]*$"


_LIST_MARKER = r"^[ \t]*(?:[-+]|[0-9]{1,9}[.)])(?:[ \t]+|$)"


_ASTERISK = "\\" + chr(42)


def apply_changes(row: Any, changes: dict[str, Any]) -> None:
    """Apply a field/value mapping onto a row in one place (novels + chapters)."""
    for field, value in changes.items():
        setattr(row, field, value)


def _scene_projection(body: Any) -> Any:
    """Canonical scene text with its non-word syntax removed: a thematic-break
    line disappears whole, a list marker disappears with its line's leading
    indentation, an emphasis asterisk disappears in place. The frontend's
    ``projectText`` is the authority; this strip is its corpus-pinned SQL
    twin. Backslash escapes left behind never change a whitespace token's
    count."""
    without_rules = func.regexp_replace(body, _RULE_LINE, "", "gn")
    without_markers = func.regexp_replace(without_rules, _LIST_MARKER, "", "gn")
    return func.regexp_replace(without_markers, _ASTERISK, "", "g")


def word_count_expression(body: Any) -> Any:
    """The one whitespace rule as a SQL expression over any body value:
    tokens of the trimmed projection, zero when the trim is empty. The shelf's
    grouped sum and the activity's write-path diff count through this one
    expression, so the two cannot drift."""
    trimmed = func.regexp_replace(_scene_projection(body), _TRIM_PATTERN, "", "g")
    return case(
        (
            trimmed != "",
            func.coalesce(
                func.array_length(func.regexp_split_to_array(trimmed, _SPLIT_PATTERN), 1), 0
            ),
        ),
        else_=0,
    )
