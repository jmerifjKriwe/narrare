"""Align marked chapters with the recorded frames that painted them.

A page can lay out and paint new content while Playwright's video capture still
feeds the recorder the previous frames; the film then opens a chapter on a shell.
The capture package leaves a :class:`PaintMarker` — the compositor screenshot and
the marked region's crop — and this module finds the first recorded frame that
genuinely matches it. Only the system ffmpeg and Pillow are used: frames are
decoded to PNGs, scaled to the screenshot's size, cropped and compared by mean
absolute difference (MAD). The match is conservative: the first frame at or after
the nominal start whose MAD is under the threshold.

A marker may name any chapter after the first. An incoming marker aligns that
chapter's start and the previous chapter's end only: the marked chapter's own end and
``freeze_from`` stay, every later chapter stays, the clip's last end stays, and the
camera is recomputed from the new close-to-start gap. Markers are listed in chapter
order and may be adjacent: a later marker then moves the earlier marked chapter's
end, which only extends that chapter's raw gap (``gap_frames``); its ``freeze_from``,
output length and every later chapter stay valid.

An outgoing marker is the content crop taken immediately before a leaving click. It is
searched backwards from the recorded close, but never before the chapter's own start,
and the last matching frame at or before that close becomes ``freeze_from``, so the
hold freezes the painted control instead of the navigation frame that follows the
click. Outgoing markers change only ``freeze_from``; a chapter may carry one incoming
and one outgoing marker. Outgoing markers are processed before incoming ones. Final
contiguity, duration and every close are validated after all markers, and every marked
chapter's aligned live time must still meet the ``min_live`` its package recorded.
"""

from __future__ import annotations

import itertools
import math
import subprocess
import tempfile
from dataclasses import replace
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from scripts.demo_video.recorder import NAVIGATION_GAP_SECONDS
from scripts.demo_video_manifest import (
    VALID_PAINT_EDGES,
    CaptureError,
    Chapter,
    Clip,
    PaintMarker,
)

# Conservative: identical page content scores ~1-4 after VP9/JPEG compression; a
# different screen scores far higher. A higher threshold would accept a shell.
MATCH_MAD = 8.0
WINDOW_BEFORE_SECONDS = 0.5
WINDOW_AFTER_SECONDS = 1.5
# An outgoing crop is searched backwards from the close: enough source to cover the
# capture lag, and a tenth of a second after the nominal close so a match just past it
# can be rejected rather than silently accepted.
OUTGOING_WINDOW_BEFORE_SECONDS = 1.5
OUTGOING_WINDOW_AFTER_SECONDS = 0.1
ALIGNMENT_FPS = 30
_EPSILON = 1e-6


def _mad(
    frames: list[Path], index: int, reference: Image.Image, crop: tuple[int, int, int, int]
) -> float:
    """Mean absolute RGB difference between the reference crop and one frame's crop."""
    with Image.open(frames[index]) as opened:
        frame = opened.convert("RGB").crop(crop)
    difference = ImageChops.difference(reference, frame)
    channel_means = ImageStat.Stat(difference).mean
    return sum(channel_means) / len(channel_means)


def _decode_window(
    ffmpeg: Path,
    webm: Path,
    *,
    window_start: float,
    seconds: float,
    size: tuple[int, int],
    destination: Path,
) -> list[Path]:
    """Decode the alignment window to PNG frames at the reference's size."""
    command = [
        str(ffmpeg),
        "-v",
        "error",
        "-y",
        "-ss",
        f"{window_start:.3f}",
        "-i",
        str(webm),
        "-t",
        f"{seconds:.3f}",
        "-vf",
        f"fps={ALIGNMENT_FPS},scale={size[0]}:{size[1]}",
        "-start_number",
        "0",
        str(destination / "%04d.png"),
    ]
    subprocess.run(command, check=True, capture_output=True, text=True)  # noqa: S603
    frames = sorted(destination.glob("*.png"))
    if not frames:
        raise CaptureError(f"ffmpeg decoded no frames from {webm} at {window_start:.3f}s")
    return frames


def _camera(previous_freeze: float | None, start: float) -> str:
    """The recorder's own camera rule, replayed for the aligned start."""
    if previous_freeze is None:
        return "ease"
    gap = start - previous_freeze
    return "ease" if gap <= NAVIGATION_GAP_SECONDS else "cut"


