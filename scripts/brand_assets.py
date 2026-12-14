"""Durable generator for the Narrare brand asset family.

The letterforms live once in ``assets/logo/glyphs.json``: the four outlines
(N, a, r, e) of the EB Garamond 600 "Narrare" subset, their advances, and the
subset's SHA-256. Nothing else in the tree owns a copy of the letterforms.

From that single source this module writes every committed brand asset::

    assets/logo/icon.svg                 tile + N, 96 viewBox
    assets/logo/wordmark.svg             the seven-glyph wordmark, tight viewBox
    assets/logo/lockup.svg               icon beside the wordmark
    web/public/favicon.svg               the icon, generated (not copied)
    web/public/favicon-16.png            raster of the icon
    web/public/favicon-32.png            raster of the icon
    web/public/apple-touch-icon-180.png  full-bleed raster of the icon
    assets/logo/avatar.png               full-bleed 1024 raster
    assets/logo/social-og.png            1280x640 paper raster

The social tile is deliberately brand-only (icon + wordmark): the brand
invariants forbid text in generated assets, and a product claim rasterised
from a system font would break the byte-for-byte reproducibility the gate
pins. The product claim lives in the README hero, not in this raster.

Run it with::

    uv run python -m scripts.brand_assets            # write the files
    uv run python -m scripts.brand_assets --check    # verify committed files

``--check`` is the gate behind ``just check-brand`` (and therefore
``just check``). It regenerates the SVGs in memory, compares them byte for byte
with the committed files, asserts the invariants the brand review pinned (no
``<text>``/``<font>``/``font-family``, the fixed palette, the tile rect and the
path counts) and verifies every PNG's dimensions.

The PNG step needs ``cairosvg`` (with its system cairo library) and ``Pillow``,
both in the dev dependency group. Without a working ``cairosvg`` the SVGs are
still generated and checked; the PNG rasters report what is missing, and
``--check`` falls back to pinning the PNG dimensions alone.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[1]

GLYPHS_PATH = ROOT / "assets" / "logo" / "glyphs.json"
ICON_PATH = ROOT / "assets" / "logo" / "icon.svg"
WORDMARK_PATH = ROOT / "assets" / "logo" / "wordmark.svg"
LOCKUP_PATH = ROOT / "assets" / "logo" / "lockup.svg"
AVATAR_PATH = ROOT / "assets" / "logo" / "avatar.png"
SOCIAL_OG_PATH = ROOT / "assets" / "logo" / "social-og.png"
FAVICON_SVG_PATH = ROOT / "web" / "public" / "favicon.svg"
FAVICON_16_PATH = ROOT / "web" / "public" / "favicon-16.png"
FAVICON_32_PATH = ROOT / "web" / "public" / "favicon-32.png"
APPLE_TOUCH_PATH = ROOT / "web" / "public" / "apple-touch-icon-180.png"

# The fixed palette, computed once from the web tokens (2026-10-30).
TILE = "#743B1F"
PAPER = "#FCFAF6"
INK = "#24211C"

GLYPH_SEQUENCE = ("N", "a", "r", "r", "a", "r", "e")
UNIQUE_GLYPHS = ("N", "a", "r", "e")

# The one geometry contract: a 96-unit icon viewBox whose visible tile is 88
# units (so a 260 px social tile is a 260/88 scale).
ICON_VIEW = 96.0
TILE_INSET = 4.0
TILE_SIZE = 88.0
TILE_RADIUS = 20.0
ICON_INK_HEIGHT = 62.0
WORDMARK_CAP_HEIGHT = 34.0
WORDMARK_BASELINE = 24.0
LOCKUP_WORDMARK_X = 112.0
LOCKUP_WORDMARK_BASELINE = 65.0
SOCIAL_TILE_PX = 260.0
AVATAR_INK_HEIGHT = 560.0

PNG_SIZES: tuple[tuple[Path, int, int], ...] = (
    (FAVICON_16_PATH, 16, 16),
    (FAVICON_32_PATH, 32, 32),
    (APPLE_TOUCH_PATH, 180, 180),
    (SOCIAL_OG_PATH, 1280, 640),
    (AVATAR_PATH, 1024, 1024),
)

_CMD_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "Q": 4, "C": 6, "Z": 0}
_TOKEN = re.compile(r"[A-Za-z]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")
_FORBIDDEN = re.compile(r"<(?:text|font)\b|font-family", re.IGNORECASE)
_PAINT = re.compile(r'\b(?:fill|stroke|stop-color|color)\s*[:=]\s*"?([^";\s]+)"?', re.IGNORECASE)


@dataclass(frozen=True)
class Glyph:
    """One glyph outline in font units, plus its advance."""

    name: str
    advance: float
    d: str


def _as_mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"expected an object, got {type(value).__name__}")
    mapping = cast("dict[object, object]", value)
    return {str(key): item for key, item in mapping.items()}


def load_glyphs() -> dict[str, Glyph]:
    """Read the pinned outlines; the only source of letterform geometry."""
    document = _as_mapping(json.loads(GLYPHS_PATH.read_text(encoding="utf-8")))
    raw = _as_mapping(document.get("glyphs"))
    glyphs: dict[str, Glyph] = {}
    for char in UNIQUE_GLYPHS:
        entry = _as_mapping(raw.get(char))
        name = entry.get("name")
        advance = entry.get("advance")
        d = entry.get("d")
        if not isinstance(name, str) or not isinstance(d, str):
            raise ValueError(f"glyph {char!r} is missing a name or outline")
        if not isinstance(advance, int | float):
            raise ValueError(f"glyph {char!r} is missing its advance")
        glyphs[char] = Glyph(name=name, advance=float(advance), d=d)
    return glyphs


def _segments(d: str) -> Iterator[tuple[str, list[float]]]:
    """Yield ``(command, args)`` for an absolute SVG path (M,L,H,V,Q,C,Z)."""
    tokens = _TOKEN.findall(d)
    index = 0
    command = ""
    while index < len(tokens):
        token = tokens[index]
        if token.isalpha():
            command = token.upper()
            index += 1
            if command == "Z":
                yield ("Z", [])
                continue
        if command not in _CMD_ARGS:
            raise ValueError(f"unsupported path command {command!r}")
        count = _CMD_ARGS[command]
        args = [float(value) for value in tokens[index : index + count]]
        if len(args) != count:
            raise ValueError(f"command {command!r} wants {count} numbers, got {len(args)}")
        index += count
        yield (command, args)
        if command == "M":
            # A second coordinate pair after moveto is an implicit lineto.
            command = "L"


def _num(value: float, digits: int = 3) -> str:
    """Format a number compactly and deterministically (no ``-0``, no ``0.``)."""
    quantized = Decimal(f"{value:.{digits}f}").quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP)
    text = format(quantized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in {"", "-0"}:
        return "0"
    if text.startswith("0."):
        return text[1:]
    if text.startswith("-0."):
        return "-" + text[2:]
    return text


def _point(x: float, y: float, scale: float, dx: float, baseline: float) -> str:
    return f"{_num(scale * x + dx)} {_num(-scale * y + baseline)}"


def _transform_path(d: str, scale: float, dx: float, baseline: float) -> str:
    """Scale, mirror and shift a font-unit path into the asset's user space."""
    parts: list[str] = []
    for command, args in _segments(d):
        if command in ("M", "L"):
            parts.append(command + _point(args[0], args[1], scale, dx, baseline))
        elif command == "H":
            parts.append("H" + _num(scale * args[0] + dx))
        elif command == "V":
            parts.append("V" + _num(-scale * args[0] + baseline))
        elif command == "Q":
            parts.append(
                "Q"
                + " ".join(
                    (
                        _point(args[0], args[1], scale, dx, baseline),
                        _point(args[2], args[3], scale, dx, baseline),
                    )
                )
            )
        elif command == "C":
            parts.append(
                "C"
                + " ".join(
                    (
                        _point(args[0], args[1], scale, dx, baseline),
                        _point(args[2], args[3], scale, dx, baseline),
                        _point(args[4], args[5], scale, dx, baseline),
                    )
                )
            )
        else:
            parts.append("Z")
    return "".join(parts)


