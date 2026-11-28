"""Contracts for aligning a marked chapter with its recorded frame."""

from __future__ import annotations

from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from PIL import Image, ImageDraw

from scripts.demo_video import alignment
from scripts.demo_video.alignment import align_marked_clip
from scripts.demo_video_manifest import (
    CaptureError,
    Chapter,
    Clip,
    PaintEdge,
    PaintMarker,
    Recipe,
    build_video_props,
)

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


def _four_clip(*markers: PaintMarker) -> Clip:
    """Four contiguous chapters; ``c`` and ``d`` can be marked in that order."""
    return Clip(
        id="demo",
        src="captures/demo.webm",
        duration=20.0,
        chapters=(
            Chapter("a", "A", "A.", 0.0, 4.0, None, freeze_from=3.0),
            Chapter("b", "B", "B.", 4.0, 8.0, None, freeze_from=6.5),
            Chapter("c", "C", "C.", 8.0, 12.0, None, freeze_from=11.0),
            Chapter("d", "D", "D.", 12.0, 20.0, None, freeze_from=19.0),
        ),
        trim_before=2.0,
        paint_markers=markers,
    )


def _decode_sequence(*frame_sets: Sequence[Path]):
    """A decode fake that returns one prepared frame set per call, in order."""
    calls: list[dict[str, object]] = []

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
        calls.append(
            {
                "ffmpeg": ffmpeg,
                "webm": webm,
                "window_start": window_start,
                "seconds": seconds,
                "size": size,
            }
        )
        return frame_sets[len(calls) - 1]

    return decode, calls


def test_alignment_moves_a_middle_chapters_start_and_previous_end_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Nominal 2.0 + 8.0 = 10.0; the window opens at 9.5 and frame 27 is 10.4,
    # so the marked chapter starts at 8.4 s and the previous chapter ends there.
    frames = _write_frames(tmp_path / "frames", 60, first_match=27)
    decode, calls = _decode_sequence(frames)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = _four_clip(PaintMarker("c", _screenshot(), CROP))

    aligned = align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)
    a, b, c, d = aligned.chapters

    assert c.start == pytest.approx(8.4)
    assert b.end == pytest.approx(8.4)
    # The marked chapter keeps its own end and close; every later chapter is untouched.
    assert c.end == pytest.approx(12.0)
    assert c.freeze_from == pytest.approx(11.0)
    assert (d.start, d.end, d.freeze_from) == (12.0, 20.0, 19.0)
    assert (a.start, a.end) == (0.0, 4.0)
    assert c.camera == "cut"
    assert aligned.duration == pytest.approx(20.0)
    assert aligned.paint_markers == ()
    assert [call["window_start"] for call in calls] == [pytest.approx(9.5)]
    assert all(
        left.end == right.start
        for left, right in zip(aligned.chapters, aligned.chapters[1:], strict=False)
    )


def test_multiple_markers_align_in_chapter_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # b: nominal 6.0 from window 5.5, frame 21 = 6.2 -> start 4.2.
    # d: nominal 14.0 from window 13.5, frame 30 = 14.5 -> start 12.5.
    before = _write_frames(tmp_path / "before", 60, first_match=21)
    after = _write_frames(tmp_path / "after", 60, first_match=30)
    decode, calls = _decode_sequence(before, after)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = _four_clip(
        PaintMarker("b", _screenshot(), CROP),
        PaintMarker("d", _screenshot(), CROP),
    )

    aligned = align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)
    a, b, c, d = aligned.chapters

    assert (a.end, b.start) == (pytest.approx(4.2), pytest.approx(4.2))
    assert b.end == pytest.approx(8.0)
    assert (c.start, c.end) == (8.0, pytest.approx(12.5))
    assert (d.start, d.end, d.freeze_from) == (pytest.approx(12.5), 20.0, 19.0)
    assert b.camera == "cut"
    assert d.camera == "cut"
    assert aligned.duration == pytest.approx(20.0)
    assert aligned.paint_markers == ()
    assert [call["window_start"] for call in calls] == [pytest.approx(5.5), pytest.approx(13.5)]
    assert all(
        left.end == right.start
        for left, right in zip(aligned.chapters, aligned.chapters[1:], strict=False)
    )


def test_markers_must_name_chapters_in_order() -> None:
    clip = _four_clip(
        PaintMarker("d", _screenshot(), CROP),
        PaintMarker("b", _screenshot(), CROP),
    )

    with pytest.raises(CaptureError, match="in chapter order"):
        align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)


def _write_marked_frames(directory: Path, count: int, matches: set[int]) -> list[Path]:
    """Write ``count`` frames; only the indices in ``matches`` show the marker."""
    directory.mkdir(parents=True, exist_ok=True)
    shelf = Image.open(BytesIO(_screenshot())).convert("RGB")
    shell = Image.new("RGB", SIZE, SHELL)
    frames: list[Path] = []
    for index in range(count):
        path = directory / f"{index:04d}.png"
        (shelf if index in matches else shell).save(path)
        frames.append(path)
    return frames


