"""The shell's wait and failure faces drive the real stack (#1384).

Each face is held or refused at the one seam that can actually reach it:

- Boot loading (``shell-boot``): ``/api/settings`` is *held*, never refused.
  ``useSettingsQuery`` turns a refusal into the empty row, so an aborted
  settings ask opens no face at all; held, the query pends and the root
  renders its boot shell until the ask settles.
- Root error: ``/api/setup/status`` is refused. The status query throws on
  a non-OK answer, the route gate ensures it, and the throw lands on the
  root's error component (heading, alert, retry).
- Shelf error: only the novels ask is refused while setup, settings and
  activity answer, so the shelf mounts and renders its own alert and
  retry from the novels query alone. Refusing activity as well would put
  a second, identically named retry on the banner and race this one's
  locator.
- Route loading (``shell-route-loading``): delaying ``/api/**`` can never
  reach this face. The wait has two seams — the router Match Suspense
  boundary when a lazy chunk suspends at render, and the router's
  ``defaultPendingComponent`` when the match is still pending during
  the load phase. The held-chunk click drives the first seam or the
  second (either renders the same face); the held setup gate on a cold
  load of ``/statistics`` can only ever reach the second, because the
  chunk is not held and the page cannot render — let alone suspend —
  while its gate is pending. Neither seam may stand as a blank main.

The holds keep the ``Route`` and answer nothing (the mobile suite's
deterministic pattern): the ask pends, the dispatcher stays free, and the
test releases it itself — no sleeping handler that could let a face pass
vacuously. Every face carries its visibility assertions and the axe floor.
"""

import re
import time
from contextlib import suppress
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Error, Page, Route, expect

from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL


def _hold(page: Page, pattern: str) -> list[Route]:
    """Keep every matching ``Route`` pending until the test releases it."""
    held: list[Route] = []

    def hold(route: Route) -> None:
        # Keep the Route, answer nothing: the ask pends until released.
        held.append(route)

    page.route(pattern, hold)
    return held


def _wait_held(page: Page, held: list[Route]) -> None:
    """Wait for the interception itself, not the page's mood."""
    deadline = time.monotonic() + 15
    while not held and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    assert held, "the held ask never reached the route handler"


def _release(page: Page, pattern: str, held: list[Route]) -> None:
    for route in held:
        # The browser may already have settled this ask (aborted and
        # re-issued while held): nothing is left to release on it, and
        # failing the release would mask the face the test just proved.
        with suppress(Error):
            route.continue_()
    page.unroute(pattern)


def test_the_boot_face_stands_while_the_settings_ask_pends(page: Page, installed: Stack) -> None:
    """Held settings, settled everything else: the boot shell is the face."""
    held = _hold(page, "**/api/settings*")
    try:
        page.goto(BASE + "/")
        expect(page.get_by_test_id("shell-boot")).to_be_visible(timeout=30_000)
        _wait_held(page, held)
        assert_accessible(page)
    finally:
        _release(page, "**/api/settings*", held)
    # Released, the gate opens onto the installed shelf.
    expect(page.get_by_role("heading", name=t("writing.shelf.title"))).to_be_visible(timeout=30_000)


def test_the_root_error_face_answers_a_refused_setup_status(page: Page, installed: Stack) -> None:
    """Refused setup status: the root error component, with its retry."""
    page.route("**/api/setup/status*", lambda route: route.abort())
    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=t("shell.error"))).to_be_visible(timeout=30_000)
    expect(page.get_by_role("alert")).to_be_visible()
    expect(page.get_by_role("button", name=t("shell.retry"))).to_be_visible()
    assert_accessible(page)


def test_the_shelf_error_face_answers_a_refused_novels_ask(page: Page, installed: Stack) -> None:
    """Refused novels alone: the shelf's own alert and retry, scoped."""
    page.route("**/api/writing/novels*", lambda route: route.abort())
    page.goto(BASE + "/")
    alert = page.get_by_role("alert").filter(
        has=page.get_by_role("heading", name=t("writing.shelf.error.title"))
    )
    expect(alert).to_be_visible(timeout=30_000)
    expect(alert.get_by_role("button", name=t("writing.shelf.error.retry"))).to_be_visible()
    assert_accessible(page)


def test_the_route_loading_face_stands_while_the_chunk_pends(page: Page, installed: Stack) -> None:
    """Held StatisticsPage chunk, in-app navigation: the loading face
    stands instead of a blank main while the chunk is awaited."""
    page.goto(BASE + "/")
    door = page.get_by_role("link", name=t("writing.shelf.banner.stats"))
    expect(door).to_be_visible(timeout=30_000)
    held = _hold(page, "**/*StatisticsPage*")
    try:
        door.click()
        _wait_held(page, held)
        expect(page.get_by_test_id("shell-route-loading")).to_be_visible(timeout=30_000)
        assert_accessible(page)
    finally:
        _release(page, "**/*StatisticsPage*", held)
    expect(page.get_by_test_id("shell-route-loading")).to_be_hidden(timeout=90_000)
    # Post-release completion is one stage: chunk download/compile + mount
    # replaces the loading face; the heading stands with the mount while its
    # data ask pends. Under full-suite/CI load that stage exceeded the 30s
    # budget (CI e2e-suites shell job 152454070375 at 6d8aa459b; local
    # verify-all on 441957e70; 2026-12-15 verify-all: loading face still visible
    # after 30s, E2E 1 failed/292 passed) while isolated runs pass in seconds —
    # both waits carry the load-sized 90s budget.
    expect(page.get_by_role("heading", name=t("writing.statistics.title"))).to_be_visible(
        timeout=90_000
    )


def test_the_pending_face_stands_while_the_setup_gate_pends(page: Page, installed: Stack) -> None:
    """Held setup gate on a cold load: the match itself is pending, so
    only the router's pending component can show the face — no chunk
    suspension is involved."""
    held = _hold(page, "**/api/setup/status*")
    try:
        page.goto(BASE + "/statistics")
        _wait_held(page, held)
        expect(page.get_by_test_id("shell-route-loading")).to_be_visible(timeout=30_000)
        assert_accessible(page)
    finally:
        _release(page, "**/api/setup/status*", held)
    expect(page.get_by_role("heading", name=t("writing.statistics.title"))).to_be_visible(
        timeout=30_000
    )


def test_the_language_menu_marks_the_current_language(page: Page, installed: Stack) -> None:
    """Task 11: the chrome language menu carries the radio state — the
    current language (Deutsch on the installed stack) is checked, the
    others are not, and Escape folds the menu back onto the chip."""
    page.goto(BASE + "/")
    chip = page.get_by_role("button", name=re.compile("Sprache"))
    expect(chip).to_be_visible(timeout=30_000)
    chip.click()
    menu = page.get_by_role("menu", name=t("shell.language"))
    expect(menu).to_be_visible()
    current = menu.get_by_role("menuitemradio", name=re.compile("Deutsch"))
    expect(current).to_have_attribute("aria-checked", "true")
    other = menu.get_by_role("menuitemradio", name=re.compile("English"))
    expect(other).to_have_attribute("aria-checked", "false")
    assert_accessible(page)
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    expect(chip).to_be_focused()