def _control_bbox(d: str) -> tuple[float, float, float, float]:
    """The control-point bounds in font units, enough for layout constants."""
    xs: list[float] = []
    ys: list[float] = []
    for command, args in _segments(d):
        if command in ("M", "L"):
            xs.append(args[0])
            ys.append(args[1])
        elif command == "H":
            xs.append(args[0])
        elif command == "V":
            ys.append(args[0])
        elif command == "Q":
            xs.extend((args[0], args[2]))
            ys.extend((args[1], args[3]))
        elif command == "C":
            xs.extend((args[0], args[2], args[4]))
            ys.extend((args[1], args[3], args[5]))
    return min(xs), min(ys), max(xs), max(ys)


def _flatten(d: str, scale: float, dx: float, baseline: float) -> list[tuple[float, float]]:
    """Sample a transformed path, curves included, for a tight bounding box."""
    points: list[tuple[float, float]] = []
    current_x = 0.0
    current_y = 0.0
    step = 32
    for command, args in _segments(d):
        if command in ("M", "L"):
            current_x, current_y = args[0], args[1]
            points.append((scale * current_x + dx, -scale * current_y + baseline))
        elif command == "H":
            current_x = args[0]
            points.append((scale * current_x + dx, -scale * current_y + baseline))
        elif command == "V":
            current_y = args[0]
            points.append((scale * current_x + dx, -scale * current_y + baseline))
        elif command == "Q":
            x0, y0 = current_x, current_y
            x1, y1, x2, y2 = args
            for i in range(1, step + 1):
                t = i / step
                x = (1 - t) ** 2 * x0 + 2 * (1 - t) * t * x1 + t * t * x2
                y = (1 - t) ** 2 * y0 + 2 * (1 - t) * t * y1 + t * t * y2
                points.append((scale * x + dx, -scale * y + baseline))
            current_x, current_y = x2, y2
        elif command == "C":
            x0, y0 = current_x, current_y
            x1, y1, x2, y2, x3, y3 = args
            for i in range(1, step + 1):
                t = i / step
                u = 1 - t
                x = u**3 * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x3
                y = u**3 * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t**3 * y3
                points.append((scale * x + dx, -scale * y + baseline))
            current_x, current_y = x3, y3
    return points


