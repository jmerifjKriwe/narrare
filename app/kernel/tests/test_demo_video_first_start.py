"""Contracts for the reusable first-start setup capture package."""

from __future__ import annotations

import itertools
import json
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from app.kernel.tests.demo_video_fakes import (
    FAKE_ORIGIN,
    FakeAPI,
    FakeResponse,
    fake_expect,
    fake_page,
)
from scripts.demo_video import recorder as recorder_module
from scripts.demo_video.packages import first_start
from scripts.demo_video.packages.first_start import first_start_copy, require_fresh_instance
from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import (
    CAPTURE_HEIGHT,
    CAPTURE_WIDTH,
    CaptureError,
    Chapter,
    Clip,
    Focus,
    Recipe,
    build_video_props,
    reading_frames,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Locator, Page

    from app.kernel.tests.demo_video_fakes import FakeLocator


SETUP_URL = f"{FAKE_ORIGIN}/api/setup"
# A screen this slow to arrive would read as navigation if it started the next
# chapter early; the recorder must cut instead of easing across it.
NAVIGATION_SETTLE_SECONDS = 0.7
# The library route swaps into a shell whose shelf heading is on the page before the
# content is drawn; the Dead Signal card is the content the chapter may open on.
LIBRARY_CONTENT_SECONDS = 0.8
CHAPTER_IDS = ("welcome", "structure", "form", "ai_rules", "library")
# The structure screen's two sections and the ai-rules screen's two columns: the
# blocks the split beats frame and the ai_rules caption must keep clear.
TYPOLOGY_SECTION_BOX = {"x": 60.0, "y": 120.0, "width": 760.0, "height": 280.0}
FORM_SECTION_BOX = {"x": 60.0, "y": 420.0, "width": 760.0, "height": 280.0}
ROLE_GROUP_BOX = {"x": 60.0, "y": 300.0, "width": 760.0, "height": 420.0}
CANON_SECTION_BOX = {"x": 840.0, "y": 120.0, "width": 380.0, "height": 360.0}
# The welcome screen's two doors the caption names: the blank-book wizard card and
# the curated-world card. The camera frames both together after the full frame holds.
WELCOME_OPEN_CARD_BOX = {"x": 32.0, "y": 460.0, "width": 400.0, "height": 260.0}
WELCOME_DEMO_CARD_BOX = {"x": 456.0, "y": 460.0, "width": 400.0, "height": 260.0}
# The library's recorded hold: its caption's reading measure (160 frames at the
# pipeline's 30 fps), rounded up to whole milliseconds so the recorder's
# millisecond truncation cannot shorten it below the measure.
LIBRARY_HOLD_SECONDS = 5.334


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


# The bound face's two entry doors, by the setup catalog's English keys. They are
# live links since #1028 (the writing workspace and its lore graph), so the capture
# may never click one: a click leaves the filmed route instead of passing through.
# The guard reads the catalog rather than a hand-copied selector, so a renamed door
# fails here instead of leaving a key that matches nothing while the test stays green.
#
# This read is test infrastructure, not an import direction: app/kernel/** production
# code must never reach into a capability. It sits in this test only so a renamed door
# fails loudly; it is no precedent for kernel code importing capability files.
SETUP_EN_CATALOG = Path(__file__).parents[2] / "capabilities/setup/web/i18n/en.json"
PROVISIONING_DOOR_LABELS = (
    "setup.provisioning.cta.lore",
    "setup.provisioning.cta.workspace",
)


def _provisioning_door_keys() -> frozenset[str]:
    catalog = cast("dict[str, str]", json.loads(SETUP_EN_CATALOG.read_text(encoding="utf-8")))
    return frozenset(f"link:{catalog[key]}" for key in PROVISIONING_DOOR_LABELS)


PROVISIONING_ENTRY_DOORS = _provisioning_door_keys()
ROLES: dict[tuple[str, str | None], str] = {
    ("heading", "Step in. Your unwritten work awaits."): "welcome",
    ("radio", "English"): "english",
    ("link", "»Dead Signal«"): "dead-signal-link",
    ("heading", "How would you like to begin your literary work?"): "basis",
    ("button", "Continue to step 2 — dramaturgy & structure"): "continue-step-2",
    ("heading", "Dramaturgic framework & narrative architecture"): "structure",
    ("radio", "The Architect (Plotter)"): "typology",
    ("radio", "Classic three-act arc"): "form",
    ("radiogroup", "Dramaturgic form"): "form-group",
    ("button", "Continue to step 3 — AI partner & causality rules"): "continue-step-3",
    ("heading", "How should your AI partner work with you?"): "ai-rules",
    ("radio", "Silent archivist & fact-checker"): "role",
    ("slider", "Canon strictness"): "canon",
    ("button", "Continue to step 4 — connection & models"): "continue-step-4",
    ("heading", "Connect a language model and an embedding"): "connection",
    ("button", "Continue without AI"): "without-ai",
    ("heading", "Your atelier for “Dead Signal” is being bound."): "provisioning",
    ("link", "Back to the library overview"): "back-to-library",
    ("heading", "The Bookshelf"): "bookshelf",
    ("heading", "Dead Signal"): "book",
    ("link", "Continue Writing — Chapter 7 · Scene 2"): "write-cta",
}
DESTINATIONS = {
    "dead-signal-link": "/setup/basis?demo=dead-signal",
    "continue-step-2": "/setup/structure?demo=dead-signal",
    "continue-step-3": ("/setup/ai-rules?demo=dead-signal&typology=plotter&form=three-act&canon=3"),
    "continue-step-4": (
        "/setup/connection?demo=dead-signal&typology=plotter&form=three-act&canon=3&role=archivar"
    ),
    "ai-off-continue": (
        "/setup/provisioning?demo=dead-signal&typology=plotter&form=three-act&canon=3&role=archivar&ohne-ki=1"
    ),
    "back-to-library": "/",
}
SELECTIONS = frozenset({"typology", "form", "role"})
# The focus element each leaving click detaches in the product; the recorder's
# pre-click snapshot is the only thing that can keep the chapter's focus.
LEAVING_FOCUS = {
    "dead-signal-link": "dead-signal-link",
    "continue-step-3": "form-group:..",
    "continue-step-4": "role",
}


def _fresh_api(*, complete: bool = False, novels: list[dict[str, str]] | None = None) -> FakeAPI:
    return FakeAPI(
        {
            "/api/setup/status": {"complete": complete},
            "/api/writing/novels": [] if novels is None else novels,
        }
    )


def test_require_fresh_instance_accepts_an_unconfigured_empty_stack() -> None:
    api = _fresh_api()

    require_fresh_instance(cast("httpx.Client", api))

    assert api.calls == ["/api/setup/status", "/api/writing/novels"]


def test_require_fresh_instance_refuses_completed_setup() -> None:
    api = _fresh_api(complete=True)

    with pytest.raises(CaptureError, match="setup already complete"):
        require_fresh_instance(cast("httpx.Client", api))

    assert api.calls == ["/api/setup/status"]


def test_require_fresh_instance_refuses_an_existing_novel() -> None:
    api = _fresh_api(novels=[{"id": "existing"}])

    with pytest.raises(CaptureError, match="already contains a novel"):
        require_fresh_instance(cast("httpx.Client", api))


def test_english_copy_defines_the_five_shown_chapters_in_order() -> None:
    assert tuple(first_start_copy("en")) == CHAPTER_IDS
    assert first_start_copy("en") == {
        "welcome": ("Start here", "No account, no key. Start from a demo or a blank book."),
        "structure": (
            "Choose a working style",
            "Pick The Architect to plan plot and scenes.",
        ),
        "form": (
            "Pick a dramatic form",
            "Pick the classic three-act arc for Dead Signal.",
        ),
        "ai_rules": ("Silent fact-checker", "The silent fact-checker never writes unasked."),
        "library": ("Your library is ready", "Dead Signal waits on the shelf, ready to write."),
    }
    assert all(
        len(title) <= 32 and len(caption) <= 90
        for title, caption in first_start_copy("en").values()
    )


def test_non_english_capture_is_refused_before_recording() -> None:
    with pytest.raises(CaptureError, match="English"):
        first_start_copy("fr")


def _capture_first_start(
    monkeypatch: pytest.MonkeyPatch, *, setup_ok: bool = True, scroll_reset: bool = True
) -> SimpleNamespace:
    """Drive the package's real script against the shared fake browser and API."""
    state: dict[str, object] = {"complete": False, "novels": []}
    api = FakeAPI(
        {
            "/api/setup/status": lambda: {"complete": state["complete"]},
            "/api/writing/novels": lambda: state["novels"],
        }
    )
    clock, page = fake_page(api=api)
    clicks: list[tuple[str, bool]] = []
    holds: list[float] = []
    hold_ends: list[float] = []

    class SpyRecorder(Recorder):
        """Record each click's locator key and leaving flag before the real click."""

        def click(self, locator: Locator, *, leaves: bool = False) -> None:
            clicks.append((cast("FakeLocator", locator).key, leaves))
            super().click(locator, leaves=leaves)

        def hold(self, seconds: float) -> None:
            holds.append(seconds)
            super().hold(seconds)
            hold_ends.append(clock.value)

    page.roles.update(ROLES)
    page.labels.update({"Working title (bound)": "title", "Genre (bound)": "genre"})
    page.boxes["welcome-card-open"] = WELCOME_OPEN_CARD_BOX
    page.boxes["welcome-card-demo"] = WELCOME_DEMO_CARD_BOX
    page.boxes["role:.."] = ROLE_GROUP_BOX
    page.boxes["typology:../.."] = TYPOLOGY_SECTION_BOX
    page.boxes["form-group:.."] = FORM_SECTION_BOX
    page.boxes["canon:../../.."] = CANON_SECTION_BOX
    page.disabled.update({"title", "genre"})
    page.values.update({"title": "Dead Signal", "genre": "Science Fiction", "canon": "3"})
    page.text_queries["Ready (100%)"] = "ready"
    # The shelf heading belongs to the route's shell and is free; the Dead Signal card
    # is the content that only exists once the shelf renders.
    for destination in ("basis", "structure", "ai-rules", "connection", "provisioning"):
        page.visible_delays[destination] = NAVIGATION_SETTLE_SECONDS
    page.visible_delays["book"] = LIBRARY_CONTENT_SECONDS
    page.response = FakeResponse(
        url=SETUP_URL, method="POST", ok=setup_ok, status=200 if setup_ok else 500
    )

    def react_to_click(key: str) -> None:
        assert key not in PROVISIONING_ENTRY_DOORS, (
            f"first_start clicked the live provisioning door {key!r}"
        )
        if key in SELECTIONS:
            page.checked.add(key)
        if key in DESTINATIONS:
            page.url = f"{FAKE_ORIGIN}{DESTINATIONS[key]}"
        if key == "form" and scroll_reset:
            # Answering resets the wizard's scroll to the top: the pick's box
            # leaves the viewport until the package scrolls it back in.
            page.boxes["form"] = {"x": 60.0, "y": 900.0, "width": 40.0, "height": 40.0}
        # The one POST rides the provisioning mount now, not the ai_rules continue.
        if key == "ai-off-continue":
            state.update({"complete": True, "novels": [{"id": "created", "title": "Dead Signal"}]})
        # Navigation detaches the chapter's focus element before the chapter closes;
        # only a leaving click's pre-click snapshot keeps the focus non-None.
        focus_key = LEAVING_FOCUS.get(key)
        if focus_key is not None:
            page.boxes[focus_key] = None
            page.visible.discard(focus_key)

    page.on_click = react_to_click

    # The recorder owns the clock, so the package gets the fake one at construction.
    monkeypatch.setattr(first_start, "Recorder", partial(SpyRecorder, clock=clock.monotonic))
    monkeypatch.setattr(first_start, "expect", fake_expect)
    monkeypatch.setattr(recorder_module, "expect", fake_expect)

    clip = first_start.capture(cast("Page", page), cast("httpx.Client", api), "", "en")
    return SimpleNamespace(
        page=page,
        api=api,
        state=state,
        clicks=clicks,
        holds=holds,
        hold_ends=hold_ends,
        clip=clip,
    )


def test_the_capture_guard_names_the_live_provisioning_doors() -> None:
    """The guard's two keys are the live links, not the buttons #1028 retired.

    A key built from a stale label matches nothing, and a guard that matches
    nothing cannot fail — the drift this test exists to catch.
    """
    assert {
        "link:Explore the entity & lore graph first",
        "link:Enter the writing workspace directly",
    } == PROVISIONING_ENTRY_DOORS


@pytest.mark.parametrize("door_key", sorted(PROVISIONING_ENTRY_DOORS))
def test_a_package_click_on_a_live_provisioning_door_is_refused(
    monkeypatch: pytest.MonkeyPatch, door_key: str
) -> None:
    """Neither live door may be clicked: the capture passes the bound face through.

    Both are real links since #1028 (the workspace and its lore graph), so a
    click leaves the filmed route. The guard therefore trips on the link's own
    key, the one a package query for the door produces.
    """
    captured = _capture_first_start(monkeypatch)

    with pytest.raises(AssertionError, match="live provisioning door"):
        captured.page.get_by_role("link", name=door_key.removeprefix("link:")).click()


def test_capture_drives_the_real_setup_order_and_returns_no_suggestions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture_first_start(monkeypatch)
    page = captured.page
    api = captured.api
    clip = captured.clip
    copy = first_start_copy("en")
    chapters = {chapter.id: chapter for chapter in clip.chapters}

    assert clip.id == "first_start"
    assert clip.src == "captures/first_start.webm"
    assert clip.suggestions == ()
    assert clip.trim_before == pytest.approx(0.3)
    assert [(chapter.id, chapter.title, chapter.caption) for chapter in clip.chapters] == [
        (identifier, *copy[identifier]) for identifier in CHAPTER_IDS
    ]
    assert all(
        left.end == right.start
        for left, right in zip(clip.chapters, clip.chapters[1:], strict=False)
    )
    assert clip.chapters[-1].end == pytest.approx(clip.duration)
    assert all(chapter.focus is not None for chapter in clip.chapters if chapter.id != "ai_rules")
    assert chapters["ai_rules"].focus is None
    # The welcome chapter frames the two doors the caption names, not the one demo
    # link, and eases to a moderate crop only after the full frame has held.
    assert chapters["welcome"].focus == _union([WELCOME_OPEN_CARD_BOX, WELCOME_DEMO_CARD_BOX])
    assert chapters["welcome"].zoom == pytest.approx(1.2)
    assert chapters["welcome"].ease_delay == pytest.approx(1.9)
    # Each structure beat frames its own section of the one screen.
    assert chapters["structure"].focus == _normalized(TYPOLOGY_SECTION_BOX)
    assert chapters["form"].focus == _normalized(FORM_SECTION_BOX)
    # The ai_rules caption keeps clear of the role cards and the strictness card:
    # the union of the two columns, measured at the chapter close.
    assert chapters["ai_rules"].keep_clear == _union([ROLE_GROUP_BOX, CANON_SECTION_BOX])
    for identifier, minimum in {
        "welcome": 3.4,
        "structure": 3.2,
        "form": 3.6,
        "ai_rules": 3.8,
        "library": LIBRARY_HOLD_SECONDS,
    }.items():
        chapter = chapters[identifier]
        freeze_from = chapter.freeze_from
        assert freeze_from is not None
        assert freeze_from - chapter.start >= minimum - 1e-9
    # The reading rule holds on the *captured* five chapters, not a synthetic fixture.
    placed = (
        build_video_props(
            Recipe(
                id="first-start",
                title="From first open to ready",
                demo="dead-signal",
                locale="en",
                packages=("first_start",),
                output=Path("assets/video/first-start.mp4"),
            ),
            (clip,),
        )
        .clips[0]
        .chapters
    )
    assert len(placed) == len(CHAPTER_IDS)
    for chapter in placed:
        assert chapter.hold_frames <= min(90, chapter.live_frames)
    assert (
        build_video_props(
            Recipe(
                id="first-start",
                title="From first open to ready",
                demo="dead-signal",
                locale="en",
                packages=("first_start",),
                output=Path("assets/video/first-start.mp4"),
            ),
            (clip,),
        ).total_frames
        <= 45 * 30
    )
    # The first screen eases in; the form beat stays on the structure screen and
    # eases with it, while every other later chapter follows a navigation settle.
    assert chapters["welcome"].camera == "ease"
    assert chapters["form"].camera == "ease"
    for identifier in ("structure", "ai_rules", "library"):
        assert chapters[identifier].camera == "cut"
    # Basis, connection and provisioning are passed through unseen: no chapter, no marker.
    assert [marker.chapter_id for marker in clip.paint_markers] == [
        "welcome",
        "structure",
        "form",
        "ai_rules",
        "ai_rules",
        "library",
    ]

    # No recorded page action precedes the first navigation; the first chapter's zero
    # start is a separate clip-shape assertion.
    assert page.events[0][0] == "goto"
    assert clip.chapters[0].start == 0.0
    assert captured.clicks == [
        ("dead-signal-link", True),
        ("continue-step-2", False),
        ("typology", False),
        ("form", False),
        ("continue-step-3", False),
        ("role", False),
        ("continue-step-4", False),
        ("without-ai", False),
        ("ai-off-continue", False),
        ("back-to-library", False),
    ]
    assert captured.holds == [0.3, 3.4, 2.4, 2.4, 3.8, LIBRARY_HOLD_SECONDS]
    click_times = {
        cast("str", event[1]): cast("float", event[2])
        for event in page.events
        if event[0] == "click"
    }
    for identifier, hold_index, click_key in (
        ("structure", 2, "form"),
        ("form", 3, "continue-step-3"),
        ("ai_rules", 4, "continue-step-4"),
    ):
        chapter_close = clip.trim_before + cast("float", chapters[identifier].freeze_from)
        assert chapter_close == pytest.approx(captured.hold_ends[hold_index])
        assert click_times[click_key] > chapter_close
    # The form pick is scrolled into view between the beats, in the unseen gap —
    # after the structure chapter closes, before the form chapter's first
    # action — so the chapter opens on the form section. Answering then resets
    # the wizard's scroll to the top (its update is a router navigation), so
    # the package waits for the pick to leave the viewport and scrolls it back
    # in before the hold: three pick scrolls in all — between the beats, the
    # click's own (a no-op on the real page), and the re-scroll after the reset.
    form_scrolls = [
        cast("float", event[2])
        for event in page.events
        if event[0] == "scroll" and event[1] == "form"
    ]
    assert len(form_scrolls) == 3
    structure_close = clip.trim_before + cast("float", chapters["structure"].freeze_from)
    assert structure_close <= form_scrolls[0] < form_scrolls[1] <= click_times["form"]
    scroll_events = [
        index
        for index, event in enumerate(page.events)
        if event[0] == "scroll" and event[1] == "form"
    ]
    form_click = next(
        index
        for index, event in enumerate(page.events)
        if event[0] == "click" and event[1] == "form"
    )
    assert scroll_events[2] > form_click
    # The section itself is never scrolled into view: its tall box would re-scroll
    # the page at the close measurement, away from the position every form
    # chapter frame shows. The focus is measured where the chapter filmed it.
    assert not any(event[0] == "scroll" and event[1] == "form-group:.." for event in page.events)
    # The welcome cards are framed where the recording stands: no card scroll may
    # move the page between the filmed frames and the close measurement.
    assert not any(
        event[0] == "scroll" and event[1] in {"welcome-card-open", "welcome-card-demo"}
        for event in page.events
    )
    assert [event[1] for event in page.events if event[0] == "click"] == [
        "dead-signal-link",
        "continue-step-2",
        "typology",
        "form",
        "continue-step-3",
        "role",
        "continue-step-4",
        "without-ai",
        "ai-off-continue",
        "back-to-library",
    ]
    # The pre-start locale pick and the unseen connection step's acknowledgement are
    # bare `check()`s; every filmed choice is a real pointer click, so the pointer
    # shows the choice.
    assert [event[1] for event in page.events if event[0] == "check"] == [
        "english",
        "ai-off-acknowledge",
    ]
    assert page.url == f"{FAKE_ORIGIN}/"
    assert [
        event[:-1] for event in page.events if event[0] in {"url", "disabled", "checked", "value"}
    ] == [
        ("url", r"/setup/basis\?demo=dead-signal$"),
        ("disabled", "title"),
        ("value", "title", "Dead Signal"),
        ("disabled", "genre"),
        ("value", "genre", "Science Fiction"),
        ("checked", "typology"),
        ("checked", "form"),
        ("checked", "role"),
        ("value", "canon", "3"),
        ("url", r"/setup/connection(?:\?.*)?$"),
        ("url", r"/setup/provisioning(?:\?.*)?$"),
        ("url", "/$"),
    ]
    # Every positive visibility expectation, in order.
    assert [event[1] for event in page.events if event[0] == "visible"] == [
        "welcome",
        "dead-signal-link",
        "welcome",
        "basis",
        "title",
        "typology",
        "structure",
        "form-group:..",
        "role",
        "ai-rules",
        "connection",
        "provisioning",
        "text:Novel basis & metadata",
        "ready",
        "book",
        "write-cta",
        "book:xpath=ancestor::section[1]",
        "bookshelf",
        "book",
    ]
    assert api.calls == [
        "/api/setup/status",
        "/api/writing/novels",
        "/api/setup/status",
        "/api/writing/novels",
    ]
    assert captured.state == {
        "complete": True,
        "novels": [{"id": "created", "title": "Dead Signal"}],
    }


def test_first_start_intro_is_the_one_subtitle_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = _capture_first_start(monkeypatch)
    subtitle = "No account, no key — the real setup wizard."
    recipe = Recipe(
        id="first-start",
        title="From first open to ready",
        demo="dead-signal",
        locale="en",
        packages=("first_start",),
        output=Path("assets/video/first-start.mp4"),
        intro_subtitle=subtitle,
    )

    props = build_video_props(recipe, (captured.clip,))

    # The reading rule, not a hand-picked number: title + subtitle at 15 cps plus
    # the 0.8 s look, and only this film gets the soft transition.
    assert props.intro_frames == reading_frames("From first open to ready", subtitle, 30)
    assert props.intro_frames == 158
    assert props.intro_subtitle == subtitle
    assert props.intro_fade_frames == 12
    assert props.total_frames == 158 + props.clips[0].duration_frames + 120
    welcome = props.clips[0].chapters[0]
    assert welcome.id == "welcome"
    assert welcome.zoom == pytest.approx(1.2)
    # 1.5 s visible after the 12-frame intro dissolve.
    assert welcome.ease_delay_frames == 57
    assert welcome.ease_delay_frames - props.intro_fade_frames >= 45


def test_capture_completes_when_answering_does_not_reset_the_scroll(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The settle poll's bounded wait is safe when no scroll reset ever comes.

    If a future wizard stops resetting scroll on answer, the pick stays in the
    viewport: the poll exhausts its bound, the re-scroll is a no-op, and the
    chapter records the same actions as the resetting flow.
    """
    captured = _capture_first_start(monkeypatch, scroll_reset=False)
    page = captured.page
    clip = captured.clip
    chapters = {chapter.id: chapter for chapter in clip.chapters}

    assert [chapter.id for chapter in clip.chapters] == list(CHAPTER_IDS)
    assert chapters["form"].focus == _normalized(FORM_SECTION_BOX)
    assert captured.clicks == [
        ("dead-signal-link", True),
        ("continue-step-2", False),
        ("typology", False),
        ("form", False),
        ("continue-step-3", False),
        ("role", False),
        ("continue-step-4", False),
        ("without-ai", False),
        ("ai-off-continue", False),
        ("back-to-library", False),
    ]
    assert captured.holds == [0.3, 3.4, 2.4, 2.4, 3.8, LIBRARY_HOLD_SECONDS]
    # The pick is still scrolled three times: into view between the beats, by
    # the click, and by the exhausted poll's re-scroll.
    assert len([event for event in page.events if event[0] == "scroll" and event[1] == "form"]) == 3


def test_library_records_a_paint_marker_and_starts_immediately(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The library chapter starts on the card and leaves the frame alignment to the marker."""
    captured = _capture_first_start(monkeypatch)
    chapters = {chapter.id: chapter for chapter in captured.clip.chapters}
    trim = captured.clip.trim_before
    library_start = trim + chapters["library"].start
    visible = [
        (cast("str", event[1]), cast("float", event[2]))
        for event in captured.page.events
        if event[0] == "visible"
    ]
    first_visible: dict[str, float] = {}
    for key, when in visible:
        first_visible.setdefault(key, when)
    shots = [cast("float", event[2]) for event in captured.page.events if event[0] == "screenshot"]

    # The shelf heading is the route's shell and is free; the Dead Signal card is the
    # content that only exists once the shelf renders.
    assert captured.page.visible_delays.get("bookshelf", 0.0) == 0.0
    assert captured.page.visible_delays["book"] == pytest.approx(LIBRARY_CONTENT_SECONDS)

    # The chapter screenshots: welcome outgoing, structure incoming, form outgoing,
    # ai_rules incoming/outgoing, library incoming.
    assert len(shots) == 6
    assert shots[1] == pytest.approx(first_visible["typology"])
    # The form beat's outgoing band is painted on its last live frame: the
    # screenshot lands exactly at the chapter's freeze point, after its hold.
    assert shots[2] == pytest.approx(trim + cast("float", chapters["form"].freeze_from))
    assert shots[3] == pytest.approx(first_visible["role"])
    # The library marker screenshot waits for the settled card: the CTA's
    # chapter-specific label only exists once its queries have landed.
    assert shots[5] == pytest.approx(first_visible["write-cta"])
    assert library_start == pytest.approx(first_visible["book"])
    assert all(left < right for left, right in itertools.pairwise(shots))

    markers = captured.clip.paint_markers
    assert [
        (marker.chapter_id, marker.edge, marker.min_live, marker.crop) for marker in markers
    ] == [
        ("welcome", "outgoing", 3.4, (138, 138, 462, 222)),
        ("structure", "incoming", 3.2, (138, 138, 462, 222)),
        ("form", "outgoing", 3.6, (0, 0, 1920, 144)),
        ("ai_rules", "incoming", 3.8, (138, 138, 462, 222)),
        ("ai_rules", "outgoing", 3.8, (0, 0, 1920, 648)),
        # The library's marker floor accepts the shelf's measured 0.5 s paint lag:
        # the recorded reading-measure hold (pinned above) may lose that much to
        # alignment, and the pace machinery holds the lost frames back.
        ("library", "incoming", 4.834, (138, 138, 462, 222)),
    ]
    assert all(marker.png == b"" for marker in markers)


def test_library_hold_survives_a_half_second_paint_alignment() -> None:
    """The measured worst shape: reading measure recorded, 0.5 s lost, held back."""
    title, caption = first_start_copy("en")["library"]
    assert reading_frames(title, caption, 30) == 160
    recipe = Recipe(
        id="first-start",
        title="From first open to ready",
        demo="dead-signal",
        locale="en",
        packages=("first_start",),
        output=Path("assets/video/first-start.mp4"),
    )
    clip = Clip(
        id="first_start",
        src="captures/first_start.webm",
        duration=LIBRARY_HOLD_SECONDS,
        chapters=(
            Chapter(
                "library",
                title,
                caption,
                0.0,
                LIBRARY_HOLD_SECONDS,
                None,
                freeze_from=LIBRARY_HOLD_SECONDS - 0.5,
            ),
        ),
    )

    placed = build_video_props(recipe, (clip,)).clips[0].chapters
    for placed_chapter in placed:
        assert placed_chapter.hold_frames <= min(90, placed_chapter.live_frames)
    chapter = placed[0]

    assert chapter.live_frames == 145  # reading measure minus the 0.5 s alignment lag
    assert chapter.hold_frames == 15  # the lag, held back by the pace machinery
    assert chapter.hold_frames / 30 <= 3.0
    assert chapter.duration_frames == 160  # exactly the caption's reading measure


def test_capture_fails_when_the_setup_post_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(CaptureError, match="setup request was refused"):
        _capture_first_start(monkeypatch, setup_ok=False)
