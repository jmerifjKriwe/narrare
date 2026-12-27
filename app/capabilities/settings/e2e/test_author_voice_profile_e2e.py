"""The author voice profile on the real stack (contract 2.3, Task 3): the
Stimmprofil section proven over browser, API and Postgres.

The walk follows the section's own contract: a user-wide save at the
Atelier-Standard scope persists across a reload; switching the scope
picker to a book opens on the resolved default, and a dirtied save there
writes that book's override — a reload reads the override back for that
book and the default for another book and for the Atelier-Standard. The
novel's author byline is seeded through the writing API and asserted
byte-identical after every voice save (spec A5: saving a voice profile
never writes a byline). A held scope-switch read proves the form rests
disabled while a book's resolved read is in flight, opens enabled on the
seeded values, and saves the first edit to that book's row while the
default stands. The section clears the axe floor with the page.
"""

import contextlib
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Page, Route, expect

from app.capabilities.settings.e2e.helpers import (
    api_client,
    create_novel,
    goto_settings,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

HEADING = t("settings.voice.heading")
SCOPE_LABEL = t("settings.voice.scope.label")
SAVE = t("settings.voice.save")
DIRTY = t("settings.voice.dirty")
DICTION_LABEL = t("settings.voice.core.diction")
TENSE_LABEL = t("settings.voice.narrative.tense")
CATCH_LABEL = t("settings.voice.core.catchphrases")

BYLINE = "Erika Quell"


def _read_profile(novel_id: str | None = None) -> dict[str, Any]:
    with api_client() as client:
        response = client.get(
            "/api/settings/voice-profile",
            params={"novel_id": novel_id} if novel_id is not None else None,
        )
    response.raise_for_status()
    row: dict[str, Any] = response.json()
    return row


def _await_profile(novel_id: str | None = None, **fields: Any) -> dict[str, Any]:
    """Poll the profile read until the row answers ``fields`` — the browser
    write's landing on the wire, not a sleep-and-hope."""
    deadline = time.monotonic() + 10.0
    row = _read_profile(novel_id)
    while time.monotonic() < deadline:
        if all(row[key] == value for key, value in fields.items()):
            return row
        time.sleep(0.1)
        row = _read_profile(novel_id)
    raise AssertionError(f"the voice profile never answered {fields!r}; last read: {row!r}")


def _seed_profile(**fields: Any) -> None:
    """Seed the user-wide default voice row through the API, before the page opens."""
    with api_client() as client:
        response = client.patch("/api/settings/voice-profile", json=fields)
    response.raise_for_status()


def _set_byline(novel_id: str) -> None:
    with api_client() as client:
        response = client.patch(f"/api/writing/novels/{novel_id}", json={"author": BYLINE})
    response.raise_for_status()


def _read_byline(novel_id: str) -> str | None:
    with api_client() as client:
        response = client.get(f"/api/writing/novels/{novel_id}")
    response.raise_for_status()
    novel: dict[str, Any] = response.json()
    author: str | None = novel["author"]
    return author


def _voice_section(page: Page):
    return page.locator("section").filter(has=page.get_by_role("heading", name=HEADING))


def _scope(page: Page):
    return page.get_by_label(SCOPE_LABEL)


def _save_voice(page: Page) -> None:
    page.get_by_role("button", name=SAVE).click()
    expect(page.get_by_text(DIRTY)).to_have_count(0)


def test_the_author_voice_profile_round_trips_per_scope(page: Page, installed: Stack) -> None:
    dead_signal = create_novel("Dead Signal")
    other_book = create_novel("Zweites Buch")
    _set_byline(dead_signal)
    assert _read_byline(dead_signal) == BYLINE

    goto_settings(page)
    section = _voice_section(page)
    expect(section.get_by_role("heading", name=HEADING)).to_be_visible()

    # The honest blank: no row stands at either scope, and no example
    # content pretends to be the author's voice (spec G5/A7).
    expect(page.get_by_label(DICTION_LABEL)).to_have_value("")
    expect(page.get_by_label(TENSE_LABEL)).to_have_value("")
    expect(page.get_by_label(CATCH_LABEL)).to_have_value("")
    expect(_scope(page)).to_have_value("")

    # The user-wide save at the Atelier-Standard scope.
    page.get_by_label(DICTION_LABEL).fill("Knapp und klar")
    page.get_by_label(TENSE_LABEL).fill("Präsens")
    page.get_by_label(CATCH_LABEL).fill("Hör zu.\nKomm her.")
    _save_voice(page)
    saved = _await_profile(diction="Knapp und klar", catchphrases=["Hör zu.", "Komm her."])
    assert saved["subject_kind"] == "author"
    assert saved["entity_id"] is None
    assert saved["novel_id"] is None
    assert _read_byline(dead_signal) == BYLINE

    # Reload: the default persists, byte for byte.
    goto_settings(page)
    expect(page.get_by_label(DICTION_LABEL)).to_have_value("Knapp und klar")
    expect(page.get_by_label(CATCH_LABEL)).to_have_value("Hör zu.\nKomm her.")

    # The book scope opens on the resolved default; a dirtied save writes
    # Dead Signal's own override row.
    _scope(page).select_option(value=dead_signal)
    expect(page.get_by_label(DICTION_LABEL)).to_have_value("Knapp und klar")
    page.get_by_label(DICTION_LABEL).fill("Nur für Dead Signal")
    _save_voice(page)
    override = _await_profile(
        dead_signal,
        diction="Nur für Dead Signal",
        tense="Präsens",
        catchphrases=["Hör zu.", "Komm her."],
    )
    assert override["novel_id"] == dead_signal
    assert _read_byline(dead_signal) == BYLINE

    # Reload: the override stands for its book, the default everywhere
    # else — the other book and the Atelier-Standard itself.
    goto_settings(page)
    _scope(page).select_option(value=dead_signal)
    expect(page.get_by_label(DICTION_LABEL)).to_have_value("Nur für Dead Signal")
    # The diction-only book edit inherited tense and catchphrases from the
    # default (copy-on-first-write): they survive the reload, not blanked.
    expect(page.get_by_label(TENSE_LABEL)).to_have_value("Präsens")
    expect(page.get_by_label(CATCH_LABEL)).to_have_value("Hör zu.\nKomm her.")

    _scope(page).select_option(value=other_book)
    expect(page.get_by_label(DICTION_LABEL)).to_have_value("Knapp und klar")

    _scope(page).select_option(value="")
    expect(page.get_by_label(DICTION_LABEL)).to_have_value("Knapp und klar")
    expect(page.get_by_label(TENSE_LABEL)).to_have_value("Präsens")

    # The byline never moved: saving voice profiles writes no byline (A5).
    assert _read_byline(dead_signal) == BYLINE
    assert_accessible(page)


def test_the_scope_switch_holds_the_book_read_until_seeded(page: Page, installed: Stack) -> None:
    """A scope switch keeps the controls disabled while the book's resolved read
    is held in flight, then enables them with the seeded values; the first edit
    saves to that book's row while the default stands."""
    first_book = create_novel("Dead Signal")
    second_book = create_novel("Zweites Buch")
    _seed_profile(diction="Knapp und klar", tense="Präsens")

    goto_settings(page)
    expect(_scope(page)).to_have_value("")
    diction = page.get_by_label(DICTION_LABEL)
    expect(diction).to_have_value("Knapp und klar")
    expect(diction).to_be_enabled()

    held: list[Route] = []

    def _hold_book_read(route: Route) -> None:
        request = route.request
        query = parse_qs(urlparse(request.url).query)
        if request.method != "GET" or query.get("novel_id") != [first_book]:
            route.continue_()
            return
        held.append(route)

    page.route("**/api/settings/voice-profile*", _hold_book_read)
    try:
        _scope(page).select_option(value=first_book)
        # Wait through Playwright's own pump: the route callback runs on the
        # same synchronous dispatcher, so a blocking wait can starve it.
        deadline = time.monotonic() + 10
        while not held and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert held, "the book's voice-profile GET never reached the route handler"
        expect(diction).to_be_disabled()
        expect(page.get_by_label(TENSE_LABEL)).to_be_disabled()
        with page.expect_response(
            lambda answer: (
                answer.request.method == "GET"
                and "/api/settings/voice-profile" in answer.url
                and parse_qs(urlparse(answer.url).query).get("novel_id") == [first_book]
            )
        ) as answered:
            held.pop(0).continue_()
        assert answered.value.status == 200
    finally:
        page.unroute("**/api/settings/voice-profile*", _hold_book_read)
        for route in held:
            with contextlib.suppress(Exception):
                route.continue_()

    expect(diction).to_have_value("Knapp und klar")
    expect(diction).to_be_enabled()
    expect(page.get_by_label(TENSE_LABEL)).to_have_value("Präsens")

    diction.fill("Nur für Dead Signal")
    _save_voice(page)
    override = _await_profile(first_book, diction="Nur für Dead Signal")
    assert override["novel_id"] == first_book
    assert override["tense"] == "Präsens"
    default = _read_profile()
    assert default["novel_id"] is None
    assert default["diction"] == "Knapp und klar"
    assert default["tense"] == "Präsens"
    assert second_book != first_book
    assert _read_profile(second_book)["diction"] == "Knapp und klar"


def test_the_voice_section_alone_clears_the_accessibility_floor(
    page: Page, installed: Stack
) -> None:
    """The section's own face — scope picker, core textareas, list hints,
    narrative inputs, footer — under axe, on the blank form."""
    book = create_novel("Dead Signal")
    goto_settings(page)
    expect(_voice_section(page).get_by_role("heading", name=HEADING)).to_be_visible()
    expect(_scope(page)).to_have_value("")
    _scope(page).select_option(value=book)
    expect(page.get_by_label(DICTION_LABEL)).to_have_value("")
    assert_accessible(page)
    assert page.url.startswith(WEB_URL)