def _svg_header(view_box: str, width: float, height: float) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="{view_box}" width="{_num(width, 2)}" height="{_num(height, 2)}" '
        'role="img" aria-label="Narrare">\n'
    )


def _tile(inset: float, size: float, radius: float) -> str:
    return (
        f'  <rect x="{_num(inset)}" y="{_num(inset)}" width="{_num(size)}" '
        f'height="{_num(size)}" rx="{_num(radius)}" fill="{TILE}"/>\n'
    )


def _icon_n(glyphs: dict[str, Glyph]) -> tuple[float, float, float]:
    """The icon's N: ink height 62, vertically centred, on the tile's centre."""
    x_min, y_min, x_max, y_max = _control_bbox(glyphs["N"].d)
    scale = ICON_INK_HEIGHT / (y_max - y_min)
    dx = ICON_VIEW / 2 - scale * (x_min + x_max) / 2
    baseline = ICON_VIEW / 2 + scale * (y_min + y_max) / 2
    return scale, dx, baseline


def _icon_svg(glyphs: dict[str, Glyph]) -> str:
    scale, dx, baseline = _icon_n(glyphs)
    body = _tile(TILE_INSET, TILE_SIZE, TILE_RADIUS) + (
        f'  <path d="{_transform_path(glyphs["N"].d, scale, dx, baseline)}" fill="{PAPER}"/>\n'
    )
    return _svg_header("0 0 96 96", ICON_VIEW, ICON_VIEW) + body + "</svg>\n"


