"""Validated recipes and frame-accurate timelines for maintainer demo videos.

A recipe names reusable capture packages in playback order. Each package returns
one real browser recording and the chapters inside it; this module turns those
clips into the JSON props consumed by the Remotion composition. Keeping the
frame math here makes it testable without a browser or a video renderer.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypedDict, cast

if TYPE_CHECKING:
    from playwright.sync_api import FloatRect

_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_PACKAGE = re.compile(r"[a-z][a-z0-9_]*")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
BROWSER_LOCALES = {"de": "de-DE", "en": "en-US", "fr": "fr-FR"}
_LOCALES = frozenset(BROWSER_LOCALES)
CAPTURE_WIDTH = 1280
CAPTURE_HEIGHT = 720
# The context's device scale factor; the CLI pairs it with the window's
# --force-device-scale-factor so the 1280x720 CSS viewport rasterises at a
# native 1920x1080 instead of being padded or upscaled.
CAPTURE_SCALE = 1.5
CAMERA_MODES = ("ease", "cut")
# The renderer's camera clamp; a chapter's package-local zoom may reach it but not pass it.
MAX_CAMERA_SCALE = 1.75
# A paint crop carries a little context around the marked region, in CSS pixels.
MARKER_PAD_CSS = 8
# A viewer reads roughly fifteen characters a second and needs a beat to look at the
# frame before the caption fades; a hold may not exceed three seconds nor the chapter's
# own live part, and copy that cannot be read in that window is refused, not sped up.
READING_CHARS_PER_SECOND = 15
LOOK_SECONDS = 0.8
MAX_HOLD_SECONDS = 3.0
TITLE_MAX_CHARS = 32
CAPTION_MAX_CHARS = 90
CARD_TITLE_MAX_CHARS = 30
INTRO_SUBTITLE_MAX_CHARS = 90
# The first-start intro's one documented page-turn: the card fades into the welcome
# page instead of cutting. Its subtitle opt-in is what turns the dissolve on.
INTRO_FADE_FRAMES = 12
_EPSILON = 1e-9


class RecipeError(ValueError):
    """A recipe cannot be captured safely or reproducibly."""


class TimelineError(ValueError):
    """A captured clip cannot be turned into a contiguous video timeline."""


def reading_frames(title: str, caption: str, fps: int) -> int:
    """The frames a viewer needs to read one chapter's title and caption."""
    characters = len(title) + len(caption)
    return math.ceil(characters * fps / READING_CHARS_PER_SECOND + LOOK_SECONDS * fps)


def hold_frames(live_frames: int, need_frames: int) -> int:
    """How long the last live frame must stand still for the caption to be read."""
    return max(0, need_frames - live_frames)


class CaptureError(RuntimeError):
    """A reusable capture package cannot satisfy its documented preconditions."""


@dataclass(frozen=True)
class OutroCopy:
    """Recipe-owned closing copy; the locale still supplies eyebrow and footer."""

    title: str


@dataclass(frozen=True)
class Recipe:
    """One maintainer video: its framing and ordered capture packages."""

    id: str
    title: str
    demo: str
    locale: str
    packages: tuple[str, ...]
    output: Path
    outro: OutroCopy | None = None
    setup: bool = False
    # The opt-in exception for one film: an explanatory line under the intro title.
    # Its presence also derives the longer intro card and the soft intro transition;
    # an absent field keeps every other film on the 120-frame card and the hard cut.
    intro_subtitle: str | None = None


@dataclass(frozen=True)
class Focus:
    """A normalized rectangle in the CSS-pixel browser viewport."""

    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Chapter:
    """One narrated moment inside a package's continuous browser recording."""

    id: str
    title: str
    caption: str
    start: float
    end: float
    focus: Focus | None
    freeze_from: float | None = None
    keep_clear: Focus | None = None
    camera: str = "ease"
    # A package-local zoom multiplier on the focus's own camera scale, for a proof
    # block too wide for the focus formula to zoom (owner exception, 2026-11-29).
    zoom: float = 1.0
    # Seconds the previous framing holds before an eased chapter's camera starts
    # moving (the first chapter holds the full frame); zero preserves the
    # first-start era's ease from the chapter's first frame.
    ease_delay: float = 0.0


