"""Localized copy for the reusable entity-interview capture package."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from scripts.demo_video.focus import focus_for_locator
from scripts.demo_video.packages import entity_interview
from scripts.demo_video.packages.entity_interview import (
    CaptureError,
    _one,  # pyright: ignore[reportPrivateUsage]  the postcondition read is the unit under test
    ensure_demo_entities,
    interview_copy,
)
from scripts.demo_video_manifest import (
    CAPTURE_HEIGHT,
    CAPTURE_SCALE,
    CAPTURE_WIDTH,
    Recipe,
    build_video_props,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Locator, Page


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


def test_chapter_clock_precondition_names_the_entity_package() -> None:
    # The closure path is unreachable from capture(): chapter_started is set
    # before the first elapsed() read, so the guard is pinned at its smallest
    # seam — the module-level check the closure delegates to.
    with pytest.raises(CaptureError, match="entity_interview chapter timing started"):
        entity_interview._chapter_elapsed(None)  # pyright: ignore[reportPrivateUsage]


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

    assert tuple(chapters) == ("graph", "start", "answers", "review", "handover", "saved")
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


def test_saved_chapter_starts_after_the_dossier_is_visible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Clock:
        value = 0.0

        def monotonic(self) -> float:
            return self.value

        def advance(self, seconds: float) -> None:
            self.value += seconds

    class Response:
        def __init__(self, data: object) -> None:
            self.data = data

        def raise_for_status(self) -> None:
            pass

        def json(self) -> object:
            return self.data

    class API:
        saved = False

        def get(self, path: str) -> Response:
            if path.endswith("/entities"):
                rows: list[dict[str, object]] = [{"id": "maya", "name": "Dr. Maya Chen"}]
                if self.saved:
                    rows.append(
                        {
                            "id": "relay",
                            "name": "Resonance Transponder LC-89",
                            "type": "object",
                            "content": "A relay that responds to the station's pressure curve.",
                            "aliases": [],
                            "tags": [],
                        }
                    )
                return Response(rows)
            if path.endswith("/relations"):
                return Response(
                    [
                        {
                            "id": "relation",
                            "from_entity_id": "relay",
                            "to_entity_id": "maya",
                            "relation_type": "connected to",
                            "note": None,
                        }
                    ]
                )
            raise AssertionError(f"unexpected API read {path}")

    class FakeLocator:
        def __init__(self, page: FakePage, key: str) -> None:
            self.page = page
            self.key = key

        @property
        def first(self) -> FakeLocator:
            return self

        def locator(self, selector: str) -> FakeLocator:
            if selector == "textarea":
                return FakeLocator(self.page, f"{self.key}:textarea")
            if selector == "#dossier-relations":
                return FakeLocator(self.page, "dossier-relations")
            raise AssertionError(f"unexpected locator {selector}")

        def get_by_test_id(self, key: str) -> FakeLocator:
            return FakeLocator(self.page, key)

        def scroll_into_view_if_needed(self) -> None:
            pass

        def bounding_box(self) -> None:
            return None

        def fill(self, text: str) -> None:
            assert text

        def click(self) -> None:
            self.page.events.append(("click", self.key, self.page.clock.value))
            if self.key == "entity-create-save":
                self.page.api.saved = True
                self.page.visible.discard("entity-create-dialog")
                self.page.clock.advance(0.001)

        def evaluate(self, script: str) -> None:
            assert script

    class FakeExpectation:
        def __init__(self, locator: FakeLocator, negated: bool = False) -> None:
            self.locator = locator
            self.negated = negated

        @property
        def not_(self) -> FakeExpectation:
            return FakeExpectation(self.locator, not self.negated)

        def to_be_visible(self) -> None:
            visible = self.locator.key in self.locator.page.visible
            if self.negated:
                assert not visible
                return
            if self.locator.key == "entity-dossier":
                assert self.locator.page.api.saved
            self.locator.page.visible.add(self.locator.key)
            self.locator.page.events.append(
                ("visible", self.locator.key, self.locator.page.clock.value)
            )

        def not_to_be_visible(self) -> None:
            assert self.locator.key not in self.locator.page.visible

        def to_contain_text(self, text: str) -> None:
            assert not self.negated
            assert text

        def to_have_value(self, value: str) -> None:
            assert not self.negated
            assert value

        def to_be_enabled(self) -> None:
            assert not self.negated
            self.locator.page.enabled.add(self.locator.key)

    class FakePage:
        def __init__(self, clock: Clock, api: API) -> None:
            self.clock = clock
            self.api = api
            self.events: list[tuple[str, str, float]] = []
            self.visible: set[str] = set()
            self.enabled: set[str] = set()

        def get_by_test_id(self, key: str) -> FakeLocator:
            return FakeLocator(self, key)

        def goto(self, url: str) -> None:
            assert url.endswith("/knowledge/graph")

        def wait_for_timeout(self, milliseconds: int) -> None:
            self.clock.advance(milliseconds / 1000)

    clock = Clock()
    api = API()
    page = FakePage(clock, api)

    def fake_expect(locator: FakeLocator) -> FakeExpectation:
        return FakeExpectation(locator)

    monkeypatch.setattr(entity_interview.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(entity_interview, "expect", fake_expect)

    clip = entity_interview.capture(cast("Page", page), cast("httpx.Client", api), "novel", "en")
    chapters = {chapter.id: chapter for chapter in clip.chapters}
    saved_start = 0.3 + chapters["saved"].start
    save_click = next(
        timestamp
        for event, key, timestamp in page.events
        if event == "click" and key == "entity-create-save"
    )
    dossier_visible = next(
        timestamp
        for event, key, timestamp in page.events
        if event == "visible" and key == "entity-dossier"
    )

    assert chapters["handover"].end == chapters["saved"].start
    assert save_click < saved_start
    assert dossier_visible <= saved_start
    for identifier, minimum in {
        "graph": 2.8,
        "review": 3.0,
        "handover": 2.5,
        "saved": 3.2,
    }.items():
        chapter = chapters[identifier]
        assert chapter.end - chapter.start >= minimum - 1e-9
    recipe = Recipe(
        id="demo",
        title="Demo",
        subtitle="A demo.",
        demo="dead-signal",
        locale="en",
        packages=("entity_interview",),
        output=Path("demo.mp4"),
    )
    build_video_props(recipe, (clip,))
