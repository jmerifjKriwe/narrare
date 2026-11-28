"""Capture the live writing-continuation flow from request to accepted manuscript."""

from __future__ import annotations

import time
from dataclasses import replace
from typing import TYPE_CHECKING

from playwright.sync_api import Locator, Page, expect

from scripts.demo_video.focus import focus_for_locator
from scripts.demo_video_manifest import CaptureError, Chapter, Clip

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    import httpx

CHAPTER_TITLE = "Ghost in the Machine"
SEED_MARKER = "Lila was out there"
INSTRUCTION = "Continue in English with a relay beneath the station."
CONTINUATION = "Somewhere behind the console a relay clicked, once."
CHAPTER_CLOCK_PRECONDITION = (
    "writing_continuation chapter timing started before the scene was ready"
)


def _chapter_elapsed(chapter_started: float | None) -> float:
    """The chapter clock's elapsed time; a clock that never started fails by name."""
    if chapter_started is None:
        raise CaptureError(CHAPTER_CLOCK_PRECONDITION)
    return time.monotonic() - chapter_started


def continuation_copy(locale: str) -> dict[str, tuple[str, str]]:
    """The bundled English narrative for one continuous continuation recording."""
    if locale != "en":
        raise CaptureError("writing_continuation package currently records the English UI")
    return {
        "open": (
            "Open the scene",
            "Chapter 1 already contains the setup and a clear hook.",
        ),
        "ask": (
            "Ask for a continuation",
            "Give ARIA a focused instruction without changing the manuscript.",
        ),
        "review": (
            "Review the ghost text",
            "The proposal stays outside the scene until you accept it.",
        ),
        "accept": (
            "Accept the suggestion",
            "Tab inserts the proposal and autosave writes the scene.",
        ),
        "saved": (
            "Keep the good line",
            "The accepted sentence is now part of the saved manuscript.",
        ),
    }


def find_demo_scene(
    chapters: Sequence[Mapping[str, object]],
    scenes: Sequence[Mapping[str, object]],
    *,
    allow_continuation: bool = False,
) -> tuple[Mapping[str, object], Mapping[str, object]]:
    """Find chapter 1's single scene and refuse a missing or already-used demo body."""
    chapter = next(
        (row for row in chapters if row.get("title") == CHAPTER_TITLE and row.get("position") == 0),
        None,
    )
    if chapter is None:
        raise CaptureError(f"dead-signal is missing chapter 1 {CHAPTER_TITLE!r}")
    scene = next((row for row in scenes if row.get("position") == 1), None)
    if scene is None:
        raise CaptureError(f"chapter {CHAPTER_TITLE!r} is missing its first scene")
    body = scene.get("body")
    if not isinstance(body, str):
        raise CaptureError(f"chapter {CHAPTER_TITLE!r} scene has no readable body")
    if SEED_MARKER not in body:
        raise CaptureError(f"chapter {CHAPTER_TITLE!r} scene is missing the expected hook")
    if not allow_continuation and CONTINUATION in body:
        raise CaptureError(f"chapter {CHAPTER_TITLE!r} already contains the demo continuation")
    return chapter, scene


def chapter_button_name(chapter: Mapping[str, object]) -> str:
    """The tree row's chapter-open button, by the accessible name the product builds.

    The row's first button expands or collapses the chapter; the one that opens
    it carries the localized ``Chapter N — Title`` name
    (``writing.workspace.tree.chapterName``). Addressing it by that name keeps
    the capture independent of the row's button count; the package records the
    English UI, so the untitled fallback is English too.
    """
    number = int(str(chapter["position"])) + 1
    title = str(chapter.get("title") or "").strip() or "Untitled chapter"
    return f"Chapter {number} — {title}"


def _read_demo_scene(
    api: httpx.Client, novel_id: str, *, allow_continuation: bool = False
) -> tuple[Mapping[str, object], Mapping[str, object]]:
    chapters = api.get(f"/api/writing/novels/{novel_id}/chapters")
    chapters.raise_for_status()
    rows = chapters.json()
    chapter = next(
        (row for row in rows if row.get("title") == CHAPTER_TITLE and row.get("position") == 0),
        None,
    )
    if chapter is None:
        raise CaptureError(f"dead-signal is missing chapter 1 {CHAPTER_TITLE!r}")
    scenes = api.get(f"/api/writing/chapters/{chapter['id']}/scenes")
    scenes.raise_for_status()
    return find_demo_scene([chapter], scenes.json(), allow_continuation=allow_continuation)


