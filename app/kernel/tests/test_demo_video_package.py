"""Contracts for the reusable entity-interview capture package."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from app.kernel.tests.demo_video_fakes import FakeAPI, fake_expect, fake_page
from scripts.demo_video import recorder as recorder_module
from scripts.demo_video.focus import focus_for_locator
from scripts.demo_video.packages import entity_interview
from scripts.demo_video.packages.entity_interview import (
    CaptureError,
    _one,  # pyright: ignore[reportPrivateUsage]  the postcondition read is the unit under test
    ensure_demo_entities,
    interview_copy,
)
from scripts.demo_video.recorder import NAVIGATION_GAP_SECONDS, Recorder
from scripts.demo_video_manifest import (
    CAPTURE_HEIGHT,
    CAPTURE_SCALE,
    CAPTURE_WIDTH,
    EntitySuggestion,
    Recipe,
    build_video_props,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Locator, Page

    from app.kernel.tests.demo_video_fakes import FakeLocator


CHAPTER_IDS = ("graph", "start", "answers", "review", "handover", "saved")
# The composer's textarea, keyed the way the fake page addresses a descendant.
COMPOSER = "entity-interview-composer:textarea"
SAVED_CONTENT = "A relay that responds to the station's pressure curve."
# The product takes a moment to render the saved dossier; the wait sits inside the
# saved chapter, so the save latency cannot open a chapter gap.
DOSSIER_SETTLE_SECONDS = 0.7
# The interview panel renders after the graph click; the delay must stay short enough
# for the camera to ease into the next chapter.
PANEL_SETTLE_SECONDS = 0.3
# A read-back this slow would read as navigation if its latency sat between two chapters.
READ_BACK_SECONDS = 0.7
MAYA: dict[str, object] = {"id": "maya", "name": "Dr. Maya Chen"}
# The interview panel is the tall aside that carries the proposal, transcript and
# composer; the proposal card inside it is only a slice of that panel.
PANEL_BOX = {"x": 900.0, "y": 60.0, "width": 380.0, "height": 660.0}
PROPOSAL_BOX = {"x": 916.0, "y": 180.0, "width": 348.0, "height": 260.0}
RELAY: dict[str, object] = {
    "id": "relay",
    "name": "Resonance Transponder LC-89",
    "type": "object",
    "content": SAVED_CONTENT,
    "aliases": [],
    "tags": [],
}
RELATION: dict[str, object] = {
    "id": "relation",
    "from_entity_id": "relay",
    "to_entity_id": "maya",
    "relation_type": "connected to",
    "note": None,
}


def test_focus_normalizes_a_measured_box_against_the_css_viewport() -> None:
    class BoxLocator:
        def scroll_into_view_if_needed(self) -> None:
            pass

        def bounding_box(self) -> dict[str, float]:
            return {"x": 900, "y": 64, "width": 380, "height": 656}

    focus = focus_for_locator(cast("Locator", BoxLocator()))

    assert (CAPTURE_WIDTH, CAPTURE_HEIGHT, CAPTURE_SCALE) == (1280, 720, 1.5)
    assert focus is not None
    assert focus.x == pytest.approx(0.703125)
    assert focus.y == pytest.approx(0.0888888889)
    assert focus.width == pytest.approx(0.296875)
    assert focus.height == pytest.approx(0.9111111111)


def test_focus_can_use_an_explicit_scroll_position() -> None:
    class BoxLocator:
        scrolled = 0

        def scroll_into_view_if_needed(self) -> None:
            self.scrolled += 1

        def bounding_box(self) -> dict[str, float]:
            return {"x": 900, "y": 64, "width": 380, "height": 656}

    locator = BoxLocator()

    focus_for_locator(cast("Locator", locator), scroll=False)

    assert locator.scrolled == 0


def test_one_returns_the_first_row_matching_the_postcondition() -> None:
    rows = [{"name": "Dr. Maya Chen"}, {"name": "Resonance Transponder LC-89"}]

    found = _one(rows, lambda row: row["name"] == "Resonance Transponder LC-89", "not found")

    assert found == rows[1]


def test_one_names_a_missing_postcondition_row() -> None:
    # A missing saved entity or relation must read as a named capture failure,
    # never as a bare StopIteration from ``next(...)``.
    with pytest.raises(CaptureError, match=r"saved relation .* is missing"):
        _one(
            [{"from_entity_id": "relay", "to_entity_id": "other"}],
            lambda row: row["to_entity_id"] == "maya",
            "saved relation to Dr. Maya Chen is missing",
        )


def test_ensure_demo_entities_rejects_a_missing_relation_target() -> None:
    with pytest.raises(CaptureError, match="relation target"):
        ensure_demo_entities([])


def test_ensure_demo_entities_rejects_an_existing_new_entity_name() -> None:
    rows = [
        {"id": "maya", "name": "Dr. Maya Chen"},
        {"id": "relay", "name": "Resonance Transponder LC-89"},
    ]

    with pytest.raises(CaptureError, match="already exists"):
        ensure_demo_entities(rows)


def test_interview_copy_uses_english_input_and_captions() -> None:
    copy = interview_copy("en")

    assert copy["name_line"] == "Entity name: Resonance Transponder LC-89"
    assert copy["description_line"].startswith("Description: ")
    assert copy["relation_line"] == "Relation: Dr. Maya Chen | connected to"
    assert copy["chapters"]["graph"] == (
        "Open the lore graph",
        "Dead Signal already connects its characters, places, and systems.",
    )
    assert copy["chapters"]["saved"] == (
        "Save to the knowledge graph",
        "The relay and its relation to Dr. Maya Chen join Dead Signal.",
    )


def test_interview_copy_has_one_clear_continuous_narrative() -> None:
    chapters = interview_copy("en")["chapters"]

    assert tuple(chapters) == CHAPTER_IDS
    assert chapters["answers"][0] == "Build the proposal"
    assert chapters["saved"][0] == "Save to the knowledge graph"


def test_interview_copy_uses_french_input_and_captions() -> None:
    copy = interview_copy("fr")

    assert copy["name_line"] == "Nom : Resonance Transponder LC-89"
    assert copy["description_line"].startswith("Description : ")
    assert copy["relation_line"] == "Relation : Dr. Maya Chen | reliée à"
    assert copy["chapters"]["saved"] == (
        "Enregistrer dans le graphe",
        "Le nouveau relais et son lien avec Dr. Maya Chen font maintenant partie de Dead Signal.",
    )


def _capture_entity_interview(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Drive the package's real script against the shared fake browser and API."""
    state: dict[str, object] = {"saved": False}
    proposal_lines: list[str] = []
    readbacks: list[float] = []
    readback_returns: list[float] = []
    clock, page = fake_page()

    def entities_payload() -> list[dict[str, object]]:
        rows: list[dict[str, object]] = [MAYA]
        if state["saved"]:
            # The read-back begins at the saved chapter's last live frame; its latency
            # then falls in the never-shown tail after the chapter.
            readbacks.append(clock.value)
            clock.advance(READ_BACK_SECONDS)
            readback_returns.append(clock.value)
            rows.append(RELAY)
        return rows

    api = FakeAPI({"/entities": entities_payload, "/relations": [RELATION]})
    page.texts["entity-dossier"] = ""
    page.boxes["entity-interview"] = PANEL_BOX
    page.boxes["entity-interview-proposal"] = PROPOSAL_BOX
    # The graph chapter is full-frame and the caption talks about the canvas itself.
    page.boxes["graph-canvas"] = {"x": 0.0, "y": 0.0, "width": 1280.0, "height": 720.0}
    page.visible_delays["entity-interview"] = PANEL_SETTLE_SECONDS
    page.visible_delays["entity-dossier"] = DOSSIER_SETTLE_SECONDS
    # The graph, the review screen's transcript and its save button are already on
    # screen when the chapter that runs on them begins.
    page.visible.update({"graph-page", "entity-interview-transcript", "entity-interview-save"})
    clicks: list[tuple[str, bool]] = []
    holds: list[float] = []

    class SpyRecorder(Recorder):
        """Record each click's locator key and leaving flag before the real click."""

        def click(self, locator: Locator, *, leaves: bool = False) -> None:
            clicks.append((cast("FakeLocator", locator).key, leaves))
            super().click(locator, leaves=leaves)

        def hold(self, seconds: float) -> None:
            holds.append(seconds)
            super().hold(seconds)

    def react_to_click(key: str) -> None:
        if key == "entity-interview-send":
            proposal_lines.append(page.values[COMPOSER])
            page.texts["entity-interview-proposal"] = "\n".join(proposal_lines)
        elif key == "entity-interview-save":
            page.visible.add("entity-create-dialog")
            page.values["entity-create-name"] = entity_interview.NAME
            page.values["entity-create-relation-0-entity"] = entity_interview.RELATION_TARGET
        elif key == "entity-create-save":
            state["saved"] = True
            page.texts["entity-dossier"] = (
                f"{entity_interview.NAME}\n{entity_interview.RELATION_TARGET}"
            )
            # Saving closes the dialog before the chapter can measure its focus: only
            # the leaving click's pre-click snapshot can keep the handover's rectangle.
            page.visible.discard("entity-create-dialog")
            page.boxes["entity-create-dialog"] = None

    page.on_click = react_to_click

    # The recorder owns the clock, so the package gets the fake one at construction.
    monkeypatch.setattr(entity_interview, "Recorder", partial(SpyRecorder, clock=clock.monotonic))
    monkeypatch.setattr(entity_interview, "expect", fake_expect)
    monkeypatch.setattr(recorder_module, "expect", fake_expect)

    clip = entity_interview.capture(cast("Page", page), cast("httpx.Client", api), "novel", "en")
    return SimpleNamespace(
        page=page,
        api=api,
        state=state,
        readbacks=readbacks,
        readback_returns=readback_returns,
        clicks=clicks,
        holds=holds,
        clip=clip,
    )


