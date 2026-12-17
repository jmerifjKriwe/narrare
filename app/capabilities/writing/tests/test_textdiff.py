"""The pure paragraph diff: no DB, no provider — text in, hunks out (contract 2.2).

The properties the accept engine stands on: an empty diff is no hunks (and
so no stored proposal), insertions and deletions are single hunks that apply
on their own, and any accepted subset applied bottom-up over the base
reproduces exactly the base with those regions swapped — canonical markers
byte-exact, because replacements are opaque text the diff never re-parses.
"""

from collections.abc import Sequence  # noqa: TC003

import pytest

from app.capabilities.writing.textdiff import HunkSpec, apply_hunks, paragraph_hunks


def _regions(hunks: Sequence[HunkSpec]) -> list[tuple[int, int, str]]:
    return [(hunk.base_start, hunk.base_end, hunk.replacement) for hunk in hunks]


def test_identical_text_diffs_to_no_hunks() -> None:
    assert paragraph_hunks("One.\n\nTwo.", "One.\n\nTwo.") == []
    assert paragraph_hunks("", "") == []


def test_a_single_paragraph_change_is_one_hunk() -> None:
    hunks = paragraph_hunks("One.\n\nTwo.", "One!\n\nTwo.")
    assert len(hunks) == 1
    assert hunks[0].ordinal == 0
    assert hunks[0].quote == "One."
    assert hunks[0].replacement == "One!"
    assert apply_hunks("One.\n\nTwo.", _regions(hunks)) == "One!\n\nTwo."


def test_an_insertion_is_one_hunk_that_applies_alone() -> None:
    base = "One.\n\nThree."
    hunks = paragraph_hunks(base, "One.\n\nTwo.\n\nThree.")
    assert len(hunks) == 1
    assert hunks[0].quote == ""
    assert hunks[0].base_start == hunks[0].base_end
    assert apply_hunks(base, _regions(hunks)) == "One.\n\nTwo.\n\nThree."


def test_an_insertion_at_the_end_carries_its_separator() -> None:
    hunks = paragraph_hunks("One.", "One.\n\nTwo.")
    assert len(hunks) == 1
    assert hunks[0].replacement == "\n\nTwo."
    # Accepted alone, the new paragraph lands separated, never glued.
    assert apply_hunks("One.", _regions(hunks)) == "One.\n\nTwo."


def test_a_deletion_is_one_hunk_with_an_empty_replacement() -> None:
    base = "One.\n\nTwo.\n\nThree."
    hunks = paragraph_hunks(base, "One.\n\nThree.")
    assert len(hunks) == 1
    assert hunks[0].replacement == ""
    assert hunks[0].quote == "\n\nTwo."
    assert apply_hunks(base, _regions(hunks)) == "One.\n\nThree."


def test_multi_paragraph_changes_compose_in_any_accept_order() -> None:
    base = "Alpha.\n\nBeta.\n\nGamma."
    proposed = "Alpha!\n\nBeta.\n\nGamma!"
    hunks = paragraph_hunks(base, proposed)
    assert [hunk.ordinal for hunk in hunks] == [0, 1]
    # Odd order: the later hunk first, then the earlier — bottom-up apply
    # over the stored base reproduces the proposed text either way.
    assert apply_hunks(base, _regions(hunks)) == proposed
    assert apply_hunks(base, _regions(hunks[1:])) == "Alpha.\n\nBeta.\n\nGamma!"
    assert apply_hunks(base, _regions(hunks[:1])) == "Alpha!\n\nBeta.\n\nGamma."


def test_canonical_markers_survive_byte_exact() -> None:
    """Emphasis/strong markers are opaque bytes: preserved, never re-parsed."""
    base = "Der *Nebel* hob sich.\n\n**Stille** am See."
    proposed = "Der *Nebel* hob sich langsam.\n\n**Stille** über dem See."
    hunks = paragraph_hunks(base, proposed)
    assert apply_hunks(base, _regions(hunks)) == proposed
    # Both paragraphs changed: a same-length replace pairs them by
    # position, one hunk per paragraph, each replacement byte-exact.
    assert len(hunks) == 2
    assert hunks[0].replacement == "Der *Nebel* hob sich langsam."
    assert "*Nebel*" in hunks[0].replacement
    assert "**Stille**" in hunks[1].replacement