def _outgoing_clip() -> Clip:
    """A two-chapter clip whose first chapter carries an outgoing marker."""
    return Clip(
        id="demo",
        src="captures/demo.webm",
        duration=12.0,
        chapters=(
            Chapter("a", "A", "A.", 0.0, 6.0, None, freeze_from=5.0),
            Chapter("b", "B", "B.", 6.0, 12.0, None, freeze_from=11.0),
        ),
        trim_before=2.0,
        paint_markers=(PaintMarker("a", _screenshot(), CROP, edge="outgoing"),),
    )


def test_an_outgoing_marker_chooses_the_last_painted_frame_before_the_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Nominal 2.0 + 5.0 = 7.0; the window opens at 5.5. Matches at frames 30, 36, 40,
    # 44 (6.967 s) and 46 (7.033 s, after the close). The last pre-close one is 44.
    frames = _write_marked_frames(tmp_path / "frames", 48, {30, 36, 40, 44, 46})
    decode, calls = _decode_sequence(frames)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = _outgoing_clip()

    aligned = align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)

    first = aligned.chapters[0]
    assert first.freeze_from == pytest.approx(5.5 + 44 / 30 - 2.0)
    assert (first.start, first.end) == (0.0, 6.0)
    assert aligned.chapters[1] == clip.chapters[1]
    assert aligned.paint_markers == ()
    assert calls[0]["window_start"] == pytest.approx(5.5)
    assert calls[0]["seconds"] == pytest.approx(1.6)


def test_an_outgoing_marker_with_no_pre_close_match_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Only frames after the close match; they must not be accepted.
    frames = _write_marked_frames(tmp_path / "frames", 48, {46, 47})
    decode, _calls = _decode_sequence(frames)
    monkeypatch.setattr(alignment, "_decode_window", decode)

    with pytest.raises(CaptureError, match=r"no captured frame before .* close"):
        align_marked_clip(_outgoing_clip(), Path("captures/demo.webm"), FFMPEG)


def test_incoming_and_outgoing_markers_on_one_chapter_run_outgoing_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Outgoing c: nominal 2 + 11 = 13.0, window 11.5, last match frame 44 -> 11.467.
    # Incoming c: nominal 2 + 8 = 10.0, window 9.5, first match frame 24 -> 8.3.
    outgoing = _write_marked_frames(tmp_path / "outgoing", 48, {30, 40, 44, 46})
    incoming = _write_frames(tmp_path / "incoming", 60, first_match=24)
    decode, calls = _decode_sequence(outgoing, incoming)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = _four_clip(
        PaintMarker("c", _screenshot(), CROP, edge="incoming"),
        PaintMarker("c", _screenshot(), CROP, edge="outgoing"),
    )

    aligned = align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)
    a, b, c, d = aligned.chapters

    assert [call["window_start"] for call in calls] == [pytest.approx(11.5), pytest.approx(9.5)]
    assert c.freeze_from == pytest.approx(11.5 + 44 / 30 - 2.0)
    assert (b.end, c.start) == (pytest.approx(8.3), pytest.approx(8.3))
    assert c.end == pytest.approx(12.0)
    assert (d.start, d.end, d.freeze_from) == (12.0, 20.0, 19.0)
    assert (a.start, a.end) == (0.0, 4.0)
    assert aligned.duration == pytest.approx(20.0)
    assert aligned.paint_markers == ()


@pytest.mark.parametrize(
    ("marker", "message"),
    [
        (PaintMarker("b", _screenshot(), CROP, edge="incoming"), "more than one incoming"),
        (PaintMarker("b", _screenshot(), CROP, edge="outgoing"), "more than one outgoing"),
    ],
)
def test_one_marker_per_edge_and_chapter(
    marker: PaintMarker, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = _four_clip(
        PaintMarker("b", _screenshot(), CROP, edge=marker.edge),
        marker,
    )

    with pytest.raises(CaptureError, match=message):
        align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)


def test_outgoing_markers_must_name_chapters_in_order() -> None:
    clip = _four_clip(
        PaintMarker("d", _screenshot(), CROP, edge="outgoing"),
        PaintMarker("b", _screenshot(), CROP, edge="outgoing"),
    )

    with pytest.raises(CaptureError, match=r"outgoing paint markers .* chapter order"):
        align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)


def test_an_outgoing_marker_may_align_the_first_chapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frames = _write_marked_frames(tmp_path / "frames", 48, {44})
    decode, _calls = _decode_sequence(frames)
    monkeypatch.setattr(alignment, "_decode_window", decode)

    aligned = align_marked_clip(_outgoing_clip(), Path("captures/demo.webm"), FFMPEG)

    assert aligned.chapters[0].start == 0.0


