"""Capture Narrare's real first-start setup from welcome to the library."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING, cast

from playwright.sync_api import expect

from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import (
    CaptureError,
    Clip,
    band_marker,
    paint_marker,
    viewport_marker,
)

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Page

# The package's visible-action live floor per chapter, carried on every marker so the
# post-capture alignment cannot silently shorten a chapter past it.
LIVE_MINIMUMS: dict[str, float] = {
    "welcome": 3.4,
    "basis": 3.8,
    "structure": 2.8,
    "ai_rules": 3.8,
    "provisioning": 4.3,
    "library": 5.0,
}
# The shelf paints up to half a second after its route shell, and the recorded 5.0 s
# library hold exists to absorb exactly that lag (the caption needs 7.1 s either
# way). The marker's post-alignment floor therefore accepts the lag: a 0.5 s shift
# still passes, a larger one fails loudly instead of shipping a too-short chapter.
LIBRARY_PAINT_LAG_SECONDS = 0.5
# The structure step's outgoing band: the wizard's sticky header plus the strip of
# stable surface beneath it, stopping above the form cards that scroll and change
# hover state while the pointer glides to the continue control. The top-60% viewport
# crop this replaces matched the flat blank a route swap leaves at the click (MAD
# 7.80 against the 8.0 threshold); this 144-device-row band measures 3.35-3.66 on
# painted frames and 12.28 on that blank, 4.3 points above the threshold.
STRUCTURE_OUTGOING_BAND_BOTTOM_CSS = 96.0


def first_start_copy(locale: str) -> dict[str, tuple[str, str]]:
    """The bundled English narrative for one continuous setup recording."""
    if locale != "en":
        raise CaptureError("first_start package currently records the English UI")
    return {
        "welcome": (
            "Welcome to the atelier",
            "Choose Dead Signal and begin with a ready-made manuscript.",
        ),
        "basis": (
            "Start from Dead Signal",
            "The template supplies the title and genre; your choices follow.",
        ),
        "structure": (
            "Shape the story",
            "Choose a working style and a three-act structure.",
        ),
        "ai_rules": (
            "Choose your AI partner",
            "Use a fact-checking partner with canon strictness set to three.",
        ),
        "provisioning": (
            "Bind your atelier",
            "Narrare creates the novel and imports the demo through the real setup flow.",
        ),
        "library": (
            "Your library is ready",
            "Dead Signal is waiting on the shelf, ready for the first writing session.",
        ),
    }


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
    with recorder.chapter("welcome", welcome) as handle:
        handle.hold(3.55)
        welcome_out = viewport_marker(
            page.screenshot(),
            "welcome",
            edge="outgoing",
            min_live=LIVE_MINIMUMS["welcome"],
        )
        handle.click(dead_signal_link, leaves=True)

    basis = page.get_by_role("heading", name="How would you like to begin your literary work?")
    title = page.get_by_label("Working title (bound)")
    genre = page.get_by_label("Genre (bound)")
    continue_step_2 = page.get_by_role("button", name="Continue to step 2 — dramaturgy & structure")
    # The route's shell can precede the form by a few recorded frames. The bound title
    # field is the content that only exists once the form paints; keep its crop for the
    # post-capture alignment, before the chapter opens.
    expect(title).to_be_visible()
    basis_marker = paint_marker(
        page.screenshot(),
        title.bounding_box(),
        "basis",
        min_live=LIVE_MINIMUMS["basis"],
    )
    with recorder.chapter("basis", title, ready=basis) as handle:
        expect(page).to_have_url(re.compile(r"/setup/basis\?demo=dead-signal$"))
        expect(title).to_be_disabled()
        expect(title).to_have_value("Dead Signal")
        expect(genre).to_be_disabled()
        expect(genre).to_have_value("Science Fiction")
        handle.hold(3.95)
        basis_out = viewport_marker(
            page.screenshot(),
            "basis",
            edge="outgoing",
            min_live=LIVE_MINIMUMS["basis"],
        )
        handle.click(continue_step_2, leaves=True)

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
    with recorder.chapter("structure", form_group, ready=structure) as handle:
        handle.click(typology)
        expect(typology).to_be_checked()
        handle.click(form)
        expect(form).to_be_checked()
        handle.hold(2.95)
        structure_out = band_marker(
            page.screenshot(),
            "structure",
            edge="outgoing",
            bottom_css=STRUCTURE_OUTGOING_BAND_BOTTOM_CSS,
            min_live=LIVE_MINIMUMS["structure"],
        )
        handle.click(continue_step_3, leaves=True)

    rules = page.get_by_role("heading", name="How should your AI partner work with you?")
    role = page.get_by_role("radio", name="Silent archivist & fact-checker")
    canon = page.get_by_role("slider", name="Canon strictness")
    continue_step_4 = page.get_by_role("button", name="Continue to step 4 — provisioning & start")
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
    with recorder.chapter("ai_rules", role, ready=rules) as handle:
        handle.click(role)
        expect(role).to_be_checked()
        expect(canon).to_have_value("3")
        handle.hold(3.95)
        rules_out = viewport_marker(
            page.screenshot(),
            "ai_rules",
            edge="outgoing",
            min_live=LIVE_MINIMUMS["ai_rules"],
        )
        with page.expect_response(
            lambda response: (
                response.url.endswith("/api/setup") and response.request.method == "POST"
            )
        ) as setup:
            handle.click(continue_step_4, leaves=True)
        if not setup.value.ok:
            raise CaptureError(f"setup request was refused with status {setup.value.status}")

    provisioning = page.get_by_role(
        "heading", name="Your atelier for “Dead Signal” is being bound."
    )
    back_to_library = page.get_by_role("link", name="Back to the library overview")
    # The provisioning route can open on the wizard chrome before the bound-atelier
    # page paints. The first progress row is content the shell does not have; waiting for
    # it starts the chapter on the painted page rather than the navigation frame.
    expect(provisioning).to_be_visible()
    expect(page.get_by_text("Novel basis & metadata")).to_be_visible()
    provisioning_marker = paint_marker(
        page.screenshot(),
        provisioning.bounding_box(),
        "provisioning",
        min_live=LIVE_MINIMUMS["provisioning"],
    )
    with recorder.chapter("provisioning", provisioning, ready=provisioning) as handle:
        expect(page).to_have_url(re.compile(r"/setup/provisioning(?:\?.*)?$"))
        expect(provisioning).to_be_visible()
        expect(page.get_by_text("Ready (100%)", exact=True)).to_be_visible()
        handle.hold(4.45)
        provisioning_out = viewport_marker(
            page.screenshot(),
            "provisioning",
            edge="outgoing",
            min_live=LIVE_MINIMUMS["provisioning"],
        )
        handle.click(back_to_library, leaves=True)

    library = page.get_by_role("heading", name="The Bookshelf")
    book = page.get_by_role("heading", name="Dead Signal", level=2)
    # Chapter boundaries come from the recorded clock, which can open on the shell the
    # route painted before the shelf. The screenshot and the card's padded crop are
    # reference data for the post-capture alignment, not a timing trick.
    expect(book).to_be_visible()
    marker_box = book.bounding_box()
    marker_png = page.screenshot()
    marker = paint_marker(
        marker_png,
        marker_box,
        "library",
        min_live=LIVE_MINIMUMS["library"] - LIBRARY_PAINT_LAG_SECONDS,
    )
    with recorder.chapter("library", book) as handle:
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

        handle.hold(5.0)

    clip = recorder.clip("first_start")
    return replace(
        clip,
        paint_markers=(
            welcome_out,
            basis_marker,
            basis_out,
            structure_marker,
            structure_out,
            rules_marker,
            rules_out,
            provisioning_marker,
            provisioning_out,
            marker,
        ),
    )
