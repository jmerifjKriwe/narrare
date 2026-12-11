"""Review sheets for one rendered demo video: where to look, and at what pace.

The sheets are contact prints made with the system ffmpeg: Remotion's bundled binary is
minimal and lacks ``select``, ``tile`` and ``fps``. Nothing is burned into an image; the
timing table on stdout names every frame. The CLI resolves the executable and skips the
sheets when it is absent. A failed sheet write must never stop the film from being
published — the MP4 is still the product, and the run says to watch it.
"""

from __future__ import annotations

import math
import shutil
import subprocess
from typing import TYPE_CHECKING

from scripts.demo_video_manifest import reading_frames

if TYPE_CHECKING:
    from pathlib import Path

    from scripts.demo_video_manifest import PlacedChapter, PlacedClip, VideoProps

OVERVIEW_TILE = (800, 450)
STRIP_TILE = (480, 270)
BOUNDARY_BEFORE_FRAMES = 15  # 0.5 s at the capture's 30 fps
BOUNDARY_AFTER_FRAMES = 30  # 1.0 s at the capture's 30 fps
STRIP_FPS = 10
ACTION_FRAMES = 8  # 5 fps over the first 1.6 s of a chapter
ACTION_FPS = 5
# The owner's low-resolution contact print is three across; a full sheet is 4x4 and an
# action strip 4x2, so the brief's tile grammar stays one argument everywhere.
OVERVIEW_COLUMNS = 3
BOUNDARY_TILE = "4x4"
ACTION_TILE = "4x2"


def _chapters(props: VideoProps) -> list[tuple[PlacedClip, PlacedChapter]]:
    return [(clip, chapter) for clip in props.clips for chapter in clip.chapters]


def _placed(props: VideoProps) -> list[tuple[PlacedClip, PlacedChapter, int]]:
    """Every chapter with its output start, the running sum of live and held frames."""
    placed: list[tuple[PlacedClip, PlacedChapter, int]] = []
    for clip in props.clips:
        from_frame = 0
        for chapter in clip.chapters:
            placed.append((clip, chapter, from_frame))
            from_frame += chapter.duration_frames
    return placed


def chapter_starts(props: VideoProps) -> list[tuple[str, int]]:
    """Return every chapter's id and its output frame, in film order."""
    return [
        (chapter.id, clip.from_frame + from_frame) for clip, chapter, from_frame in _placed(props)
    ]


