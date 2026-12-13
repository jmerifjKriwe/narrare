"""Contracts for the deterministic planning capture package."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from app.kernel.tests.demo_video_fakes import FakeAPI, fake_expect, fake_page
from scripts.demo_video import recorder as recorder_module
from scripts.demo_video.packages import plot_planning
from scripts.demo_video.packages.plot_planning import (
    CAUSALITY_ZOOM,
    CONFLICT,
    COPY,
    RESOLUTION,
)
from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import (
    CAPTURE_HEIGHT,
    CAPTURE_WIDTH,
    CaptureError,
    Focus,
    Recipe,
    build_video_props,
    load_recipe,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Locator, Page


CHAPTER_IDS = ("storyboard", "remap", "scene_add", "scene_write", "causality")
NAVIGATION_SETTLE_SECONDS = 0.8
CHAPTER_TITLE = "Ghost in the Machine"
GRID_BOX = {"x": 140.0, "y": 300.0, "width": 1100.0, "height": 420.0}
DOCK_BOX = {"x": 900.0, "y": 200.0, "width": 380.0, "height": 500.0}
DIALOG_BOX = {"x": 300.0, "y": 150.0, "width": 680.0, "height": 560.0}
CHAIN_BOX = {"x": 1067.0, "y": 127.0, "width": 180.0, "height": 24.0}
SCENE_BOXES = (
    {"x": 280.0, "y": 213.0, "width": 273.0, "height": 100.0},
    {"x": 600.0, "y": 213.0, "width": 287.0, "height": 100.0},
)
IDLING_BOX = {"x": 300.0, "y": 560.0, "width": 300.0, "height": 120.0}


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


@pytest.mark.parametrize(
    ("boxes", "message"),
    [
        pytest.param(
            [None, DIALOG_BOX],
            "a planning block the capture frames is not on the page",
            id="missing-measurement",
        ),
        pytest.param(
            [
                {"x": 300.0, "y": 150.0, "width": 0.0, "height": 560.0},
                {"x": 300.0, "y": 150.0, "width": 0.0, "height": 560.0},
            ],
            "the framed planning blocks have no visible area",
            id="empty-measurement",
        ),
    ],
)
def test_union_keeps_the_planning_measurement_diagnostic(
    boxes: list[dict[str, float] | None], message: str
) -> None:
    class BoxLocator:
        def __init__(self, box: dict[str, float] | None) -> None:
            self.box = box

        def bounding_box(self) -> dict[str, float] | None:
            return self.box

    locators = [cast("Locator", BoxLocator(box)) for box in boxes]

    with pytest.raises(CaptureError, match=message):
        plot_planning._union(locators)  # pyright: ignore[reportPrivateUsage]  the contextual diagnostic is the unit under test


def test_bundled_recipe_is_the_english_planning_film() -> None:
    root = Path(__file__).resolve().parents[3]

    recipe = load_recipe(root / "docs/demos/keep-the-plot-honest.json")

    assert recipe.id == "keep-the-plot-honest"
    assert recipe.title == "Keep the plot honest"
    assert recipe.demo == "dead-signal"
    assert recipe.locale == "en"
    assert recipe.packages == ("plot_planning",)
    assert recipe.setup is False
    assert recipe.output == Path("assets/video/keep-the-plot-honest.mp4")
    assert recipe.outro is not None
    assert recipe.outro.title == "Gaps show before you write."


def test_planning_copy_is_the_approved_english_film() -> None:
    assert tuple(COPY) == CHAPTER_IDS
    assert COPY["storyboard"] == (
        "Your chapters as cards",
        "Seven chapters in the stages of the structure you chose.",
    )
    assert COPY["remap"] == (
        "Switch the structure",
        "Pick another structure: Narrare remaps every chapter.",
    )
    assert COPY["scene_add"] == (
        "Add two scenes",
        "Add two scenes to chapter 1's drill-in.",
    )
    assert COPY["scene_write"] == (
        "Plan a scene",
        "Conflict and resolution, typed before the first word.",
    )
    assert COPY["causality"] == (
        "The chain shows the gap",
        "Scenes without conflict or resolution show as idling.",
    )
    assert all(len(title) <= 32 and len(caption) <= 90 for title, caption in COPY.values())


def _capture_plot_planning(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Drive the package's real script against the shared fake browser."""
    clock, page = fake_page()
    api = FakeAPI()
    holds: list[float] = []

    class SpyRecorder(Recorder):
        def hold(self, seconds: float) -> None:
            holds.append(seconds)
            super().hold(seconds)

    page.counts.update(
        {
            "storyboard-card": 7,
            "storyboard-stage": 3,
            "storyboard-stage:nth=0:article": 2,
            "storyboard-stage:nth=1:article": 3,
            "storyboard-stage:nth=2:article": 2,
        }
    )
    page.visible.update({"storyboard-page", "storyboard-card:has-text=Ghost in the Machine"})
    page.visible_delays["causality-page"] = NAVIGATION_SETTLE_SECONDS
    page.visible_delays["dialog"] = 0.3
    page.boxes.update(
        {
            "storyboard-stage:..": GRID_BOX,
            "drill-in": DOCK_BOX,
            "dialog": DIALOG_BOX,
            "causality-chain": CHAIN_BOX,
            "causality-scene:nth=0": SCENE_BOXES[0],
            "causality-scene:nth=1": SCENE_BOXES[1],
            "causality-planned-only:nth=0:xpath=ancestor::article[1]": SCENE_BOXES[0],
            "causality-planned-only:nth=1:xpath=ancestor::article[1]": SCENE_BOXES[1],
            "text:Checking for idling": IDLING_BOX,
        }
    )

    def react_to_click(key: str) -> None:
        if key == "storyboard-structure-switcher:button:Hero's Journey (12 Stages)":
            page.visible.add("storyboard-remap-notice")
        elif key == "storyboard-remap-notice:button:Apply remap":
            page.texts["dialog"] = "Change the structure"
        elif key == "dialog:button:Apply":
            page.visible.discard("dialog")
            page.counts["dialog"] = 0
        elif key == "storyboard-card:has-text=Ghost in the Machine:text:Ghost in the Machine":
            page.visible.add("drill-in")
        elif key == "drill-in:button:Add a scene to chapter 1":
            page.counts["drill-in-scene"] = page.counts.get("drill-in-scene", 0) + 1
        elif key == "drill-in-scene:first:button:Edit the scene":
            pass
        elif key == "dialog:button:Save changes":
            page.visible.discard("dialog")
            page.counts["dialog"] = 0
        elif key == "drill-in:button:Save scenes":
            page.texts["drill-in"] = RESOLUTION
        elif key == "storyboard-causality-door":
            page.texts["causality-chain"] = (
                "7 chapters · 2 scenes in total · Causal thread: 1 open gap"
            )
            page.counts["causality-scene"] = 2
            page.counts["causality-planned-only"] = 2
            page.texts["causality-link"] = "Forces"

    page.on_click = react_to_click

    monkeypatch.setattr(plot_planning, "Recorder", partial(SpyRecorder, clock=clock.monotonic))
    monkeypatch.setattr(plot_planning, "expect", fake_expect)
    monkeypatch.setattr(recorder_module, "expect", fake_expect)

    clip = plot_planning.capture(cast("Page", page), cast("httpx.Client", api), "novel", "en")
    return SimpleNamespace(page=page, api=api, clip=clip, holds=holds)


