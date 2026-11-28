"""Contracts for the recorder every capture package drives.

The recorder waits for a chapter's ready locator through Playwright's ``expect``, so
the module-level expectation is the fake page's while these tests run; the recorder's
own await is the unit under test, not Playwright's.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from app.kernel.tests.demo_video_fakes import fake_expect, fake_page
from scripts.demo_video import recorder as recorder_module
from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import CaptureError, Focus, Recipe, build_video_props

if TYPE_CHECKING:
    from playwright.sync_api import Page


@pytest.fixture(autouse=True)
def _fake_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    """Answer the recorder's readiness wait from the fake page, not a browser."""
    monkeypatch.setattr(recorder_module, "expect", fake_expect)


def test_first_action_waits_for_the_pre_roll_and_a_navigation_cuts() -> None:
    clock, page = fake_page()
    recorder = Recorder(
        cast("Page", page), {"a": ("T", "C"), "b": ("T", "C")}, clock=clock.monotonic
    )
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("box")) as handle:
        handle.click(page.get_by_test_id("box"))
    first_click = cast("float", next(e[2] for e in page.events if e[0] == "click"))
    assert first_click >= 1.2 - 1e-9
    clock.advance(1.0)
    with recorder.chapter("b", None) as handle:
        handle.press("Tab")
    clip = recorder.clip("demo")
    key = cast("float", next(e[2] for e in page.events if e[0] == "key"))
    assert clip.chapters[1].camera == "cut"
    assert key - clip.chapters[1].start >= 0.8 - 1e-9


def test_click_moves_the_pointer_in_steps_then_clicks() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("box")) as handle:
        handle.click(page.get_by_test_id("box"))
    moves = [e for e in page.events if e[0] == "mouse-move"]
    click = next(e for e in page.events if e[0] == "click")
    assert len(moves) == 16
    assert all(e[3] == 1 for e in moves)  # one interpolated step per call
    assert (moves[-1][1], moves[-1][2]) == (200.0, 120.0)  # the centre of the default box
    click_at = cast("float", click[2])
    arrived_at = cast("float", moves[-1][4])
    assert click_at >= arrived_at + 0.12 - 1e-9  # the pause after the pointer has arrived


def test_type_text_clicks_then_types_with_delay() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("field")) as handle:
        handle.type_text(page.get_by_test_id("field"), "Continue")
    clicks = [e for e in page.events if e[0] == "click"]
    types = [e for e in page.events if e[0] == "type"]
    assert [(e[0], e[1]) for e in (clicks[0], types[0])] == [("click", "field"), ("type", "field")]
    assert types[0][2] == ("Continue", 45)
    assert cast("float", types[0][3]) >= cast("float", clicks[0][2])
    assert page.values["field"] == "Continue"


def test_a_chapter_closes_after_its_last_action_and_a_hold_is_not_an_action() -> None:
    clock, page = fake_page()
    recorder = Recorder(
        cast("Page", page), {"a": ("T", "C"), "b": ("T", "C")}, clock=clock.monotonic
    )
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("box")) as handle:
        handle.click(page.get_by_test_id("box"))
    click = cast("float", next(e[2] for e in page.events if e[0] == "click"))
    clicked = recorder.clip("clicked").chapters[0]
    assert clicked.freeze_from is not None
    assert clicked.freeze_from - click >= 0.15 - 1e-9

    with recorder.chapter("b", None) as handle:
        handle.hold(2.0)
    held = recorder.clip("held").chapters[1]
    assert held.freeze_from == pytest.approx(held.start + 2.0)


def test_clip_chapters_are_contiguous_and_freeze_at_their_close() -> None:
    clock, page = fake_page()
    recorder = Recorder(
        cast("Page", page), {"a": ("T", "C"), "b": ("T", "C")}, clock=clock.monotonic
    )
    clock.advance(0.3)
    recorder.start()
    clock.advance(0.05)  # a real readiness check costs time a chapter must not lose
    with recorder.chapter("a", page.get_by_test_id("box")) as handle:
        handle.hold(1.0)
        handle.click(page.get_by_test_id("box"))
    with recorder.chapter("b", page.get_by_test_id("box")) as handle:
        handle.hold(1.5)
    clip = recorder.clip("demo")
    first, second = clip.chapters
    assert clip.trim_before == pytest.approx(0.3)
    assert first.start == 0.0
    assert first.end == second.start
    assert first.freeze_from == pytest.approx(first.end)
    assert second.freeze_from == pytest.approx(second.end - 0.4)
    assert clip.duration == second.end
    assert [chapter.id for chapter in clip.chapters] == ["a", "b"]
    assert [chapter.camera for chapter in clip.chapters] == ["ease", "ease"]
    assert clip.src == "captures/demo.webm"
    # The manifest accepts the clip: contiguous, covering it, closes inside their chapters.
    build_video_props(
        Recipe(
            id="demo",
            title="Demo",
            subtitle="A demo.",
            demo="dead-signal",
            locale="en",
            packages=("demo",),
            output=Path("demo.mp4"),
        ),
        (clip,),
    )


