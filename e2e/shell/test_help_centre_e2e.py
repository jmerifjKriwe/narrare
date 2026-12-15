"""The help centre drives the real stack: browser, API and Postgres.

The shell-level leg (the TopBar's help chip and the dialog it opens belong
to the shell, not to any capability): the chip opens the Help Centre on the
shared ``help-centre`` surface, a writing topic's body reads with its real
heading and no frontmatter, and under a stored German locale a topic with
no German translation shows its English body under the honest fallback
hint rather than an empty dialog. The phone-width leg proves the chip the
jsdom suite cannot measure stays visible and the page fits at 390 px.

Every test opens on a freshly installed instance (``conftest.py`` empties
the database and completes setup through the real API) and switches the
stored locale through the settings PATCH before the first navigation — the
shell adopts it at boot, as the language switcher's own write does.
"""

import time
from contextlib import suppress
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Error, Page, Route, expect

from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.viewport import assert_page_fits
from e2e.shell.helpers import set_locale

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

# The shell's own faces, per locale (i18n catalogs, read literally).
HELP_CHIP_EN = "Help"
HELP_CHIP_DE = "Hilfe"
DIALOG_TITLE_EN = "Help Centre"
DIALOG_TITLE_DE = "Hilfe-Zentrum"
FALLBACK_HINT_EN = "Shown in English — this topic has no translation in your language yet."
FALLBACK_HINT_DE = (
    "Wird auf Englisch gezeigt — für dieses Thema gibt es noch keine Übersetzung in deiner Sprache."
)

# The settled chrome's skip link and the published page names (D1/D5), in
# the stored German the shell adopts at boot.
SKIP_LINK_DE = "Zum Hauptinhalt springen"
SHELF_TITLE_DE = "Das Bücherregal"
SETTINGS_TITLE_DE = "Atelier-Einstellungen"

# One writing topic, named by its registry title; its body's own sentence is
# the proof the English text arrived (the topic exists only in English).
WRITING_TOPIC = "The Writing Workspace"
WRITING_BODY = "is where a book is written"


def _open_help(page: Page, chip: str, title: str) -> None:
    """The TopBar's help chip opens the dialog; its heading names the face."""
    page.get_by_role("button", name=chip, exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_role("heading", name=title, exact=True)).to_be_visible()
    expect(dialog).to_have_attribute("aria-modal", "true")


def _open_writing_topic(page: Page) -> None:
    """The dialog lists every topic by capability; pick the writing one."""
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name=WRITING_TOPIC, exact=True).click()
    expect(dialog.get_by_role("heading", name=WRITING_TOPIC, exact=True)).to_be_visible()
    expect(dialog).to_contain_text(WRITING_BODY)


def test_help_opens_from_the_shell_and_a_writing_topic_reads_without_frontmatter(
    page: Page, installed: Stack
) -> None:
    """In English: the chip opens the centre, the writing topic's body leads
    with its real heading, no frontmatter line reaches the reader, and no
    fallback hint stands — the topic is at home in this language."""
    set_locale("en")
    page.goto(BASE + "/")
    chip = page.get_by_role("button", name=HELP_CHIP_EN, exact=True)
    expect(chip).to_be_visible()

    _open_help(page, HELP_CHIP_EN, DIALOG_TITLE_EN)
    _open_writing_topic(page)

    dialog = page.get_by_role("dialog")
    # The stripped body: the frontmatter the generator removes never renders.
    expect(dialog).not_to_contain_text("surfaces:")
    expect(dialog).not_to_contain_text("topic: workspace")
    expect(dialog.get_by_text(FALLBACK_HINT_EN)).to_have_count(0)
    assert_accessible(page)

    # A press on the scrim corner closes (the Dialog's scrim dismiss), and
    # focus returns to the chip that opened it (#1426: the dismissing press
    # must not blur the pending unmount return).
    page.mouse.click(8, 8)
    expect(dialog).to_have_count(0)
    expect(chip).to_be_focused()


def test_the_german_face_shows_the_english_body_under_the_fallback_hint(
    page: Page, installed: Stack
) -> None:
    """No German topic exists yet: under the stored German locale the same
    writing topic shows its English body, named as English by the German
    hint above it — never an empty dialog, never English passed off as German."""
    set_locale("de")
    page.goto(BASE + "/")
    chip = page.get_by_role("button", name=HELP_CHIP_DE, exact=True)
    expect(chip).to_be_visible()

    _open_help(page, HELP_CHIP_DE, DIALOG_TITLE_DE)
    _open_writing_topic(page)

    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text(FALLBACK_HINT_DE)).to_be_visible()
    assert_accessible(page)


