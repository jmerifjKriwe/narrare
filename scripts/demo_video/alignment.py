"""Align a marked chapter's start with the recorded frame that painted it.

A page can lay out and paint new content while Playwright's video capture still
feeds the recorder the previous frames; the film then opens a chapter on a shell.
The capture package leaves a :class:`PaintMarker` — the compositor screenshot and
the marked region's crop — and this module finds the first recorded frame that
genuinely matches it. Only the system ffmpeg and Pillow are used: frames are
decoded to PNGs, scaled to the screenshot's size, cropped and compared by mean
absolute difference (MAD). The match is conservative: the first frame at or after
the nominal start whose MAD is under the threshold.

The marked chapter must be the clip's last. Its start moves to the match, the
previous chapter's end moves with it, ``freeze_from`` and the final end stay, and
the camera is recomputed from the new close-to-start gap.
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
from scripts.demo_video_manifest import CaptureError, Chapter, Clip

# Conservative: identical page content scores ~1-4 after VP9/JPEG compression; a
# different screen scores far higher. A higher threshold would accept a shell.
MATCH_MAD = 8.0
WINDOW_BEFORE_SECONDS = 0.5
WINDOW_AFTER_SECONDS = 1.5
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
    """The aligned chapters must stay contiguous and cover the clip."""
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


def align_marked_clip(clip: Clip, webm: Path, ffmpeg: Path) -> Clip:
    """Return the clip with its marked last chapter aligned, or raise by score."""
    if not clip.paint_markers:
        return clip
    if len(clip.paint_markers) != 1:
        raise CaptureError(f"clip {clip.id!r} must carry exactly one paint marker")
    if not clip.chapters or clip.chapters[-1].id != clip.paint_markers[0].chapter_id:
        raise CaptureError("a paint marker can only align the clip's last chapter")
    marker = clip.paint_markers[0]
    chapter = clip.chapters[-1]
    previous = clip.chapters[-2] if len(clip.chapters) > 1 else None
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
    aligned_start = match_time - clip.trim_before
    if chapter.freeze_from is not None and aligned_start > chapter.freeze_from:
        raise CaptureError(
            f"the matched frame {aligned_start:.3f}s would pass {chapter.id!r}'s close at "
            f"{chapter.freeze_from:.3f}s (MAD {match_score:.2f})"
        )
    if (
        previous is not None
        and previous.freeze_from is not None
        and aligned_start < previous.freeze_from - _EPSILON
    ):
        raise CaptureError(
            f"the matched frame {aligned_start:.3f}s precedes {previous.id!r}'s close at "
            f"{previous.freeze_from:.3f}s"
        )

    chapters = list(clip.chapters)
    if previous is not None:
        chapters[-2] = replace(previous, end=aligned_start)
    chapters[-1] = replace(
        chapter,
        start=aligned_start,
        camera=_camera(previous.freeze_from if previous is not None else None, aligned_start),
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
    print(
        f"aligned {clip.id}/{chapter.id}: {chapter.start:.2f}s -> {aligned_start:.2f}s, "
        f"MAD {match_score:.2f} (threshold {MATCH_MAD:.1f}); {len(frames)} frames decoded"
    )
    return aligned
