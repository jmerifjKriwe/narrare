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


def test_check_passes_on_the_committed_assets() -> None:
    assert brand_assets._check() == 0  # pyright: ignore[reportPrivateUsage]


def test_main_runs_the_check(capsys: pytest.CaptureFixture[str]) -> None:
    assert brand_assets.main(["--check"]) == 0
    assert "match the generator" in capsys.readouterr().out


def test_write_restores_every_asset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if brand_assets._load_cairosvg() is None:  # pyright: ignore[reportPrivateUsage]
        pytest.skip("cairosvg is a developer tool and is not importable here")
    outputs = {
        "ICON_PATH": "icon.svg",
        "WORDMARK_PATH": "wordmark.svg",
        "LOCKUP_PATH": "lockup.svg",
        "AVATAR_PATH": "avatar.png",
        "SOCIAL_OG_PATH": "social-og.png",
        "FAVICON_SVG_PATH": "favicon.svg",
        "FAVICON_16_PATH": "favicon-16.png",
        "FAVICON_32_PATH": "favicon-32.png",
        "APPLE_TOUCH_PATH": "apple-touch-icon-180.png",
    }
    for attribute, name in outputs.items():
        monkeypatch.setattr(brand_assets, attribute, tmp_path / name)
    dimensions = {
        "favicon-16.png": (16, 16),
        "favicon-32.png": (32, 32),
        "apple-touch-icon-180.png": (180, 180),
        "social-og.png": (1280, 640),
        "avatar.png": (1024, 1024),
    }
    monkeypatch.setattr(
        brand_assets,
        "PNG_SIZES",
        tuple((tmp_path / name, width, height) for name, (width, height) in dimensions.items()),
    )

    assert brand_assets._write() == 0  # pyright: ignore[reportPrivateUsage]

    for name in ("icon.svg", "wordmark.svg", "lockup.svg", "favicon.svg"):
        assert (tmp_path / name).read_text(encoding="utf-8").startswith("<svg")
    for name, (width, height) in dimensions.items():
        assert brand_assets._png_size((tmp_path / name).read_bytes()) == (  # pyright: ignore[reportPrivateUsage]
            width,
            height,
        )


def test_the_source_reader_rejects_a_non_object() -> None:
    with pytest.raises(ValueError):
        brand_assets._as_mapping([])  # pyright: ignore[reportPrivateUsage]


def test_the_source_reader_rejects_a_glyph_without_an_outline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "glyphs.json"
    source.write_text('{"glyphs": {"N": {"name": "N", "advance": 1}}}', encoding="utf-8")
    monkeypatch.setattr(brand_assets, "GLYPHS_PATH", source)
    with pytest.raises(ValueError):
        brand_assets.load_glyphs()


def test_the_path_reader_rejects_unknown_and_short_commands() -> None:
    with pytest.raises(ValueError):
        list(brand_assets._segments("X1 2"))  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(ValueError):
        list(brand_assets._segments("M1"))  # pyright: ignore[reportPrivateUsage]


def test_an_implicit_pair_after_moveto_reads_as_a_line() -> None:
    commands = [command for command, _ in brand_assets._segments("M0 0 1 1")]  # pyright: ignore[reportPrivateUsage]
    assert commands == ["M", "L"]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("M10 20", [("M", [10.0, 20.0])]),
        ("M10.5.25-3+4", [("M", [10.5, 0.25]), ("L", [-3.0, 4.0])]),
        ("M1e2-3E+4 5e-6 0", [("M", [100.0, -30000.0]), ("L", [5e-6, 0.0])]),
        ("M0 0L1. 2.", [("M", [0.0, 0.0]), ("L", [1.0, 2.0])]),
        ("Z", [("Z", list[float]())]),
    ],
)
def test_segments_tokenize_svg_number_forms(
    path: str, expected: list[tuple[str, list[float]]]
) -> None:
    assert list(brand_assets._segments(path)) == expected  # pyright: ignore[reportPrivateUsage]


def test_cubic_curves_are_transformed_and_sampled() -> None:
    path = "M0 0C1 2 3 4 5 6Z"
    assert "C" in brand_assets._transform_path(path, 1.0, 0.0, 0.0)  # pyright: ignore[reportPrivateUsage]
    assert brand_assets._flatten(path, 1.0, 0.0, 0.0)  # pyright: ignore[reportPrivateUsage]


def test_numbers_compact_without_negative_zero() -> None:
    assert brand_assets._num(-0.0004) == "0"  # pyright: ignore[reportPrivateUsage]
    assert brand_assets._num(0.5) == ".5"  # pyright: ignore[reportPrivateUsage]
    assert brand_assets._num(-0.5) == "-.5"  # pyright: ignore[reportPrivateUsage]


def test_the_png_reader_rejects_a_non_png() -> None:
    with pytest.raises(ValueError):
        brand_assets._png_size(b"not a png")  # pyright: ignore[reportPrivateUsage]
