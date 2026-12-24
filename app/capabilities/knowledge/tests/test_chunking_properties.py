"""Property-based tests for the passage chunker (Hypothesis).

These complement the example-based tests: they state invariants that must hold
for *every* input, which example tests cannot cover exhaustively.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.capabilities.knowledge.chunking import chunk_text


@given(st.text(min_size=0, max_size=2000), st.integers(min_value=1, max_value=500))
def test_chunks_reconstruct_non_empty_content(text: str, size: int) -> None:
    chunks = chunk_text(text, size=size)
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    # Every chunk is non-empty.
    assert all(chunk.strip() for chunk in chunks)
    # Reassembling the chunks recovers every non-empty paragraph exactly, in
    # order, with intentional repetitions preserved and no duplication,
    # omission or mutation.
    assert "\n\n".join(chunks) == "\n\n".join(paragraphs)
    # No chunk exceeds size unless it is a single oversized paragraph, which
    # stays whole rather than being cut.
    for chunk in chunks:
        assert len(chunk) <= size or chunk in paragraphs


@given(
    st.lists(st.text(min_size=1, max_size=30), min_size=1, max_size=8),
    st.integers(min_value=1, max_value=100),
)
def test_generated_paragraph_sequences_reconstruct_exactly(
    paragraphs: list[str], size_percent: int
) -> None:
    text = "\n\n".join(paragraphs)
    size = max(1, len(text) * size_percent // 100)
    chunks = chunk_text(text, size=size)
    normalized = [paragraph.strip() for paragraph in text.split("\n\n") if paragraph.strip()]
    assert "\n\n".join(chunks) == "\n\n".join(normalized)
    for chunk in chunks:
        assert len(chunk) <= size or chunk in normalized


@given(st.text(alphabet=" \t\r\n", min_size=0, max_size=500))
def test_empty_or_whitespace_input_yields_no_chunks(text: str) -> None:
    assert chunk_text(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "",
        " ",
        "   ",
        "\t",
        "\n",
        "\n\n",
        " \t\r\n ",
        "   \n\n  ",
        "   \n\n  \n\n \t ",
        "\n\n\n\n\n",
    ],
)
@pytest.mark.parametrize("size", [1, 8, 800])
def test_whitespace_only_examples_yield_no_chunks(text: str, size: int) -> None:
    assert chunk_text(text, size=size) == []


def test_size_boundary_keeps_or_splits_exactly() -> None:
    # "aaa\n\nbb" is 3 + 2 + 2 = 7 characters: the separator counts.
    assert chunk_text("aaa\n\nbb", size=7) == ["aaa\n\nbb"]
    assert chunk_text("aaa\n\nbb", size=6) == ["aaa", "bb"]


def test_single_oversized_paragraph_stays_whole() -> None:
    paragraph = "x" * 20
    assert chunk_text(paragraph, size=10) == [paragraph]


def test_oversized_paragraph_among_others_keeps_order() -> None:
    oversized = "x" * 20
    text = f"alpha\n\n{oversized}\n\nomega"
    assert chunk_text(text, size=10) == ["alpha", oversized, "omega"]


def test_blank_paragraphs_are_dropped_but_content_order_is_kept() -> None:
    text = "first\n\n   \n\n\t\n\nsecond\n\nsecond\n\n   "
    assert chunk_text(text, size=800) == ["first\n\nsecond\n\nsecond"]
