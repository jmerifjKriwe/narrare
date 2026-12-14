"""Capture the deterministic planning flow, from storyboard to the causality gap."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from playwright.sync_api import expect

from scripts.demo_video.focus import union_focus
from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import (
    CaptureError,
    Clip,
    Focus,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Locator, Page

CHAPTER_TITLE = "Ghost in the Machine"
CONFLICT = "The pressure curve is rising."
RESOLUTION = "Maya must decide whether to trust the relay."
# The owner-authorised, package-local crop: the strip block is 1152 CSS px wide, so
# the renderer's focus formula stays at full frame; 1.23x brings its 13 px labels to
# about 24 px on the 1080p frame. It is this chapter only and never generalised.
CAUSALITY_ZOOM = 1.23
COPY = {
    "storyboard": (
        "Your chapters as cards",
        "Seven chapters in the stages of the structure you chose.",
    ),
    "remap": (
        "Switch the structure",
        "Pick another structure: Narrare remaps every chapter.",
    ),
    "scene_add": (
        "Add two scenes",
        "Add two scenes to chapter 1's drill-in.",
    ),
    "scene_write": (
        "Plan a scene",
        "Conflict and resolution, typed before the first word.",
    ),
    "causality": (
        "The chain shows the gap",
        "Scenes without conflict or resolution show as idling.",
    ),
}


def _union(locators: list[Locator]) -> Focus:
    """The normalized union of several measured element boxes."""
    boxes = [box for locator in locators if (box := locator.bounding_box()) is not None]
    if len(boxes) != len(locators):
        raise CaptureError("a planning block the capture frames is not on the page")
    focus = union_focus(boxes)
    if focus is None:
        raise CaptureError("the framed planning blocks have no visible area")
    return focus


def capture(page: Page, api: httpx.Client, novel_id: str, locale: str) -> Clip:
    """Drive the real planning UI and return one recording's chapter map."""
    if locale != "en":
        raise CaptureError("plot_planning package currently records the English UI")
    recorder = Recorder(page, COPY)
    # A fresh page parks the pointer on the icon rail; seed the centre before the
    # clip so the flyout never opens over the storyboard.
    recorder.place_pointer(640, 360)

    page.goto(f"/novels/{novel_id}/planning/storyboard")
    expect(page.get_by_test_id("storyboard-page")).to_be_visible()
    cards = page.get_by_test_id("storyboard-card")
    expect(cards).to_have_count(7)
    stages = page.get_by_test_id("storyboard-stage")
    expect(stages).to_have_count(3)
    for index, count in ((0, 2), (1, 3), (2, 2)):
        expect(stages.nth(index).locator("article")).to_have_count(count)
    chapter_one = cards.filter(has_text=CHAPTER_TITLE)
    expect(chapter_one).to_be_visible()

    recorder.hold(0.3)
    recorder.start()

    grid = stages.first.locator("..")
    with recorder.chapter("storyboard", keep_clear=grid) as handle:
        handle.move_pointer(chapter_one)
        handle.hold(3.2)

    switcher = page.get_by_test_id("storyboard-structure-switcher")
    dialog = page.get_by_role("dialog")
    with recorder.chapter("remap") as handle:
        handle.click(switcher.get_by_role("button", name="Hero's Journey (12 Stages)"))
        notice = page.get_by_test_id("storyboard-remap-notice")
        expect(notice).to_be_visible()
        handle.click(notice.get_by_role("button", name="Apply remap"))
        expect(dialog).to_be_visible()
        expect(dialog.get_by_text("Change the structure")).to_be_visible()
        expect(dialog.get_by_role("listitem").first).to_be_visible()
        # The dialog unmounts when the remap is confirmed, so its rectangle is
        # measured while it stands and applied to the chapter after the clip.
        remap_clear = _union([dialog])
        handle.click(dialog.get_by_role("button", name="Apply", exact=True))
        expect(page.get_by_role("dialog")).to_have_count(0)
        expect(cards).to_have_count(7)
        handle.hold(0.5)

    chapter_one.get_by_text(CHAPTER_TITLE).click()
    dock = page.get_by_test_id("drill-in")
    expect(dock).to_be_visible()
    add = dock.get_by_role("button", name="Add a scene to chapter 1")
    # The dock stands before its scene fan answers; the enabled add control is the
    # screen the chapter can start on, so that load waits in the unseen gap.
    expect(add).to_be_enabled()
    with recorder.chapter("scene_add", dock, ready=dock) as handle:
        handle.click(add)
        handle.click(add)
        rows = dock.get_by_test_id("drill-in-scene")
        expect(rows).to_have_count(2)
        handle.hold(0.5)

    with recorder.chapter("scene_write", dock, ready=dock) as handle:
        rows = dock.get_by_test_id("drill-in-scene")
        handle.click(rows.first.get_by_role("button", name="Edit the scene"))
        editor = page.get_by_role("dialog")
        expect(editor).to_be_visible()
        handle.type_text(editor.get_by_label("Conflict"), CONFLICT)
        expect(editor.get_by_label("Conflict")).to_have_value(CONFLICT)
        handle.type_text(editor.get_by_label("Resolution"), RESOLUTION)
        expect(editor.get_by_label("Resolution")).to_have_value(RESOLUTION)
        handle.click(editor.get_by_role("button", name="Save changes"))
        expect(page.get_by_role("dialog")).to_have_count(0)
        save_scenes = dock.get_by_role("button", name="Save scenes")
        handle.click(save_scenes)
        expect(save_scenes).to_have_count(0)
        expect(dock).to_contain_text(RESOLUTION)

    recorder.click(page.get_by_test_id("storyboard-causality-door"))
    expect(page.get_by_test_id("causality-page")).to_be_visible()
    chain = page.get_by_test_id("causality-chain")
    expect(chain).to_contain_text("1 open gap")
    first_chapter = page.get_by_test_id("causality-chapter").first
    # The chain also carries the chapter's written scenes; the proof is the
    # two planned-only cards the drill-in just created, planned and blank.
    planned_only = first_chapter.get_by_test_id("causality-planned-only")
    expect(planned_only).to_have_count(2)
    planned_cards = [
        planned_only.nth(0).locator("xpath=ancestor::article[1]"),
        planned_only.nth(1).locator("xpath=ancestor::article[1]"),
    ]
    # The link between the two scenes is positional; its word is the strip's own.
    expect(page.get_by_test_id("causality-link").first).to_contain_text("Forces")
    # The proof: the gap-count chip and the first chapter's two scenes, including
    # the positional "Forces" link between them.
    strip = _union([chain, *planned_cards])
    # The caption must also clear the card below the strip whose heading it
    # paraphrases; clearing only the strip still parks the caption on it.
    idling_card = page.get_by_text("Checking for idling")
    expect(idling_card).to_be_visible()
    keep_clear = _union([chain, *planned_cards, idling_card])
    with recorder.chapter("causality", ready=page.get_by_test_id("causality-page")) as handle:
        handle.hold(3.0)

    clip = recorder.clip("plot_planning")
    return replace(
        clip,
        suggestions=(),
        chapters=tuple(
            replace(
                chapter,
                focus=strip,
                keep_clear=keep_clear,
                zoom=CAUSALITY_ZOOM,
            )
            if chapter.id == "causality"
            else replace(chapter, keep_clear=remap_clear)
            if chapter.id == "remap"
            else chapter
            for chapter in clip.chapters
        ),
    )