def test_an_outgoing_match_outside_the_chapter_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A close at 11.0 opens its window at 9.5; the only match is at 9.5, before the
    # chapter's 10.0 s start, so it is outside (start, end] and must be refused.
    frames = _write_marked_frames(tmp_path / "frames", 48, {0})
    decode, _calls = _decode_sequence(frames)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = Clip(
        id="demo",
        src="captures/demo.webm",
        duration=12.0,
        chapters=(Chapter("a", "A", "A.", 10.0, 12.0, None, freeze_from=11.0),),
        trim_before=2.0,
        paint_markers=(PaintMarker("a", _screenshot(), CROP, edge="outgoing"),),
    )

    with pytest.raises(CaptureError, match="outside chapter"):
        align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)


def test_an_outgoing_search_starts_at_the_chapter_not_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Close 11.0 with trim 2.0 gives nominal 13.0; the nominal - 1.5 window would open
    # at 11.5, before the chapter's 10.0 s start (WebM 12.0). The clamp must win.
    frames = _write_marked_frames(tmp_path / "frames", 48, {0, 30})
    decode, calls = _decode_sequence(frames)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = Clip(
        id="demo",
        src="captures/demo.webm",
        duration=12.0,
        chapters=(Chapter("a", "A", "A.", 10.0, 12.0, None, freeze_from=11.0),),
        trim_before=2.0,
        paint_markers=(PaintMarker("a", _screenshot(), CROP, edge="outgoing"),),
    )

    aligned = align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)

    assert calls[0]["window_start"] == pytest.approx(12.0)
    assert aligned.chapters[0].freeze_from == pytest.approx(11.0)


def test_an_invalid_edge_fails_by_name_before_any_decode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clip = _four_clip(PaintMarker("b", _screenshot(), CROP, edge=cast("PaintEdge", "sideways")))

    def fail_decode(*_args: object, **_kwargs: object) -> list[Path]:
        pytest.fail("decode must not run for an invalid edge")

    monkeypatch.setattr(alignment, "_decode_window", fail_decode)

    with pytest.raises(CaptureError, match=r"invalid edge 'sideways'"):
        align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)


def test_a_marker_live_minimum_passes_after_alignment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frames = _write_marked_frames(tmp_path / "frames", 48, {45})
    decode, _calls = _decode_sequence(frames)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = _outgoing_clip()
    clip = replace(
        clip,
        paint_markers=(PaintMarker("a", _screenshot(), CROP, edge="outgoing", min_live=4.0),),
    )

    aligned = align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)

    assert aligned.chapters[0].freeze_from == pytest.approx(5.0)


def test_a_marker_live_minimum_fails_after_alignment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frames = _write_marked_frames(tmp_path / "frames", 48, {45})
    decode, _calls = _decode_sequence(frames)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = replace(
        _outgoing_clip(),
        paint_markers=(PaintMarker("a", _screenshot(), CROP, edge="outgoing", min_live=6.0),),
    )

    with pytest.raises(CaptureError, match=r"below its 6\.000s minimum"):
        align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)


def test_mixed_markers_share_the_live_minimum_on_one_chapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The mixed c alignment lands at 8.3-10.967 (2.667 s live); 2.7 is just over it.
    outgoing = _write_marked_frames(tmp_path / "outgoing", 48, {30, 40, 44, 46})
    incoming = _write_frames(tmp_path / "incoming", 60, first_match=24)
    decode, _calls = _decode_sequence(outgoing, incoming)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = _four_clip(
        PaintMarker("c", _screenshot(), CROP, edge="incoming", min_live=2.7),
        PaintMarker("c", _screenshot(), CROP, edge="outgoing", min_live=2.7),
    )

    with pytest.raises(CaptureError, match=r"below its 2\.700s minimum"):
        align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)


