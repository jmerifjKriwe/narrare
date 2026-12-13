"""Capture Narrare's real first-start setup from welcome to the library."""

from __future__ import annotations

import math
import re
from dataclasses import replace
from typing import TYPE_CHECKING, cast

from playwright.sync_api import expect

from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import (
    CAPTURE_HEIGHT,
    CaptureError,
    Clip,
    band_marker,
    paint_marker,
    reading_frames,
    viewport_marker,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Page


def first_start_copy(locale: str) -> dict[str, tuple[str, str]]:
    """The bundled English narrative for one continuous setup recording."""
    if locale != "en":
        raise CaptureError("first_start package currently records the English UI")
    return {
        "welcome": ("Start here", "No account, no key. Start from a demo or a blank book."),
        "structure": (
            "Choose a working style",
            "Pick The Architect to plan plot and scenes.",
        ),
        "form": (
            "Pick a dramatic form",
            "Pick the classic three-act arc for Dead Signal.",
        ),
        "ai_rules": (
            "Silent fact-checker",
            "The silent fact-checker never writes unasked.",
        ),
        "library": (
            "Your library is ready",
            "Dead Signal waits on the shelf, ready to write.",
        ),
    }


# The pipeline renders at a fixed 30 fps (build_video_props' fps default and
# alignment.ALIGNMENT_FPS); the library measure below is taken at that rate.
LIBRARY_MEASURE_FPS = 30
# The library chapter is a still shelf, so its recorded hold is the caption's own
# reading measure — derived from the copy at LIBRARY_MEASURE_FPS and rounded up
# to whole milliseconds, because the recorder truncates its waits to milliseconds
# and must never record a hair less than the measure. The pace machinery then
# holds back only what paint alignment takes from the chapter's head, and the
# output is the reading measure either way. There is no second, hand-picked
# hold number to drift from the copy.
LIBRARY_HOLD_SECONDS = (
    math.ceil(
        reading_frames(*first_start_copy("en")["library"], fps=LIBRARY_MEASURE_FPS)
        * 1000
        / LIBRARY_MEASURE_FPS
    )
    / 1000
)
# The package's visible-action live floor per chapter, carried on every marker so the
# post-capture alignment cannot silently shorten a chapter past it.
LIVE_MINIMUMS: dict[str, float] = {
    "welcome": 3.4,
    "structure": 3.2,
    "form": 3.6,
    "ai_rules": 3.8,
    "library": LIBRARY_HOLD_SECONDS,
}
# The shelf paints up to half a second after its route shell. The marker's
# post-alignment floor therefore accepts exactly that lag from the recorded
# reading measure: a 0.5 s shift still passes and is held back by the pace
# machinery, a larger one fails loudly instead of shipping a too-short chapter.
LIBRARY_PAINT_LAG_SECONDS = 0.5
# The form beat's outgoing band: the wizard's sticky header plus the strip of
# stable surface beneath it, stopping above the form cards that scroll and change
# hover state while the pointer glides to the continue control. The top-60% viewport
# crop this replaces matched the flat blank a route swap leaves at the click (MAD
# 7.80 against the 8.0 threshold); this 144-device-row band measures 3.35-3.66 on
# painted frames and 12.28 on that blank, 4.3 points above the threshold.
FORM_OUTGOING_BAND_BOTTOM_CSS = 96.0
# The welcome chapter's camera: the full frame (hero plus the entry cards) holds
# before the move, then eases to the two doors the caption names together. The
# 1.2x crop keeps both cards readable without the old 1.75x dive onto one link.
# The delay is 1.5 s of visible welcome after the 12-frame intro dissolve (0.4 s),
# so a viewer sees the establishing frame for the full 1.5 s before the ease.
WELCOME_EASE_DELAY_SECONDS = 1.9
WELCOME_ZOOM = 1.2


def require_fresh_instance(api: httpx.Client) -> None:
    """Refuse a configured or populated stack before any setup footage starts."""
    status = api.get("/api/setup/status")
    status.raise_for_status()
    payload = status.json()
    if not isinstance(payload, dict):
        raise CaptureError("first_start capture could not read the setup status")
    status_data = cast("dict[str, object]", payload)
    if status_data.get("complete") is not False:
        raise CaptureError(
            "first_start capture requires an unconfigured setup; setup already complete"
        )
    novels = api.get("/api/writing/novels")
    novels.raise_for_status()
    payload = novels.json()
    if not isinstance(payload, list):
        raise CaptureError("first_start capture could not read the novel list")
    rows = cast("list[object]", payload)
    if rows:
        raise CaptureError(
            "first_start capture requires an empty library; it already contains a novel"
        )


def capture(page: Page, api: httpx.Client, novel_id: str, locale: str) -> Clip:
    """Drive the real setup wizard and return one recording's chapter map."""
    copy = first_start_copy(locale)
    require_fresh_instance(api)
    recorder = Recorder(page, copy)

    page.goto("/")
    welcome = page.get_by_role("heading", name="Step in. Your unwritten work awaits.")
    expect(welcome).to_be_visible()
    page.get_by_role("radio", name="English").check()
    recorder.hold(0.3)
    recorder.start()

    dead_signal_link = page.get_by_role("link", name="»Dead Signal«")
    # The caption names a demo or a blank book: frame the two door cards together,
    # not the one demo link, so both stay readable after the move. scroll=False
    # keeps the close measurement on the scroll position the chapter filmed.
    welcome_doors = (
        page.get_by_test_id("welcome-card-open"),
        page.get_by_test_id("welcome-card-demo"),
    )
    with recorder.chapter(
        "welcome",
        welcome_doors,
        ready=dead_signal_link,
        scroll=False,
        zoom=WELCOME_ZOOM,
        ease_delay=WELCOME_EASE_DELAY_SECONDS,
    ) as handle:
        expect(welcome).to_be_visible()
        handle.hold(3.4)
        # The card is content-rich: a viewport crop matched the blank page a leaving
        # click paints under the 8.0 MAD threshold, so the freeze stayed on the blank.
        welcome_out = paint_marker(
            page.screenshot(),
            dead_signal_link.bounding_box(),
            "welcome",
            edge="outgoing",
            min_live=LIVE_MINIMUMS["welcome"],
        )
        handle.click(dead_signal_link, leaves=True)

    # The basis step is passed through, never narrated: its real checks and click
    # still run, but their footage falls into the contiguous tail.
    basis = page.get_by_role("heading", name="How would you like to begin your literary work?")
    title = page.get_by_label("Working title (bound)")
    genre = page.get_by_label("Genre (bound)")
    continue_step_2 = page.get_by_role("button", name="Continue to step 2 — dramaturgy & structure")
    expect(basis).to_be_visible()
    expect(title).to_be_visible()
    expect(page).to_have_url(re.compile(r"/setup/basis\?demo=dead-signal$"))
    expect(title).to_be_disabled()
    expect(title).to_have_value("Dead Signal")
    expect(genre).to_be_disabled()
    expect(genre).to_have_value("Science Fiction")
    recorder.click(continue_step_2)

    structure = page.get_by_role("heading", name="Dramaturgic framework & narrative architecture")
    typology = page.get_by_role("radio", name="The Architect (Plotter)")
    form = page.get_by_role("radio", name="Classic three-act arc")
    form_group = page.get_by_role("radiogroup", name="Dramaturgic form")
    continue_step_3 = page.get_by_role(
        "button", name="Continue to step 3 — AI partner & causality rules"
    )
    # The structure route can also open on its shell; the typology card is the content
    # the shell does not have, and its screenshot is the chapter's paint reference.
    expect(typology).to_be_visible()
    structure_marker = paint_marker(
        page.screenshot(),
        typology.bounding_box(),
        "structure",
        min_live=LIVE_MINIMUMS["structure"],
    )
    # The screen has two sections with a pick each: the working style first, then
    # the dramatic form. Each beat frames its own section and holds on the pick.
    with recorder.chapter("structure", typology.locator("../.."), ready=structure) as handle:
        handle.click(typology)
        expect(typology).to_be_checked()
        handle.hold(2.4)

    # The form section sits below the fold. Scroll its pick into view here,
    # between the beats in the unseen gap, so the form chapter's frames, the
    # click and the focus its close measures share one scroll position. The
    # pick itself, not its section: scrolling only the section leaves the pick
    # below the fold, and the click's own scroll into view would carry the page
    # further — the close would then measure the focus from a deeper scroll
    # while the chapter's early frames still show the typology section the
    # caption has left.
    form.scroll_into_view_if_needed()

    # scroll=False: the close measurement must not scroll the tall section into
    # view — that re-scroll would move the page away from the position the
    # chapter filmed (the pick scrolled in above), and the measured focus would
    # frame the typology region of the chapter's own frames.
    with recorder.chapter("form", form_group.locator(".."), scroll=False) as handle:
        handle.click(form)
        expect(form).to_be_checked()
        # Answering resets the wizard's scroll to the top: its state update is a
        # router navigation, and navigation resets scroll — the pick leaves the
        # viewport a beat after the click. Wait for that reset, then scroll the
        # pick back in, so the hold and the close measure the framed section
        # instead of the page top the caption has already left.
        for _ in range(30):
            box = form.bounding_box()
            if box is None or box["y"] > CAPTURE_HEIGHT:
                break
            page.wait_for_timeout(100)
        form.scroll_into_view_if_needed()
        handle.hold(2.4)
        form_out = band_marker(
            page.screenshot(),
            "form",
            edge="outgoing",
            bottom_css=FORM_OUTGOING_BAND_BOTTOM_CSS,
            min_live=LIVE_MINIMUMS["form"],
        )
    recorder.click(continue_step_3)

    rules = page.get_by_role("heading", name="How should your AI partner work with you?")
    role = page.get_by_role("radio", name="Silent archivist & fact-checker")
    canon = page.get_by_role("slider", name="Canon strictness")
    continue_step_4 = page.get_by_role("button", name="Continue to step 4 — connection & models")
    # The route can open on the shell while the role cards are still being painted.
    # Wait for the target card, then keep its screenshot and padded crop as the
    # post-capture alignment reference, exactly as the library does.
    expect(role).to_be_visible()
    rules_marker = paint_marker(
        page.screenshot(),
        role.bounding_box(),
        "ai_rules",
        min_live=LIVE_MINIMUMS["ai_rules"],
    )
    # The caption keeps clear of both columns of the one grid row — the role cards
    # and the strictness/causality card beside them — measured together at the
    # chapter close, where both still stand in the one scroll position.
    with recorder.chapter(
        "ai_rules",
        keep_clear=[role.locator(".."), canon.locator("../../..")],
        ready=rules,
    ) as handle:
        handle.click(role)
        expect(role).to_be_checked()
        expect(canon).to_have_value("3")
        handle.hold(3.8)
        rules_out = viewport_marker(
            page.screenshot(),
            "ai_rules",
            edge="outgoing",
            min_live=LIVE_MINIMUMS["ai_rules"],
        )
    recorder.click(continue_step_4)

    # The connection step is passed through unseen, like the basis: the film shows
    # no provider story. Its one honest way onward without a model is the explicit
    # "Continue without AI" confirmation, acknowledged in its dialog; that way
    # provisions with AI disabled, and no chapter claims either path.
    connection = page.get_by_role("heading", name="Connect a language model and an embedding")
    expect(connection).to_be_visible()
    expect(page).to_have_url(re.compile(r"/setup/connection(?:\?.*)?$"))
    recorder.click(page.get_by_role("button", name="Continue without AI"))
    page.get_by_test_id("ai-off-acknowledge").check()

    # The provisioning page is passed through as well: it is real work, not a step
    # the film narrates. Its mount carries the one setup POST these answers ride.
    provisioning = page.get_by_role(
        "heading", name="Your atelier for “Dead Signal” is being bound."
    )
    back_to_library = page.get_by_role("link", name="Back to the library overview")
    with page.expect_response(
        lambda response: response.url.endswith("/api/setup") and response.request.method == "POST"
    ) as setup:
        recorder.click(page.get_by_test_id("ai-off-continue"))
        expect(provisioning).to_be_visible()
        expect(page.get_by_text("Novel basis & metadata")).to_be_visible()
        expect(page).to_have_url(re.compile(r"/setup/provisioning(?:\?.*)?$"))
        expect(page.get_by_text("Ready (100%)", exact=True)).to_be_visible()
    if not setup.value.ok:
        raise CaptureError(f"setup request was refused with status {setup.value.status}")
    recorder.click(back_to_library)

    library = page.get_by_role("heading", name="The Bookshelf")
    book = page.get_by_role("heading", name="Dead Signal", level=2)
    hero = book.locator("xpath=ancestor::section[1]")
    # Chapter boundaries come from the recorded clock, which can open on the shell the
    # route painted before the shelf. The screenshot and the card's padded crop are
    # reference data for the post-capture alignment, not a timing trick.
    expect(book).to_be_visible()
    # The heading is painted before the card settles: its CTA only names the
    # last-edited chapter and scene once the chapter and scene queries land.
    # The marker screenshot waits for that settled card, or its crop depicts a
    # state no recorded frame ever shows and alignment finds no match.
    expect(page.get_by_role("link", name="Continue Writing — Chapter 7 · Scene 2")).to_be_visible()
    marker = paint_marker(
        page.screenshot(),
        book.bounding_box(),
        "library",
        min_live=LIVE_MINIMUMS["library"] - LIBRARY_PAINT_LAG_SECONDS,
    )
    with recorder.chapter("library", hero) as handle:
        expect(page).to_have_url(re.compile(r"/$"))
        expect(library).to_be_visible()
        expect(book).to_be_visible()

        status = api.get("/api/setup/status")
        status.raise_for_status()
        status_payload = status.json()
        if not isinstance(status_payload, dict):
            raise CaptureError("setup completed without a readable setup status")
        status_data = cast("dict[str, object]", status_payload)
        if status_data.get("complete") is not True:
            raise CaptureError("setup completed without a complete setup status")
        novels = api.get("/api/writing/novels")
        novels.raise_for_status()
        novel_payload = novels.json()
        if not isinstance(novel_payload, list):
            raise CaptureError("setup completed without a readable novel list")
        novel_rows = cast("list[object]", novel_payload)
        if not any(
            isinstance(row, dict) and cast("dict[str, object]", row).get("title") == "Dead Signal"
            for row in novel_rows
        ):
            raise CaptureError("setup completed without Dead Signal in the library")

        handle.hold(LIBRARY_HOLD_SECONDS)

    clip = recorder.clip("first_start")
    return replace(
        clip,
        paint_markers=(
            welcome_out,
            structure_marker,
            form_out,
            rules_marker,
            rules_out,
            marker,
        ),
    )
