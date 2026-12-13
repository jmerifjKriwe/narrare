"""One recorder for every demo capture package: chapters, pre-rolls and real input.

A package drives the real UI; this module owns the timing that turns the session into a
chapter map. A chapter starts once its ready locator is visible, gives its first action a
pre-roll (1.2 s while the camera eases in, 0.8 s while it cuts after a navigation) and
closes at its last visible moment: a ``leaves=True`` click closes on the click itself, a
normal action keeps the 0.15 s beat that shows the pressed control, and a hold closes at
its end. ``freeze_from`` marks that close. Chapters are contiguous, so the source between
a close and the next start still belongs to the closed chapter; it can contain the
navigation the next chapter's ready wait skipped, but the renderer freezes before it.

Every action is real input, so the recorded page shows what happened: the pointer glides
to the control before it clicks, and typing runs at the pace a viewer can follow.
"""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import expect

from scripts.demo_video.focus import focus_for_locators, union_focus
from scripts.demo_video_manifest import CaptureError, Chapter, Clip, EntitySuggestion, Focus

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping

    from playwright.sync_api import FloatRect, Locator, Page

# The pre-roll holds the first action back until the camera has arrived: easing takes
# 18 frames plus a 0.6 s beat, a cut needs only the beat.
PREROLL_EASE_SECONDS = 1.2
PREROLL_CUT_SECONDS = 0.8
# The press must be in the chapter's last live frame; the blank page after it must not.
CLOSE_DELAY_SECONDS = 0.15
# More than this between a close and the next start means navigation, so the camera cuts.
NAVIGATION_GAP_SECONDS = 0.6
POINTER_STEPS = 16
POINTER_STEP_MS = 16
CLICK_PAUSE_MS = 120
TYPE_DELAY_MS = 45
# A millisecond of guard on a wait to a deadline: float accumulation must never wake an
# action a hair before its pre-roll or close.
_WAIT_EPSILON = 1e-6


def _locator_tuple(value: Locator | Sequence[Locator] | None, *, field: str) -> tuple[Locator, ...]:
    """One block or several, as the tuple the chapter's close measures."""
    if value is None:
        return ()
    locators = tuple(value) if isinstance(value, Sequence) else (value,)
    for locator in locators:
        if not callable(getattr(locator, "scroll_into_view_if_needed", None)) or not callable(
            getattr(locator, "bounding_box", None)
        ):
            raise CaptureError(f"every {field} entry must be a locator")
    return locators


def _keep_clear_locators(
    keep_clear: Locator | Sequence[Locator] | None,
) -> tuple[Locator, ...]:
    """One keep-clear block or several, as the tuple the chapter's close measures."""
    return _locator_tuple(keep_clear, field="keep_clear")


class ChapterHandle:
    """The actions of one live chapter; the recorder owns their timing."""

    def __init__(self, recorder: Recorder) -> None:
        self._recorder = recorder

    def hold(self, seconds: float) -> None:
        """Wait in front of the viewer; a hold is not an action."""
        self._recorder.hold(seconds)

    def click(self, locator: Locator, *, leaves: bool = False) -> None:
        """Move the real pointer to the control, pause, then click it.

        ``leaves`` marks the click that leaves this chapter's screen.
        """
        self._recorder.click(locator, leaves=leaves)

    def type_text(self, locator: Locator, text: str) -> None:
        """Click the field, then type into it at the recording's pace."""
        self._recorder.type_text(locator, text)

    def press(self, key: str) -> None:
        """Send one named key, which the page shows as a key cap."""
        self._recorder.press(key)

    def move_pointer(self, locator: Locator) -> None:
        """Rest the real pointer on a control without pressing it."""
        self._recorder.move_pointer(locator)


