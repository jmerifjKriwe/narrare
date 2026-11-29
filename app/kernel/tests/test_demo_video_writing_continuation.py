"""Contracts for the reusable writing-continuation capture package."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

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
    CaptureError,
    OutroCopy,
    Recipe,
    build_video_props,
    load_recipe,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Page


SEED_BODY = "Lila was out there. And I was going to bring her home."
SCENE_URL = "http://narrare.test/api/writing/scenes/scene-1"
# A read-back this slow would read as navigation if its latency sat between two chapters.
READ_BACK_SECONDS = 0.7
ROLES: dict[tuple[str, str | None], str] = {
    ("textbox", "Scene prose"): "prose",
    ("textbox", "Instruction for the continuation"): "prompt",
    ("button", "Continue writing"): "continue",
    ("button", "Accept suggestion"): "accept",
    ("button", "Focus (F9)"): "focus",
}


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


def test_continuation_copy_is_english_and_has_one_continuous_narrative() -> None:
    copy = continuation_copy("en")

    assert tuple(copy) == ("open", "ask", "review", "accept", "saved")
    assert copy["open"][0] == "Open the scene"
    assert copy["review"][0] == "Review the ghost text"
    assert copy["saved"][0] == "Keep the good line"
    assert INSTRUCTION == "Continue in English with a relay beneath the station."
    assert CONTINUATION == "Somewhere behind the console a relay clicked, once."

    with pytest.raises(CaptureError, match="English"):
        continuation_copy("de")


def test_find_demo_scene_selects_chapter_one_and_checks_the_body() -> None:
    chapter = {"id": "chapter-1", "title": "Ghost in the Machine", "position": 0}
    scene = {"id": "scene-1", "position": 1, "body": SEED_BODY}

    assert find_demo_scene([chapter], [scene]) == (chapter, scene)

    with pytest.raises(CaptureError, match="Ghost in the Machine"):
        find_demo_scene([], [scene])
    with pytest.raises(CaptureError, match="scene"):
        find_demo_scene([chapter], [])
    with pytest.raises(CaptureError, match="already contains"):
        find_demo_scene([chapter], [{**scene, "body": f"{SEED_BODY}\n\n{CONTINUATION}"}])
    with pytest.raises(CaptureError, match="expected hook"):
        find_demo_scene([chapter], [{**scene, "body": ""}])
    with pytest.raises(CaptureError, match="expected hook"):
        find_demo_scene([chapter], [{**scene, "body": "A different hook entirely."}])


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

    def scenes_payload() -> list[dict[str, object]]:
        reads["scenes"] += 1
        if reads["scenes"] == 2:
            # The read-back runs once the saved chapter has closed; however slow it is,
            # its latency must fall outside every chapter's start.
            clock.advance(READ_BACK_SECONDS)
        return [{"id": "scene-1", "position": 1, "body": body["text"], "title": ""}]

    api = FakeAPI(
        {
            "/chapters": [{"id": "chapter-1", "title": "Ghost in the Machine", "position": 0}],
            "/scenes": scenes_payload,
        }
    )
    page.api = api
    page.roles.update(ROLES)
    page.text_queries.update({"Automatically saved": "saved-foot", CONTINUATION: "accepted"})
    page.texts.update({"prose": SEED_BODY, "workspace-ribbon": "Chapter 1"})
    page.visible_delays["ghost-preview"] = 0.3
    page.response = FakeResponse(
        url=SCENE_URL, method="PUT", ok=saved_ok, status=200 if saved_ok else 500
    )

    def react_to_click(key: str) -> None:
        if key == "continue":
            page.counts.update({"accept": 1, "ghost-preview": 1})
            page.texts["ghost-preview"] = CONTINUATION
        elif key == "focus":
            page.visible.add("zen-mode")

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

    # The recorder owns the clock, so the package gets the fake one at construction; the
    # page's own waits advance the same clock.
    monkeypatch.setattr(writing_continuation, "Recorder", partial(Recorder, clock=clock.monotonic))
    monkeypatch.setattr(writing_continuation, "expect", fake_expect)
    monkeypatch.setattr(recorder_module, "expect", fake_expect)

    clip = capture(cast("Page", page), cast("httpx.Client", api), "novel", "en")
    return SimpleNamespace(page=page, body=body, clip=clip)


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
    assert any(event[0] == "click" and event[1] == "focus" for event in page.events)
    assert "zen-mode" in page.visible
    # The ask hold stays inside its live chapter, so review follows its close with no
    # navigation gap and eases in instead of cutting.
    assert chapters["review"].camera == "ease"
    # Neither the ask hold nor the read-back's latency may read as a navigation.
    assert {chapter.camera for chapter in clip.chapters} == {"ease"}
    # The chapter row is clicked inside its element, by the name the product builds.
    assert any(
        event[0] == "click"
        and event[1] == "tree-chapter-chapter-1:button:Chapter 1 — Ghost in the Machine"
        for event in page.events
    )
    scrolls = [event for event in page.events if event[0] == "evaluate"]
    assert any(
        event[1] == "ghost-preview" and "block: 'center'" in cast("str", event[2])
        for event in scrolls
    )
    assert any(
        event[1] == "accepted" and "block: 'center'" in cast("str", event[2]) for event in scrolls
    )
    for identifier, minimum in {
        "open": 2.9,
        "ask": 3.7,
        "review": 3.4,
        "accept": 3.3,
        "saved": 3.3,
    }.items():
        chapter = chapters[identifier]
        freeze_from = chapter.freeze_from
        assert freeze_from is not None
        assert freeze_from - chapter.start >= minimum - 1e-9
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


def test_capture_fails_when_the_save_request_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(CaptureError, match="save request was refused"):
        _capture_writing_continuation(monkeypatch, saved_ok=False)