def _validate(chapters: tuple[Chapter, ...], clip: Clip) -> None:
    """The aligned chapters must stay contiguous, close inside, and cover the clip."""
    for chapter in chapters:
        if chapter.freeze_from is not None and not (
            chapter.start < chapter.freeze_from <= chapter.end
        ):
            raise CaptureError(
                f"alignment broke {chapter.id!r}'s close: it is at "
                f"{chapter.freeze_from:.3f}s outside ({chapter.start:.3f}, "
                f"{chapter.end:.3f}]"
            )
    for left, right in itertools.pairwise(chapters):
        if not math.isclose(left.end, right.start, abs_tol=_EPSILON):
            raise CaptureError(
                f"alignment broke contiguity: {left.id} ends at {left.end:.3f}s "
                f"but {right.id} starts at {right.start:.3f}s"
            )
    if not math.isclose(chapters[-1].end, clip.duration, abs_tol=_EPSILON):
        raise CaptureError(
            f"alignment broke the clip: the last chapter ends at "
            f"{chapters[-1].end:.3f}s, the clip at {clip.duration:.3f}s"
        )


def _match_start(
    clip: Clip,
    webm: Path,
    ffmpeg: Path,
    chapter: Chapter,
    marker: PaintMarker,
) -> tuple[float, float, int]:
    """Find the first recorded frame at or after the chapter's start that matches."""
    with Image.open(BytesIO(marker.png)) as opened:
        reference = opened.convert("RGB")
        size = reference.size
        reference = reference.crop(marker.crop)
    nominal = clip.trim_before + chapter.start
    window_start = max(0.0, nominal - WINDOW_BEFORE_SECONDS)
    seconds = WINDOW_BEFORE_SECONDS + WINDOW_AFTER_SECONDS

    with tempfile.TemporaryDirectory(prefix=".demo-align-") as scratch:
        frames = _decode_window(
            ffmpeg,
            webm,
            window_start=window_start,
            seconds=seconds,
            size=size,
            destination=Path(scratch),
        )
        best_score = math.inf
        best_time = window_start
        match_time: float | None = None
        match_score = math.inf
        for index in range(len(frames)):
            when = window_start + index / ALIGNMENT_FPS
            if when < nominal - _EPSILON:
                continue
            score = _mad(frames, index, reference, marker.crop)
            if score < best_score:
                best_score, best_time = score, when
            if score <= MATCH_MAD:
                match_time, match_score = when, score
                break

    if match_time is None:
        raise CaptureError(
            f"no captured frame matches the painted marker for chapter {chapter.id!r}; "
            f"best MAD {best_score:.2f} at {best_time - clip.trim_before:.3f}s "
            f"(threshold {MATCH_MAD:.1f})"
        )
    # The decoded window is in the WebM's time; chapters are clip-local.
    return match_time - clip.trim_before, match_score, len(frames)


def _match_freeze(
    clip: Clip,
    webm: Path,
    ffmpeg: Path,
    chapter: Chapter,
    marker: PaintMarker,
) -> tuple[float, float, int]:
    """Find the last recorded frame at or before the chapter's close that matches."""
    freeze = chapter.freeze_from
    if freeze is None:
        raise CaptureError(f"chapter {chapter.id!r} has no close to align an outgoing marker")
    with Image.open(BytesIO(marker.png)) as opened:
        reference = opened.convert("RGB")
        size = reference.size
        reference = reference.crop(marker.crop)
    nominal = clip.trim_before + freeze
    # Never search before the chapter's own start: a short chapter must not match the
    # previous chapter's footage.
    chapter_start = clip.trim_before + chapter.start
    window_start = max(0.0, chapter_start, nominal - OUTGOING_WINDOW_BEFORE_SECONDS)
    seconds = OUTGOING_WINDOW_BEFORE_SECONDS + OUTGOING_WINDOW_AFTER_SECONDS

    with tempfile.TemporaryDirectory(prefix=".demo-align-") as scratch:
        frames = _decode_window(
            ffmpeg,
            webm,
            window_start=window_start,
            seconds=seconds,
            size=size,
            destination=Path(scratch),
        )
        best_score = math.inf
        best_time = window_start
        match_time: float | None = None
        match_score = math.inf
        for index in range(len(frames)):
            when = window_start + index / ALIGNMENT_FPS
            if when > nominal + _EPSILON:
                continue
            score = _mad(frames, index, reference, marker.crop)
            if score < best_score:
                best_score, best_time = score, when
            if score <= MATCH_MAD:
                # The last painted frame before the click wins, not the first.
                match_time, match_score = when, score

    if match_time is None:
        raise CaptureError(
            f"no captured frame before chapter {chapter.id!r}'s close at {freeze:.3f}s "
            f"matches the painted marker; best MAD {best_score:.2f} at "
            f"{best_time - clip.trim_before:.3f}s (threshold {MATCH_MAD:.1f})"
        )
    return match_time - clip.trim_before, match_score, len(frames)


