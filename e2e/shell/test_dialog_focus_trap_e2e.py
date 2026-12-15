# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The shared Dialog's panel focus trap drives a real dialog in the browser.

Issue #1423: when the dialog panel itself holds focus, the shared modal
keyboard discipline must keep Tab and Shift+Tab inside the dialog instead of
stepping behind the scrim for one keypress. The shared `Dialog` panel carries
`tabIndex={-1}` (the landing fallback when no control takes focus), so the
panel is a legitimate focus holder; the real surface here is the shell's
`AiOffDialog` (the shared Dialog), opened from the settings AI-rules
master switch. Playwright arranges the panel-focused state on the panel
locator, then real browser key presses prove the wrap and the Escape answer.
"""

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Locator, Page, expect

from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t
from e2e.shell.helpers import set_locale

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL


def _open_ai_off_dialog(page: Page) -> tuple[Locator, Locator]:
    """Open the shared Dialog (AiOffDialog) through the settings AI-rules
    master switch; return the dialog and its opener."""
    set_locale("de")
    page.goto(BASE + "/settings/ai-regeln")
    expect(page.get_by_test_id("ai-rules-page")).to_be_visible(timeout=30000)
    expect(page.get_by_role("heading", name=t("settings.ai.heading"))).to_be_visible()
    switch = page.get_by_test_id("ai-master-switch")
    expect(switch).to_be_visible()
    switch.click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_text(t("app.aiOff.title"))).to_be_visible()
    return dialog, switch


def test_panel_focused_dialog_traps_tab_and_escape_answers(page: Page, installed: Stack) -> None:
    """Panel-focused Tab wraps to the first control and Shift+Tab to the last
    — never behind the scrim — while Escape still closes the dialog and
    returns focus to its opener."""
    dialog, opener = _open_ai_off_dialog(page)

    back = dialog.get_by_role("button", name=t("app.aiOff.back"), exact=True)
    expect(back).to_be_focused()
    checkbox = dialog.get_by_test_id("ai-off-acknowledge")
    continue_button = dialog.get_by_test_id("ai-off-continue")
    checkbox.check()
    expect(continue_button).to_be_enabled()

    # The panel-focused state (#1423): the panel is tabIndex=-1 and can hold
    # focus legitimately; Playwright arranges that state on the panel locator.
    dialog.focus()
    expect(dialog).to_be_focused()

    page.keyboard.press("Shift+Tab")
    expect(continue_button).to_be_focused()

    dialog.focus()
    expect(dialog).to_be_focused()
    page.keyboard.press("Tab")
    expect(checkbox).to_be_focused()

    dialog.focus()
    expect(dialog).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(opener).to_be_focused()
