"""Capture the live writing-continuation flow from request to accepted manuscript."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, cast

from playwright.sync_api import expect

from app.kernel.llm.fake import DEMO_CONTINUATION_INSTRUCTION
from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import CaptureError, Clip

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    import httpx
    from playwright.sync_api import Page

CHAPTER_TITLE = "Ghost in the Machine"
SEED_MARKER = "Lila was out there"
INSTRUCTION = DEMO_CONTINUATION_INSTRUCTION
CONTINUATION = (
    "Somewhere behind the console a relay clicked, once. "
    "I held my breath, waiting for Lila to answer. "
    "Her voice came through a heartbeat later, thin with static."
)


def continuation_copy(locale: str) -> dict[str, tuple[str, str]]:
    """The bundled English narrative for one continuous continuation recording."""
    if locale != "en":
        raise CaptureError("writing_continuation package currently records the English UI")
    return {
        "open": (
            "The scene ends on a hook",
            "Chapter 1 stops here: Maya wants to bring Lila home.",
        ),
        "ask": (
            "Ask for the next lines",
            "Type a short instruction for the next lines.",
        ),
        "send": (
            "Send the instruction",
            "Press Continue writing to send it.",
        ),
        "review": (
            "A ghost, not your text",
            "The continuation arrives grey, outside your manuscript.",
        ),
        "accept": ("You decide", "Tab accepts the ghost: now it is manuscript."),
        "saved": (
            "Saved with your scene",
            "The accepted lines are in the chapter. Autosave does the rest.",
        ),
    }


def find_demo_scene(
    chapters: Sequence[Mapping[str, object]],
    scenes: Sequence[Mapping[str, object]],
    *,
    allow_continuation: bool = False,
) -> tuple[Mapping[str, object], Mapping[str, object]]:
    """Find chapter 1's hook scene and refuse a missing or already-used demo body.

    The archive imports one scene per section, and the hook line ends the
    chapter's last section — so the scene the film continues is the first scene
    (in the order given, the API's position order) whose body carries the marker,
    never a hard-coded position.
    """
    chapter = next(
        (row for row in chapters if row.get("title") == CHAPTER_TITLE and row.get("position") == 0),
        None,
    )
    if chapter is None:
        raise CaptureError(f"dead-signal is missing chapter 1 {CHAPTER_TITLE!r}")
    if not scenes:
        raise CaptureError(f"chapter {CHAPTER_TITLE!r} is missing its first scene")
    scene = next(
        (
            row
            for row in scenes
            if isinstance(row.get("body"), str) and SEED_MARKER in cast("str", row["body"])
        ),
        None,
    )
    if scene is None:
        raise CaptureError(f"chapter {CHAPTER_TITLE!r} scene is missing the expected hook")
    body = cast("str", scene["body"])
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


def scene_button_name(scene: Mapping[str, object]) -> str:
    """The tree row's scene-open button, by the accessible name the product builds.

    Selecting a chapter opens its first scene, so the hook scene the film
    continues is picked by its own row: ``Scene N · Title`` with the untitled
    fallback the English UI speaks (``writing.workspace.tree.sceneLabel``).
    """
    title = str(scene.get("title") or "").strip() or "Untitled scene"
    return f"Scene {scene['position']} · {title}"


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
    recorder = Recorder(page, copy)
    recorder.place_pointer(640, 360)

    page.goto(f"/novels/{novel_id}")
    ribbon = page.get_by_test_id("workspace-ribbon")
    prose = page.get_by_role("textbox", name="Scene prose")
    editor = page.get_by_test_id("workspace-prose").locator("../..")
    expect(ribbon).to_be_visible()
    expect(prose).to_be_visible()
    page.get_by_test_id(f"tree-chapter-{chapter['id']}").get_by_role(
        "button", name=chapter_button_name(chapter)
    ).click()
    # The chapter click lands on its first scene; the hook scene is its own tree
    # row, expanded by that click, and must be picked before the marker is read.
    page.get_by_test_id(f"tree-scene-{scene_id}").get_by_role(
        "button", name=scene_button_name(scene)
    ).click()
    expect(ribbon).to_contain_text("Chapter 1")
    expect(prose).to_contain_text("Lila was out there")
    # The editor's own focus scroll settles first, then the hook the first caption
    # names is centred above the prompt bar; both happen before the clip starts.
    page.wait_for_timeout(300)
    page.evaluate(
        """() => {
          const prose = document.querySelector('[data-testid="workspace-prose"]');
          let scroll = prose;
          while (
            scroll &&
            getComputedStyle(scroll).overflowY !== "auto" &&
            getComputedStyle(scroll).overflowY !== "scroll"
          ) {
            scroll = scroll.parentElement;
          }
          if (scroll) scroll.scrollTop = scroll.scrollHeight;
        }"""
    )
    recorder.hold(0.3)
    recorder.start()
    with recorder.chapter("open", editor, scroll=False) as handle:
        handle.hold(3.0)

    prompt = page.get_by_role("textbox", name="Instruction for the continuation")
    continue_writing = page.get_by_role("button", name="Continue writing")
    ghost = page.get_by_test_id("ghost-preview")
    with recorder.chapter("ask", prompt) as handle:
        handle.type_text(prompt, INSTRUCTION)
        expect(prompt).to_have_value(INSTRUCTION)

    # The send beat: the typed instruction rests under its caption, then Continue
    # writing is pressed. The click leaves the bar's form face (the streaming
    # face replaces it), so it snapshots the instruction bar before pressing.
    with recorder.chapter("send", prompt) as handle:
        handle.hold(2.2)
        handle.click(continue_writing, leaves=True)
        expect(ghost).to_be_visible()

    accept = page.get_by_role("button", name="Accept suggestion")
    # Full frame: the smallest framing that keeps the page-bottom band with the real
    # Tab cap inside the shot. The ghost and the instruction bar below it are the
    # caption's keep-clear union, not the camera target, and the acceptance inherits
    # the same full frame, so the camera is still.
    with recorder.chapter("review", keep_clear=[ghost, prompt], scroll=False) as handle:
        expect(accept).to_be_visible(timeout=10_000)
        expect(ghost).to_contain_text(CONTINUATION)
        expect(prose).to_contain_text("Lila was out there")
        expect(prose).not_to_contain_text(CONTINUATION)
        # The ghost is the tail of a scroll container whose bottom sits under the
        # prompt bar; at max scroll its Tab hint is clipped. Give it scroll room so
        # it can centre above the bar, and measure the focus as filmed (scroll=False).
        ghost.evaluate(
            "element => { const room = document.createElement('div');"
            " room.style.height = '180px'; element.after(room);"
            " room.id = 'demo-ghost-room';"
            " element.scrollIntoView({block: 'center'}); }"
        )
        # The pointer rests on the acceptance control after the pre-roll, so the Tab
        # hint is the operation the viewer sees; it never presses it.
        handle.move_pointer(accept)
        handle.hold(3.4)

    accepted = page.get_by_text(CONTINUATION, exact=True)
    with recorder.chapter("accept", accepted, ready=accept, scroll=False) as handle:
        # Keep the accepted lines where the ghost stood: the ghost row's height on
        # unmount would otherwise clamp the scroller and jerk the manuscript.
        pin = page.evaluate(
            """() => {
              const ghost = document.querySelector('[data-testid="ghost-preview"]');
              const prose = document.querySelector('[data-testid="workspace-prose"]');
              let scroll = prose;
              while (
                scroll &&
                getComputedStyle(scroll).overflowY !== "auto" &&
                getComputedStyle(scroll).overflowY !== "scroll"
              ) {
                scroll = scroll.parentElement;
              }
              return {top: ghost ? ghost.getBoundingClientRect().top : null};
            }"""
        )
        with page.expect_response(
            lambda response: (
                f"/api/writing/scenes/{scene_id}" in response.url
                and response.request.method == "PUT"
            )
        ) as saved:
            handle.press("Tab")
        if not saved.value.ok:
            raise CaptureError(f"save request was refused with status {saved.value.status}")
        expect(accept).to_have_count(0)
        expect(ghost).to_have_count(0)
        expect(prose).to_contain_text(CONTINUATION)
        expect(page.get_by_text("Automatically saved")).to_be_visible()
        pin_top = cast("dict[str, object]", pin).get("top") if isinstance(pin, dict) else None
        if isinstance(pin_top, (int, float)):
            accepted_top = accepted.evaluate("element => element.getBoundingClientRect().top")
            page.evaluate(
                """(args) => {
                  const prose = document.querySelector('[data-testid="workspace-prose"]');
                  let scroll = prose;
                  while (
                    scroll &&
                    getComputedStyle(scroll).overflowY !== "auto" &&
                    getComputedStyle(scroll).overflowY !== "scroll"
                  ) {
                    scroll = scroll.parentElement;
                  }
                  if (scroll && typeof args.acceptedTop === "number") {
                    scroll.scrollTop += args.acceptedTop - args.top;
                  }
                }""",
                {"acceptedTop": accepted_top, "top": float(pin_top)},
            )
        handle.hold(1.6)

    # Show the accepted lines with the autosave footer: the article is taller than
    # the viewport, so the footer is scrolled to its place before the focus is read.
    autosave = page.get_by_text("Automatically saved")
    # Scroll the stage to its end: the article's bottom padding then carries the
    # autosave foot above the floating bar (a minimal scroll-into-view stops at the
    # bar's edge).
    page.evaluate(
        """() => {
          const prose = document.querySelector('[data-testid="workspace-prose"]');
          let scroll = prose;
          while (scroll) {
            const style = getComputedStyle(scroll);
            if (style.overflowY === "auto" || style.overflowY === "scroll") {
              scroll.scrollTop = scroll.scrollHeight;
              return;
            }
            scroll = scroll.parentElement;
          }
        }"""
    )
    # Full frame keeps the accepted lines and the autosave footer in one shot; the
    # footer is the caption's keep-clear, not the camera target, so the taller paper
    # cannot centre the camera away from it.
    with recorder.chapter("saved", keep_clear=autosave, scroll=False) as handle:
        handle.hold(3.5)

    # Read the persisted scene back last: the read-back's latency then falls into the
    # final tail after the clip's last live frame, never into a chapter gap.
    _, saved_scene = _read_demo_scene(api, novel_id, allow_continuation=True)
    if CONTINUATION not in str(saved_scene.get("body")):
        raise CaptureError("accepted continuation was not persisted to the scene")

    clip = recorder.clip("writing_continuation")
    # The ghost unmounts on acceptance: the camera and caption stay on the same
    # blocks by copying the review's measured rectangles (the ghost and instruction
    # bar union) onto the acceptance.
    review = next(chapter for chapter in clip.chapters if chapter.id == "review")
    return replace(
        clip,
        chapters=tuple(
            replace(
                chapter,
                focus=review.focus,
                keep_clear=review.keep_clear,
            )
            if chapter.id == "accept"
            else chapter
            for chapter in clip.chapters
        ),
    )
