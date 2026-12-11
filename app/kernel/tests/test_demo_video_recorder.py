"""Contracts for the recorder every capture package drives.

The recorder waits for a chapter's ready locator through Playwright's ``expect``, so
the module-level expectation is the fake page's while these tests run; the recorder's
own await is the unit under test, not Playwright's.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from app.kernel.tests.demo_video_fakes import FakeResponse, fake_expect, fake_page
from scripts.demo_video import recorder as recorder_module
from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import CaptureError, Focus, Recipe, build_video_props

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page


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


def test_a_leaving_click_closes_at_the_click_not_after_the_navigation_delay() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("box")) as handle:
        handle.click(page.get_by_test_id("box"), leaves=True)
    click = cast("float", next(e[2] for e in page.events if e[0] == "click"))
    chapter = recorder.clip("demo").chapters[0]
    assert chapter.freeze_from is not None
    # The navigation the click starts must not be filmed: its frame is the close.
    assert chapter.freeze_from - (click - recorder.trim_before) == pytest.approx(0.0, abs=1e-9)


def test_a_hold_after_an_action_closes_at_the_holds_end() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("box")) as handle:
        handle.click(page.get_by_test_id("box"))
        handle.hold(2.0)
    click = cast("float", next(e[2] for e in page.events if e[0] == "click"))
    chapter = recorder.clip("demo").chapters[0]
    assert chapter.freeze_from is not None
    # The held frame is the chapter's last visible moment, not the earlier click's tail.
    assert chapter.freeze_from - (click - recorder.trim_before) == pytest.approx(2.0, abs=1e-9)


def test_a_chapter_closes_after_its_last_action_and_a_hold_is_not_an_action() -> None:
    clock, page = fake_page()
    recorder = Recorder(
        cast("Page", page), {"a": ("T", "C"), "b": ("T", "C")}, clock=clock.monotonic
    )
    clock.advance(0.3)  # a nonzero trim: the clip's clock starts at the chapter clock
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("box")) as handle:
        handle.click(page.get_by_test_id("box"))
    click = cast("float", next(e[2] for e in page.events if e[0] == "click"))
    clicked = recorder.clip("clicked").chapters[0]
    assert clicked.freeze_from is not None
    # One clock origin: the event time is absolute, the chapter's times are clip-relative.
    assert clicked.freeze_from - (click - recorder.trim_before) == pytest.approx(0.15, abs=1e-9)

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


def test_a_chapter_with_two_keep_clear_locators_records_their_union() -> None:
    clock, page = fake_page()
    page.boxes["caption-a"] = {"x": 320.0, "y": 180.0, "width": 320.0, "height": 180.0}
    page.boxes["caption-b"] = {"x": 640.0, "y": 360.0, "width": 320.0, "height": 180.0}
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter(
        "a",
        None,
        keep_clear=[page.get_by_test_id("caption-a"), page.get_by_test_id("caption-b")],
    ) as handle:
        handle.hold(0.5)
    chapter = recorder.clip("demo").chapters[0]
    assert chapter.keep_clear == Focus(0.25, 0.25, 0.5, 0.5)


def test_a_leaving_click_snapshots_the_union_of_two_keep_clear_locators() -> None:
    clock, page = fake_page()
    page.boxes["caption-a"] = {"x": 320.0, "y": 180.0, "width": 320.0, "height": 180.0}
    page.boxes["caption-b"] = {"x": 640.0, "y": 360.0, "width": 320.0, "height": 180.0}

    def leave(key: str) -> None:
        if key == "next":
            # The navigation detaches one of the two blocks and moves the other.
            page.boxes["caption-a"] = None
            page.boxes["caption-b"] = {"x": 0.0, "y": 0.0, "width": 128.0, "height": 72.0}

    page.on_click = leave
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter(
        "a",
        None,
        keep_clear=(page.get_by_test_id("caption-a"), page.get_by_test_id("caption-b")),
    ) as handle:
        handle.click(page.get_by_test_id("next"), leaves=True)
    chapter = recorder.clip("demo").chapters[0]
    # Both pre-click areas, even though one detached and the other moved after it.
    assert chapter.keep_clear == Focus(0.25, 0.25, 0.5, 0.5)


def test_a_zero_area_keep_clear_sibling_does_not_expand_the_union() -> None:
    clock, page = fake_page()
    page.boxes["caption-a"] = {"x": 320.0, "y": 180.0, "width": 320.0, "height": 180.0}
    # A zero-width block in the far corner: its point must not stretch the union.
    page.boxes["caption-b"] = {"x": 1152.0, "y": 648.0, "width": 0.0, "height": 72.0}
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter(
        "a",
        None,
        keep_clear=[page.get_by_test_id("caption-a"), page.get_by_test_id("caption-b")],
    ) as handle:
        handle.hold(0.5)
    chapter = recorder.clip("demo").chapters[0]
    assert chapter.keep_clear == Focus(0.25, 0.25, 0.25, 0.25)


def test_a_keep_clear_block_without_a_box_at_the_close_is_dropped_from_the_union() -> None:
    clock, page = fake_page()
    page.boxes["caption-a"] = None
    page.boxes["caption-b"] = {"x": 640.0, "y": 360.0, "width": 320.0, "height": 180.0}
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter(
        "a",
        None,
        keep_clear=[page.get_by_test_id("caption-a"), page.get_by_test_id("caption-b")],
    ) as handle:
        handle.hold(0.5)
    chapter = recorder.clip("demo").chapters[0]
    # The lenient single-locator semantics, pinned for several: no box, no share.
    assert chapter.keep_clear == Focus(0.5, 0.5, 0.25, 0.25)


def test_keep_clear_with_a_none_entry_fails_before_the_chapter_body_runs() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with (
        pytest.raises(CaptureError, match="every keep_clear entry must be a locator"),
        recorder.chapter(
            "a",
            None,
            keep_clear=[page.get_by_test_id("box"), cast("Locator", None)],
        ),
    ):
        pytest.fail("the chapter body must not run")


def test_an_empty_keep_clear_list_records_the_same_as_none() -> None:
    clock, page = fake_page()
    recorder = Recorder(
        cast("Page", page), {"a": ("T", "C"), "b": ("T", "C")}, clock=clock.monotonic
    )
    recorder.start()
    with recorder.chapter("a", None, keep_clear=[]) as handle:
        handle.hold(0.5)
    with recorder.chapter("b", None, keep_clear=None) as handle:
        handle.hold(0.5)
    empty, none = recorder.clip("demo").chapters
    assert empty.keep_clear is None
    assert empty.keep_clear == none.keep_clear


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


def test_a_gap_of_exactly_the_navigation_threshold_still_eases() -> None:
    clock, page = fake_page()
    recorder = Recorder(
        cast("Page", page), {"a": ("T", "C"), "b": ("T", "C")}, clock=clock.monotonic
    )
    recorder.start()
    with recorder.chapter("a", None) as handle:
        handle.hold(0.4)
    clock.advance(0.6)  # exactly NAVIGATION_GAP_SECONDS after the close
    with recorder.chapter("b", None) as handle:
        handle.hold(0.2)
    first, second = recorder.clip("demo").chapters
    assert first.freeze_from is not None
    assert second.start - first.freeze_from == pytest.approx(0.6, abs=1e-9)
    assert second.camera == "ease"  # only more than 0.6 s means navigation


def test_type_text_waits_for_the_pre_roll_too() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("field")) as handle:
        handle.type_text(page.get_by_test_id("field"), "Continue")
    chapter = recorder.clip("demo").chapters[0]
    click = next(e for e in page.events if e[0] == "click")
    typed = next(e for e in page.events if e[0] == "type")
    assert cast("float", typed[3]) - chapter.start >= 1.2 - 1e-9
    # The fake's click costs no time, so typing starts at the same instant, after it.
    assert cast("float", typed[3]) >= cast("float", click[2])


def test_a_click_outside_a_chapter_has_no_pre_roll() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.start()
    started = clock.value
    recorder.click(page.get_by_test_id("box"))
    click = cast("float", next(e[2] for e in page.events if e[0] == "click"))
    # The pointer still travels and pauses (0.376 s); no pre-roll holds the click back.
    assert click - started == pytest.approx(0.376)
    assert click - started < 1.2


def test_a_chapter_whose_body_raises_leaves_no_state_behind() -> None:
    clock, page = fake_page()
    page.boxes["panel"] = None
    recorder = Recorder(
        cast("Page", page), {"a": ("T", "C"), "b": ("T", "C")}, clock=clock.monotonic
    )
    recorder.start()
    with (
        pytest.raises(RuntimeError, match="capture failed"),
        recorder.chapter("a", page.get_by_test_id("panel")) as handle,
    ):
        handle.click(page.get_by_test_id("box"), leaves=True)  # snapshot: (None, None)
        raise RuntimeError("capture failed")
    with recorder.chapter("b", page.get_by_test_id("box")) as handle:
        handle.hold(0.5)
    clip = recorder.clip("demo")
    assert [chapter.id for chapter in clip.chapters] == ["b"]
    assert clip.chapters[0].focus is not None  # measured for b, not the dead chapter's snapshot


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
    recorder.click(page.get_by_test_id("box"), leaves=True)  # outside a chapter: inert
    with pytest.raises(CaptureError, match="chapter 'y' has no copy"), recorder.chapter("y", None):
        pytest.fail("the chapter body must not run")
    with pytest.raises(CaptureError, match="clip 'demo' has no chapters"):
        recorder.clip("demo")


# ---------------------------------------------------------------------------
# The shared fake page's own contract, exercised here until Tasks 4-6 move the
# three packages' fakes onto it.
# ---------------------------------------------------------------------------


def test_fake_expectation_reads_text_instead_of_writing_it() -> None:
    _clock, page = fake_page()
    prose = page.get_by_test_id("prose")
    page.texts["prose"] = "Lila was out there."
    fake_expect(prose).to_contain_text("Lila")
    assert page.texts["prose"] == "Lila was out there."  # the expectation wrote nothing
    fake_expect(prose).not_to_contain_text("a relay clicked")
    with pytest.raises(AssertionError):
        fake_expect(prose).to_contain_text("a relay clicked")


def test_fake_expectation_negations_invert_each_state_check() -> None:
    _clock, page = fake_page()
    field = page.get_by_test_id("field")
    page.values["field"] = "Continue"
    page.counts["field"] = 2
    page.disabled.add("field")
    page.url = "http://narrare.test/setup/basis?demo=dead-signal"

    fake_expect(field).to_have_value("Continue")
    with pytest.raises(AssertionError):
        fake_expect(field).not_.to_have_value("Continue")
    fake_expect(field).not_.to_have_value("Other")

    fake_expect(field).to_have_count(2)
    with pytest.raises(AssertionError):
        fake_expect(field).not_.to_have_count(2)
    fake_expect(field).not_.to_have_count(3)

    fake_expect(field).to_be_disabled()
    with pytest.raises(AssertionError):
        fake_expect(field).not_.to_be_disabled()
    with pytest.raises(AssertionError):
        fake_expect(field).to_be_enabled()
    fake_expect(field).not_.to_be_enabled()

    fake_expect(page).to_have_url("/setup/basis?demo=dead-signal")
    with pytest.raises(AssertionError):
        fake_expect(page).not_.to_have_url("/setup/basis?demo=dead-signal")
    fake_expect(page).not_.to_have_url("/elsewhere")


def test_fake_expectation_counts_an_absent_key_as_zero() -> None:
    _clock, page = fake_page()
    absent = page.get_by_test_id("absent")
    fake_expect(absent).to_have_count(0)  # Playwright counts matches, and there are none
    with pytest.raises(AssertionError):
        fake_expect(absent).not_.to_have_count(0)
    fake_expect(absent).not_.to_have_count(1)
    with pytest.raises(AssertionError):
        fake_expect(absent).to_have_count(1)


def test_fake_page_resolves_addresses_and_compares_them_exactly() -> None:
    _clock, page = fake_page()
    page.goto("/setup/basis?demo=dead-signal")
    assert page.url == "http://narrare.test/setup/basis?demo=dead-signal"
    fake_expect(page).to_have_url("/setup/basis?demo=dead-signal")
    fake_expect(page).to_have_url(re.compile(r"/setup/basis\?demo=dead-signal$"))
    with pytest.raises(AssertionError):
        fake_expect(page).to_have_url("/setup/basis")  # exact: the query belongs to it
    page.goto("https://elsewhere.test/other")  # an absolute URL is kept as it is
    assert page.url == "https://elsewhere.test/other"


def test_fake_page_charges_a_visibility_delay_only_once() -> None:
    clock, page = fake_page()
    page.visible_delays["panel"] = 0.7
    panel = page.get_by_test_id("panel")
    fake_expect(panel).to_be_visible()
    assert clock.value == pytest.approx(0.7)
    fake_expect(panel).to_be_visible()  # already on the page: a re-check costs nothing
    assert clock.value == pytest.approx(0.7)

    fake_expect(page.get_by_test_id("gone")).to_be_visible(visible=False)
    page.visible.add("open")
    with pytest.raises(AssertionError):
        fake_expect(page.get_by_test_id("open")).to_be_visible(visible=False)
    # `visible` is keyword-only, as Playwright's own shape is.
    with pytest.raises(TypeError):
        fake_expect(page.get_by_test_id("gone")).to_be_visible(False)  # pyright: ignore[reportCallIssue]


def test_fake_page_accepts_the_keyword_arguments_playwright_passes() -> None:
    _clock, page = fake_page()
    field = page.get_by_test_id("field")
    assert field.bounding_box(timeout=1000) == {
        "x": 100.0,
        "y": 100.0,
        "width": 200.0,
        "height": 40.0,
    }
    field.scroll_into_view_if_needed(timeout=1000)
    field.click(timeout=1000, force=True)
    field.fill("Draft", timeout=1000)
    field.press_sequentially("ed", delay=45, timeout=1000)
    field.evaluate("element => { element.scrollTop = 0; }", arg=None)
    field.check(timeout=1000)
    page.goto("/", wait_until="load")
    assert page.values["field"] == "Drafted"


def test_fake_page_expect_response_matches_its_predicate() -> None:
    _clock, page = fake_page()
    page.response = FakeResponse(
        {"complete": False}, url="http://narrare.test/api/setup", method="POST"
    )
    with page.expect_response(
        lambda response: response.url.endswith("/api/setup") and response.request.method == "POST"
    ) as captured:
        assert captured.value.ok
    with (
        pytest.raises(AssertionError),
        page.expect_response(lambda response: response.request.method == "GET"),
    ):
        pytest.fail("the body must not run")


def test_move_pointer_waits_for_the_pre_roll_and_leaves_the_pointer_there() -> None:
    clock, page = fake_page()
    recorder = Recorder(
        cast("Page", page), {"a": ("T", "C"), "b": ("T", "C")}, clock=clock.monotonic
    )
    recorder.start()
    page.boxes["rest"] = {"x": 500.0, "y": 300.0, "width": 100.0, "height": 40.0}
    with recorder.chapter("a", None) as handle:
        handle.move_pointer(page.get_by_test_id("rest"))
    moves = [e for e in page.events if e[0] == "mouse-move"]
    assert not any(e[0] == "click" for e in page.events)
    assert len(moves) == 16
    assert (moves[-1][1], moves[-1][2]) == (550.0, 320.0)
    # The first chapter starts at zero: the gesture waits out the 1.2 s pre-roll.
    assert cast("float", moves[0][4]) >= 1.2 - 1e-9
    # A later click glides from where the pointer rests, not from the session origin.
    with recorder.chapter("b", page.get_by_test_id("box")) as handle:
        handle.click(page.get_by_test_id("box"))
    after = [e for e in page.events if e[0] == "mouse-move"][16:]
    assert (after[0][1], after[0][2]) == pytest.approx(
        (550.0 + (200.0 - 550.0) / 16, 320.0 + (120.0 - 320.0) / 16)
    )


def test_place_pointer_seeds_the_real_pointer_and_the_next_glide() -> None:
    clock, page = fake_page()
    recorder = Recorder(cast("Page", page), {"a": ("T", "C")}, clock=clock.monotonic)
    recorder.place_pointer(640.0, 360.0)
    seeded = [e for e in page.events if e[0] == "mouse-move"]
    assert (seeded[-1][1], seeded[-1][2]) == (640.0, 360.0)
    recorder.start()
    with recorder.chapter("a", page.get_by_test_id("box")) as handle:
        handle.move_pointer(page.get_by_test_id("box"))
    moves = [e for e in page.events if e[0] == "mouse-move"]
    assert len(moves) == 17  # the seed, then the gesture's sixteen steps
    assert (moves[1][1], moves[1][2]) == pytest.approx(
        (640.0 + (200.0 - 640.0) / 16, 360.0 + (120.0 - 360.0) / 16)
    )
