# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The release-notes dialog drives the real stack from the shell banner.

The shell-level leg (the update banner and the dialog it opens belong to
the shell, not to any capability): with the release source seeded to a
newer tag before the first navigation, the banner mounts on a fresh
instance, its door opens the notes dialog, the close button takes the
initial focus, and Escape closes the dialog with focus back on the
opener. The deep walk — overflow, dismissal and interval — is the
settings leg's own; this leg proves only that the dialog is reachable
from the shell in a fresh-environment run.

The release source is ``ReleaseVendor`` (a real local HTTP server named
by the shell stack's ``NARRE_UPDATE_CHECK_URL``), so the check, the JSON
parse and the browser's rendering are the product's own, only GitHub is
not. The vendor is reset in ``finally``: it is session-scoped and shared
by every module of this suite, and a later test must not inherit a
standing release.

The stored locale is switched to German through the settings PATCH
before the first navigation — the shell adopts it at boot, as the
language switcher's own write does — and the browser context is pinned
to de-DE in ``conftest.py``, so the German face is the deterministic one.
"""

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, expect

from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import ATTACH, WEB_URL
from app.kernel.version import __version__
from e2e.shell.helpers import set_locale

if TYPE_CHECKING:
    from app.kernel.testing.release_vendor import ReleaseVendor
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

RELEASE_TAG = "v999.0.0"
RELEASE_URL = f"https://example.test/narrare/{RELEASE_TAG}"
RELEASE_NOTES = f"## Was ist neu\n\n- Narrare {RELEASE_TAG} nennt seinen Namen im Banner."

# The shell's own faces, per locale (i18n catalogs, read literally).
BANNER_DE = f"Narrare {RELEASE_TAG} ist verfügbar"
HEADING_DE = f"Was sich in {RELEASE_TAG} geändert hat"
NOTES_HEADING = "Was ist neu"
NOTES_BUTTON_DE = "Versionshinweise"
CLOSE_DE = "Schließen"


def test_the_release_notes_dialog_opens_from_the_shell_banner(
    page: Page, installed: Stack, release_vendor: ReleaseVendor
) -> None:
    """Seeded newer release: the banner names it, the door opens the dialog
    on the seeded notes with focus on the close button, axe is clean, and
    Escape closes the dialog with focus back on the banner's door.

    An attached stack cannot serve this face: the instance was already
    spawned with its own ``NARRE_UPDATE_CHECK_URL`` (the container gates
    run it ``off``), so the seeded vendor never reaches its API and the
    banner would time out unseen. Skip by name instead.
    """
    if ATTACH:
        pytest.skip(
            "the seeded release needs a spawned stack: an attached instance"
            " brings its own NARRE_UPDATE_CHECK_URL"
        )
    release_vendor.state.update(tag=RELEASE_TAG, notes=RELEASE_NOTES, url=RELEASE_URL)
    try:
        set_locale("de")
        page.goto(BASE + "/")

        banner = page.get_by_test_id("update-banner")
        expect(banner).to_be_visible(timeout=15000)
        expect(banner).to_contain_text(BANNER_DE)

        opener = banner.get_by_role("button", name=NOTES_BUTTON_DE, exact=True)
        opener.click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_be_visible()
        expect(dialog.get_by_role("heading", name=HEADING_DE, exact=True)).to_be_visible()
        expect(dialog.get_by_role("heading", name=NOTES_HEADING, exact=True)).to_be_visible()

        header_close = dialog.get_by_role("button", name=CLOSE_DE, exact=True).first
        expect(header_close).to_be_focused()
        assert_accessible(page)

        # The Dialog scrim carries no tab stop (Issue #1397 Task 10): it is
        # a presentation surface, and the only Close doors are the panel's
        # own — the header cross and the footer button.
        scrim = page.get_by_test_id("dialog-scrim")
        expect(scrim).to_have_count(1)
        scrim_facts = scrim.evaluate(
            "element => ({ tag: element.tagName, tabindex: element.getAttribute('tabindex') })"
        )
        assert scrim_facts == {"tag": "DIV", "tabindex": None}, scrim_facts
        expect(page.get_by_role("button", name=CLOSE_DE, exact=True)).to_have_count(2)

        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(opener).to_be_focused()
    finally:
        release_vendor.state.update(tag=__version__, notes="", url="")
