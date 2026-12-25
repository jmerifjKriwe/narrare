"""Pure logic of the writing measurement tool (no database or browser)."""

from typing import TYPE_CHECKING

import pytest

from scripts.measure_writing import structured_body, text_fields, variant_dir, word_band

if TYPE_CHECKING:
    from pathlib import Path


def test_word_band_and_structured_body() -> None:
    numbers = (9_999, 10_000, 49_999, 50_000, 99_999, 100_000)
    expected = ["short", "novella", "novella", "novel", "novel", "epic"]
    assert [word_band(n) for n in numbers] == expected
    body = structured_body(1_000)
    assert len(body.split()) == 1_000
    assert "\n\n" in body and body.startswith("Silbe0 ")
    assert structured_body(0) == ""


def test_text_fields_counts_nested_body_and_text_bytes() -> None:
    fields = text_fields({"body": "abc", "nested": [{"text": "é"}], "other": "x"})
    assert fields == (2, len(b"abc") + len("é".encode()))


def test_variant_dir_refuses_existing_directory(tmp_path: Path) -> None:
    target = variant_dir(str(tmp_path), "before")
    assert target == tmp_path / "before" and not target.exists()
    target.mkdir()
    with pytest.raises(FileExistsError):
        variant_dir(str(tmp_path), "before")
    with pytest.raises(ValueError):
        variant_dir(str(tmp_path), "../escape")