PaintEdge = Literal["incoming", "outgoing"]
VALID_PAINT_EDGES: tuple[PaintEdge, ...] = ("incoming", "outgoing")
# The outgoing sentinel's fixed viewport crop: the app's in-page header plus the
# visible page content beneath it (a page screenshot carries no browser chrome). A
# header-only shell cannot match it, and it does not depend on a scrollable locator.
VIEWPORT_MARKER_FRACTION = 0.6


@dataclass(frozen=True)
class PaintMarker:
    """One painted region a capture wants aligned to its recorded frame.

    ``png`` is the compositor screenshot taken right after the region became
    visible; ``crop`` is that region's (left, top, right, bottom) in the
    screenshot's device pixels, padded and clamped. ``edge`` says whether the crop
    anchors the chapter's first painted frame or the last frame before a leaving
    click. ``min_live`` is the chapter's post-alignment live-time floor, re-asserted
    after alignment; a package may pass a value below its recorded live time to
    accept a documented paint lag. All three are reference data for the post-capture
    alignment, never part of the rendered props.
    """

    chapter_id: str
    png: bytes
    crop: tuple[int, int, int, int]
    edge: PaintEdge = "incoming"
    min_live: float | None = None


def paint_marker(
    png: bytes,
    box: FloatRect | None,
    chapter_id: str,
    *,
    edge: PaintEdge = "incoming",
    min_live: float | None = None,
) -> PaintMarker:
    """Build the padded, clamped reference crop for one marked region."""
    if box is None:
        raise CaptureError(f"the marked region {chapter_id!r} has no box to align against")
    width = round(CAPTURE_WIDTH * CAPTURE_SCALE)
    height = round(CAPTURE_HEIGHT * CAPTURE_SCALE)
    left = max(0, round((box["x"] - MARKER_PAD_CSS) * CAPTURE_SCALE))
    top = max(0, round((box["y"] - MARKER_PAD_CSS) * CAPTURE_SCALE))
    right = min(width, round((box["x"] + box["width"] + MARKER_PAD_CSS) * CAPTURE_SCALE))
    bottom = min(height, round((box["y"] + box["height"] + MARKER_PAD_CSS) * CAPTURE_SCALE))
    if right <= left or bottom <= top:
        raise CaptureError(
            f"the marked region {chapter_id!r} is outside the captured frame: {box!r}"
        )
    return PaintMarker(
        chapter_id=chapter_id,
        png=png,
        crop=(left, top, right, bottom),
        edge=edge,
        min_live=min_live,
    )


def viewport_marker(
    png: bytes,
    chapter_id: str,
    *,
    edge: PaintEdge = "incoming",
    min_live: float | None = None,
) -> PaintMarker:
    """Build a fixed top-of-viewport crop: app header and visible content, no locator."""
    width = round(CAPTURE_WIDTH * CAPTURE_SCALE)
    height = round(CAPTURE_HEIGHT * CAPTURE_SCALE)
    return PaintMarker(
        chapter_id=chapter_id,
        png=png,
        crop=(0, 0, width, round(height * VIEWPORT_MARKER_FRACTION)),
        edge=edge,
        min_live=min_live,
    )


def band_marker(
    png: bytes,
    chapter_id: str,
    *,
    bottom_css: float,
    edge: PaintEdge = "incoming",
    min_live: float | None = None,
) -> PaintMarker:
    """Build a fixed full-width band from the frame's top to ``bottom_css``.

    The band is geometry, not a locator: the sticky app header plus the strip of
    surface beneath it, stopping above page content that scrolls or changes hover
    state while the pointer glides to a leaving click. A deep viewport crop cannot
    separate a painted page from the flat blank a fast route swap leaves at the
    click — the app's parchment background averages close enough to the painted
    page that the blank scores under the match threshold — while the header band
    measures 3.35-3.66 on painted frames and 12.28 on that blank, 4.3 points above
    the 8.0 threshold.
    """
    width = round(CAPTURE_WIDTH * CAPTURE_SCALE)
    height = round(CAPTURE_HEIGHT * CAPTURE_SCALE)
    bottom = round(bottom_css * CAPTURE_SCALE)
    if bottom <= 0:
        raise CaptureError(f"the band for {chapter_id!r} has no height below {bottom_css!r} css px")
    if bottom > height:
        raise CaptureError(
            f"the band for {chapter_id!r} ends at {bottom_css!r} css px, outside the "
            f"{CAPTURE_HEIGHT} css px frame"
        )
    return PaintMarker(
        chapter_id=chapter_id,
        png=png,
        crop=(0, 0, width, bottom),
        edge=edge,
        min_live=min_live,
    )