def test_the_help_chip_stays_visible_and_the_page_fits_on_a_phone(
    page: Page, installed: Stack
) -> None:
    """390 px: the chip the jsdom suite cannot measure stands inside the
    viewport beside the folded word chip, the page fits, and the dialog it
    opens fits the phone too."""
    set_locale("de")
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(BASE + "/")
    chip = page.get_by_role("button", name=HELP_CHIP_DE, exact=True)
    expect(chip).to_be_visible()
    box = chip.bounding_box()
    assert box is not None, "the help chip did not render"
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390, box
    assert_page_fits(page)

    _open_help(page, HELP_CHIP_DE, DIALOG_TITLE_DE)
    dialog_box = page.get_by_role("dialog").bounding_box()
    assert dialog_box is not None, "the help dialog did not render"
    assert dialog_box["x"] >= 0 and dialog_box["x"] + dialog_box["width"] <= 390, dialog_box
    assert_accessible(page)


def _hold(page: Page, pattern: str) -> list[Route]:
    """Keep every matching request pending until the test releases it."""
    held: list[Route] = []

    def hold(route: Route) -> None:
        held.append(route)

    page.route(pattern, hold)
    return held


def _wait_held(page: Page, held: list[Route]) -> None:
    deadline = time.monotonic() + 15
    while not held and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    assert held, "the held ask never reached the route handler"


def _release(page: Page, pattern: str, held: list[Route]) -> None:
    for route in held:
        with suppress(Error):
            route.continue_()
    page.unroute(pattern)


def test_the_first_tab_reaches_the_skip_link_and_activation_lands_on_main(
    page: Page, installed: Stack
) -> None:
    """Settled chrome (D5): the first Tab lands on the skip link, it stands
    visible while focused, and activating it moves focus to the one
    ``#main`` — exactly one main and one banner header in the settled view."""
    set_locale("de")
    page.goto(BASE + "/")
    skip = page.get_by_role("link", name=SKIP_LINK_DE, exact=True)
    expect(skip).to_have_count(1)
    expect(page.get_by_role("main")).to_have_count(1)
    expect(page.get_by_role("banner")).to_have_count(1)

    page.keyboard.press("Tab")
    expect(skip).to_be_visible()
    assert skip.evaluate("el => el === document.activeElement")

    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement?.id") == "main"
    assert_accessible(page)


def test_the_boot_face_carries_no_skip_link_until_the_chrome_settles(
    page: Page, installed: Stack
) -> None:
    """While the settings ask pends, the boot branch is the face: it keeps
    the single ``#main`` contract and renders no skip link (D5 settled-only);
    releasing the ask settles the chrome, whose first focusable is the link."""
    set_locale("de")
    held = _hold(page, "**/api/settings*")
    try:
        page.goto(BASE + "/")
        expect(page.get_by_test_id("shell-boot")).to_be_visible(timeout=30_000)
        _wait_held(page, held)
        expect(page.get_by_role("link", name=SKIP_LINK_DE, exact=True)).to_have_count(0)
        expect(page.get_by_role("main")).to_have_count(1)
        assert_accessible(page)
    finally:
        _release(page, "**/api/settings*", held)
    expect(page.get_by_role("heading", name=SHELF_TITLE_DE, exact=True)).to_be_visible(
        timeout=30_000
    )
    expect(page.get_by_role("link", name=SKIP_LINK_DE, exact=True)).to_have_count(1)


def test_the_topbar_crumb_and_tab_read_the_published_page_title(
    page: Page, installed: Stack
) -> None:
    """D1: the TopBar's second crumb and the tab both wear the name the page
    publishes through ``usePageTitle`` — on the shelf and on the settings
    hub, whose published name is its own heading, never a computed face."""
    set_locale("de")
    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE_DE, exact=True)).to_be_visible()
    banner = page.get_by_role("banner")
    expect(banner.get_by_text(SHELF_TITLE_DE, exact=True)).to_be_visible()
    assert page.title() == f"{SHELF_TITLE_DE} — Narrare"
    assert_accessible(page)

    page.goto(BASE + "/settings")
    expect(page.get_by_role("heading", name=SETTINGS_TITLE_DE, exact=True)).to_be_visible()
    banner = page.get_by_role("banner")
    expect(banner.get_by_text(SETTINGS_TITLE_DE, exact=True)).to_be_visible()
    assert page.title() == f"{SETTINGS_TITLE_DE} — Narrare"
    assert_accessible(page)