def test_capture_walks_the_real_planning_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture_plot_planning(monkeypatch)
    page = captured.page
    api = captured.api
    clip = captured.clip
    chapters = {chapter.id: chapter for chapter in clip.chapters}

    assert clip.id == "plot_planning"
    assert clip.src == "captures/plot_planning.webm"
    assert clip.suggestions == ()
    assert [(chapter.id, chapter.title, chapter.caption) for chapter in clip.chapters] == [
        (identifier, *COPY[identifier]) for identifier in CHAPTER_IDS
    ]
    assert all(
        left.end == right.start
        for left, right in zip(clip.chapters, clip.chapters[1:], strict=False)
    )
    assert clip.chapters[0].start == 0.0
    assert clip.chapters[-1].end == pytest.approx(clip.duration)
    assert captured.holds == [0.3, 3.2, 0.5, 0.5, 3.0]

    for identifier, minimum in {
        "storyboard": 3.1,
        "remap": 2.9,
        "scene_add": 2.2,
        "scene_write": 5.5,
        "causality": 3.0,
    }.items():
        chapter = chapters[identifier]
        freeze_from = chapter.freeze_from
        assert freeze_from is not None
        assert freeze_from - chapter.start >= minimum - 1e-9

    # The storyboard keeps the whole stage grid clear and never opens the drill-in
    # with the pointer that only rests on chapter 1.
    assert chapters["storyboard"].focus is None
    assert chapters["storyboard"].keep_clear == _normalized(GRID_BOX)
    assert chapters["storyboard"].camera == "ease"
    assert any(
        event[0] == "mouse-move" and (event[1], event[2]) == (200.0, 120.0) for event in page.events
    )
    # The remap keeps clear of the dialog it unmounts on confirm.
    assert chapters["remap"].focus is None
    assert chapters["remap"].keep_clear == _normalized(DIALOG_BOX)
    # Adding and writing the scenes frame the same drill-in dock, on the same page.
    assert chapters["scene_add"].focus == _normalized(DOCK_BOX)
    assert chapters["scene_write"].focus == _normalized(DOCK_BOX)
    assert chapters["scene_add"].camera == "ease"
    assert chapters["scene_write"].camera == "ease"
    # The causality chapter is the owner-authorised 1.23x crop: the gap chip and
    # the first chapter's two scenes, including the positional link between them.
    strip = _union([CHAIN_BOX, *SCENE_BOXES])
    assert chapters["causality"].focus == strip
    assert chapters["causality"].keep_clear == _union([CHAIN_BOX, *SCENE_BOXES, IDLING_BOX])
    assert chapters["causality"].zoom == CAUSALITY_ZOOM
    assert chapters["causality"].camera == "cut"

    assert not any(event[0] == "fill" for event in page.events)
    assert [(event[1], event[2]) for event in page.events if event[0] == "type"] == [
        ("dialog:label:Conflict", (CONFLICT, 45)),
        ("dialog:label:Resolution", (RESOLUTION, 45)),
    ]
    assert page.texts["drill-in"] == RESOLUTION
    assert api.calls == []
    recipe = Recipe(
        id="keep-the-plot-honest",
        title="Keep the plot honest",
        demo="dead-signal",
        locale="en",
        packages=("plot_planning",),
        output=Path("assets/video/keep-the-plot-honest.mp4"),
    )
    props = build_video_props(recipe, (clip,))
    for chapter in props.clips[0].chapters:
        assert chapter.hold_frames <= min(90, chapter.live_frames)
    assert props.total_frames <= 45 * 30
    assert [cast("int", event[2]) for event in page.events if event[0] == "screenshot"] == []