@dataclass(frozen=True)
class Clip:
    """One package capture, its chapters and optional demo-promotion suggestions."""

    id: str
    src: str
    duration: float
    chapters: tuple[Chapter, ...]
    suggestions: tuple[EntitySuggestion, ...] = ()
    trim_before: float = 0.0
    # Frame-alignment reference data; deliberately not serialized into the props.
    paint_markers: tuple[PaintMarker, ...] = ()


class EntityIdentity(TypedDict):
    """The identity fields shared by a new entity and its relation target."""

    id: str
    name: str


class EntityRow(EntityIdentity):
    """The full entity record a promotion suggestion preserves."""

    type: str
    content: str
    aliases: list[str]
    tags: list[str]


class RelationRow(TypedDict):
    """The relation fields a promotion suggestion needs from the real API."""

    from_entity_id: str
    to_entity_id: str
    relation_type: str


@dataclass(frozen=True)
class EntitySuggestion:
    """One reviewable proposal; it never mutates the bundled demo archive."""

    name: str
    entity_type: str
    content: str
    aliases: tuple[str, ...]
    tags: tuple[str, ...]
    relation_target: str
    relation_type: str


@dataclass(frozen=True)
class PlacedChapter:
    """A chapter with its live, held and raw-tail frames inside its package clip.

    ``duration_frames`` is the output length: the live part the renderer shows plus
    the hold on its last live frame. ``gap_frames`` is the raw source tail after the
    chapter's close (navigation or other footage); it is carried for the record and
    never rendered.
    """

    id: str
    title: str
    caption: str
    focus: Focus | None
    local_start_frame: int
    live_frames: int
    hold_frames: int
    gap_frames: int
    duration_frames: int
    keep_clear: Focus | None
    camera: str
    zoom: float = 1.0
    ease_delay_frames: int = 0


@dataclass(frozen=True)
class PlacedClip:
    """A clip with its absolute position in the finished composition."""

    id: str
    src: str
    from_frame: int
    duration_frames: int
    trim_before_frames: int
    chapters: tuple[PlacedChapter, ...]


@dataclass(frozen=True)
class VideoProps:
    """JSON-serializable input props for the Remotion composition."""

    title: str
    locale: str
    fps: int
    width: int
    height: int
    intro_frames: int
    outro_frames: int
    total_frames: int
    clips: tuple[PlacedClip, ...]
    outro: OutroCopy | None = None
    intro_subtitle: str | None = None
    intro_fade_frames: int = 0


