"""Contracts for aligning a marked chapter with its recorded frame."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from PIL import Image, ImageDraw

from scripts.demo_video import alignment
from scripts.demo_video.alignment import align_marked_clip
from scripts.demo_video_manifest import CaptureError, Chapter, Clip, PaintMarker

if TYPE_CHECKING:
    from collections.abc import Sequence

SIZE = (160, 100)
CROP = (20, 20, 120, 80)
SHELL = (18, 18, 18)
PAPER = (242, 238, 228)
INK = (60, 50, 40)
FFMPEG = Path("/usr/bin/ffmpeg")


def _screenshot() -> bytes:
    """A screenshot whose crop holds the painted shelf's text-like bars."""
    image = Image.new("RGB", SIZE, SHELL)
    draw = ImageDraw.Draw(image)
    draw.rectangle((CROP[0], CROP[1], CROP[2] - 1, CROP[3] - 1), fill=PAPER)
    for y in range(CROP[1] + 8, CROP[3] - 8, 8):
        draw.rectangle((CROP[0] + 10, y, CROP[2] - 10, y + 3), fill=INK)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _write_frames(directory: Path, count: int, first_match: int) -> list[Path]:
    """Write ``count`` frames; every frame from ``first_match`` is the shelf."""
    directory.mkdir(parents=True, exist_ok=True)
    shelf = Image.open(BytesIO(_screenshot())).convert("RGB")
    shell = Image.new("RGB", SIZE, SHELL)
    frames: list[Path] = []
    for index in range(count):
        path = directory / f"{index:04d}.png"
        (shelf if index >= first_match else shell).save(path)
        frames.append(path)
    return frames


def _clip(*, start: float = 10.0, freeze_from: float | None = 11.5) -> Clip:
    """A two-chapter clip whose last chapter is marked for alignment."""
    return Clip(
        id="demo",
        src="captures/demo.webm",
        duration=12.0,
        chapters=(
            Chapter("prev", "Prev", "Before.", 8.0, start, None, freeze_from=9.4),
            Chapter("last", "Last", "After.", start, 12.0, None, freeze_from=freeze_from),
        ),
        trim_before=2.0,
        paint_markers=(PaintMarker("last", _screenshot(), CROP),),
    )


def test_alignment_moves_the_start_previous_end_and_camera_and_clears_the_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frames = _write_frames(tmp_path / "frames", 60, first_match=21)
    seen: dict[str, object] = {}

    def decode(
        ffmpeg: Path,
        webm: Path,
        *,
        window_start: float,
        seconds: float,
        size: tuple[int, int],
        destination: Path,
    ) -> Sequence[Path]:
        del destination
        seen.update(ffmpeg=ffmpeg, webm=webm, window_start=window_start, seconds=seconds, size=size)
        return frames

    monkeypatch.setattr(alignment, "_decode_window", decode)

    aligned = align_marked_clip(_clip(), Path("captures/demo.webm"), FFMPEG)
    previous, last = aligned.chapters

    # Frame 21 is at 9.5 + 21/30 = 10.2 s; the recorded camera eases at a 0.6 s gap but
    # the 0.8 s aligned gap cuts.
    assert last.start == pytest.approx(10.2)
    assert previous.end == pytest.approx(10.2)
    assert last.camera == "cut"
    assert last.freeze_from == pytest.approx(11.5)
    assert last.end == pytest.approx(12.0)
    assert aligned.duration == pytest.approx(12.0)
    assert aligned.paint_markers == ()
    assert seen["window_start"] == pytest.approx(11.5)
    assert seen["seconds"] == pytest.approx(2.0)
    assert seen["size"] == SIZE


def test_an_already_aligned_clip_keeps_its_times_and_only_clears_the_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frames = _write_frames(tmp_path / "frames", 60, first_match=15)

    def decode(*_args: object, **_kwargs: object) -> list[Path]:
        return frames

    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = _clip()

    aligned = align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)

    assert aligned.chapters == clip.chapters
    assert aligned.paint_markers == ()


def test_no_matching_frame_fails_with_the_best_score(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frames = _write_frames(tmp_path / "frames", 60, first_match=60)

    def decode(*_args: object, **_kwargs: object) -> list[Path]:
        return frames

    monkeypatch.setattr(alignment, "_decode_window", decode)

    with pytest.raises(CaptureError, match=r"no captured frame matches.*best MAD"):
        align_marked_clip(_clip(), Path("captures/demo.webm"), FFMPEG)


def test_a_match_after_the_close_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 11.1 s is index 48; the chapter closed at 10.9 s.
    frames = _write_frames(tmp_path / "frames", 60, first_match=48)

    def decode(*_args: object, **_kwargs: object) -> list[Path]:
        return frames

    monkeypatch.setattr(alignment, "_decode_window", decode)

    with pytest.raises(CaptureError, match=r"would pass .*close"):
        align_marked_clip(_clip(freeze_from=10.9), Path("captures/demo.webm"), FFMPEG)


def test_an_unmarked_clip_is_returned_unchanged() -> None:
    clip = Clip(
        id="demo",
        src="captures/demo.webm",
        duration=1.0,
        chapters=(Chapter("only", "Only", "One.", 0.0, 1.0, None),),
    )

    assert align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG) is clip
