"""Durable exporter for Narrare's portable design tokens.

``web/globals.css`` is the implementation truth for the shell's tokens: one
``:root`` block of custom properties, every colour a ``light-dark()`` pair.
This module writes the tool-neutral view beside the canonical design
reference::

    docs/design/system/tokens.css

The file is generated, never edited by hand: it carries the ``:root`` block's
declarations verbatim (comments included) under a header that names its source.
Run it with::

    uv run python -m scripts.export_design_tokens            # write the file
    uv run python -m scripts.export_design_tokens --check    # verify it

``--check`` is the gate behind ``just check-design-tokens`` (and therefore
``just check``): it regenerates in memory and compares byte for byte with the
committed file, so the portable view cannot drift from globals.css.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GLOBALS_PATH = ROOT / "web" / "globals.css"
TOKENS_PATH = ROOT / "docs" / "design" / "system" / "tokens.css"

HEADER = """\
/* Generated from web/globals.css by scripts/export_design_tokens.py.
   Do not edit by hand: change web/globals.css and rerun the exporter. */

"""

_ROOT = re.compile(r"^:root\s*\{", re.MULTILINE)


def root_block(css: str) -> str:
    """The body of the first ``:root`` block, verbatim.

    Braces inside CSS comments never open or close a block: the scan tracks
    comments so a comment's text cannot cut the block short.
    """
    match = _ROOT.search(css)
    if match is None:
        raise ValueError("globals.css has no :root block")
    depth = 0
    i = match.end() - 1
    in_comment = False
    while i < len(css):
        if in_comment:
            if css.startswith("*/", i):
                in_comment = False
                i += 2
                continue
            i += 1
            continue
        if css.startswith("/*", i):
            in_comment = True
            i += 2
            continue
        if css[i] == "{":
            depth += 1
        elif css[i] == "}":
            depth -= 1
            if depth == 0:
                return css[match.end() : i]
        i += 1
    raise ValueError("globals.css's :root block never closes")


def render(css: str) -> str:
    """The portable tokens file for a globals.css source."""
    return f"{HEADER}:root {{\n{root_block(css).strip(chr(10))}\n}}\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the committed file instead of writing it",
    )
    args = parser.parse_args(argv)
    expected = render(GLOBALS_PATH.read_text(encoding="utf-8"))
    if args.check:
        actual = TOKENS_PATH.read_text(encoding="utf-8") if TOKENS_PATH.exists() else ""
        if actual != expected:
            print(
                f"{TOKENS_PATH.relative_to(ROOT)} is stale: rerun `just design-tokens`",
                file=sys.stderr,
            )
            return 1
        return 0
    TOKENS_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOKENS_PATH.write_text(expected, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
