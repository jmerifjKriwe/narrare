"""Boundary contracts for the review sheets written after every demo render."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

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

if TYPE_CHECKING:
    import pytest

ROOT = Path("/repo")
PNPM = Path("/usr/bin/pnpm")
RENDERED = Path("/repo/.demo-video/rendered.mp4")


def _props() -> VideoProps:
    """Two chapters of 150 and 90 output frames inside one 240-frame clip."""
    first = PlacedChapter(
        id="a",
        title="You decide",
        caption="Tab accepts the ghost: now it is manuscript.",
        focus=None,
        local_start_frame=0,
        duration_frames=150,
        live_frames=150,
        keep_clear=None,
        camera="ease",
    )
    second = PlacedChapter(
        id="b",
        title="Saved",
        caption="The entry is in the canon.",
        focus=None,
        local_start_frame=150,
        duration_frames=90,
        live_frames=90,
        keep_clear=None,
        camera="cut",
    )
    return VideoProps(
        title="Demo",
        subtitle="A demo.",
        locale="en",
        fps=30,
        width=1920,
        height=1080,
        intro_frames=120,
        outro_frames=120,
        total_frames=480,
        clips=(PlacedClip("demo", "captures/demo.webm", 120, 240, 0, (first, second)),),
    )


def test_overview_frames_cover_intro_chapters_and_outro() -> None:
    assert overview_frames(_props()) == [
        ("intro", 60),
        ("a", 120 + 90),
        ("b", 270 + 54),
        ("outro", 480 - 60),
    ]


def test_boundary_and_action_windows_straddle_each_chapter_start() -> None:
    assert chapter_starts(_props()) == [("a", 120), ("b", 270)]


def test_timing_table_names_each_chapters_pace() -> None:
    lines = timing_table(_props()).splitlines()

    assert lines[0].split() == [
        "chapter",
        "live_s",
        "gap_s",
        "output_s",
        "characters",
        "characters_per_s",
        "camera",
    ]
    row = lines[1].split()
    assert row == ["a", "5.0", "0.0", "5.0", "54", "10.8", "ease"]
    assert lines[2].split() == ["b", "3.0", "0.0", "3.0", "31", "10.3", "cut"]


def _fake_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], dict[str, object]]]:
    calls: list[tuple[list[str], dict[str, object]]] = []

    def fake_run(command: list[str], **kwargs: object) -> None:
        calls.append((command, kwargs))
        Path(command[-1]).write_bytes(b"png")

    monkeypatch.setattr("scripts.demo_video.review.subprocess.run", fake_run)
    return calls


def test_write_sheets_uses_remotion_ffmpeg_without_a_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_ffmpeg(monkeypatch)
    destination = tmp_path / "sheets"

    files = write_sheets(PNPM, ROOT, RENDERED, _props(), destination)

    prefix = [str(PNPM), "--dir", str(ROOT / "video"), "exec", "remotion", "ffmpeg"]
    assert calls
    assert all(command[:6] == prefix for command, _kwargs in calls)
    assert all(kwargs.get("shell") is not True for _command, kwargs in calls)
    assert all(kwargs.get("cwd") == ROOT for _command, kwargs in calls)
    assert {path.name for path in files} == {
        "overview.png",
        "chapter-a.png",
        "chapter-b.png",
        "boundary-1-a.png",
        "boundary-2-b.png",
        "action-1-a.png",
        "action-2-b.png",
    }
    assert all(path.is_file() for path in files)

    by_name = {Path(command[-1]).name: " ".join(command) for command, _kwargs in calls}
    overview = by_name["overview.png"]
    assert "select=" in overview
    assert f"scale={OVERVIEW_TILE[0]}:{OVERVIEW_TILE[1]}" in overview
    assert "tile=3x2" in overview
    boundary = by_name["boundary-1-a.png"]
    assert f"fps={STRIP_FPS}" in boundary
    assert f"scale={STRIP_TILE[0]}:{STRIP_TILE[1]}" in boundary
    assert "tile=4x4" in boundary
    action = by_name["action-1-a.png"]
    assert "fps=5" in action and "tile=4x2" in action


def test_boundary_and_action_windows_use_the_briefs_frame_constants() -> None:
    assert (BOUNDARY_BEFORE_FRAMES, BOUNDARY_AFTER_FRAMES) == (15, 30)
    assert STRIP_FPS == 10
    assert ACTION_FRAMES == 8