def _text(value: object, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or _CONTROL.search(value):
        raise RecipeError(f"{field} must be non-empty text without control characters")
    return value.strip()


def _card_title(value: object, *, field: str) -> str:
    """A card title: non-empty plain text within the 30-character card limit."""
    title = _text(value, field=field)
    if len(title) > CARD_TITLE_MAX_CHARS:
        raise RecipeError(f"{field} must be at most {CARD_TITLE_MAX_CHARS} characters")
    return title


def _intro_subtitle(raw: object) -> str | None:
    """The optional explanatory line under one film's intro title."""
    if raw is None:
        return None
    subtitle = _text(raw, field="introSubtitle")
    if len(subtitle) > INTRO_SUBTITLE_MAX_CHARS:
        raise RecipeError(f"introSubtitle must be at most {INTRO_SUBTITLE_MAX_CHARS} characters")
    return subtitle


def _relative_path(value: object, *, field: str, suffix: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise RecipeError(f"{field} must be a relative path")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or path.suffix != suffix:
        raise RecipeError(f"{field} must be a relative path ending in {suffix}")
    return path


def _outro(raw: object) -> OutroCopy | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise RecipeError("outro must be an object or null")
    outro_data = cast("dict[str, object]", raw)
    unknown = set(outro_data) - {"title"}
    if unknown:
        raise RecipeError(f"unknown outro fields: {', '.join(sorted(unknown))}")
    return OutroCopy(title=_card_title(outro_data.get("title"), field="outro title"))


def _recipe(data: object) -> Recipe:
    if not isinstance(data, dict):
        raise RecipeError("recipe must be a JSON object")
    recipe_data = cast("dict[str, object]", data)
    allowed = {
        "id",
        "title",
        "demo",
        "locale",
        "packages",
        "output",
        "outro",
        "setup",
        "introSubtitle",
    }
    unknown = set(recipe_data) - allowed
    if unknown:
        raise RecipeError(f"unknown recipe fields: {', '.join(sorted(unknown))}")

    setup = recipe_data.get("setup", False)
    if not isinstance(setup, bool):
        raise RecipeError("setup must be a boolean")

    identifier = _text(recipe_data.get("id"), field="id")
    demo = _text(recipe_data.get("demo"), field="demo")
    if _SLUG.fullmatch(identifier) is None or _SLUG.fullmatch(demo) is None:
        raise RecipeError("id and demo must be lowercase hyphenated slugs")
    locale = _text(recipe_data.get("locale"), field="locale")
    if locale not in _LOCALES:
        raise RecipeError(f"locale must be one of {', '.join(sorted(_LOCALES))}")

    raw_packages = recipe_data.get("packages")
    if not isinstance(raw_packages, list) or not raw_packages:
        raise RecipeError("packages must be a non-empty list")
    packages: list[str] = []
    for raw in cast("list[object]", raw_packages):
        package = _text(raw, field="package")
        if _PACKAGE.fullmatch(package) is None:
            raise RecipeError(f"package {package!r} is not a safe module name")
        if package in packages:
            raise RecipeError(f"duplicate package {package!r}")
        packages.append(package)

    return Recipe(
        id=identifier,
        title=_card_title(recipe_data.get("title"), field="title"),
        demo=demo,
        locale=locale,
        packages=tuple(packages),
        output=_relative_path(recipe_data.get("output"), field="output", suffix=".mp4"),
        outro=_outro(recipe_data.get("outro")),
        setup=setup,
        intro_subtitle=_intro_subtitle(recipe_data.get("introSubtitle")),
    )


def load_recipe(path: Path) -> Recipe:
    """Read and validate one recipe from disk."""
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RecipeError(f"cannot read recipe {path}: {error}") from error
    return _recipe(data)


def _focus(raw: object) -> Focus | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TimelineError("focus must be an object or null")
    focus_data = cast("dict[str, object]", raw)
    try:
        focus = Focus(
            x=float(cast("float", focus_data["x"])),
            y=float(cast("float", focus_data["y"])),
            width=float(cast("float", focus_data["width"])),
            height=float(cast("float", focus_data["height"])),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise TimelineError("focus needs numeric x, y, width and height") from error
    values = (focus.x, focus.y, focus.width, focus.height)
    if not all(math.isfinite(value) for value in values):
        raise TimelineError("focus values must be finite")
    if focus.width <= 0 or focus.height <= 0:
        raise TimelineError("focus width and height must be positive")
    if (
        focus.x < 0
        or focus.y < 0
        or focus.x + focus.width > 1 + _EPSILON
        or focus.y + focus.height > 1 + _EPSILON
    ):
        raise TimelineError("focus must stay inside the recorded frame")
    return focus


def _validate_chapters(clip: Clip) -> None:
    expected_start = 0.0
    seen: set[str] = set()
    for chapter in clip.chapters:
        if chapter.id in seen:
            raise TimelineError(f"duplicate chapter {chapter.id!r} in clip {clip.id!r}")
        seen.add(chapter.id)
        if not math.isfinite(chapter.start) or not math.isfinite(chapter.end):
            raise TimelineError(f"chapter {chapter.id!r} times must be finite")
        if chapter.end <= chapter.start:
            raise TimelineError(f"chapter {chapter.id!r} must move forward in time")
        if not math.isclose(chapter.start, expected_start, abs_tol=_EPSILON):
            raise TimelineError(f"clip {clip.id!r} chapters must be contiguous")
        if chapter.camera not in CAMERA_MODES:
            raise TimelineError(
                f"chapter {chapter.id!r} camera must be one of {', '.join(CAMERA_MODES)}, "
                f"got {chapter.camera!r}"
            )
        if chapter.freeze_from is not None and not (
            chapter.start <= chapter.freeze_from <= chapter.end
        ):
            raise TimelineError(
                f"chapter {chapter.id!r} freeze_from must not precede its start and no later "
                f"than its end, got {chapter.freeze_from!r}"
            )
        expected_start = chapter.end
    if not math.isclose(expected_start, clip.duration, abs_tol=_EPSILON):
        raise TimelineError(f"clip {clip.id!r} chapters must cover its full duration")


def build_video_props(
    recipe: Recipe,
    clips: tuple[Clip, ...],
    *,
    fps: int = 30,
    intro_frames: int = 120,
    outro_frames: int = 120,
    width: int = 1920,
    height: int = 1080,
) -> VideoProps:
    """Place validated package clips and chapters on one frame-accurate timeline."""
    if fps <= 0 or intro_frames < 0 or outro_frames < 0 or width <= 0 or height <= 0:
        raise TimelineError(
            "fps and dimensions must be positive; intro and outro cannot be negative"
        )
    if tuple(clip.id for clip in clips) != recipe.packages:
        raise TimelineError("captured clips must match the recipe's package order")

    intro_fade_frames = INTRO_FADE_FRAMES if recipe.intro_subtitle is not None else 0
    if recipe.intro_subtitle is not None:
        # The subtitle is read with the title; the card only grows for the one film
        # that opts in, so every other film keeps the 120-frame default.
        intro_frames = max(intro_frames, reading_frames(recipe.title, recipe.intro_subtitle, fps))

    placed: list[PlacedClip] = []
    cursor = intro_frames
    for clip in clips:
        if clip.src != f"captures/{clip.id}.webm":
            raise TimelineError(f"clip {clip.id!r} src must be captures/{clip.id}.webm")
        if not math.isfinite(clip.trim_before) or clip.trim_before < 0:
            raise TimelineError(f"clip {clip.id!r} trim_before must be non-negative and finite")
        _validate_chapters(clip)
        for chapter in clip.chapters:
            _focus(asdict(chapter.focus) if chapter.focus is not None else None)
            _focus(asdict(chapter.keep_clear) if chapter.keep_clear is not None else None)
        placed_chapters: list[PlacedChapter] = []
        for chapter in clip.chapters:
            if len(chapter.title) > TITLE_MAX_CHARS:
                raise TimelineError(
                    f"chapter {chapter.id!r} title is {len(chapter.title)} characters; "
                    f"the limit is {TITLE_MAX_CHARS}"
                )
            if len(chapter.caption) > CAPTION_MAX_CHARS:
                raise TimelineError(
                    f"chapter {chapter.id!r} caption is {len(chapter.caption)} characters; "
                    f"the limit is {CAPTION_MAX_CHARS}"
                )
            if not math.isfinite(chapter.zoom) or not 1.0 <= chapter.zoom <= MAX_CAMERA_SCALE:
                raise TimelineError(
                    f"chapter {chapter.id!r} zoom is {chapter.zoom:g}; "
                    f"it must be between 1.0 and {MAX_CAMERA_SCALE}"
                )
            if chapter.focus is None and chapter.zoom > 1.0:
                raise TimelineError(
                    f"chapter {chapter.id!r} sets a zoom without a focus to magnify"
                )
            if not math.isfinite(chapter.ease_delay) or chapter.ease_delay < 0:
                raise TimelineError(
                    f"chapter {chapter.id!r} ease_delay must be non-negative and finite"
                )
            local_start = round(chapter.start * fps)
            local_end = round(chapter.end * fps)
            if local_end - local_start <= 0:
                raise TimelineError(f"chapter {chapter.id!r} is shorter than one frame")
            live_frames = (
                round(chapter.freeze_from * fps) - local_start
                if chapter.freeze_from is not None
                else local_end - local_start
            )
            if live_frames <= 0:
                raise TimelineError(
                    f"chapter {chapter.id!r} freeze_from leaves it shorter than one frame"
                )
            ease_delay_frames = round(chapter.ease_delay * fps)
            if ease_delay_frames >= live_frames:
                raise TimelineError(
                    f"chapter {chapter.id!r} ease_delay is {chapter.ease_delay:g}s but it is "
                    f"live for only {live_frames / fps:.1f}s"
                )
            need_frames = reading_frames(chapter.title, chapter.caption, fps)
            hold = hold_frames(live_frames, need_frames)
            if hold > min(round(MAX_HOLD_SECONDS * fps), live_frames):
                raise TimelineError(
                    f"chapter {chapter.id!r} is live for {live_frames / fps:.1f}s but its "
                    f"caption needs {need_frames / fps:.1f}s: shorten the caption or let the "
                    f"moment last longer"
                )
            gap_frames = (
                local_end - round(chapter.freeze_from * fps)
                if chapter.freeze_from is not None
                else 0
            )
            placed_chapters.append(
                PlacedChapter(
                    id=chapter.id,
                    title=chapter.title,
                    caption=chapter.caption,
                    focus=chapter.focus,
                    local_start_frame=local_start,
                    live_frames=live_frames,
                    hold_frames=hold,
                    gap_frames=gap_frames,
                    duration_frames=live_frames + hold,
                    keep_clear=chapter.keep_clear,
                    camera=chapter.camera,
                    zoom=chapter.zoom,
                    ease_delay_frames=ease_delay_frames,
                )
            )
        clip_frames = sum(chapter.duration_frames for chapter in placed_chapters)
        placed.append(
            PlacedClip(
                id=clip.id,
                src=clip.src,
                from_frame=cursor,
                duration_frames=clip_frames,
                trim_before_frames=round(clip.trim_before * fps),
                chapters=tuple(placed_chapters),
            )
        )
        cursor += clip_frames

    return VideoProps(
        title=recipe.title,
        locale=recipe.locale,
        fps=fps,
        width=width,
        height=height,
        intro_frames=intro_frames,
        outro_frames=outro_frames,
        total_frames=cursor + outro_frames,
        clips=tuple(placed),
        outro=recipe.outro,
        intro_subtitle=recipe.intro_subtitle,
        intro_fade_frames=intro_fade_frames,
    )


def entity_suggestion(
    created: EntityRow, target: EntityIdentity, relation: RelationRow
) -> EntitySuggestion:
    """Describe one newly created entity and the real relation it received."""
    if relation["from_entity_id"] != created["id"] or relation["to_entity_id"] != target["id"]:
        raise CaptureError(f"relation does not connect {created['name']!r} to {target['name']!r}")
    return EntitySuggestion(
        name=created["name"],
        entity_type=created["type"],
        content=created["content"],
        aliases=tuple(created["aliases"]),
        tags=tuple(created["tags"]),
        relation_target=target["name"],
        relation_type=relation["relation_type"],
    )


def write_promotion_suggestions(
    path: Path, demo: str, suggestions: tuple[EntitySuggestion, ...]
) -> None:
    """Write a review-only report beside the finished video."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": 2,
        "demo": demo,
        "status": "review-required",
        "entities": [
            {
                "name": suggestion.name,
                "type": suggestion.entity_type,
                "content": suggestion.content,
                "aliases": list(suggestion.aliases),
                "tags": list(suggestion.tags),
                "relationTarget": suggestion.relation_target,
                "relationType": suggestion.relation_type,
            }
            for suggestion in suggestions
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_video_props(path: Path, props: VideoProps) -> None:
    """Write the exact JSON object passed to ``remotion render --props``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {
        "title": props.title,
        "locale": props.locale,
        "fps": props.fps,
        "width": props.width,
        "height": props.height,
        "introFrames": props.intro_frames,
        "outroFrames": props.outro_frames,
        "totalFrames": props.total_frames,
        "outro": asdict(props.outro) if props.outro is not None else None,
        "clips": [
            {
                "id": clip.id,
                "src": clip.src,
                "fromFrame": clip.from_frame,
                "durationFrames": clip.duration_frames,
                "trimBeforeFrames": clip.trim_before_frames,
                "chapters": [
                    {
                        "id": chapter.id,
                        "title": chapter.title,
                        "caption": chapter.caption,
                        "localStartFrame": chapter.local_start_frame,
                        "liveFrames": chapter.live_frames,
                        "holdFrames": chapter.hold_frames,
                        "gapFrames": chapter.gap_frames,
                        "durationFrames": chapter.duration_frames,
                        "focus": asdict(chapter.focus) if chapter.focus is not None else None,
                        "keepClear": (
                            asdict(chapter.keep_clear) if chapter.keep_clear is not None else None
                        ),
                        "camera": chapter.camera,
                        "zoom": chapter.zoom,
                        **(
                            {"easeDelayFrames": chapter.ease_delay_frames}
                            if chapter.ease_delay_frames
                            else {}
                        ),
                    }
                    for chapter in clip.chapters
                ],
            }
            for clip in props.clips
        ],
    }
    if props.intro_subtitle is not None:
        payload["introSubtitle"] = props.intro_subtitle
    if props.intro_fade_frames:
        payload["introFadeFrames"] = props.intro_fade_frames
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