def capture(page: Page, api: httpx.Client, novel_id: str, locale: str) -> Clip:
    """Drive the real continuation UI and return one recording's chapter map."""
    copy = continuation_copy(locale)
    chapter, scene = _read_demo_scene(api, novel_id)
    scene_id = str(scene["id"])
    recording_started = time.monotonic()
    chapter_started: float | None = None
    chapters: list[Chapter] = []

    def elapsed() -> float:
        return _chapter_elapsed(chapter_started)

    def begin() -> float:
        now = elapsed()
        if chapters:
            chapters[-1] = replace(chapters[-1], end=now)
        return now

    def end(
        start: float,
        identifier: str,
        locator: Locator | None = None,
        *,
        scroll: bool = True,
    ) -> None:
        title, caption = copy[identifier]
        chapters.append(
            Chapter(
                id=identifier,
                title=title,
                caption=caption,
                start=start,
                end=elapsed(),
                focus=(focus_for_locator(locator, scroll=scroll) if locator is not None else None),
            )
        )

    def hold(seconds: float) -> None:
        page.wait_for_timeout(int(seconds * 1000))

    page.goto(f"/novels/{novel_id}")
    ribbon = page.get_by_test_id("workspace-ribbon")
    prose = page.get_by_role("textbox", name="Scene prose")
    expect(ribbon).to_be_visible()
    expect(prose).to_be_visible()
    page.get_by_test_id(f"tree-chapter-{chapter['id']}").get_by_role(
        "button", name=chapter_button_name(chapter)
    ).click()
    expect(ribbon).to_contain_text("Chapter 1")
    expect(prose).to_contain_text("Lila was out there")
    hold(0.3)
    trim_before = time.monotonic() - recording_started
    chapter_started = time.monotonic()

    start = 0.0
    hold(2.4)
    end(start, "open", prose)

    start = begin()
    prompt = page.get_by_role("textbox", name="Instruction for the continuation")
    expect(prompt).to_be_visible()
    prompt.fill(INSTRUCTION)
    page.get_by_role("button", name="Continue writing").click()
    ghost = page.get_by_test_id("ghost-preview")
    expect(ghost).to_be_visible()
    hold(1.0)
    end(start, "ask", prompt)

    start = begin()
    accept = page.get_by_role("button", name="Accept suggestion")
    expect(accept).to_be_visible(timeout=10_000)
    expect(ghost).to_contain_text(CONTINUATION)
    expect(prose).to_contain_text("Lila was out there")
    expect(prose).not_to_contain_text(CONTINUATION)
    ghost.evaluate("element => element.scrollIntoView({block: 'center'})")
    hold(3.0)
    end(start, "review", ghost)

    start = begin()
    with page.expect_response(
        lambda response: (
            f"/api/writing/scenes/{scene_id}" in response.url and response.request.method == "PUT"
        )
    ) as saved:
        page.keyboard.press("Tab")
    if not saved.value.ok:
        raise CaptureError(f"save request was refused with status {saved.value.status}")
    expect(accept).to_have_count(0)
    expect(ghost).to_have_count(0)
    expect(prose).to_contain_text(CONTINUATION)
    expect(page.get_by_text("Automatically saved")).to_be_visible()
    page.get_by_role("button", name="Focus (F9)").click()
    expect(page.get_by_test_id("zen-mode")).to_be_visible()
    accepted = page.get_by_text(CONTINUATION, exact=True)
    expect(accepted).to_be_visible()
    accepted.evaluate("element => element.scrollIntoView({block: 'center'})")
    hold(1.2)
    end(start, "accept", accepted, scroll=False)

    _, saved_scene = _read_demo_scene(api, novel_id, allow_continuation=True)
    if CONTINUATION not in str(saved_scene.get("body")):
        raise CaptureError("accepted continuation was not persisted to the scene")
    start = begin()
    hold(3.0)
    end(start, "saved", accepted, scroll=False)

    duration = elapsed() + 0.4
    chapters[-1] = replace(chapters[-1], end=duration)
    return Clip(
        id="writing_continuation",
        src="captures/writing_continuation.webm",
        duration=duration,
        chapters=tuple(chapters),
        suggestions=(),
        trim_before=trim_before,
    )
