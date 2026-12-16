# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The update check on the real stack: banner, notes and dismissal in a browser.

The release source is ``ReleaseVendor`` (a real local HTTP server named by the
settings stack's ``NARRE_UPDATE_CHECK_URL``), so the check, the JSON parse and
the browser's rendering are the product's own, only GitHub is not. The test
changes the vendor's mutable tag to a newer release, sees the banner after the
start check, opens the notes in the modal, ignores the version, and proves the
answer survived a fresh page load — the banner stays away. The walk also sets
the settings page's check interval and reads it back after the reload.

The vendor is reset and the dismissal neutralised in ``finally``: the settings
database is shared by every module of this suite, and a later test must not
inherit a standing release.
"""

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, expect

from app.capabilities.settings.e2e.helpers import (
    await_settings,
    dismiss_update,
    expect_settings,
    goto_settings,
    seed_settings,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.texts import t
from app.kernel.version import __version__

if TYPE_CHECKING:
    from app.kernel.testing.release_vendor import ReleaseVendor
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

RELEASE_TAG = "v999.0.0"
RELEASE_URL = f"https://example.test/narrare/{RELEASE_TAG}"
# Plain entries without links so the dialog's max-h-[80vh] body actually
# overflows and axe-core evaluates ``scrollable-region-focusable`` on it.
_OVERFLOW_ITEMS = "\n".join(
    f"- Hinweis {index}: Tastaturfokus und Scrollbereich für längere Versionshinweise."
    for index in range(1, 31)
)
RELEASE_NOTES = (
    f"## Was ist neu\n\n"
    f"- Narrare {RELEASE_TAG} nennt seinen Namen im Banner.\n\n"
    f"### Fehler behoben\n\n"
    f"- Nichts, was dich beim Schreiben stört.\n\n"
    f"### Weitere Hinweise\n\n"
    f"{_OVERFLOW_ITEMS}"
)

# The catalog's own words, pinned where the leg leans on them (de-DE context).
BANNER_DE = f"Narrare {RELEASE_TAG} ist verfügbar"
HEADING_DE = f"Was sich in {RELEASE_TAG} geändert hat"
NOTES_HEADING = "Was ist neu"
OPEN_RELEASE = t("shell.update.openRelease")
NOTES_BUTTON = t("shell.update.notes")
IGNORE = t("shell.update.ignore")
CLOSE = t("shell.update.close")
INTERVAL_LABEL = t("settings.update.label")
SAVE_INTERVAL = t("settings.update.save")


def test_the_newer_release_is_announced_read_and_dismissed(
    page: Page, installed: Stack, release_vendor: ReleaseVendor
) -> None:
    """The whole promise in one walk: the banner names the release, the modal
    reads its Markdown, the dismissal reaches the user row, and a reload keeps
    the banner away — no refresh tricks, the browser drives the real API."""
    release_vendor.state.update(tag=RELEASE_TAG, notes=RELEASE_NOTES, url=RELEASE_URL)
    try:
        # The walk owns its baseline: the shared row is seeded to the product
        # default before the start assertion leans on it (the cleanup restores
        # it too).
        seed_settings(update_check_interval_days=7)
        goto_settings(page)

        # The start check asks once the shell mounts; the banner names the
        # version the vendor serves.
        banner = page.get_by_test_id("update-banner")
        expect(banner).to_be_visible(timeout=15000)
        expect(banner).to_contain_text(BANNER_DE)

        # The notes door opens the modal on the release body: the dialog's
        # heading, the Markdown's own heading, and the link to the source.
        banner.get_by_role("button", name=NOTES_BUTTON).click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_be_visible()
        expect(dialog.get_by_role("heading", name=HEADING_DE)).to_be_visible()
        expect(dialog.get_by_role("heading", name=NOTES_HEADING)).to_be_visible()
        expect(dialog.get_by_role("link", name=OPEN_RELEASE)).to_have_attribute("href", RELEASE_URL)

        # The scroll region overflows and stays keyboard-reachable even when
        # the notes hold no links: initial focus lands on the header close
        # button and Tab moves it straight onto the scroll body.
        header_close = dialog.get_by_role("button", name=CLOSE, exact=True).first
        expect(header_close).to_be_focused()
        scroll_region = dialog.get_by_test_id("release-notes-body")
        expect(scroll_region).to_have_attribute("tabindex", "0")
        measured = scroll_region.evaluate(
            """(element) => ({
                scrollHeight: element.scrollHeight,
                clientHeight: element.clientHeight,
            })"""
        )
        assert measured["scrollHeight"] > measured["clientHeight"], measured
        page.keyboard.press("Tab")
        expect(scroll_region).to_be_focused()
        assert_accessible(page)

        # Ignore this version: the dialog closes, the strip goes at once, and
        # the write lands on the user row.
        dialog.get_by_role("button", name=IGNORE).click()
        expect(banner).to_have_count(0)

        # The dismissed strip took its opener with it: focus falls to the
        # shell's one main landmark, never to <body> (Issue #1397 Task 10).
        expect(page.locator("#main")).to_be_focused()

        # The settings section's interval writes through the same row: set it
        # to one day, prove the server keeps it, then the reload below reads
        # the field back — the browser's value and the row are one truth.
        interval = page.get_by_label(INTERVAL_LABEL)
        expect(interval).to_have_value("7")
        interval.fill("1")
        page.get_by_role("button", name=SAVE_INTERVAL).click()
        await_settings(update_check_interval_days=1)

        # A fresh page load asks again (force=true) and shows nothing: the
        # dismissal the browser posted is the server's own answer now. The
        # interval survives the reload, read from the row.
        with page.expect_response(
            lambda response: "/api/updates" in response.url and "force" in response.url
        ) as read:
            page.reload()
        assert read.value.ok, read.value.status
        # The response that would re-render the banner is the proof, not a
        # fixed sleep: the server answers that the version is dismissed and no
        # newer one exists, so the browser has nothing to announce.
        answer = read.value.json()
        assert answer["update_available"] is False
        assert answer["dismissed"] is True
        # The network is idle once the reload's check has settled, so the
        # absence below cannot pass before a late re-render arrives.
        page.wait_for_load_state("networkidle")
        expect_settings(page)
        expect(page.get_by_label(INTERVAL_LABEL)).to_have_value("1")
        expect(page.get_by_test_id("update-banner")).to_have_count(0)
        expect(page.get_by_test_id("update-toast")).to_have_count(0)
    finally:
        # The suite shares this database and this worker's vendor: leave both
        # as a fresh instance would have them — the default interval included.
        release_vendor.state.update(tag=__version__, notes="", url="")
        dismiss_update(__version__)
        seed_settings(update_check_interval_days=7)
