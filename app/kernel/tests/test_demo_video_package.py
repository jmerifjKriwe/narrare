"""Contracts for the reusable entity-interview capture package."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from app.kernel.tests.demo_video_fakes import FakeAPI, fake_expect, fake_page
from scripts.demo_video import focus as focus_module
from scripts.demo_video import recorder as recorder_module
from scripts.demo_video.focus import focus_for_locator
from scripts.demo_video.packages import entity_interview
from scripts.demo_video.packages.entity_interview import (
    ANSWERS,
    DESCRIPTION,
    NAME,
    RELATION_TARGET,
    THINKING,
    CaptureError,
    _one,  # pyright: ignore[reportPrivateUsage]  the postcondition read is the unit under test
    _union_focus,  # pyright: ignore[reportPrivateUsage]  the focus measurement is the unit under test
    ensure_demo_entities,
    interview_copy,
)
from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import (
    CAPTION_MAX_CHARS,
    CAPTURE_HEIGHT,
    CAPTURE_SCALE,
    CAPTURE_WIDTH,
    TITLE_MAX_CHARS,
    EntitySuggestion,
    Focus,
    Recipe,
    build_video_props,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Locator, Page

    from app.kernel.tests.demo_video_fakes import FakeLocator


CHAPTER_IDS = ("graph", "start", "name", "complete", "review", "saved")
UI_THINKING = {
    "de": "Der Assistent überlegt ...",
    "en": THINKING,
    "fr": "L'assistant réfléchit ...",
}
# The composer's textarea, keyed the way the fake page addresses a descendant.
COMPOSER = "entity-interview-composer:textarea"
# The product takes a moment to render the saved dossier; the wait sits after the
# save click, so the save latency opens the navigation gap before the payoff.
DOSSIER_SETTLE_SECONDS = 0.7
# The interview panel renders after the graph click, inside the start chapter.
PANEL_SETTLE_SECONDS = 0.3
# A read-back this slow would read as navigation if its latency sat between two chapters.
READ_BACK_SECONDS = 0.7
MAYA: dict[str, object] = {"id": "maya", "name": RELATION_TARGET}
# The interview panel is the tall aside that carries the proposal, transcript and
# composer; the proposal card inside it is only a slice of that panel.
PANEL_BOX = {"x": 900.0, "y": 60.0, "width": 380.0, "height": 660.0}
PROPOSAL_BOX = {"x": 916.0, "y": 180.0, "width": 348.0, "height": 260.0}
# The imported graph's one-hop cluster around Dr. Maya Chen, whatever the layout
# puts them: the package measures the node cards, never a hard-coded rectangle.
CLUSTER_BOXES = {
    "ARIA (Autonomous Response and Intelligence Algorithm)": {
        "x": 180.0,
        "y": 120.0,
        "width": 220.0,
        "height": 70.0,
    },
    "Director Kavic": {"x": 470.0, "y": 90.0, "width": 220.0, "height": 70.0},
    "Dr. Lila Chen": {"x": 180.0, "y": 360.0, "width": 220.0, "height": 70.0},
    "Nevada Tiefraumarray": {"x": 700.0, "y": 300.0, "width": 220.0, "height": 70.0},
}
RELAY: dict[str, object] = {
    "id": "relay",
    "name": NAME,
    "type": "object",
    "content": DESCRIPTION,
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
DIALOG_BOX = {"x": 100.0, "y": 100.0, "width": 200.0, "height": 40.0}
DOSSIER_BOX = {"x": 760.0, "y": 80.0, "width": 420.0, "height": 600.0}


def _node_key(name: str) -> str:
    # The package addresses a node card by the exact name span inside it, never by
    # substring: other cards' content snippets name Director Kavic in prose.
    return f"graph-node:has=text:{name}"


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


def test_shared_union_focus_clamps_the_measured_union_to_the_capture_frame() -> None:
    focus = focus_module.union_focus(
        [
            {"x": -100.0, "y": -50.0, "width": 600.0, "height": 400.0},
            {"x": 900.0, "y": 500.0, "width": 500.0, "height": 400.0},
        ]
    )

    assert focus == Focus(x=0.0, y=0.0, width=1.0, height=1.0)


def test_shared_union_focus_reports_zero_area_as_no_focus() -> None:
    focus = focus_module.union_focus([{"x": 760.0, "y": 80.0, "width": 0.0, "height": 600.0}])

    assert focus is None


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


@pytest.mark.parametrize(
    ("boxes", "message"),
    [
        pytest.param(
            [None, DOSSIER_BOX],
            "a lore-graph node the capture frames is not on the page",
            id="missing-measurement",
        ),
        pytest.param(
            [
                {"x": 760.0, "y": 80.0, "width": 0.0, "height": 600.0},
                {"x": 760.0, "y": 100.0, "width": 0.0, "height": 400.0},
            ],
            "the framed lore-graph nodes have no visible area",
            id="empty-measurement",
        ),
    ],
)
def test_union_focus_keeps_the_lore_graph_measurement_diagnostic(
    boxes: list[dict[str, float] | None], message: str
) -> None:
    class BoxLocator:
        def __init__(self, box: dict[str, float] | None) -> None:
            self.box = box

        def bounding_box(self) -> dict[str, float] | None:
            return self.box

    locators = [cast("Locator", BoxLocator(box)) for box in boxes]

    with pytest.raises(CaptureError, match=message):
        _union_focus(locators)


def test_one_returns_the_first_row_matching_the_postcondition() -> None:
    rows = [{"name": RELATION_TARGET}, {"name": NAME}]

    found = _one(rows, lambda row: row["name"] == NAME, "not found")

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
    rows = [{"id": "maya", "name": RELATION_TARGET}, {"id": "relay", "name": NAME}]

    with pytest.raises(CaptureError, match="already exists"):
        ensure_demo_entities(rows)


def test_interview_copy_is_the_approved_english_film() -> None:
    copy = interview_copy("en")

    assert tuple(copy) == CHAPTER_IDS
    assert copy["graph"] == (
        "The lore graph of your novel",
        "Dead Signal's people, places and systems, connected.",
    )
    assert copy["start"] == (
        "Start a new entity",
        "New entity, type Object: the assistant takes it from there.",
    )
    assert copy["name"] == (
        "Name the object",
        "Type its name; the assistant asks its purpose.",
    )
    assert copy["complete"] == (
        "Complete the proposal",
        "Purpose and owner follow; the proposal fills in.",
    )
    assert copy["review"] == (
        "A proposal, not canon yet",
        "Save opens the prefilled form. Nothing is stored until you confirm.",
    )
    assert copy["saved"] == (
        "It joins the lore graph",
        "The new object, linked to Dr. Maya Chen.",
    )


def test_interview_copy_keeps_the_german_and_french_ui_copies() -> None:
    for locale in ("de", "fr"):
        copy = interview_copy(locale)
        assert tuple(copy) == CHAPTER_IDS
        assert all(title and caption for title, caption in copy.values())
    assert interview_copy("de")["graph"] == (
        "Der Lore-Graph des Romans",
        "Dead Signals Figuren, Orte und Systeme, verbunden.",
    )
    assert interview_copy("de")["start"] == (
        "Eine neue Entität anlegen",
        "Neue Entität, Typ Objekt: Der Assistent führt weiter.",
    )
    assert interview_copy("de")["name"] == (
        "Das Objekt benennen",
        "Name eintippen; der Assistent fragt nach seiner Funktion.",
    )
    assert interview_copy("de")["complete"] == (
        "Vorschlag vervollständigen",
        "Zweck und Besitzer folgen; der Vorschlag füllt sich.",
    )
    assert interview_copy("de")["review"] == (
        "Ein Vorschlag, kein Kanon",
        "Speichern öffnet das vorausgefüllte Formular. Nichts wird vorher gespeichert.",
    )
    assert interview_copy("de")["saved"] == (
        "Sie wird Teil des Lore-Graph",
        "Das neue Objekt, verknüpft mit Dr. Maya Chen.",
    )
    assert interview_copy("fr")["graph"] == (
        "Le graphe du lore de votre roman",
        "Les personnages, lieux et systèmes de Dead Signal, reliés.",
    )
    assert interview_copy("fr")["start"] == (
        "Créer une nouvelle entité",
        "Nouvelle entité, type Objet : l'assistant prend le relais.",
    )
    assert interview_copy("fr")["name"] == (
        "Nommer l'objet",
        "Tapez son nom ; l'assistant demande à quoi il sert.",
    )
    assert interview_copy("fr")["complete"] == (
        "Compléter la proposition",
        "Destination et propriétaire suivent ; la proposition se remplit.",
    )
    assert interview_copy("fr")["review"] == (
        "Une proposition, pas le canon",
        "Enregistrer ouvre le formulaire prérempli. Rien n'est stocké avant votre accord.",
    )
    assert interview_copy("fr")["saved"] == (
        "Elle rejoint le graphe du lore",
        "Le nouvel objet, relié à Dr. Maya Chen.",
    )


def test_interview_copy_fits_the_renderer_limits_in_every_locale() -> None:
    for locale in ("de", "en", "fr"):
        assert all(
            len(title) <= TITLE_MAX_CHARS and len(caption) <= CAPTION_MAX_CHARS
            for title, caption in interview_copy(locale).values()
        )


@pytest.mark.parametrize("locale", ("de", "fr"))
def test_localized_capture_waits_for_the_ui_locales_thinking_text(
    monkeypatch: pytest.MonkeyPatch,
    locale: str,
) -> None:
    captured = _capture_entity_interview(monkeypatch, locale=locale)
    reads = [
        cast("tuple[str, object]", event[1:3])
        for event in captured.page.events
        if event[0] == "text"
    ]

    assert reads.count(("entity-interview-transcript", UI_THINKING[locale])) == len(ANSWERS)
    assert ("entity-interview-transcript", UI_THINKING["en"]) not in reads


def _capture_entity_interview(
    monkeypatch: pytest.MonkeyPatch,
    *,
    locale: str = "en",
    dossier_box: dict[str, float] | None = DOSSIER_BOX,
) -> SimpleNamespace:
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
    page.boxes["entity-create-dialog"] = DIALOG_BOX
    page.boxes["entity-dossier"] = dossier_box
    for name, box in CLUSTER_BOXES.items():
        page.boxes[_node_key(name)] = box
    page.visible_delays["entity-interview"] = PANEL_SETTLE_SECONDS
    page.visible_delays["entity-dossier"] = DOSSIER_SETTLE_SECONDS
    page.visible.update({"graph-page", "graph-node:first", "entity-interview-save"})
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
            sent = page.values[COMPOSER]
            update, reply = next(
                (update, reply) for answer, update, reply in ANSWERS if answer == sent
            )
            page.values[COMPOSER] = ""
            page.texts["entity-interview-transcript"] = (
                page.texts.get("entity-interview-transcript", "")
                + f"\n{UI_THINKING[locale]}\n{reply}"
            ).strip()
            proposal_lines.append(update)
            page.texts["entity-interview-proposal"] = "\n".join(proposal_lines)
        elif key == "entity-interview-save":
            page.visible.add("entity-create-dialog")
            page.values["entity-create-name"] = NAME
            page.values["entity-create-relation-0-entity"] = RELATION_TARGET
        elif key == "entity-create-save":
            state["saved"] = True
            page.texts["entity-dossier"] = f"{NAME}\n{DESCRIPTION}\n{RELATION_TARGET}"
            # Saving closes the dialog before the chapter can measure its focus: only
            # the leaving click's pre-click snapshot can keep the review's rectangle.
            page.visible.discard("entity-create-dialog")
            page.boxes["entity-create-dialog"] = None

    page.on_click = react_to_click

    # The recorder owns the clock, so the package gets the fake one at construction.
    monkeypatch.setattr(entity_interview, "Recorder", partial(SpyRecorder, clock=clock.monotonic))
    monkeypatch.setattr(entity_interview, "expect", fake_expect)
    monkeypatch.setattr(recorder_module, "expect", fake_expect)

    clip = entity_interview.capture(cast("Page", page), cast("httpx.Client", api), "novel", locale)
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


@pytest.mark.parametrize(
    ("dossier_box", "message"),
    [
        pytest.param(
            None,
            "an entity dossier the capture frames is not on the page",
            id="missing-measurement",
        ),
        pytest.param(
            {"x": 760.0, "y": 80.0, "width": 0.0, "height": 600.0},
            "the framed entity dossier has no visible area",
            id="empty-measurement",
        ),
    ],
)
def test_capture_names_the_dossier_when_focus_measurement_fails(
    monkeypatch: pytest.MonkeyPatch,
    dossier_box: dict[str, float] | None,
    message: str,
) -> None:
    with pytest.raises(CaptureError, match=message):
        _capture_entity_interview(monkeypatch, dossier_box=dossier_box)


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
        (identifier, *copy[identifier]) for identifier in CHAPTER_IDS
    ]
    assert all(
        left.end == right.start
        for left, right in zip(clip.chapters, clip.chapters[1:], strict=False)
    )
    assert clip.chapters[-1].end == pytest.approx(clip.duration)
    assert clip.chapters[0].start == 0.0
    assert clip.trim_before == pytest.approx(0.3)
    for identifier, minimum in {
        "graph": 3.1,
        "start": 3.0,
        "name": 3.8,
        "complete": 5.8,
        "review": 3.5,
        "saved": 2.5,
    }.items():
        chapter = chapters[identifier]
        freeze_from = chapter.freeze_from
        assert freeze_from is not None
        assert freeze_from - chapter.start >= minimum - 1e-9

    # The graph chapter eases from the full frame onto the one-hop cluster, and its
    # caption keeps clear of the same union.
    cluster_focus = _union(list(CLUSTER_BOXES.values()))
    assert chapters["graph"].camera == "ease"
    assert chapters["graph"].focus == cluster_focus
    assert chapters["graph"].keep_clear == cluster_focus
    assert all(
        left.start < right.start
        for left, right in zip(clip.chapters, clip.chapters[1:], strict=False)
    )
    # The start chapter opens on the graph itself: the New entity click is the
    # filmed operation, and the panel's render delay is charged inside it.
    graph_close = clip.trim_before + cast("float", chapters["graph"].freeze_from)
    start_start = clip.trim_before + chapters["start"].start
    assert start_start == pytest.approx(graph_close)
    assert chapters["start"].camera == "ease"
    assert chapters["start"].focus is None
    assert chapters["start"].keep_clear == focus_for_locator(
        cast("Locator", page.get_by_test_id("entity-interview"))
    )
    click_times = {
        cast("str", event[1]): cast("float", event[2])
        for event in page.events
        if event[0] == "click"
    }
    panel_visible = next(
        cast("float", event[2])
        for event in page.events
        if event[0] == "visible" and event[1] == "entity-interview"
    )
    assert click_times["graph-new-entity"] < panel_visible
    assert panel_visible - click_times["graph-new-entity"] == pytest.approx(PANEL_SETTLE_SECONDS)

    # The saved payoff is the dossier itself: it stays open, ready and framed with
    # the full description and relation visible.
    dossier = page.get_by_test_id("entity-dossier")
    saved_focus = focus_for_locator(cast("Locator", dossier))
    assert chapters["saved"].focus == saved_focus
    assert chapters["saved"].keep_clear == saved_focus
    assert "entity-dossier" in page.visible
    assert any(
        event[0] == "text" and event[1] == "entity-dossier" and event[2] == DESCRIPTION
        for event in page.events
    )
    saved_start = clip.trim_before + chapters["saved"].start
    visible_before_saved = [
        event[1]
        for event in page.events
        if event[0] == "visible" and cast("float", event[2]) <= saved_start
    ]
    assert visible_before_saved[-1] == "entity-dossier"
    assert chapters["saved"].camera == "cut"

    # The review is full-frame and keeps clear of the prefilled form; the form's
    # rectangle is the leaving click's pre-click snapshot, because the save closes it.
    assert chapters["review"].focus is None
    assert chapters["review"].keep_clear == _normalized(DIALOG_BOX)
    # Both answer beats frame the whole panel, on the same page, so the camera eases.
    panel_focus = focus_for_locator(cast("Locator", page.get_by_test_id("entity-interview")))
    assert chapters["name"].focus == panel_focus
    assert chapters["complete"].focus == panel_focus
    assert chapters["name"].camera == "ease"
    assert chapters["complete"].camera == "ease"

    # The only leaving click is the form's save; every other click stays on screen.
    assert captured.clicks == [
        ("graph-new-entity", False),
        ("entity-interview-type-object", False),
        ("entity-interview-start", False),
        ("entity-interview-composer:textarea", False),
        ("entity-interview-send", False),
        ("entity-interview-composer:textarea", False),
        ("entity-interview-send", False),
        ("entity-interview-composer:textarea", False),
        ("entity-interview-send", False),
        ("entity-interview-save", False),
        ("entity-create-save", True),
    ]
    assert captured.holds == [0.3, 3.8, 0.8, 1.2, 0.8, 0.5, 3.75, 4.0]
    assert [(marker.chapter_id, marker.edge, marker.min_live) for marker in clip.paint_markers] == [
        ("review", "outgoing", 3.5)
    ]
    assert clip.paint_markers[0].crop == (138, 138, 462, 222)

    # The New entity click happens inside the start chapter, before Object and Start.
    assert [event[1] for event in page.events if event[0] == "click"] == [
        "graph-new-entity",
        "entity-interview-type-object",
        "entity-interview-start",
        "entity-interview-composer:textarea",
        "entity-interview-send",
        "entity-interview-composer:textarea",
        "entity-interview-send",
        "entity-interview-composer:textarea",
        "entity-interview-send",
        "entity-interview-save",
        "entity-create-save",
    ]

    # The three natural sentences are typed at the recording's pace; nothing fills.
    assert [(event[1], event[2]) for event in page.events if event[0] == "type"] == [
        (COMPOSER, (answer, 45)) for answer, _update, _reply in ANSWERS
    ]
    assert not any(event[0] == "fill" for event in page.events)
    # The thinking state is read before the proposal updates, for every answer.
    reads = [cast("tuple[str, object]", event[1:3]) for event in page.events if event[0] == "text"]
    for _answer, update, reply in ANSWERS:
        thinking_at = reads.index(("entity-interview-transcript", THINKING))
        proposal_at = reads.index(("entity-interview-proposal", update))
        assert thinking_at < proposal_at
        assert ("entity-interview-transcript", reply) in reads
        reads = reads[proposal_at + 1 :]

    # The newest exchange is scrolled into the transcript's viewport after each reply.
    assert (
        sum(
            1
            for event in page.events
            if event[0] == "evaluate"
            and event[1] == "entity-interview-transcript"
            and "scrollHeight" in cast("str", event[2])
        )
        >= 4
    )

    # The prefilled form's two fields, in order, and the dossier's own proof.
    assert [
        event[:-1]
        for event in page.events
        if event[0] == "value" and cast("str", event[1]).startswith("entity-create")
    ] == [
        ("value", "entity-create-name", NAME),
        ("value", "entity-create-relation-0-entity", RELATION_TARGET),
    ]
    assert clip.suggestions == (
        EntitySuggestion(
            name=NAME,
            entity_type="object",
            content=DESCRIPTION,
            aliases=(),
            tags=(),
            relation_target=RELATION_TARGET,
            relation_type="connected to",
        ),
    )
    assert api.calls == [
        "/api/knowledge/novels/novel/entities",
        "/api/knowledge/novels/novel/entities",
        "/api/knowledge/novels/novel/relations",
    ]
    assert captured.state["saved"] is True
    # The read-back starts exactly at the saved chapter's last live frame.
    saved_end = clip.trim_before + cast("float", chapters["saved"].freeze_from)
    assert captured.readbacks == [pytest.approx(saved_end)]
    assert captured.readback_returns[0] == pytest.approx(saved_end + READ_BACK_SECONDS)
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
    assert build_video_props(recipe, (clip,)).total_frames <= 45 * 30


def test_answer_beats_frame_the_panel_that_holds_the_composer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both answer beats show the whole panel, not only the proposal card."""
    captured = _capture_entity_interview(monkeypatch)
    chapters = {chapter.id: chapter for chapter in captured.clip.chapters}
    panel = captured.page.get_by_test_id("entity-interview")
    for focus in (chapters["name"].focus, chapters["complete"].focus):
        assert focus is not None
        assert focus == focus_for_locator(cast("Locator", panel))
        assert (focus.width, focus.height) == pytest.approx(
            (PANEL_BOX["width"] / CAPTURE_WIDTH, PANEL_BOX["height"] / CAPTURE_HEIGHT)
        )
        # The proposal card is only a slice of the panel: focusing it crops the composer
        # and the Send row out of the film.
        assert (focus.width, focus.height) != pytest.approx(
            (PROPOSAL_BOX["width"] / CAPTURE_WIDTH, PROPOSAL_BOX["height"] / CAPTURE_HEIGHT)
        )