def test_chapter_that_never_becomes_ready_raises_a_named_capture_error() -> None:
    clock, page = fake_page()
    page.never_visible.add("panel")
    recorder = Recorder(cast("Page", page), {"x": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with (
        pytest.raises(CaptureError, match="chapter 'x' never became ready"),
        recorder.chapter("x", None, ready=page.get_by_test_id("panel")),
    ):
        pytest.fail("the chapter body must not run")


def test_a_leaving_click_records_the_rectangles_it_was_clicked_from() -> None:
    clock, page = fake_page()
    page.boxes["panel"] = {"x": 0.0, "y": 0.0, "width": 1280.0, "height": 720.0}
    page.boxes["caption"] = None

    def leave(key: str) -> None:
        if key == "next":
            # The navigation detaches both elements the chapter was focused on.
            page.boxes["panel"] = None
            page.boxes["caption"] = {"x": 320.0, "y": 180.0, "width": 640.0, "height": 360.0}

    page.on_click = leave
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter(
        "a", page.get_by_test_id("panel"), keep_clear=page.get_by_test_id("caption")
    ) as handle:
        handle.click(page.get_by_test_id("next"), leaves=True)
    chapter = recorder.clip("demo").chapters[0]
    assert chapter.focus == Focus(0.0, 0.0, 1.0, 1.0)
    assert chapter.keep_clear is None  # a snapshot of None stays a captured None


def test_a_normal_click_measures_its_rectangles_at_the_close() -> None:
    clock, page = fake_page()
    page.boxes["panel"] = {"x": 0.0, "y": 0.0, "width": 1280.0, "height": 720.0}
    page.boxes["caption"] = None

    def leave(key: str) -> None:
        if key == "next":
            page.boxes["panel"] = None
            page.boxes["caption"] = {"x": 320.0, "y": 180.0, "width": 640.0, "height": 360.0}

    page.on_click = leave
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter(
        "a", page.get_by_test_id("panel"), keep_clear=page.get_by_test_id("caption")
    ) as handle:
        handle.click(page.get_by_test_id("next"))
    chapter = recorder.clip("demo").chapters[0]
    assert chapter.focus is None  # the screen the chapter named has left by the close
    assert chapter.keep_clear == Focus(0.25, 0.25, 0.5, 0.5)


def test_a_ready_screen_that_takes_time_after_a_close_cuts_the_camera() -> None:
    clock, page = fake_page()
    page.visible_delays["panel"] = 0.7
    recorder = Recorder(
        cast("Page", page), {"a": ("T", "C"), "b": ("T", "C")}, clock=clock.monotonic
    )
    recorder.start()
    with recorder.chapter("a", None) as handle:
        handle.hold(1.0)
    with recorder.chapter("b", None, ready=page.get_by_test_id("panel")) as handle:
        handle.hold(0.5)
    clip = recorder.clip("demo")
    first, second = clip.chapters
    assert (first.camera, second.camera) == ("ease", "cut")
    assert first.freeze_from is not None
    assert second.start - first.freeze_from == pytest.approx(0.7)


def test_starting_twice_fails_by_name() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with pytest.raises(CaptureError, match="recorder already started"):
        recorder.start()


def test_preconditions_fail_by_name() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"x": ("T", "C")}, clock=clock.monotonic)

    with (
        pytest.raises(CaptureError, match="chapter 'x' started before the recorder did"),
        recorder.chapter("x", None),
    ):
        pytest.fail("the chapter body must not run")

    recorder.start()
    recorder.click(page.get_by_test_id("box"), True)  # outside a chapter, leaves is inert
    with pytest.raises(CaptureError, match="chapter 'y' has no copy"), recorder.chapter("y", None):
        pytest.fail("the chapter body must not run")
    with pytest.raises(CaptureError, match="clip 'demo' has no chapters"):
        recorder.clip("demo")