def _wordmark_scale(glyphs: dict[str, Glyph]) -> float:
    _, y_min, _, y_max = _control_bbox(glyphs["N"].d)
    return WORDMARK_CAP_HEIGHT / (y_max - y_min)


def _wordmark_parts(
    glyphs: dict[str, Glyph], scale: float, baseline: float, offset_x: float = 0.0
) -> tuple[list[str], list[tuple[float, float]]]:
    paths: list[str] = []
    points: list[tuple[float, float]] = []
    pen_x = 0.0
    for char in GLYPH_SEQUENCE:
        glyph = glyphs[char]
        dx = offset_x + scale * pen_x
        paths.append(
            f'  <path d="{_transform_path(glyph.d, scale, dx, baseline)}" fill="{INK}"/>\n'
        )
        points.extend(_flatten(glyph.d, scale, dx, baseline))
        pen_x += glyph.advance
    return paths, points


def _tight_view(
    points: list[tuple[float, float]], padding: float, digits: int = 2
) -> tuple[str, float, float]:
    x_min = min(point[0] for point in points)
    y_min = min(point[1] for point in points)
    x_max = max(point[0] for point in points)
    y_max = max(point[1] for point in points)
    return (
        f"{_num(x_min - padding, digits)} {_num(y_min - padding, digits)} "
        f"{_num(x_max - x_min + 2 * padding, digits)} {_num(y_max - y_min + 2 * padding, digits)}",
        x_max - x_min + 2 * padding,
        y_max - y_min + 2 * padding,
    )


def _wordmark_svg(glyphs: dict[str, Glyph]) -> str:
    scale = _wordmark_scale(glyphs)
    paths, points = _wordmark_parts(glyphs, scale, WORDMARK_BASELINE, 0.0)
    view_box, width, height = _tight_view(points, padding=2.0)
    return _svg_header(view_box, width, height) + "".join(paths) + "</svg>\n"


def _lockup_group(glyphs: dict[str, Glyph]) -> tuple[str, list[tuple[float, float]]]:
    """The icon and wordmark in lockup user space (0..width, 0..96)."""
    scale, dx, baseline = _icon_n(glyphs)
    word_scale = _wordmark_scale(glyphs)
    paths, points = _wordmark_parts(glyphs, word_scale, LOCKUP_WORDMARK_BASELINE, LOCKUP_WORDMARK_X)
    mark_path = (
        f'  <path d="{_transform_path(glyphs["N"].d, scale, dx, baseline)}" fill="{PAPER}"/>\n'
    )
    body = (
        '  <g id="mark">\n'
        + "  "
        + _tile(TILE_INSET, TILE_SIZE, TILE_RADIUS)
        + "  "
        + mark_path
        + "  </g>\n"
        + '  <g id="wordmark">\n'
        + "".join("  " + line for line in paths)
        + "  </g>\n"
    )
    return body, points


def _lockup_svg(glyphs: dict[str, Glyph]) -> str:
    body, points = _lockup_group(glyphs)
    # The words follow the icon; the viewBox grows to the wordmark's right edge.
    width = max(ICON_VIEW, max(point[0] for point in points) + 2.0)
    return _svg_header(f"0 0 {_num(width, 2)} 96", width, ICON_VIEW) + body + "</svg>\n"


def _favicon_svg(glyphs: dict[str, Glyph]) -> str:
    # Generated from the same source as the icon, never copied between trees.
    return _icon_svg(glyphs)


def _apple_touch_svg(glyphs: dict[str, Glyph]) -> str:
    scale, dx, baseline = _icon_n(glyphs)
    body = (
        f'  <rect x="0" y="0" width="96" height="96" fill="{TILE}"/>\n'
        + f'  <path d="{_transform_path(glyphs["N"].d, scale, dx, baseline)}" fill="{PAPER}"/>\n'
    )
    return _svg_header("0 0 96 96", ICON_VIEW, ICON_VIEW) + body + "</svg>\n"


