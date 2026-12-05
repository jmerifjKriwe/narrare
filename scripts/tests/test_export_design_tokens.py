"""Pins for the portable design tokens exporter.

The exporter derives ``docs/design/system/tokens.css`` from
``web/globals.css``; if it cannot reproduce the committed file byte for byte,
the portable view and the implementation truth have drifted apart.
"""

from __future__ import annotations

import pytest

from scripts import export_design_tokens

_ROOT_CSS = """
:root {
  /* a comment with } and { inside */
  --paper: #FFF8F2;
  --ink: light-dark(#1E1B16, #DFDEDA);
}
"""


def test_the_committed_tokens_match_the_exporter() -> None:
    css = export_design_tokens.GLOBALS_PATH.read_text(encoding="utf-8")
    committed = export_design_tokens.TOKENS_PATH.read_text(encoding="utf-8")
    assert export_design_tokens.render(css) == committed, (
        "tokens.css drifted; rerun `just design-tokens`"
    )


def test_the_root_block_keeps_comments_and_ignores_their_braces() -> None:
    body = export_design_tokens.root_block(_ROOT_CSS)
    assert "--paper: #FFF8F2;" in body
    assert "--ink: light-dark(#1E1B16, #DFDEDA);" in body
    assert "a comment with } and { inside" in body


def test_a_missing_root_block_is_an_error() -> None:
    with pytest.raises(ValueError, match="no :root"):
        export_design_tokens.root_block("body { color: red; }")


def test_an_unclosed_root_block_is_an_error() -> None:
    with pytest.raises(ValueError, match="never closes"):
        export_design_tokens.root_block(":root { --paper: #FFF8F2;")