def align_marked_clip(clip: Clip, webm: Path, ffmpeg: Path) -> Clip:
    """Return the clip with every marked chapter aligned, or raise by score."""
    if not clip.paint_markers:
        return clip
    chapters = list(clip.chapters)
    index_by_id = {chapter.id: index for index, chapter in enumerate(chapters)}
    planned_incoming: list[tuple[int, PaintMarker]] = []
    planned_outgoing: list[tuple[int, PaintMarker]] = []
    last_edge_index = {"incoming": -1, "outgoing": -1}
    seen: set[tuple[int, str]] = set()
    for marker in clip.paint_markers:
        index = index_by_id.get(marker.chapter_id)
        if index is None:
            raise CaptureError(
                f"paint marker names unknown chapter {marker.chapter_id!r} in clip {clip.id!r}"
            )
        if marker.edge not in VALID_PAINT_EDGES:
            raise CaptureError(
                f"paint marker for chapter {marker.chapter_id!r} has invalid edge "
                f"{marker.edge!r}; expected one of {', '.join(VALID_PAINT_EDGES)}"
            )
        key = (index, marker.edge)
        if key in seen:
            raise CaptureError(
                f"clip {clip.id!r} has more than one {marker.edge} marker for "
                f"chapter {marker.chapter_id!r}"
            )
        if index <= last_edge_index[marker.edge]:
            raise CaptureError(
                f"{marker.edge} paint markers in clip {clip.id!r} must name chapters "
                "in chapter order"
            )
        if marker.edge == "incoming" and index == 0:
            raise CaptureError("an incoming paint marker cannot align the clip's first chapter")
        if marker.edge == "outgoing":
            planned_outgoing.append((index, marker))
        else:
            planned_incoming.append((index, marker))
        last_edge_index[marker.edge] = index
        seen.add(key)

    for index, marker in planned_outgoing:
        chapter = chapters[index]
        prior_freeze = chapter.freeze_from
        if prior_freeze is None:
            raise CaptureError(f"chapter {chapter.id!r} has no close to align")
        aligned_freeze, match_score, decoded = _match_freeze(clip, webm, ffmpeg, chapter, marker)
        if not (chapter.start < aligned_freeze <= chapter.end):
            raise CaptureError(
                f"outgoing match {aligned_freeze:.3f}s is outside chapter {chapter.id!r}'s "
                f"({chapter.start:.3f}, {chapter.end:.3f}]"
            )
        if not math.isclose(aligned_freeze, prior_freeze, abs_tol=_EPSILON):
            chapters[index] = replace(chapter, freeze_from=aligned_freeze)
        print(
            f"aligned {clip.id}/{chapter.id} close: {prior_freeze:.2f}s -> "
            f"{aligned_freeze:.2f}s, MAD {match_score:.2f} "
            f"(threshold {MATCH_MAD:.1f}); {decoded} frames decoded"
        )

    for index, marker in planned_incoming:
        chapter = chapters[index]
        previous = chapters[index - 1]
        aligned_start, match_score, decoded = _match_start(clip, webm, ffmpeg, chapter, marker)
        if chapter.freeze_from is not None and aligned_start > chapter.freeze_from:
            raise CaptureError(
                f"the matched frame {aligned_start:.3f}s would pass {chapter.id!r}'s close at "
                f"{chapter.freeze_from:.3f}s (MAD {match_score:.2f})"
            )
        if previous.freeze_from is not None and aligned_start < previous.freeze_from - _EPSILON:
            raise CaptureError(
                f"the matched frame {aligned_start:.3f}s precedes {previous.id!r}'s close at "
                f"{previous.freeze_from:.3f}s"
            )

        if not math.isclose(aligned_start, chapter.start, abs_tol=_EPSILON):
            chapters[index - 1] = replace(previous, end=aligned_start)
            chapters[index] = replace(
                chapter,
                start=aligned_start,
                camera=_camera(previous.freeze_from, aligned_start),
            )
        print(
            f"aligned {clip.id}/{chapter.id}: {chapter.start:.2f}s -> {aligned_start:.2f}s, "
            f"MAD {match_score:.2f} (threshold {MATCH_MAD:.1f}); {decoded} frames decoded"
        )

    minima: dict[int, float] = {}
    for index, marker in (*planned_outgoing, *planned_incoming):
        if marker.min_live is not None:
            minima[index] = max(minima.get(index, 0.0), marker.min_live)
    for index, min_live in minima.items():
        chapter = chapters[index]
        freeze = chapter.freeze_from
        if freeze is None:
            raise CaptureError(f"chapter {chapter.id!r} has no close for its live minimum")
        live = freeze - chapter.start
        if live < min_live - _EPSILON:
            raise CaptureError(
                f"aligned chapter {chapter.id!r} is live for {live:.3f}s, below its "
                f"{min_live:.3f}s minimum"
            )

    aligned = Clip(
        id=clip.id,
        src=clip.src,
        duration=clip.duration,
        chapters=tuple(chapters),
        suggestions=clip.suggestions,
        trim_before=clip.trim_before,
        paint_markers=(),
    )
    _validate(aligned.chapters, aligned)
    return aligned