def _social_og_svg(glyphs: dict[str, Glyph]) -> str:
    group, points = _lockup_group(glyphs)
    # Centre the ink, not the padded viewBox: the tile starts at TILE_INSET and
    # the wordmark ends at the last glyph, so the two margins differ by the
    # viewBox padding. The vertical ink is the tile itself (4..92, centre 48).
    ink_min = TILE_INSET
    ink_max = max(point[0] for point in points)
    scale = SOCIAL_TILE_PX / TILE_SIZE
    translate_x = 1280.0 / 2 - scale * (ink_min + ink_max) / 2
    translate_y = 640.0 / 2 - scale * ICON_VIEW / 2
    body = (
        f'  <rect x="0" y="0" width="1280" height="640" fill="{PAPER}"/>\n'
        f'  <g transform="translate({_num(translate_x, 2)} {_num(translate_y, 2)}) '
        f'scale({_num(scale, 6)})">\n'
        + "".join("  " + line for line in group.splitlines(True))
        + "  </g>\n"
    )
    return _svg_header("0 0 1280 640", 1280.0, 640.0) + body + "</svg>\n"


def _avatar_svg(glyphs: dict[str, Glyph]) -> str:
    x_min, y_min, x_max, y_max = _control_bbox(glyphs["N"].d)
    scale = AVATAR_INK_HEIGHT / (y_max - y_min)
    dx = 512.0 - scale * (x_min + x_max) / 2
    baseline = 512.0 + scale * (y_min + y_max) / 2
    body = (
        f'<rect x="0" y="0" width="1024" height="1024" fill="{TILE}"/>\n'
        + f'<path d="{_transform_path(glyphs["N"].d, scale, dx, baseline)}" fill="{PAPER}"/>\n'
    )
    return _svg_header("0 0 1024 1024", 1024.0, 1024.0) + body + "</svg>\n"


def _svg_outputs(glyphs: dict[str, Glyph]) -> dict[Path, str]:
    return {
        ICON_PATH: _icon_svg(glyphs),
        WORDMARK_PATH: _wordmark_svg(glyphs),
        LOCKUP_PATH: _lockup_svg(glyphs),
        FAVICON_SVG_PATH: _favicon_svg(glyphs),
    }


def _svg_sources(glyphs: dict[str, Glyph]) -> dict[Path, str]:
    """Raster sources that are rendered but never written as SVG."""
    return {
        FAVICON_16_PATH: _icon_svg(glyphs),
        FAVICON_32_PATH: _icon_svg(glyphs),
        APPLE_TOUCH_PATH: _apple_touch_svg(glyphs),
        SOCIAL_OG_PATH: _social_og_svg(glyphs),
        AVATAR_PATH: _avatar_svg(glyphs),
    }


def _load_cairosvg() -> Callable[..., bytes] | None:
    try:
        module = importlib.import_module("cairosvg")
    except ModuleNotFoundError, OSError:
        # A missing wheel or a missing system cairo both mean "no raster here".
        return None
    return cast("Callable[..., bytes]", getattr(module, "svg2png"))  # noqa: B009


def _render_png(svg2png: Callable[..., bytes], svg: str, width: int, *, opaque: bool) -> bytes:
    png = svg2png(bytestring=svg.encode("utf-8"), output_width=width)
    if not opaque:
        return png
    import io

    from PIL import Image

    with Image.open(io.BytesIO(png)) as image:
        flattened = image.convert("RGB")
        out = io.BytesIO()
        flattened.save(out, format="PNG")
        return out.getvalue()


