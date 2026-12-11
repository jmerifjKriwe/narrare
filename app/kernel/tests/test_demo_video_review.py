"""Boundary contracts for the review sheets written after every demo render."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.demo_video.review import (
    ACTION_FRAMES,
    BOUNDARY_AFTER_FRAMES,
    BOUNDARY_BEFORE_FRAMES,
    OVERVIEW_TILE,
    STRIP_FPS,
    STRIP_TILE,
    chapter_starts,
    overview_frames,
    timing_table,
    write_sheets,
)
from scripts.demo_video_manifest import PlacedChapter, PlacedClip, VideoProps

FFMPEG = Path("/usr/bin/ffmpeg")
RENDERED = Path("/repo/.demo-video/rendered.mp4")


def _chapter(
    identifier: str,
    start: int,
    duration: int,
    camera: str = "ease",
    *,
    live: int | None = None,
    hold: int = 0,
    gap: int = 0,
) -> PlacedChapter:
    return PlacedChapter(
        id=identifier,
        title="You decide" if identifier == "a" else "Saved",
        caption=(
            "Tab accepts the ghost: now it is manuscript."
            if identifier == "a"
            else "The entry is in the canon."
        ),
        focus=None,
        local_start_frame=start,
        duration_frames=duration,
        live_frames=duration if live is None else live,
        hold_frames=hold,
        gap_frames=gap,
        keep_clear=None,
        camera=camera,
    )


def _props() -> VideoProps:
    """Chapter a lives 90, holds 30 and carries a 30-frame raw tail; b outputs 90."""
    clip = PlacedClip(
        "demo",
        "captures/demo.webm",
        120,
        210,
        0,
        (
            _chapter("a", 0, 120, live=90, hold=30, gap=30),
            _chapter("b", 150, 90, "cut"),
        ),
    )
    return VideoProps(
        title="Demo",
        locale="en",
        fps=30,
        width=1920,
        height=1080,
        intro_frames=120,
        outro_frames=120,
        total_frames=480,
        clips=(clip,),
    )


def _two_clip_props() -> VideoProps:
    """Two clips that both name their only chapter ``a``."""
    first = PlacedClip(
        "first",
        "captures/first.webm",
        120,
        150,
        0,
        (_chapter("a", 0, 150),),
    )
    second = PlacedClip(
        "second",
        "captures/second.webm",
        270,
        90,
        0,
        (_chapter("a", 0, 90, "cut"),),
    )
    return VideoProps(
        title="Demo",
        locale="en",
        fps=30,
        width=1920,
        height=1080,
        intro_frames=120,
        outro_frames=120,
        total_frames=480,
        clips=(first, second),
    )


def test_overview_frames_cover_intro_chapters_and_outro() -> None:
    assert overview_frames(_props()) == [
        ("intro", 60),
        ("a", 120 + 72),
        ("b", 240 + 54),
        ("outro", 480 - 60),
    ]


def test_boundary_and_action_windows_straddle_each_chapter_start() -> None:
    # Chapter b starts after a's 120 output frames, not at its raw 150-frame offset.
    assert chapter_starts(_props()) == [("a", 120), ("b", 240)]


def test_timing_table_names_each_chapters_pace() -> None:
    lines = timing_table(_props()).splitlines()

    assert lines[0].split() == [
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
    ]
    # a: 54 characters need 132 frames (4.4 s at 30 fps); 90 live frames are 0.7 of that.
    # b: 31 characters need 86 frames (2.9 s); 90 live frames are 1.0 of that.
    row = lines[1].split()
    assert row == ["demo/a", "3.0", "1.0", "1.0", "4.0", "4.4", "0.7", "54", "13.5", "ease"]
    assert lines[2].split() == [
        "demo/b",
        "3.0",
        "0.0",
        "0.0",
        "3.0",
        "2.9",
        "1.0",
        "31",
        "10.3",
        "cut",
    ]


def test_timing_table_separates_the_hold_from_the_raw_gap() -> None:
    chapter = PlacedChapter(
        id="a",
        title="You decide",
        caption="Tab accepts the ghost: now it is manuscript.",
        focus=None,
        local_start_frame=0,
        duration_frames=134,
        live_frames=90,
        hold_frames=44,
        gap_frames=12,
        keep_clear=None,
        camera="ease",
    )
    props = VideoProps(
        title="Demo",
        locale="en",
        fps=30,
        width=1920,
        height=1080,
        intro_frames=0,
        outro_frames=0,
        total_frames=134,
        clips=(PlacedClip("demo", "captures/demo.webm", 0, 134, 0, (chapter,)),),
    )

    row = timing_table(props).splitlines()[1].split()

    assert row[:5] == ["demo/a", "3.0", "1.5", "0.4", "4.5"]
    # 54 characters need 132 frames (4.4 s); the 90 live frames cover 0.7 of that need.
    assert row[5:7] == ["4.4", "0.7"]
    # Pace is over the 134 output frames (4.467 s), not the 90 live frames: 54 / 4.467.
    assert row[8] == "12.1"


def _fake_ffmpeg(
    monkeypatch: pytest.MonkeyPatch, *, empty: set[str] | None = None
) -> list[tuple[list[str], dict[str, object]]]:
    calls: list[tuple[list[str], dict[str, object]]] = []
    empty_names = empty or set()

    def fake_run(command: list[str], **kwargs: object) -> None:
        calls.append((command, kwargs))
        name = Path(command[-1]).name
        Path(command[-1]).write_bytes(b"" if name in empty_names else b"png")

    monkeypatch.setattr("scripts.demo_video.review.subprocess.run", fake_run)
    return calls


def test_write_sheets_uses_system_ffmpeg_without_a_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_ffmpeg(monkeypatch)
    destination = tmp_path / "sheets"

    files = write_sheets(FFMPEG, RENDERED, _props(), destination)

    assert calls
    assert all(command[0] == str(FFMPEG) for command, _kwargs in calls)
    assert all(kwargs.get("shell") is not True for _command, kwargs in calls)
    assert {path.name for path in files} == {
        "overview.png",
        "chapter-demo-a.png",
        "chapter-demo-b.png",
        "boundary-1-demo-a.png",
        "boundary-2-demo-b.png",
        "action-1-demo-a.png",
        "action-2-demo-b.png",
    }
    assert all(path.is_file() for path in files)

    by_name = {Path(command[-1]).name: " ".join(command) for command, _kwargs in calls}
    overview = by_name["overview.png"]
    assert "select=" in overview
    assert f"scale={OVERVIEW_TILE[0]}:{OVERVIEW_TILE[1]}" in overview
    assert "tile=3x2" in overview
    boundary = by_name["boundary-1-demo-a.png"]
    assert f"fps={STRIP_FPS}" in boundary
    assert f"scale={STRIP_TILE[0]}:{STRIP_TILE[1]}" in boundary
    assert "tile=4x4" in boundary
    action = by_name["action-1-demo-a.png"]
    assert "fps=5" in action and "tile=4x2" in action

    # Seek before the input, or the tiled frame lands at the window end and -t drops it.
    for name in ("boundary-1-demo-a.png", "action-1-demo-a.png"):
        command = next(command for command, _kwargs in calls if Path(command[-1]).name == name)
        assert command.index("-ss") < command.index("-i")

    # Chapter a starts at output frame 120 (4.0 s). The boundary opens 0.5 s earlier and
    # requests 46/30 s so 10 fps yields 16 samples through +1.0 s; the action strip is
    # the first 1.6 s at 5 fps (8 frames).
    commands = {Path(command[-1]).name: command for command, _kwargs in calls}
    boundary_command = commands["boundary-1-demo-a.png"]
    assert _value(boundary_command, "-ss") == "3.500000"
    assert _value(boundary_command, "-t") == "1.533333"
    action_command = commands["action-1-demo-a.png"]
    assert _value(action_command, "-ss") == "4.000000"
    assert _value(action_command, "-t") == "1.600000"


def _value(command: list[str], option: str) -> str:
    return command[command.index(option) + 1]


def test_write_sheets_rejects_an_empty_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _calls = _fake_ffmpeg(monkeypatch, empty={"chapter-demo-a.png"})

    with pytest.raises(OSError, match=r"chapter-demo-a\.png"):
        write_sheets(FFMPEG, RENDERED, _props(), tmp_path / "sheets")


def test_write_sheets_removes_stale_files_and_names_chapters_by_clip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _calls = _fake_ffmpeg(monkeypatch)
    destination = tmp_path / "sheets"
    destination.mkdir()
    stale = destination / "chapter-stale.png"
    stale.write_bytes(b"stale")

    files = write_sheets(FFMPEG, RENDERED, _two_clip_props(), destination)

    assert not stale.exists()
    names = {path.name for path in files}
    assert "chapter-first-a.png" in names
    assert "chapter-second-a.png" in names
    assert "boundary-1-first-a.png" in names
    assert "boundary-2-second-a.png" in names
    assert "action-1-first-a.png" in names
    assert "action-2-second-a.png" in names


def test_boundary_and_action_windows_use_the_briefs_frame_constants() -> None:
    assert (BOUNDARY_BEFORE_FRAMES, BOUNDARY_AFTER_FRAMES) == (15, 30)
    assert STRIP_FPS == 10
    assert ACTION_FRAMES == 8