def overview_frames(props: VideoProps) -> list[tuple[str, int]]:
    """Name the intro, mid-chapter and outro frames the overview sheet shows."""
    frames: list[tuple[str, int]] = [("intro", props.intro_frames // 2)]
    for clip, chapter, from_frame in _placed(props):
        start = clip.from_frame + from_frame
        frames.append((chapter.id, start + round(chapter.duration_frames * 0.6)))
    frames.append(("outro", props.total_frames - props.outro_frames // 2))
    return frames


def timing_table(props: VideoProps) -> str:
    """Print one row per chapter: live, held, raw gap, output, reading need,
    live over need, characters, output pace, camera.
    """
    rows = [
        (
            "chapter",
            "live_s",
            "held_s",
            "gap_s",
            "output_s",
            "need_s",
            "live_over_need",
            "characters",
            "characters_per_s",
            "camera",
        )
    ]
    for clip, chapter in _chapters(props):
        live = chapter.live_frames / props.fps
        held = chapter.hold_frames / props.fps
        gap = chapter.gap_frames / props.fps
        output = chapter.duration_frames / props.fps
        need = reading_frames(chapter.title, chapter.caption, props.fps) / props.fps
        live_over_need = live / need
        characters = len(chapter.title) + len(chapter.caption)
        pace = characters / output if output > 0 else 0.0
        rows.append(
            (
                f"{clip.id}/{chapter.id}",
                f"{live:.1f}",
                f"{held:.1f}",
                f"{gap:.1f}",
                f"{output:.1f}",
                f"{need:.1f}",
                f"{live_over_need:.1f}",
                str(characters),
                f"{pace:.1f}",
                chapter.camera,
            )
        )
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    return "\n".join(
        "  ".join(value.ljust(widths[column]) for column, value in enumerate(row)).rstrip()
        for row in rows
    )


def _ffmpeg(ffmpeg: Path, *arguments: str) -> None:
    """Run the resolved system ffmpeg with a fixed argv and no shell."""
    command = [str(ffmpeg), *arguments]
    subprocess.run(command, check=True, capture_output=True, text=True)  # noqa: S603


def _select(frames: list[int]) -> str:
    """Select exactly these output frames; the backslash keeps ffmpeg's comma literal."""
    return "select=" + "+".join(f"eq(n\\,{frame})" for frame in frames)


def _require_output(path: Path) -> None:
    """Refuse a sheet ffmpeg reported success for but did not actually write."""
    if not path.is_file() or path.stat().st_size == 0:
        raise OSError(f"ffmpeg wrote an empty sheet: {path}")


def _single_frame(ffmpeg: Path, rendered: Path, path: Path, filter_chain: str) -> None:
    _ffmpeg(
        ffmpeg,
        "-y",
        "-i",
        str(rendered),
        "-vf",
        filter_chain,
        "-frames:v",
        "1",
        str(path),
    )
    _require_output(path)


def _strip(
    ffmpeg: Path,
    rendered: Path,
    *,
    start_seconds: float,
    seconds: float,
    filter_chain: str,
    path: Path,
) -> None:
    # Seek before the input: an output-side ``-ss`` leaves the tiled frame's
    # timestamp at the window end, where ``-t`` drops it and the sheet is empty.
    _ffmpeg(
        ffmpeg,
        "-y",
        "-ss",
        f"{start_seconds:.6f}",
        "-i",
        str(rendered),
        "-t",
        f"{seconds:.6f}",
        "-vf",
        filter_chain,
        "-frames:v",
        "1",
        str(path),
    )
    _require_output(path)


def write_sheets(
    ffmpeg: Path,
    rendered: Path,
    props: VideoProps,
    destination: Path,
) -> list[Path]:
    """Replace the sheets with a fresh set and return their paths."""
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []

    overview = overview_frames(props)
    frames = [frame for _label, frame in overview]
    rows = math.ceil(len(frames) / OVERVIEW_COLUMNS)
    overview_path = destination / "overview.png"
    _single_frame(
        ffmpeg,
        rendered,
        overview_path,
        f"{_select(frames)},scale={OVERVIEW_TILE[0]}:{OVERVIEW_TILE[1]},"
        f"tile={OVERVIEW_COLUMNS}x{rows}",
    )
    files.append(overview_path)

    for clip, chapter, from_frame in _placed(props):
        start = clip.from_frame + from_frame
        frame = start + round(chapter.duration_frames * 0.6)
        chapter_path = destination / f"chapter-{clip.id}-{chapter.id}.png"
        _single_frame(ffmpeg, rendered, chapter_path, _select([frame]))
        files.append(chapter_path)

    for number, (clip, chapter, from_frame) in enumerate(_placed(props), start=1):
        start = clip.from_frame + from_frame
        first = max(0, start - BOUNDARY_BEFORE_FRAMES)
        boundary_path = destination / f"boundary-{number}-{clip.id}-{chapter.id}.png"
        _strip(
            ffmpeg,
            rendered,
            start_seconds=first / props.fps,
            # One more frame: 16 samples fill the 4x4 tile through +1.0 s (46/30 s).
            seconds=(BOUNDARY_AFTER_FRAMES + 1 + start - first) / props.fps,
            filter_chain=(
                f"fps={STRIP_FPS},scale={STRIP_TILE[0]}:{STRIP_TILE[1]},tile={BOUNDARY_TILE}"
            ),
            path=boundary_path,
        )
        files.append(boundary_path)

    for number, (clip, chapter, from_frame) in enumerate(_placed(props), start=1):
        start = clip.from_frame + from_frame
        action_path = destination / f"action-{number}-{clip.id}-{chapter.id}.png"
        _strip(
            ffmpeg,
            rendered,
            start_seconds=start / props.fps,
            seconds=ACTION_FRAMES / ACTION_FPS,
            filter_chain=(
                f"fps={ACTION_FPS},scale={STRIP_TILE[0]}:{STRIP_TILE[1]},tile={ACTION_TILE}"
            ),
            path=action_path,
        )
        files.append(action_path)

    return files