class Recorder:
    """One recording's chapter clock, camera mode and real input.

    Construct it before the first navigation, call :meth:`start` once the first screen
    is ready and held, then record chapters. A chapter records its start, its close and
    its focus; :meth:`clip` turns them into a contiguous clip, where ``freeze_from``
    marks the close and the source between it and the next start (navigation or other
    gap footage) still belongs to the closed chapter. A leaving click is closed on the
    click; a hold is closed at its end; any other last action keeps the 0.15 s beat.

    The same four actions work outside a chapter, for steps that pass through a screen
    the film does not narrate: they still perform the real input, but no pre-roll holds
    them back, and their footage falls into the surrounding chapters' contiguous tails.
    """

    def __init__(
        self,
        page: Page,
        copy: Mapping[str, tuple[str, str]],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._page = page
        self._copy = copy
        self._clock = clock
        self._origin = clock()
        self._trim_before = 0.0
        self._chapter_origin: float | None = None
        self._pointer = (0.0, 0.0)
        self._chapters: list[Chapter] = []
        self._last_close: float | None = None
        self._preroll_end: float | None = None
        self._last_action: float | None = None
        self._last_action_leaves = False
        self._last_hold: float | None = None
        self._chapter_open = False
        self._chapter_focus: tuple[Locator, ...] = ()
        self._chapter_keep_clear: tuple[Locator, ...] = ()
        self._chapter_scroll = True
        self._chapter_zoom = 1.0
        self._chapter_ease_delay = 0.0
        self._focus_snapshot: tuple[Focus | None, Focus | None] | None = None

    @property
    def trim_before(self) -> float:
        """Seconds between the recording's start and the chapter clock's origin."""
        return self._trim_before

    def start(self) -> None:
        """Fix the trim and the chapter clock once the first screen is ready and held."""
        if self._chapter_origin is not None:
            raise CaptureError("recorder already started")
        now = self._clock()
        self._trim_before = now - self._origin
        self._chapter_origin = now

    @contextmanager
    def chapter(
        self,
        identifier: str,
        focus: Locator | Sequence[Locator] | None = None,
        *,
        ready: Locator | None = None,
        keep_clear: Locator | Sequence[Locator] | None = None,
        scroll: bool = True,
        zoom: float = 1.0,
        ease_delay: float = 0.0,
    ) -> Generator[ChapterHandle]:
        """Record one chapter from its ready screen to 0.15 s past its last action.

        ``focus`` may name one block or several; several are unioned into the one
        camera rectangle, for a chapter that frames a pair of cards together. The
        blocks must be co-visible in one scroll position. ``keep_clear`` likewise may
        name one block or several; the chapter keeps the union of every block it
        names clear of its caption. ``zoom`` multiplies the focus's camera scale and
        ``ease_delay`` holds the full frame before an eased move starts; both are
        package-local and default to the old framing and the immediate ease.
        """
        if identifier not in self._copy:
            raise CaptureError(f"chapter {identifier!r} has no copy in this clip")
        origin = self._chapter_origin
        if origin is None:
            raise CaptureError(
                f"chapter {identifier!r} started before the recorder did; "
                "call start() once the first screen is ready"
            )
        # Normalized (and validated) before any chapter state is set, so a block
        # that is not a locator fails here instead of at the snapshot or the close.
        keep_clear_locators = _keep_clear_locators(keep_clear)
        focus_locators = _locator_tuple(focus, field="focus")

        target = ready if ready is not None else (focus_locators[0] if focus_locators else None)
        if target is not None:
            # Playwright's web-first expectation raises AssertionError when it gives up, and
            # a plain wait raises its TimeoutError; either way the screen never arrived.
            try:
                expect(target).to_be_visible()
            except (PlaywrightTimeoutError, AssertionError) as error:
                raise CaptureError(f"chapter {identifier!r} never became ready: {error}") from error

        start_at = self._clock()
        # The origin is the first chapter's start: start() is called once the first
        # screen is ready, and the milliseconds a second readiness check spends are not
        # part of any chapter. Every clip's chapters must start at zero (manifest rule).
        start = 0.0 if not self._chapters else start_at - origin
        gap = None if self._last_close is None else start - self._last_close
        camera = "ease" if gap is None or gap <= NAVIGATION_GAP_SECONDS else "cut"
        self._preroll_end = start_at + (
            PREROLL_CUT_SECONDS if camera == "cut" else PREROLL_EASE_SECONDS
        )
        self._last_action = None
        self._last_action_leaves = False
        self._last_hold = None
        self._chapter_open = True
        self._chapter_focus = focus_locators
        self._chapter_keep_clear = keep_clear_locators
        self._chapter_scroll = scroll
        self._chapter_zoom = zoom
        self._chapter_ease_delay = ease_delay
        self._focus_snapshot = None
        try:
            yield ChapterHandle(self)
            # Only a chapter that ran to its end is recorded: a failing body dies with the
            # run, and the finally below clears everything the chapter borrowed either way.
            self._close_chapter(identifier, start, camera, origin)
        finally:
            self._preroll_end = None
            self._chapter_open = False
            self._chapter_focus = ()
            self._chapter_keep_clear = ()
            self._chapter_zoom = 1.0
            self._chapter_ease_delay = 0.0
            self._focus_snapshot = None

    def click(self, locator: Locator, *, leaves: bool = False) -> None:
        """Move the real pointer to the control, pause, then click it.

        ``leaves`` names the click that leaves the chapter's screen: the chapter's focus
        and keep-clear rectangles are then measured before the click, because the
        navigation it starts may detach the very elements they name. Outside a chapter
        it changes nothing.
        """
        self._await_preroll()
        if leaves:
            self._snapshot_focus()
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box is not None:
            self._point_at(box)
            self._page.wait_for_timeout(CLICK_PAUSE_MS)
        locator.click()
        self._last_action = self._clock()
        self._last_action_leaves = leaves

    def type_text(self, locator: Locator, text: str) -> None:
        """Click the field, then type into it at the recording's pace."""
        self.click(locator)
        locator.press_sequentially(text, delay=TYPE_DELAY_MS)
        self._last_action = self._clock()
        self._last_action_leaves = False

    def press(self, key: str) -> None:
        """Send one named key, which the page shows as a key cap."""
        self._await_preroll()
        self._page.keyboard.press(key)
        self._last_action = self._clock()
        self._last_action_leaves = False

    def place_pointer(self, x: float, y: float) -> None:
        """Seed the real pointer at a neutral start, before the clip begins.

        A fresh page parks Playwright's mouse at the origin, on the icon rail; its
        hover flyout would open over the first chapter. This is not a filmed gesture.
        """
        self._page.mouse.move(x, y)
        self._pointer = (x, y)

    def move_pointer(self, locator: Locator) -> None:
        """Glide the real pointer onto a control without pressing it.

        This is a presentation gesture, not an action: it waits for the chapter's
        pre-roll so it never moves during the camera's approach, and it updates the
        recorder's pointer so a later click glides from where the pointer rests."""
        self._await_preroll()
        locator.scroll_into_view_if_needed()
        box = locator.bounding_box()
        if box is not None:
            self._point_at(box)

    def hold(self, seconds: float) -> None:
        """Wait in front of the viewer; a hold is not an action and does not show input."""
        self._page.wait_for_timeout(int(seconds * 1000))
        self._last_hold = self._clock()

    def clip(
        self,
        clip_id: str,
        suggestions: tuple[EntitySuggestion, ...] = (),
        tail: float = 0.4,
    ) -> Clip:
        """Close the recording into one clip whose chapters are contiguous and cover it."""
        if not self._chapters:
            raise CaptureError(f"clip {clip_id!r} has no chapters")
        chapters: list[Chapter] = []
        for index, chapter in enumerate(self._chapters):
            following = self._chapters[index + 1] if index + 1 < len(self._chapters) else None
            end = chapter.end + tail if following is None else following.start
            chapters.append(replace(chapter, end=end))
        return Clip(
            id=clip_id,
            src=f"captures/{clip_id}.webm",
            duration=chapters[-1].end,
            chapters=tuple(chapters),
            suggestions=suggestions,
            trim_before=self._trim_before,
        )

    def _close_chapter(self, identifier: str, start: float, camera: str, origin: float) -> None:
        """Close the chapter at its last visible moment and record its rectangles.

        A leaving click closes at the click itself: the navigation it starts is the next
        chapter's gap, never this chapter's last live frame. A hold closes at its end; a
        normal action keeps the 0.15 s beat that shows the pressed control.
        """
        last_action = self._last_action
        last_hold = self._last_hold
        if last_hold is not None and (last_action is None or last_hold >= last_action):
            close_at = last_hold
        elif last_action is None:
            close_at = self._clock()
        elif self._last_action_leaves:
            close_at = last_action
        else:
            close_at = last_action + CLOSE_DELAY_SECONDS
        self._wait_until(close_at)
        close = close_at - origin
        snapshot = self._focus_snapshot
        focus_box, keep_clear_box = self._measure_focus() if snapshot is None else snapshot
        title, caption = self._copy[identifier]
        self._chapters.append(
            Chapter(
                id=identifier,
                title=title,
                caption=caption,
                start=start,
                end=close,
                focus=focus_box,
                freeze_from=close,
                keep_clear=keep_clear_box,
                camera=camera,
                zoom=self._chapter_zoom,
                ease_delay=self._chapter_ease_delay,
            )
        )
        self._last_close = close

    def _measure_focus(self) -> tuple[Focus | None, Focus | None]:
        """The chapter's focus and keep-clear rectangles as the page shows them now.

        The keep-clear rectangle is the union of every block the chapter named;
        each block is scrolled into view and measured as the single block was.
        """
        focus = self._chapter_focus
        keep_clear_boxes: list[FloatRect] = []
        for locator in self._chapter_keep_clear:
            locator.scroll_into_view_if_needed()
            box = locator.bounding_box()
            if box is not None and box["width"] > 0 and box["height"] > 0:
                keep_clear_boxes.append(box)
        return (
            focus_for_locators(focus, scroll=self._chapter_scroll) if focus else None,
            union_focus(keep_clear_boxes),
        )

    def _snapshot_focus(self) -> None:
        """Keep the rectangles the chapter shows now, for a click that ends the chapter.

        The first leaving click wins: a later one runs on the screen the first one opened.
        """
        if not self._chapter_open or self._focus_snapshot is not None:
            return
        self._focus_snapshot = self._measure_focus()

    def _point_at(self, box: FloatRect) -> None:
        """Glide the real pointer to the box's centre in sixteen visible steps."""
        target_x = box["x"] + box["width"] / 2
        target_y = box["y"] + box["height"] / 2
        from_x, from_y = self._pointer
        for step in range(1, POINTER_STEPS + 1):
            fraction = step / POINTER_STEPS
            self._page.mouse.move(
                from_x + (target_x - from_x) * fraction,
                from_y + (target_y - from_y) * fraction,
                steps=1,
            )
            self._page.wait_for_timeout(POINTER_STEP_MS)
        self._pointer = (target_x, target_y)

    def _await_preroll(self) -> None:
        """Hold an action back until the chapter's pre-roll has elapsed."""
        if self._preroll_end is not None:
            self._wait_until(self._preroll_end)

    def _wait_until(self, deadline: float) -> None:
        """Sleep to a moment on the recording's clock, never waking before it."""
        remaining = deadline - self._clock()
        if remaining > 0:
            self._page.wait_for_timeout(math.ceil(remaining * 1000 - _WAIT_EPSILON))
