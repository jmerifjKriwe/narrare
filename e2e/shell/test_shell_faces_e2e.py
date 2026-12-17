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
from playwright.sync_api import Browser, Error, Page, Route, expect

from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t
from e2e.shell.helpers import DATABASE, complete_setup, delete_novel

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

# The route-loading test's own budget (#1412 recurrence, CI run
# 49604234583): its stages sum well past the module's 240s func timeout
# under CI stall load, so the worker was killed mid-mount-wait instead
# of failing the heading assertion. 480s covers the honest stage sum
# (goto 30 + door 30 + held 15 + face 30 + axe + release 90 + mount 240
# + hidden 30 + slack), and the release/mount waits derive from the deadline
# below so a genuine stall still fails as an assertion first. A request that
# never answers is not a budget problem (#1467: the held chunk's submodule
# asks were orphaned by route teardown, see _release).
_ROUTE_LOADING_TIMEOUT_S = 480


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


@pytest.fixture(scope="module")
def _statistics_chunk_warmed(browser: Browser, stack: Stack) -> None:
    """Warm the dev-server transform for the statistics graph, once.

    Module-scoped (once per worker) and outside any test's timed
    function: the route-loading test used to carry this warmup in its
    body, where its 90s budget stacked on the stages the 240s func
    timeout then killed mid-assert (#1412 recurrence, CI run
    49604234583). The measured page keeps its own cold context, so its
    chunk request still pends at the hold — only the server-side
    transform cache is warm.

    The one-time install mirrors ``installed`` (function-scoped, so a
    module fixture cannot depend on it): ``installed`` re-installs
    before every test anyway, so this reset is overwritten losslessly.
    """
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    warm_context = browser.new_context(locale="de-DE")
    try:
        warm = warm_context.new_page()
        warm.goto(BASE + "/statistics")
        expect(warm.get_by_role("heading", name=t("writing.statistics.title"))).to_be_visible(
            timeout=90_000
        )
    finally:
        warm_context.close()


def _release(page: Page, pattern: str, held: list[Route]) -> None:
    """Drop the hold, then answer every route it kept.

    The drain is a loop over a list the route handler appends to from the
    dispatcher thread: a one-shot iteration could leave a late ask
    intercepted forever. Unrouting first stops new matches, and the
    pop-loop then answers whatever is left.

    The route-loading hang itself was upstream: Chromium request pauses
    were orphaned when the page's last route went away
    (microsoft/playwright#43619, fixed in 1.65 and floored in pyproject).
    This helper is the code that drops that last route, so its release
    stays a drain rather than a one-shot snapshot.
    """
    page.unroute(pattern)
    while held:
        route = held.pop()
        # The browser may already have settled this ask (aborted and
        # re-issued while held): nothing is left to release on it, and
        # failing the release would mask the face the test just proved.
        with suppress(Error):
            route.continue_()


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


@pytest.mark.timeout(_ROUTE_LOADING_TIMEOUT_S)
def test_the_route_loading_face_stands_while_the_chunk_pends(
    page: Page, installed: Stack, _statistics_chunk_warmed: None
) -> None:
    """Held StatisticsPage chunk, in-app navigation: the loading face
    stands instead of a blank main while the chunk is awaited."""
    # The transform warmup lives in the module-scoped fixture above —
    # outside this timed function, so its budget cannot stack toward
    # the kill analysed at _ROUTE_LOADING_TIMEOUT_S. The measured page
    # keeps a cold browser cache (its own context), so the chunk
    # request below still pends at the hold.
    # Deadline-derived stage waits: caps unchanged (door/face 30s,
    # release 90s, mount 240s, hidden 30s), but the release wait
    # reserves the mount+hidden stages and the mount wait reserves the
    # hidden check, so a genuine stall fails as its own assertion
    # while budget remains — never as a worker-level timeout kill.
    deadline = time.monotonic() + _ROUTE_LOADING_TIMEOUT_S

    def remaining_ms(reserve_s: int) -> int:
        return max(1_000, int((deadline - reserve_s - time.monotonic()) * 1000))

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
        # suite's held-route pattern): the answer to the held ask is the
        # signal that the hold is gone, not a wall-clock hope.
        with page.expect_response(
            lambda answer: "StatisticsPage" in answer.url and answer.request.method == "GET",
            timeout=min(90_000, remaining_ms(240 + 30)),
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
    # consistency assert, not a stage. The cap is additionally bounded
    # by the deadline-derived remainder above (reserving 40s: the
    # hidden check's 30s plus a 10s tail, so it never races the
    # deadline kill by milliseconds), so the 480s func budget is never
    # the thing that fires.
    expect(page.get_by_role("heading", name=t("writing.statistics.title"))).to_be_visible(
        timeout=min(240_000, remaining_ms(40))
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