def test_adjacent_markers_align_as_a_chain_and_only_extend_the_earlier_gap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # b: nominal 6.0 from window 5.5, frame 21 = 6.2 -> start 4.2.
    # c: nominal 10.0 from window 9.5, frame 24 = 10.3 -> start 8.3.
    # c's alignment moves b's end from 8.0 to 8.3; b's close and live part stay.
    before = _write_frames(tmp_path / "before", 60, first_match=21)
    after = _write_frames(tmp_path / "after", 60, first_match=24)
    decode, calls = _decode_sequence(before, after)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = _four_clip(
        PaintMarker("b", _screenshot(), CROP),
        PaintMarker("c", _screenshot(), CROP),
    )

    aligned = align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)
    a, b, c, d = aligned.chapters

    assert (a.end, b.start) == (pytest.approx(4.2), pytest.approx(4.2))
    assert b.freeze_from == pytest.approx(6.5)
    assert (b.end, c.start) == (pytest.approx(8.3), pytest.approx(8.3))
    assert c.freeze_from == pytest.approx(11.0)
    assert c.end == pytest.approx(12.0)
    assert (d.start, d.end, d.freeze_from) == (12.0, 20.0, 19.0)
    assert aligned.duration == pytest.approx(20.0)
    assert aligned.paint_markers == ()
    assert [call["window_start"] for call in calls] == [pytest.approx(5.5), pytest.approx(9.5)]
    assert all(
        left.end == right.start
        for left, right in zip(aligned.chapters, aligned.chapters[1:], strict=False)
    )

    # The placed chapter proves the contract: b's close and output stay, its raw gap
    # grows from 1.5 s to 1.8 s, and c/d keep their own output.
    props = build_video_props(_recipe(), (aligned,))
    placed = {chapter.id: chapter for chapter in props.clips[0].chapters}
    assert placed["b"].live_frames == 69  # 6.5 - 4.2 s
    assert placed["b"].hold_frames == 0
    assert placed["b"].duration_frames == 69
    assert placed["b"].gap_frames == 54  # 8.3 - 6.5 s
    assert placed["c"].live_frames == 81  # 11.0 - 8.3 s
    assert placed["c"].gap_frames == 30  # 12.0 - 11.0 s
    assert placed["d"].live_frames == 210  # 19.0 - 12.0 s


def _recipe() -> Recipe:
    """The recipe the aligned four-chapter fixture is placed into."""
    return Recipe(
        id="demo",
        title="Demo",
        subtitle="A demo.",
        demo="dead-signal",
        locale="en",
        packages=("demo",),
        output=Path("demo.mp4"),
    )


def test_a_marker_on_the_first_chapter_is_refused() -> None:
    clip = _four_clip(PaintMarker("a", _screenshot(), CROP))

    with pytest.raises(CaptureError, match="first chapter"):
        align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG)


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


def _library_clip() -> Clip:
    """The library chapter's real shape: a 5.0 s recorded live, closed at its hold."""
    return Clip(
        id="first_start",
        src="captures/first_start.webm",
        duration=16.0,
        chapters=(
            Chapter("provisioning", "Provisioning", "Bound.", 8.0, 10.0, None, freeze_from=9.4),
            Chapter(
                "library",
                "Your library is ready",
                "The shelf waits.",
                10.0,
                16.0,
                None,
                freeze_from=15.0,
            ),
        ),
        trim_before=2.0,
    )


def test_the_library_floor_accepts_a_half_second_paint_lag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The shelf paints up to half a second after its route, so the package records a
    # 5.0 s hold (10.0 to 15.0) and puts a 4.5 s floor on the marker. An alignment
    # that lands the start 0.5 s late leaves exactly 4.5 s of live and must pass.
    # Window 11.5, frame 30 is at 12.5 -> aligned start 10.5.
    frames = _write_frames(tmp_path / "frames", 60, first_match=30)
    decode, _calls = _decode_sequence(frames)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = replace(
        _library_clip(),
        paint_markers=(PaintMarker("library", _screenshot(), CROP, min_live=4.5),),
    )

    aligned = align_marked_clip(clip, Path("captures/first_start.webm"), FFMPEG)

    library = aligned.chapters[1]
    assert library.start == pytest.approx(10.5)
    freeze_from = library.freeze_from
    assert freeze_from is not None
    assert freeze_from == pytest.approx(15.0)
    assert freeze_from - library.start == pytest.approx(4.5)
    assert aligned.chapters[0].end == pytest.approx(10.5)


def test_a_paint_lag_beyond_the_library_floor_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 0.6 s late: live 4.4 s, below the 4.5 s floor the package recorded, so the
    # capture must fail loudly rather than ship a too-short chapter. Frame 33 is at
    # 12.6 -> aligned start 10.6.
    frames = _write_frames(tmp_path / "frames", 60, first_match=33)
    decode, _calls = _decode_sequence(frames)
    monkeypatch.setattr(alignment, "_decode_window", decode)
    clip = replace(
        _library_clip(),
        paint_markers=(PaintMarker("library", _screenshot(), CROP, min_live=4.5),),
    )

    with pytest.raises(CaptureError, match=r"below its 4\.500s minimum"):
        align_marked_clip(clip, Path("captures/first_start.webm"), FFMPEG)


def test_an_unmarked_clip_is_returned_unchanged() -> None:
    clip = Clip(
        id="demo",
        src="captures/demo.webm",
        duration=1.0,
        chapters=(Chapter("only", "Only", "One.", 0.0, 1.0, None),),
    )

    assert align_marked_clip(clip, Path("captures/demo.webm"), FFMPEG) is clip