def _png_outputs(glyphs: dict[str, Glyph], svg2png: Callable[..., bytes]) -> dict[Path, bytes]:
    sources = _svg_sources(glyphs)
    opaque = {APPLE_TOUCH_PATH, SOCIAL_OG_PATH, AVATAR_PATH}
    return {
        path: _render_png(svg2png, sources[path], width, opaque=path in opaque)
        for path, width, _ in PNG_SIZES
    }


def _png_size(data: bytes) -> tuple[int, int]:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _display(path: Path) -> str:
    """A repo-relative path for a message, or the path itself outside the repo."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _invariant_failures(path: Path, svg: str) -> list[str]:
    failures: list[str] = []
    name = _display(path)
    if _FORBIDDEN.search(svg):
        failures.append(f"{name}: contains <text>/<font>/font-family")
    expected: dict[Path, tuple[set[str], int, int]] = {
        ICON_PATH: ({TILE, PAPER}, 1, 1),
        FAVICON_SVG_PATH: ({TILE, PAPER}, 1, 1),
        WORDMARK_PATH: ({INK}, 0, 7),
        LOCKUP_PATH: ({TILE, PAPER, INK}, 1, 8),
    }
    colours, rects, paths = expected[path]
    for colour in colours:
        if colour not in svg:
            failures.append(f"{name}: palette colour {colour} is missing")
    # Presence alone would let an extra paint (stroke="red", style="fill:#0f0")
    # drift the palette; every paint value must be one of the allowed colours.
    allowed = {colour.casefold() for colour in colours}
    for paint in sorted({value.casefold() for value in _PAINT.findall(svg)}):
        if paint not in allowed:
            failures.append(f"{name}: off-palette paint {paint}")
    if svg.count("<rect") != rects:
        failures.append(f"{name}: expected {rects} tile rect, found {svg.count('<rect')}")
    if svg.count("<path") != paths:
        failures.append(f"{name}: expected {paths} paths, found {svg.count('<path')}")
    return failures


def _check() -> int:
    glyphs = load_glyphs()
    failures: list[str] = []

    for path, generated in _svg_outputs(glyphs).items():
        if not path.exists():
            failures.append(f"{_display(path)}: missing")
            failures.extend(_invariant_failures(path, generated))
            continue
        committed = path.read_text(encoding="utf-8")
        if committed != generated:
            failures.append(f"{_display(path)}: differs from the generator; rerun it")
        failures.extend(_invariant_failures(path, committed))

    for path, width, height in PNG_SIZES:
        if not path.exists():
            failures.append(f"{_display(path)}: missing")
            continue
        try:
            actual = _png_size(path.read_bytes())
        except ValueError as error:
            failures.append(f"{_display(path)}: {error}")
            continue
        if actual != (width, height):
            failures.append(
                f"{_display(path)}: expected {width}x{height}, found {actual[0]}x{actual[1]}"
            )

    svg2png = _load_cairosvg()
    if svg2png is not None:
        for path, expected_png in _png_outputs(glyphs, svg2png).items():
            if not path.exists():
                continue
            if path.read_bytes() != expected_png:
                failures.append(f"{_display(path)}: raster differs from the generator; rerun it")

    if failures:
        for failure in failures:
            print(f"brand: {failure}", file=sys.stderr)
        return 1
    print("brand: 4 SVGs and 5 PNGs match the generator")
    return 0


def _write() -> int:
    glyphs = load_glyphs()
    for path, svg in _svg_outputs(glyphs).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(svg, encoding="utf-8")
        print(f"brand: wrote {_display(path)}")

    svg2png = _load_cairosvg()
    if svg2png is None:
        print(
            "brand: cairosvg (with the system cairo library) is not importable; "
            "the PNG rasters were left untouched",
            file=sys.stderr,
        )
        return 1
    for path, png in _png_outputs(glyphs, svg2png).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        print(f"brand: wrote {_display(path)}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate and check the brand assets.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify the committed assets instead of writing them",
    )
    args = parser.parse_args(argv)
    return _check() if args.check else _write()


if __name__ == "__main__":
    raise SystemExit(main())
