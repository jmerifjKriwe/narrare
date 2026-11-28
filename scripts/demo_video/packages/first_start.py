"""Capture Narrare's real first-start setup from welcome to the library."""

from __future__ import annotations

import re
import time
from dataclasses import replace
from typing import TYPE_CHECKING, cast

from playwright.sync_api import Locator, Page, expect

from scripts.demo_video.focus import focus_for_locator
from scripts.demo_video_manifest import CaptureError, Chapter, Clip

if TYPE_CHECKING:
    import httpx

CHAPTER_CLOCK_PRECONDITION = (
    "first_start chapter timing started before the welcome screen was ready"
)


def _chapter_elapsed(chapter_started: float | None) -> float:
    """The chapter clock's elapsed time; a clock that never started fails by name."""
    if chapter_started is None:
        raise CaptureError(CHAPTER_CLOCK_PRECONDITION)
    return time.monotonic() - chapter_started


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
    recording_started = time.monotonic()
    chapter_started: float | None = None
    chapters: list[Chapter] = []

    def elapsed() -> float:
        return _chapter_elapsed(chapter_started)

    def begin() -> float:
        now = elapsed()
        if chapters:
            chapters[-1] = replace(chapters[-1], end=now)
        return now

    def end(start: float, identifier: str, locator: Locator) -> None:
        title, caption = copy[identifier]
        chapters.append(
            Chapter(
                id=identifier,
                title=title,
                caption=caption,
                start=start,
                end=elapsed(),
                focus=focus_for_locator(locator),
            )
        )

    def hold(seconds: float) -> None:
        page.wait_for_timeout(int(seconds * 1000))

    page.goto("/")
    welcome = page.get_by_role("heading", name="Step in. Your unwritten work awaits.")
    expect(welcome).to_be_visible()
    page.get_by_role("radio", name="English").check()
    hold(0.3)
    trim_before = time.monotonic() - recording_started
    chapter_started = time.monotonic()

    start = 0.0
    hold(2.4)
    end(start, "welcome", welcome)

    start = begin()
    page.get_by_role("link", name="»Dead Signal«").click()
    expect(page).to_have_url(re.compile(r"/setup/basis\?demo=dead-signal$"))
    basis = page.get_by_role("heading", name="How would you like to begin your literary work?")
    expect(basis).to_be_visible()
    title = page.get_by_label("Working title (bound)")
    genre = page.get_by_label("Genre (bound)")
    expect(title).to_be_disabled()
    expect(title).to_have_value("Dead Signal")
    expect(genre).to_be_disabled()
    expect(genre).to_have_value("Science Fiction")
    hold(2.6)
    end(start, "basis", title)

    start = begin()
    page.get_by_role("button", name="Continue to step 2 — dramaturgy & structure").click()
    expect(page).to_have_url(re.compile(r"/setup/structure(?:\?.*)?$"))
    structure = page.get_by_role("heading", name="Dramaturgic framework & narrative architecture")
    expect(structure).to_be_visible()
    typology = page.get_by_role("radio", name="The Architect (Plotter)")
    typology.check()
    expect(typology).to_be_checked()
    form = page.get_by_role("radio", name="Classic three-act arc")
    form.check()
    expect(form).to_be_checked()
    hold(2.8)
    end(start, "structure", form)

    start = begin()
    page.get_by_role("button", name="Continue to step 3 — AI partner & causality rules").click()
    expect(page).to_have_url(re.compile(r"/setup/ai-rules(?:\?.*)?$"))
    rules = page.get_by_role("heading", name="How should your AI partner work with you?")
    expect(rules).to_be_visible()
    role = page.get_by_role("radio", name="Silent archivist & fact-checker")
    role.check()
    expect(role).to_be_checked()
    canon = page.get_by_role("slider", name="Canon strictness")
    expect(canon).to_have_value("3")
    hold(2.6)
    end(start, "ai_rules", role)

    start = begin()
    with page.expect_response(
        lambda response: response.url.endswith("/api/setup") and response.request.method == "POST"
    ) as setup:
        page.get_by_role("button", name="Continue to step 4 — provisioning & start").click()
    if not setup.value.ok:
        raise CaptureError(f"setup request was refused with status {setup.value.status}")
    expect(page).to_have_url(re.compile(r"/setup/provisioning(?:\?.*)?$"))
    provisioning = page.get_by_role(
        "heading", name="Your atelier for “Dead Signal” is being bound."
    )
    expect(provisioning).to_be_visible()
    expect(page.get_by_text("Ready (100%)", exact=True)).to_be_visible()
    hold(3.0)
    end(start, "provisioning", provisioning)

    start = begin()
    page.get_by_role("link", name="Back to the library overview").click()
    expect(page).to_have_url(re.compile(r"/$"))
    library = page.get_by_role("heading", name="The Bookshelf")
    expect(library).to_be_visible()
    book = page.get_by_role("heading", name="Dead Signal", level=2)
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

    hold(3.0)
    end(start, "library", book)

    duration = elapsed() + 0.4
    chapters[-1] = replace(chapters[-1], end=duration)
    return Clip(
        id="first_start",
        src="captures/first_start.webm",
        duration=duration,
        chapters=tuple(chapters),
        suggestions=(),
        trim_before=trim_before,
    )