def test_capture_records_the_interview_in_six_ordered_chapters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture_entity_interview(monkeypatch)
    page = captured.page
    api = captured.api
    clip = captured.clip
    copy = interview_copy("en")
    chapters = {chapter.id: chapter for chapter in clip.chapters}

    assert clip.id == "entity_interview"
    assert clip.src == "captures/entity_interview.webm"
    assert [(chapter.id, chapter.title, chapter.caption) for chapter in clip.chapters] == [
        (identifier, *copy["chapters"][identifier]) for identifier in CHAPTER_IDS
    ]
    assert all(
        left.end == right.start
        for left, right in zip(clip.chapters, clip.chapters[1:], strict=False)
    )
    assert clip.chapters[-1].end == pytest.approx(clip.duration)
    assert clip.chapters[0].start == 0.0
    assert clip.trim_before == pytest.approx(0.3)
    for identifier, minimum in {
        "graph": 3.8,
        "start": 3.4,
        "answers": 4.8,
        "review": 4.0,
        "handover": 3.6,
        "saved": 4.0,
    }.items():
        chapter = chapters[identifier]
        freeze_from = chapter.freeze_from
        assert freeze_from is not None
        assert freeze_from - chapter.start >= minimum - 1e-9

    graph_close = clip.trim_before + cast("float", chapters["graph"].freeze_from)
    start_start = clip.trim_before + chapters["start"].start
    # The panel's render delay is the whole gap between the graph and the interview:
    # it stays under the recorder's navigation threshold, so the camera eases in.
    assert start_start - graph_close == pytest.approx(PANEL_SETTLE_SECONDS)
    assert start_start - graph_close < NAVIGATION_GAP_SECONDS
    assert chapters["start"].camera == "ease"

    saved_start = clip.trim_before + chapters["saved"].start
    saved_freeze = chapters["saved"].freeze_from
    assert saved_freeze is not None
    saved_end = clip.trim_before + saved_freeze
    save_click = cast(
        "float",
        next(
            event[2]
            for event in page.events
            if event[0] == "click" and event[1] == "entity-create-save"
        ),
    )
    dossier_visible = cast(
        "float",
        next(
            event[2]
            for event in page.events
            if event[0] == "visible" and event[1] == "entity-dossier"
        ),
    )
    assert chapters["handover"].end == chapters["saved"].start
    # The leaving click closes the handover at the click itself; that frame is both the
    # handover's last live frame and the saved chapter's start. The dialog is frozen,
    # never the dossier the click opened.
    assert save_click == pytest.approx(saved_start)
    handover_freeze = chapters["handover"].freeze_from
    assert handover_freeze is not None
    assert save_click == pytest.approx(clip.trim_before + handover_freeze)
    assert chapters["handover"].end == pytest.approx(handover_freeze)
    # The dossier's render latency is charged inside the saved chapter, not in a gap,
    # and it then stays on screen for the chapter's whole 4.0 s hold.
    assert saved_start <= dossier_visible < saved_end
    assert saved_end - dossier_visible >= 4.0 - 1e-9
    # The model's own magnitude, pinned independently: shrinking the constant must not
    # weaken the model and this expectation together.
    assert pytest.approx(0.7) == READ_BACK_SECONDS
    # The read-back starts exactly at the saved chapter's last live frame, so the 0.7 s
    # latency the fake charges falls outside every chapter and none can be opened here.
    assert len(captured.readbacks) == 1
    # Clock 0.0 plus a recorder built before goto make this reading trim + freeze_from.
    assert captured.readbacks[0] == pytest.approx(saved_end)
    # The latency itself: the read returns READ_BACK_SECONDS after it started, so a
    # deleted advance would leave the read immediate and this assertion would fail.
    assert captured.readback_returns[0] == pytest.approx(saved_end + READ_BACK_SECONDS)
    # Every chapter follows the previous one without a navigation gap, so the camera
    # never cuts inside one continuous interview; review in particular eases in.
    assert [chapter.camera for chapter in clip.chapters] == ["ease"] * len(CHAPTER_IDS)
    assert chapters["review"].camera == "ease"
    # The graph chapter has no focus locator; every later chapter keeps one, including
    # the handover whose dialog the final save detaches.
    assert chapters["graph"].focus is None
    graph_clear = chapters["graph"].keep_clear
    assert graph_clear is not None
    assert (graph_clear.x, graph_clear.y, graph_clear.width, graph_clear.height) == (
        0.0,
        0.0,
        1.0,
        1.0,
    )
    assert all(
        chapter.focus is not None
        for identifier, chapter in chapters.items()
        if identifier != "graph"
    )

    # The only leaving click is the form's save; every other click stays on screen.
    assert captured.clicks == [
        ("entity-interview-type-object", False),
        ("entity-interview-start", False),
        ("entity-interview-send", False),
        ("entity-interview-send", False),
        ("entity-interview-send", False),
        ("entity-interview-save", False),
        ("entity-create-save", True),
    ]
    # The handover's leaving click adds 150 ms to its hold so its live does not shrink,
    # and its outgoing crop is the prefilled dialog frozen before the save navigation.
    assert captured.holds == [0.3, 3.8, 0.8, 1.2, 1.6, 1.6, 1.6, 4.0, 3.75, 4.0]
    assert [(marker.chapter_id, marker.edge, marker.min_live) for marker in clip.paint_markers] == [
        ("handover", "outgoing", 3.6)
    ]
    assert clip.paint_markers[0].crop == (138, 138, 462, 222)
    # The panel click is the page's own click in the never-shown tail, so the spy does
    # not record it; the recorder's filmed clicks follow in the same order.
    assert [event[1] for event in page.events if event[0] == "click"] == [
        "graph-new-entity",
        "entity-interview-type-object",
        "entity-interview-start",
        "entity-interview-send",
        "entity-interview-send",
        "entity-interview-send",
        "entity-interview-save",
        "entity-create-save",
    ]
    # Stage 1 still enters each answer whole; the hold before each send keeps the
    # answer on screen for 1.6 s inside the live chapter.
    fills = [event for event in page.events if event[0] == "fill"]
    sends = [
        cast("float", event[2])
        for event in page.events
        if event[0] == "click" and event[1] == "entity-interview-send"
    ]
    assert [(event[1], event[2]) for event in fills] == [
        (COMPOSER, copy["name_line"]),
        (COMPOSER, copy["description_line"]),
        (COMPOSER, copy["relation_line"]),
    ]
    for fill, send in zip(fills, sends, strict=True):
        assert send - cast("float", fill[3]) >= 1.6 - 1e-9
    assert not any(event[0] == "type" for event in page.events)
    # Every positive visibility expectation, in order: the graph, the panel and the
    # proposal, each chapter's ready screen, the prefilled dialog, and the dossier.
    assert [event[1] for event in page.events if event[0] == "visible"] == [
        "graph-page",
        "graph-node",
        "entity-interview",
        "entity-interview-proposal",
        "entity-interview-proposal",
        "entity-interview-transcript",
        "entity-interview-save",
        "entity-create-dialog",
        "graph-page",
        "entity-dossier",
        "entity-dossier:#dossier-relations",
    ]
    # The handover's two prefilled fields, in order.
    assert [event[:-1] for event in page.events if event[0] == "value"] == [
        ("value", "entity-create-name", "Resonance Transponder LC-89"),
        ("value", "entity-create-relation-0-entity", "Dr. Maya Chen"),
    ]
    assert clip.suggestions == (
        EntitySuggestion(
            name="Resonance Transponder LC-89",
            entity_type="object",
            content=SAVED_CONTENT,
            aliases=(),
            tags=(),
            relation_target="Dr. Maya Chen",
            relation_type="connected to",
        ),
    )
    assert api.calls == [
        "/api/knowledge/novels/novel/entities",
        "/api/knowledge/novels/novel/entities",
        "/api/knowledge/novels/novel/relations",
    ]
    assert captured.state["saved"] is True
    recipe = Recipe(
        id="demo",
        title="Demo",
        demo="dead-signal",
        locale="en",
        packages=("entity_interview",),
        output=Path("demo.mp4"),
    )
    placed = build_video_props(recipe, (clip,)).clips[0].chapters
    for chapter in placed:
        assert chapter.hold_frames <= min(90, chapter.live_frames)


def test_answers_chapter_frames_the_panel_that_holds_the_composer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The answers chapter shows the whole panel, not only the proposal card."""
    captured = _capture_entity_interview(monkeypatch)
    chapters = {chapter.id: chapter for chapter in captured.clip.chapters}
    focus = chapters["answers"].focus

    assert focus is not None
    panel = captured.page.get_by_test_id("entity-interview")
    assert focus == focus_for_locator(cast("Locator", panel))
    assert (focus.width, focus.height) == pytest.approx(
        (PANEL_BOX["width"] / CAPTURE_WIDTH, PANEL_BOX["height"] / CAPTURE_HEIGHT)
    )
    # The proposal card is only a slice of the panel: focusing it crops the composer
    # and the Send row out of the film.
    assert (focus.width, focus.height) != pytest.approx(
        (PROPOSAL_BOX["width"] / CAPTURE_WIDTH, PROPOSAL_BOX["height"] / CAPTURE_HEIGHT)
    )