def test_offsets_address_the_base_and_context_anchors_bound_it() -> None:
    base = ("x" * 100) + "\n\nTarget.\n\n" + ("y" * 100)
    proposed = base.replace("Target.", "Changed.")
    (hunk,) = paragraph_hunks(base, proposed)
    assert base[hunk.base_start : hunk.base_end] == hunk.quote == "\n\nTarget."
    assert len(hunk.prefix) <= 32
    assert len(hunk.suffix) <= 32
    assert hunk.prefix.endswith("x")
    assert hunk.suffix.startswith("\n\ny")


def test_lines_inside_a_paragraph_stay_one_hunk() -> None:
    """A hard break inside a paragraph is prose, not a paragraph boundary."""
    base = "Line one\nline two.\n\nOther."
    proposed = "Line one\nline TWO.\n\nOther."
    hunks = paragraph_hunks(base, proposed)
    assert len(hunks) == 1
    assert hunks[0].quote == "Line one\nline two."


def test_empty_base_and_empty_proposed_edges() -> None:
    (inserted,) = paragraph_hunks("", "New.")
    assert inserted.base_start == inserted.base_end == 0
    assert apply_hunks("", _regions([inserted])) == "New."
    (deleted,) = paragraph_hunks("Old.", "")
    assert deleted.replacement == ""
    assert apply_hunks("Old.", _regions([deleted])) == ""


@pytest.mark.parametrize(
    ("base", "proposed"),
    [
        ("A", "A\n\nB\n\nC"),
        ("A\n\nB\n\nC", "A"),
        ("A\n\nB", "C\n\nD\n\nE"),
        ("A\n\n\nB", "A\n\n\nB!"),
        ("A", "A\n\n"),
    ],
)
def test_applying_every_hunk_reproduces_the_proposed_text(base: str, proposed: str) -> None:
    assert apply_hunks(base, _regions(paragraph_hunks(base, proposed))) == proposed


def test_an_insertion_at_the_head_is_one_hunk_at_offset_zero() -> None:
    base = "Beta.\n\nGamma."
    proposed = "Alpha.\n\nBeta.\n\nGamma."
    hunks = paragraph_hunks(base, proposed)
    assert len(hunks) == 1
    assert hunks[0].base_start == 0
    # The matcher pairs the old head with the inserted head plus its
    # separator-shifted twin — one region at offset zero, applying exactly.
    assert hunks[0].quote == "Beta."
    assert hunks[0].replacement == "Alpha.\n\nBeta."
    assert apply_hunks(base, _regions(hunks)) == proposed


def test_a_deletion_at_the_head_removes_the_first_paragraph() -> None:
    base = "Alpha.\n\nBeta."
    hunks = paragraph_hunks(base, "Beta.")
    assert len(hunks) == 1
    assert hunks[0].replacement == "Beta."
    assert apply_hunks(base, _regions(hunks)) == "Beta."


def test_separator_only_changes_are_hunks_that_apply() -> None:
    """Blank-line runs are content: an added empty line diffs and applies."""
    base = "A\n\nB"
    proposed = "A\n\n\n\nB"
    hunks = paragraph_hunks(base, proposed)
    assert apply_hunks(base, _regions(hunks)) == proposed
    # Separator-only texts at both ends.
    assert apply_hunks("\n\n", _regions(paragraph_hunks("\n\n", "\n\n\n\n"))) == "\n\n\n\n"
    assert apply_hunks("\n\n\n\n", _regions(paragraph_hunks("\n\n\n\n", "\n\n"))) == "\n\n"


def test_a_marker_only_change_is_one_byte_exact_hunk() -> None:
    """Emphasis added around the same words: only the markers differ."""
    base = "Just a word.\n\nPlain tail."
    proposed = "*Just* a word.\n\nPlain tail."
    hunks = paragraph_hunks(base, proposed)
    assert len(hunks) == 1
    assert hunks[0].quote == "Just a word."
    assert hunks[0].replacement == "*Just* a word."
    assert apply_hunks(base, _regions(hunks)) == proposed
