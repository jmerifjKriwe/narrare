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

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, expect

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
