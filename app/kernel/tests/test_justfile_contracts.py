"""`just --list` for the recipes #472 names (`db-init`, `test-e2e`, `verify`)
and for `test`. Each shows only its last comment line, so that line has to read as a
complete description — not the tail of a wrapped paragraph, and not a claim
narrower than the recipe. The lines for `db-reset` and `test-e2e-file`
were fragments at #472; the 2026-12-13 `--list` polish reordered them to
complete descriptions too, though only the four recipes above are asserted
here."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
JUSTFILE = ROOT / "justfile"


def _last_comment_line(recipe: str) -> str:
    lines = JUSTFILE.read_text(encoding="utf-8").splitlines()
    header = re.compile(rf"^{re.escape(recipe)}(?:\s[^:]*)?:(?:\s|$)")
    index = next(
        (position for position, line in enumerate(lines) if header.match(line)),
        None,
    )
    assert index is not None, f"no recipe {recipe!r} in {JUSTFILE}"
    comments: list[str] = []
    for line in reversed(lines[:index]):
        if not comments and line.startswith("["):
            continue
        if not line.startswith("#"):
            break
        comments.append(line.removeprefix("#").strip())
    assert comments, f"no doc comment above {recipe!r}"
    return comments[0]


@pytest.mark.parametrize("recipe", ["db-init", "test", "test-e2e", "verify"])
def test_the_just_list_line_is_a_complete_description(recipe: str) -> None:
    line = _last_comment_line(recipe)
    assert line[:1].isupper(), f"{recipe}: {line!r} starts mid-sentence"
    assert line.endswith("."), f"{recipe}: {line!r} is a fragment"


def test_verify_names_the_part_that_narrows() -> None:
    """Only the E2E leg follows the affected scope; check, test, the web
    suite and the build always run in full."""
    line = _last_comment_line("verify")
    assert "E2E" in line and "affected" in line, line
