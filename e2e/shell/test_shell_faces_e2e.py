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
    # Warm the dev-server transform in a throwaway context first (#1412
    # recurrence, PR #1427 CI at 7e09a0531): the post-release stage used to
    # include the first Vite transform of the statistics graph, which under
    # full-suite load blew the 90s budget while isolated runs take seconds.
    # The measured page keeps a cold browser cache (its own context), so
    # the request below still pends at the hold — only the server-side
    # transform cache is warm, leaving download + mount as the timed stage.
    browser = page.context.browser
    assert browser is not None
    warm_context = browser.new_context(locale="de-DE")
    try:
        warm = warm_context.new_page()
        warm.goto(BASE + "/statistics")
        expect(warm.get_by_role("heading", name=t("writing.statistics.title"))).to_be_visible(
            timeout=90_000
        )
    finally:
        warm_context.close()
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
        # Synchronise the release on the chunk response itself (the settings
        # suite's held-route pattern): the resumed download completing is
        # the signal, not a wall-clock hope.
        with page.expect_response(
            lambda answer: "StatisticsPage" in answer.url and answer.request.method == "GET",
            timeout=90_000,
        ) as arrived:
            _release(page, "**/*StatisticsPage*", held)
    assert arrived.value.status == 200
    # One mount stage, one wait: the heading is the mount signal (the
    # fallback unmounts with it), so no second sequential budget stacks on
    # top. Measured derivation for this budget: with the transform warm and
    # every response in (chunk + submodules + setup-status all landed by
    # 4.1s in the instrumented leg failure), the mount itself is under
    # 0.5s of browser work — but whole-machine stall windows under the
    # 2-worker leg inflate seconds-fast neighbours to ~90s wall (CI run
    # 49579376420: the gw1 neighbour took 91s; local leg: mount still
    # pending 90s after its last input). 240s is ~2.6x the largest stall
    # quantum observed; the face-hidden check after the heading is then a
    # consistency assert, not a stage.
    expect(page.get_by_role("heading", name=t("writing.statistics.title"))).to_be_visible(
        timeout=240_000
    )
    expect(page.get_by_test_id("shell-route-loading")).to_be_hidden(timeout=30_000)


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
