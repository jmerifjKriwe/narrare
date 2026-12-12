"""Attached-passage packing: the fixed budget slice and its verdict.

One helper, two readers: the lore dock's ``included`` verdict and the
continuation assembly pack by the same rule, so the card's claim is
exactly the set the prompt would use. Packing is prefix packing in
attach order — passages enter whole until the first that no longer
fits; packing stops there and every later passage is excluded whole,
never cut mid-passage. A single passage larger than the slice therefore
never enters while attached and shows as overflow from the first chip.
"""

from collections.abc import Sequence  # noqa: TC003

PASSAGE_CHAR_BUDGET = 2400
"""The passage slice's fixed character ceiling, independent of the
resolved model profile: the joined research block (heading, intro and
the included texts) is at most this long."""

PASSAGES_HEADING = "## Research passages for this scene"
PASSAGES_INTRO = (
    "These passages are research material the author attached to this scene. "
    "Use them as reference; they are not canon and do not override the manuscript."
)


def included_prefix(texts: Sequence[str]) -> int:
    """How many leading texts fit the joined block within the budget.

    The block is the heading, the intro and the texts joined by blank
    lines; the count is the longest prefix whose block length stays at
    or under :data:`PASSAGE_CHAR_BUDGET`. Prefix, not best-fit: the
    first text that does not fit stops the count, and every later text
    is excluded whole beside it.
    """
    total = len(PASSAGES_HEADING) + 2 + len(PASSAGES_INTRO) + 2
    count = 0
    for text in texts:
        addition = len(text) + (2 if count else 0)
        if total + addition > PASSAGE_CHAR_BUDGET:
            break
        total += addition
        count += 1
    return count


def passage_block(texts: Sequence[str]) -> str:
    """The research block for the included prefix, or ``""`` when none fit."""
    count = included_prefix(texts)
    if count == 0:
        return ""
    return PASSAGES_HEADING + "\n\n" + PASSAGES_INTRO + "\n\n" + "\n\n".join(texts[:count])
