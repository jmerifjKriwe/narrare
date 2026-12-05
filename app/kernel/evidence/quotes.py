"""The quote resolver: a finding's reading found again in the text it read.

Pure functions, the hashing module's shape: values in, values out, no
session. The resolver folds exactly one thing — the whitespace class the
formatting reader holds (:data:`app.kernel.content.WHITESPACE`, the same
class the normal form ``project_text(body, SCENE_PROFILE_ID)`` is built
on) — and nothing else: not case, not punctuation, not quote marks. It
never defines a copy of that class; the fold is the reader's own, so the
spans it answers are the source's own characters.

Offsets are N coordinates (evidence design §6.2): the caller passes the
scene's normal form and receives offsets into that same string, so a span
cuts the version's text at its edges without a second reader.
"""

from collections.abc import Iterator  # noqa: TC003  the generator's own return type
from dataclasses import dataclass
from typing import Final, NamedTuple

from app.kernel.content import WHITESPACE

RESOLUTIONS: Final = ("current", "shifted", "ambiguous", "stale")
"""The states a span's re-check can land on; ``resolution`` holds one."""

CONTEXT_CHARACTERS: Final = 32
"""The prefix and suffix cut a stored span keeps, either side of the quote."""

MAX_QUOTE_LENGTH: Final = 2_000
"""The longest quote the parse accepts — an answer bound, not a text bound."""


class Resolved(NamedTuple):
    """The quote found once: its span in the source's own characters."""

    start_n: int
    end_n: int


class Ambiguous(NamedTuple):
    """The quote found several times and the context kept more than one —
    or none. ``hits`` are the surviving candidates, source coordinates."""

    hits: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class NotFound:
    """The text no longer carries the quote."""


def _fold(text: str) -> tuple[str, list[int], list[int]]:
    """Every whitespace run collapsed to one space, with the way back.

    Returns the folded text and, per folded position, the source offset the
    position starts at and ends past: a kept character maps to itself, a
    collapsed run's space maps to the whole run — so a match's edges cut the
    source, not the fold. The fold is the reader's class and nothing else.
    """
    pieces: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    cursor = 0
    for run in WHITESPACE.finditer(text):
        pieces.append(text[cursor : run.start()])
        starts.extend(range(cursor, run.start()))
        ends.extend(range(cursor + 1, run.start() + 1))
        pieces.append(" ")
        starts.append(run.start())
        ends.append(run.end())
        cursor = run.end()
    pieces.append(text[cursor:])
    starts.extend(range(cursor, len(text)))
    ends.extend(range(cursor + 1, len(text) + 1))
    return "".join(pieces), starts, ends


def _occurrences(folded_text: str, folded_quote: str) -> Iterator[tuple[int, int]]:
    """Every occurrence of the quote in the folded text, left to right,
    overlapping ones included — ``find`` walked forward one character past
    each hit's start."""
    at = folded_text.find(folded_quote)
    while at != -1:
        yield (at, at + len(folded_quote))
        at = folded_text.find(folded_quote, at + 1)


def _kept_by_context(
    folded_text: str, hit: tuple[int, int], prefix: str | None, suffix: str | None
) -> bool:
    """Whether the hit's surroundings still read as the stored context.

    A ``None`` side asks nothing; a stored side is folded with the same
    class and must match the hit's own side exactly — empty context is
    always satisfied, the honest shape of a quote at a text's edge.
    """
    start, end = hit
    if prefix is not None and not folded_text[:start].endswith(_fold(prefix)[0]):
        return False
    return suffix is None or folded_text[end:].startswith(_fold(suffix)[0])


def resolve_quote(
    normal_text: str, quote: str, prefix: str | None = None, suffix: str | None = None
) -> Resolved | Ambiguous | NotFound:
    """Find ``quote`` in ``normal_text``, folding only the reader's whitespace.

    Both sides fold the same class; the answer's offsets are the source's
    own characters. One occurrence answers :class:`Resolved`; several keep
    those whose preceding text ends with the folded ``prefix`` and whose
    following text begins with the folded ``suffix`` — exactly one survivor
    answers ``Resolved``, the rest :class:`Ambiguous`. None answers
    :class:`NotFound`. A blank quote is the caller's bug and is refused
    before any search.
    """
    if not quote.strip():
        raise ValueError("a quote must carry text — a blank one cites nothing")
    folded_quote, _, _ = _fold(quote)
    folded_text, starts, ends = _fold(normal_text)
    hits = list(_occurrences(folded_text, folded_quote))
    if not hits:
        return NotFound()
    if len(hits) > 1:
        hits = [hit for hit in hits if _kept_by_context(folded_text, hit, prefix, suffix)]
    if len(hits) == 1:
        start, end = hits[0]
        return Resolved(starts[start], ends[end - 1])
    return Ambiguous(tuple((starts[start], ends[end - 1]) for start, end in hits))
