"""Capture Narrare's real first-start setup from welcome to the library."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

from playwright.sync_api import expect

from scripts.demo_video.recorder import Recorder
from scripts.demo_video_manifest import CaptureError, Clip

if TYPE_CHECKING:
    import httpx
    from playwright.sync_api import Page


# The route's shell paints before the shelf's content; the heading's box exists first.
# The capture waits this beat after the heading so the chapter opens on the painted page.
LIBRARY_PAINT_SETTLE_MS = 300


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
        handle.hold(3.4)
        handle.click(dead_signal_link, leaves=True)

    basis = page.get_by_role("heading", name="How would you like to begin your literary work?")
    title = page.get_by_label("Working title (bound)")
    genre = page.get_by_label("Genre (bound)")
    continue_step_2 = page.get_by_role("button", name="Continue to step 2 — dramaturgy & structure")
    with recorder.chapter("basis", title, ready=basis) as handle:
        expect(page).to_have_url(re.compile(r"/setup/basis\?demo=dead-signal$"))
        expect(title).to_be_disabled()
        expect(title).to_have_value("Dead Signal")
        expect(genre).to_be_disabled()
        expect(genre).to_have_value("Science Fiction")
        handle.hold(3.8)
        handle.click(continue_step_2, leaves=True)

    structure = page.get_by_role("heading", name="Dramaturgic framework & narrative architecture")
    typology = page.get_by_role("radio", name="The Architect (Plotter)")
    form = page.get_by_role("radio", name="Classic three-act arc")
    continue_step_3 = page.get_by_role(
        "button", name="Continue to step 3 — AI partner & causality rules"
    )
    with recorder.chapter("structure", form, ready=structure) as handle:
        handle.click(typology)
        expect(typology).to_be_checked()
        handle.click(form)
        expect(form).to_be_checked()
        handle.hold(2.8)
        handle.click(continue_step_3, leaves=True)

    rules = page.get_by_role("heading", name="How should your AI partner work with you?")
    role = page.get_by_role("radio", name="Silent archivist & fact-checker")
    canon = page.get_by_role("slider", name="Canon strictness")
    continue_step_4 = page.get_by_role("button", name="Continue to step 4 — provisioning & start")
    with recorder.chapter("ai_rules", role, ready=rules) as handle:
        handle.click(role)
        expect(role).to_be_checked()
        expect(canon).to_have_value("3")
        handle.hold(3.8)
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
    with recorder.chapter("provisioning", provisioning, ready=provisioning) as handle:
        expect(page).to_have_url(re.compile(r"/setup/provisioning(?:\?.*)?$"))
        expect(provisioning).to_be_visible()
        expect(page.get_by_text("Ready (100%)", exact=True)).to_be_visible()
        handle.hold(4.3)
        handle.click(back_to_library, leaves=True)

    library = page.get_by_role("heading", name="The Bookshelf")
    book = page.get_by_role("heading", name="Dead Signal", level=2)
    # The route paints its shell before the shelf's content: the heading's box exists
    # before the page is drawn. Wait one paint beat after the heading so the chapter's
    # first frame is the painted library, not the empty shell.
    expect(library).to_be_visible()
    page.wait_for_timeout(LIBRARY_PAINT_SETTLE_MS)
    with recorder.chapter("library", book, ready=library) as handle:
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

        handle.hold(4.4)

    return recorder.clip("first_start")
