"""Contracts for the reusable writing-continuation capture package."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from app.kernel.llm import fake as fake_provider
from app.kernel.tests.demo_video_fakes import FakeAPI, FakeResponse, fake_expect, fake_page
from scripts.demo_video import recorder as recorder_module
from scripts.demo_video.packages import writing_continuation
from scripts.demo_video.packages.writing_continuation import (
    CONTINUATION,
    INSTRUCTION,
    capture,
    chapter_button_name,
    continuation_copy,
    find_demo_scene,
)
from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import (
    CAPTURE_HEIGHT,
    CAPTURE_WIDTH,
    CaptureError,
    Focus,
    OutroCopy,
    Recipe,
    build_video_props,
    load_recipe,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Page


SEED_BODY = "Lila was out there. And I was going to bring her home."
FIRST_SCENE_BODY = "I was in the middle of recalibrating the quantum sensors — again."
SCENE_URL = "http://narrare.test/api/writing/scenes/scene-2"
# A read-back this slow would read as navigation if its latency sat between two chapters.
READ_BACK_SECONDS = 0.7
# The editor article: the scene card's prose and the autosave footer in one block.
EDITOR = "workspace-prose:../.."
ROLES: dict[tuple[str, str | None], str] = {
    ("textbox", "Scene prose"): "prose",
    ("textbox", "Instruction for the continuation"): "prompt",
    ("button", "Continue writing"): "continue",
    ("button", "Accept suggestion"): "accept",
}
# The instruction bar at the page bottom and the ghost centred above it: the two
# blocks the review (and, inheriting them, the acceptance) keep the caption clear of.
PROMPT_BOX = {"x": 320.0, "y": 540.0, "width": 640.0, "height": 90.0}
GHOST_BOX = {"x": 320.0, "y": 180.0, "width": 640.0, "height": 180.0}


def _normalized(box: dict[str, float]) -> Focus:
    x = max(0.0, min(1.0, box["x"] / CAPTURE_WIDTH))
    y = max(0.0, min(1.0, box["y"] / CAPTURE_HEIGHT))
    right = max(0.0, min(1.0, (box["x"] + box["width"]) / CAPTURE_WIDTH))
    bottom = max(0.0, min(1.0, (box["y"] + box["height"]) / CAPTURE_HEIGHT))
    return Focus(x=x, y=y, width=right - x, height=bottom - y)


def _union(boxes: list[dict[str, float]]) -> Focus:
    return _normalized(
        {
            "x": min(box["x"] for box in boxes),
            "y": min(box["y"] for box in boxes),
            "width": max(box["x"] + box["width"] for box in boxes) - min(box["x"] for box in boxes),
            "height": max(box["y"] + box["height"] for box in boxes)
            - min(box["y"] for box in boxes),
        }
    )


def test_bundled_recipe_selects_the_english_writing_continuation_package() -> None:
    root = Path(__file__).resolve().parents[3]

    recipe = load_recipe(root / "docs/demos/writing-continuation.json")

    assert recipe == Recipe(
        id="writing-continuation",
        title="Keep the good line",
        demo="dead-signal",
        locale="en",
        packages=("writing_continuation",),
        output=Path("assets/video/writing-continuation.mp4"),
        outro=OutroCopy(
            title="You keep the final say.",
        ),
    )


def test_continuation_copy_is_the_approved_english_film() -> None:
    copy = continuation_copy("en")

    assert tuple(copy) == ("open", "ask", "send", "review", "accept", "saved")
    assert copy == {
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
    assert all(len(title) <= 32 and len(caption) <= 90 for title, caption in copy.values())
    assert INSTRUCTION == fake_provider.DEMO_CONTINUATION_INSTRUCTION
    assert CONTINUATION == (
        "Somewhere behind the console a relay clicked, once. "
        "I held my breath, waiting for Lila to answer. "
        "Her voice came through a heartbeat later, thin with static."
    )

    with pytest.raises(CaptureError, match="English"):
        continuation_copy("de")


def test_find_demo_scene_selects_chapter_one_and_checks_the_body() -> None:
    chapter = {"id": "chapter-1", "title": "Ghost in the Machine", "position": 0}
    # The archive imports one scene per section: the hook line ends Scene 2, so the
    # scene the film continues is the one whose body carries the marker, not the
    # chapter's first scene.
    first = {"id": "scene-1", "position": 1, "body": "I was recalibrating the sensors again."}
    hooking = {"id": "scene-2", "position": 2, "body": SEED_BODY}

    assert find_demo_scene([chapter], [first, hooking]) == (chapter, hooking)

    with pytest.raises(CaptureError, match="Ghost in the Machine"):
        find_demo_scene([], [first, hooking])
    with pytest.raises(CaptureError, match="scene"):
        find_demo_scene([chapter], [])
    with pytest.raises(CaptureError, match="already contains"):
        find_demo_scene([chapter], [first, {**hooking, "body": f"{SEED_BODY}\n\n{CONTINUATION}"}])
    with pytest.raises(CaptureError, match="expected hook"):
        find_demo_scene([chapter], [first])
    with pytest.raises(CaptureError, match="expected hook"):
        find_demo_scene([chapter], [{**hooking, "body": ""}])
    with pytest.raises(CaptureError, match="expected hook"):
        find_demo_scene([chapter], [{**hooking, "body": "A different hook entirely."}])


def test_chapter_button_name_matches_the_tree_rows_accessible_name() -> None:
    # The package clicks the tree row's chapter button by the accessible name the
    # product builds from the chapter's number and title, never by button order.
    assert (
        chapter_button_name({"id": "chapter-1", "title": "Ghost in the Machine", "position": 0})
        == "Chapter 1 — Ghost in the Machine"
    )
    assert (
        chapter_button_name({"id": "chapter-2", "title": "", "position": 1})
        == "Chapter 2 — Untitled chapter"
    )


def _capture_writing_continuation(
    monkeypatch: pytest.MonkeyPatch, *, saved_ok: bool = True
) -> SimpleNamespace:
    """Drive the package's real script against the shared fake browser and API."""
    body = {"text": SEED_BODY}
    clock, page = fake_page()
    reads = {"scenes": 0}
    holds: list[float] = []

    def scenes_payload() -> list[dict[str, object]]:
        reads["scenes"] += 1
        if reads["scenes"] == 2:
            # The read-back runs once the saved chapter has closed; however slow it is,
            # its latency must fall outside every chapter's start.
            clock.advance(READ_BACK_SECONDS)
        # Chapter 1 imports as its two sections: the opening scene the chapter click
        # lands on, then the hook scene the film selects and continues.
        return [
            {
                "id": "scene-1",
                "position": 1,
                "body": FIRST_SCENE_BODY,
                "title": "Scene 1: The Signal",
            },
            {"id": "scene-2", "position": 2, "body": body["text"], "title": "Scene 2: The Voice"},
        ]

    api = FakeAPI(
        {
            "/chapters": [{"id": "chapter-1", "title": "Ghost in the Machine", "position": 0}],
            "/scenes": scenes_payload,
        }
    )
    page.api = api
    page.roles.update(ROLES)
    page.text_queries.update({"Automatically saved": "saved-foot", CONTINUATION: "accepted"})
    # Selecting the chapter opens its first scene; the hook scene's row must be
    # picked before the prose holds the marker the open caption names.
    page.texts.update({"prose": FIRST_SCENE_BODY, "workspace-ribbon": "Chapter 1"})
    page.boxes["accept"] = {"x": 400.0, "y": 300.0, "width": 200.0, "height": 40.0}
    page.boxes["prompt"] = PROMPT_BOX
    page.boxes["ghost-preview"] = GHOST_BOX
    page.visible_delays["ghost-preview"] = 0.3
    page.response = FakeResponse(
        url=SCENE_URL, method="PUT", ok=saved_ok, status=200 if saved_ok else 500
    )

    class SpyRecorder(Recorder):
        """Record each hold before the real one, so the storyboard's pace is pinned."""

        def hold(self, seconds: float) -> None:
            holds.append(seconds)
            super().hold(seconds)

    def react_to_click(key: str) -> None:
        if "tree-scene-scene-2" in key:
            page.texts["prose"] = body["text"]
        if key == "continue":
            page.counts.update({"accept": 1, "ghost-preview": 1})
            page.texts["ghost-preview"] = CONTINUATION

    def react_to_tab(key: str) -> None:
        assert key == "Tab"
        clock.advance(0.001)
        page.events.append(("saved", clock.value))
        body["text"] = f"{SEED_BODY}\n\n{CONTINUATION}"
        page.counts.update({"accept": 0, "ghost-preview": 0})
        page.visible.discard("accept")
        page.visible.discard("ghost-preview")
        page.visible.add("saved-foot")
        page.texts["prose"] = body["text"]

    page.on_click = react_to_click
    page.on_key = react_to_tab

    # The recorder owns the clock, so the package gets the fake one at construction;
    # the page's own waits advance the same clock.
    monkeypatch.setattr(
        writing_continuation, "Recorder", partial(SpyRecorder, clock=clock.monotonic)
    )
    monkeypatch.setattr(writing_continuation, "expect", fake_expect)
    monkeypatch.setattr(recorder_module, "expect", fake_expect)

    clip = capture(cast("Page", page), cast("httpx.Client", api), "novel", "en")
    return SimpleNamespace(page=page, body=body, clip=clip, holds=holds)


