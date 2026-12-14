"""The shell's wait and failure faces drive the real stack (#1384).

Each face is held or refused at the one seam that can actually reach it:

- Boot loading (``shell-boot``): ``/api/settings`` is *held*, never refused.
  ``useSettingsQuery`` turns a refusal into the empty row, so an aborted
  settings ask opens no face at all; held, the query pends and the root
  renders its boot shell until the ask settles.
- Root error: ``/api/setup/status`` is refused. The status query throws on
  a non-OK answer, the route gate ensures it, and the throw lands on the
  root's error component (heading, alert, retry).
- Shelf error: the novels ask is refused while setup and settings answer,
  so the shelf mounts and renders its own alert and retry from the novels
  query alone (the activity ask only drives the banner).
- Route loading (``shell-route-loading``): the fallback is the shell's
  Suspense boundary for lazy chunks, so delaying ``/api/**`` can never
  reach it. The Vite dev module request for ``StatisticsPage`` is held
  instead, and the navigation is the shelf banner's own statistics door.

The holds keep the ``Route`` and answer nothing (the mobile suite's
deterministic pattern): the ask pends, the dispatcher stays free, and the
test releases it itself — no sleeping handler that could let a face pass
vacuously. Every face carries its visibility assertions and the axe floor.
"""

import time
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, Route, expect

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
    page.unroute(pattern)
    for route in held:
        route.continue_()


def test_the_boot_face_stands_while_the_settings_ask_pends(page: Page, installed: Stack) -> None:
    """Held settings, settled everything else: the boot shell is the face."""
    held = _hold(page, "**/api/settings*")
    page.goto(BASE + "/")
    expect(page.get_by_test_id("shell-boot")).to_be_visible(timeout=30_000)
    _wait_held(page, held)
    assert_accessible(page)
    _release(page, "**/api/settings*", held)
    # Released, the gate opens onto the installed shelf.
    expect(page.get_by_role("heading", name=t("writing.shelf.title"))).to_be_visible(timeout=30_000)


def test_the_root_error_face_answers_a_refused_setup_status(page: Page, installed: Stack) -> None:
    """Refused setup status: the root error component, with its retry."""
    page.route("**/api/setup/status*", lambda route: route.abort())
    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=t("shell.error"))).to_be_visible(timeout=60_000)
    expect(page.get_by_role("alert")).to_be_visible()
    expect(page.get_by_role("button", name=t("shell.retry"))).to_be_visible()
    assert_accessible(page)


def test_the_shelf_error_face_answers_a_refused_novels_ask(page: Page, installed: Stack) -> None:
    """Refused novels (and activity): the shelf's own alert and retry."""
    page.route("**/api/writing/novels*", lambda route: route.abort())
    page.route("**/api/writing/activity*", lambda route: route.abort())
    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=t("writing.shelf.error.title"))).to_be_visible(
        timeout=60_000
    )
    expect(page.get_by_role("button", name=t("writing.shelf.error.retry"))).to_be_visible()
    assert_accessible(page)


def test_the_route_loading_face_stands_while_the_chunk_pends(page: Page, installed: Stack) -> None:
    """Held StatisticsPage chunk, in-app navigation: the Suspense fallback."""
    page.goto(BASE + "/")
    door = page.get_by_role("link", name=t("writing.shelf.banner.stats"))
    expect(door).to_be_visible(timeout=30_000)
    held = _hold(page, "**/*StatisticsPage*")
    door.click()
    expect(page.get_by_test_id("shell-route-loading")).to_be_visible(timeout=30_000)
    _wait_held(page, held)
    assert_accessible(page)
    _release(page, "**/*StatisticsPage*", held)
    expect(page.get_by_role("heading", name=t("writing.statistics.title"))).to_be_visible(
        timeout=30_000
    )
