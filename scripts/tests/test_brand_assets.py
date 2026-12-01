"""Pins for the brand asset generator.

The generator is the single source of the letterforms: if it cannot reproduce
the committed files byte for byte, the committed SVGs and the source have
drifted apart. The invariant checks are the ones the brand review pinned, and
the size bounds record that the compact-path pass actually shrank the SVGs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from scripts import brand_assets  # pyright: ignore[reportPrivateUsage]

if TYPE_CHECKING:
    from pathlib import Path

# The sizes the hand-built assets had before the generator rounded the paths
# to three decimals (2026-11-30). Every generated SVG must stay below these.
_BASELINE_BYTES = {
    brand_assets.ICON_PATH: 6745,
    brand_assets.WORDMARK_PATH: 27428,
    brand_assets.LOCKUP_PATH: 34070,
}


@pytest.mark.parametrize("path", list(_BASELINE_BYTES))
def test_generated_svg_is_smaller_than_the_hand_built_baseline(path: Path) -> None:
    assert len(path.read_bytes()) < _BASELINE_BYTES[path]


def test_the_committed_svgs_match_the_generator() -> None:
    glyphs = brand_assets.load_glyphs()  # pyright: ignore[reportPrivateUsage]
    for path, svg in brand_assets._svg_outputs(glyphs).items():  # pyright: ignore[reportPrivateUsage]
        assert path.read_text(encoding="utf-8") == svg, f"{path.name} drifted; rerun the generator"


def test_the_favicon_is_generated_from_the_same_source_as_the_icon() -> None:
    glyphs = brand_assets.load_glyphs()  # pyright: ignore[reportPrivateUsage]
    assert brand_assets._favicon_svg(glyphs) == brand_assets._icon_svg(  # pyright: ignore[reportPrivateUsage]
        glyphs
    )
    assert brand_assets.FAVICON_SVG_PATH.read_text(encoding="utf-8") == (
        brand_assets.ICON_PATH.read_text(encoding="utf-8")
    )


@pytest.mark.parametrize(
    ("path", "svg"),
    [
        (brand_assets.ICON_PATH, '<svg><text x="1">N</text></svg>'),
        (brand_assets.ICON_PATH, '<svg style="font-family: Georgia"><path d="M0 0"/></svg>'),
        (brand_assets.WORDMARK_PATH, '<svg><path d="M0 0"/></svg>'),
        (brand_assets.ICON_PATH, "<svg><rect/><path/></svg>"),
        # An extra paint must not slip past the palette check.
        (
            brand_assets.ICON_PATH,
            '<svg><rect fill="#743B1F"/><path d="M0 0" fill="#FCFAF6" stroke="red"/></svg>',
        ),
        (
            brand_assets.ICON_PATH,
            '<svg><rect fill="#743B1F"/><path d="M0 0" style="fill:#FCFAF6;color:red"/></svg>',
        ),
    ],
)
def test_the_invariants_reject_a_violation(path: Path, svg: str) -> None:
    failures = brand_assets._invariant_failures(path, svg)  # pyright: ignore[reportPrivateUsage]
    assert failures, "the invariant check let a violation through"


def test_the_committed_svgs_pass_the_invariants() -> None:
    glyphs = brand_assets.load_glyphs()  # pyright: ignore[reportPrivateUsage]
    for path, svg in brand_assets._svg_outputs(glyphs).items():  # pyright: ignore[reportPrivateUsage]
        assert brand_assets._invariant_failures(path, svg) == []  # pyright: ignore[reportPrivateUsage]


def test_the_committed_pngs_have_the_pinned_dimensions() -> None:
    for path, width, height in brand_assets.PNG_SIZES:
        assert brand_assets._png_size(path.read_bytes()) == (width, height)  # pyright: ignore[reportPrivateUsage]


def test_the_rasters_match_the_generator_when_cairosvg_is_present() -> None:
    svg2png = brand_assets._load_cairosvg()  # pyright: ignore[reportPrivateUsage]
    if svg2png is None:
        pytest.skip("cairosvg is a developer tool and is not importable here")
    glyphs = brand_assets.load_glyphs()  # pyright: ignore[reportPrivateUsage]
    for path, png in brand_assets._png_outputs(glyphs, svg2png).items():  # pyright: ignore[reportPrivateUsage]
        assert path.read_bytes() == png, f"{path.name} drifted; rerun the generator"