def test_capture_accepts_before_saved_and_returns_no_suggestions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture_writing_continuation(monkeypatch)
    page = captured.page
    clip = captured.clip
    chapters = {chapter.id: chapter for chapter in clip.chapters}
    saved_start = clip.trim_before + chapters["saved"].start
    tab_time = cast(
        "float",
        next(event[2] for event in page.events if event[0] == "key" and event[1] == "Tab"),
    )
    saved_time = cast("float", next(event[1] for event in page.events if event[0] == "saved"))

    assert clip.id == "writing_continuation"
    assert clip.suggestions == ()
    assert captured.body["text"] == f"{SEED_BODY}\n\n{CONTINUATION}"
    assert page.values["prompt"] == INSTRUCTION
    assert any(
        event[0] == "type" and event[1] == "prompt" and event[2] == (INSTRUCTION, 45)
        for event in page.events
    )
    assert not any(event[0] == "fill" for event in page.events)
    assert tab_time < saved_time <= saved_start
    assert "saved-foot" in page.visible
    # Full frame for the review and the acceptance, so the page-bottom band with the
    # real Tab cap stays inside the shot; the ghost and the instruction bar are the
    # caption's keep-clear union and the acceptance inherits both, so neither the
    # camera nor the caption moves.
    assert chapters["review"].focus is None
    assert chapters["review"].keep_clear == _union([GHOST_BOX, PROMPT_BOX])
    assert chapters["accept"].focus == chapters["review"].focus
    assert chapters["accept"].keep_clear == chapters["review"].keep_clear
    # Typing and sending frame the same instruction bar, on the same page.
    assert chapters["ask"].focus == _normalized(PROMPT_BOX)
    assert chapters["send"].focus == _normalized(PROMPT_BOX)
    assert chapters["review"].camera == "ease"
    assert {chapter.camera for chapter in clip.chapters} == {"ease"}
    # The chapter row is clicked inside its element, by the name the product builds.
    assert any(
        event[0] == "click"
        and event[1] == "tree-chapter-chapter-1:button:Chapter 1 — Ghost in the Machine"
        for event in page.events
    )
    # The hook scene's own tree row is then picked by the name the product builds
    # for it, so the editor, the ghost and the save all address that scene.
    assert any(
        event[0] == "click" and event[1] == "tree-scene-scene-2:button:Scene 2 · Scene 2: The Voice"
        for event in page.events
    )
    # The pointer rests on the Accept suggestion control without pressing it; the
    # Tab key is the only acceptance.
    moves = [event for event in page.events if event[0] == "mouse-move"]
    assert [event[0] for event in page.events if event[0] == "click"].count("accept") == 0
    assert any(event[1] == 500.0 and event[2] == 320.0 and event[3] == 1 for event in moves)
    # The autosave footer is scrolled into view before the saved chapter's focus is read.
    assert any(event[0] == "scroll" and event[1] == "saved-foot" for event in page.events)
    # The ghost workaround still gives its hint room before the focus is measured.
    scrolls = [event for event in page.events if event[0] == "evaluate"]
    assert any(
        event[1] == "ghost-preview" and "block: 'center'" in cast("str", event[2])
        for event in scrolls
    )
    # The editor article is measured for the open chapter; the saved chapter is full
    # frame so the accepted lines and the autosave footer share one shot.
    assert chapters["open"].focus is not None
    assert chapters["saved"].focus is None
    assert chapters["saved"].keep_clear is not None
    assert captured.holds == [0.3, 3.0, 2.2, 3.4, 1.6, 3.5]
    for identifier, minimum in {
        "open": 3.0,
        "ask": 3.5,
        "send": 2.4,
        "review": 3.0,
        "accept": 2.2,
        "saved": 3.2,
    }.items():
        chapter = chapters[identifier]
        freeze_from = chapter.freeze_from
        assert freeze_from is not None
        assert freeze_from - chapter.start >= minimum - 1e-9
    # No zen mode and no F9 remain in the film.
    assert not any(event[0] == "click" and event[1] == "focus" for event in page.events)
    assert "zen-mode" not in page.visible
    recipe = Recipe(
        id="writing-continuation",
        title="Keep the good line",
        demo="dead-signal",
        locale="en",
        packages=("writing_continuation",),
        output=Path("assets/video/writing-continuation.mp4"),
    )
    placed = build_video_props(recipe, (clip,)).clips[0].chapters
    # The reading rule holds: no chapter asks for more than three seconds or its
    # own live part.
    for chapter in placed:
        assert chapter.hold_frames <= min(90, chapter.live_frames)
    assert build_video_props(recipe, (clip,)).total_frames <= 45 * 30


def test_capture_fails_when_the_save_request_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(CaptureError, match="save request was refused"):
        _capture_writing_continuation(monkeypatch, saved_ok=False)
