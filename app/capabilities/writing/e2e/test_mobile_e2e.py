"""The writing surface at phone viewport sizes (#1011, #1138): browser, API, Postgres.

Two kinds of small window, one law: below 1024 px (Tailwind's `lg`) the
shell's rail is a drawer, not a column, so the editor keeps the viewport
(DESIGN.md's viewport law). The fine-pointer legs drive a desktop window set
to 360 and 390 px; `test_the_rail_is_a_drawer_on_a_touch_phone` drives a real
phone context (`has_touch` + `is_mobile`) because `set_viewport_size` cannot
flip the pointer media — the coarse pointer's 168 px standing rail was exactly
the defect #1138 measured.

The workspace's three desktop columns used to stand side by side at every
width: at 390 px the 280 px explorer and the 320 px inspector left the
editor at exactly 0 px, and the topbar's rigid right cluster pushed the
document to ~484 px. This leg opens the shelf and the workspace at 360 and
390 px, proves the page fits, opens a scene through the visible structure
door, types through the visible prose and reloads the row's own words.
Every phone face clears the same axe WCAG A/AA floor the desktop faces ride.
"""

import re
import time
from collections.abc import Iterator  # noqa: TC003
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import Browser, FloatRect, Page, Request, Route, expect

from app.capabilities.writing.e2e.helpers import (
    create_chapter,
    create_novel,
    upload_passage,
    word_body,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import API_URL, WEB_URL
from app.kernel.testing.texts import t
from app.kernel.testing.viewport import assert_overlay, assert_page_fits

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL
PROSE = t("writing.workspace.editor.proseLabel")

EXPLORER = 'aside[aria-label="Manuskript-Explorer"]'
DOCK = f'aside[aria-label="{t("writing.workspace.dock.label")}"]'


def _seed() -> str:
    """Two scenes under one chapter: the last-created leads (the workspace's
    last-edited rule), and the first scene is the one opened by hand."""
    novel = create_novel("Der schmale Raum", target_words=50000)
    chapter = create_chapter(str(novel["id"]), "Erstes Kapitel")
    write_scene(str(chapter["id"]), "Ein Wort hier.", title="Erste Szene")
    write_scene(str(chapter["id"]), "Noch ein Wort.", title="Zweite Szene")
    return str(novel["id"])


@pytest.mark.parametrize("width", [360, 390])
def test_the_loading_faces_fit_on_a_phone(page: Page, installed: Stack, width: int) -> None:
    """#1212: the shelf's loading faces measured wider than main on a 360 px
    phone while their queries were in flight — the one-off CI overflow's exact
    state. The banner skeleton's fixed ``w-80`` bone is a min-content floor its
    centered column cannot pay (368 > 360 at 360 px; at 390 it overhangs only
    the card). Both loading faces are held open here and measured where the
    failing leg measured: 360 and 390 both stay clean.

    The holds are the knowledge suite's pattern (the entity interview's
    deterministic turns, and the HeyDeer review of #1213): the handler keeps
    the ``Route`` and returns — the ask stays pending, the dispatcher stays
    free — and the test itself waits for the interception, measures, releases
    the novels ask and measures again. A sleeping handler could release both
    holds before the first measure and let the test pass vacuously."""
    _seed()
    page.set_viewport_size({"width": width, "height": 844})
    held: list[Route] = []

    def hold(route: Route) -> None:
        # Keep the Route, answer nothing: the ask pends until the test
        # releases it. Returning immediately leaves the dispatcher free.
        held.append(route)

    page.route("**/api/writing/novels*", hold)
    page.route("**/api/writing/activity*", hold)
    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=t("writing.shelf.title"))).to_be_visible()
    # The skeletons stand only while the asks are held, so wait for the
    # handlers themselves — the interception, not the page's mood.
    deadline = time.monotonic() + 10
    while len(held) < 2 and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    assert len(held) == 2, "the loading asks never reached the route handlers"
    # Both loading faces at once: the shelf skeleton and the banner's bones.
    assert_page_fits(page)
    # Novels land, the banner's ask is still held: the loaded shelf under the
    # banner skeleton — the state the CI measure caught (368 > 360).
    for route in held:
        if "novels" in route.request.url:
            route.continue_()
    expect(page.get_by_role("heading", name="Der schmale Raum", exact=True)).to_be_visible(
        timeout=30_000
    )
    assert_page_fits(page)


@pytest.fixture
def phone(browser: Browser) -> Iterator[Page]:
    """A real phone context: coarse pointer, touch, a 390 px viewport.

    ``page.set_viewport_size`` only changes the size — the pointer media of
    the window stays fine, so a narrow desktop window never enters the coarse
    branch #1138 rode. The suite pins its browser language (``de-DE``) in
    ``app/capabilities/conftest.py``; a hand-made context must repeat it or
    the machine's locale decides whether the assertions can pass.
    """
    context = browser.new_context(
        viewport={"width": 390, "height": 844},
        has_touch=True,
        is_mobile=True,
        device_scale_factor=3,
        locale="de-DE",
    )
    page = context.new_page()
    yield page
    context.close()


def _assert_breadcrumb_follows_door(breadcrumb: FloatRect, door: FloatRect) -> None:
    """The crumb sits one gap after the door, never an indent behind it.

    Below lg the rail leaves the layout; an indent returning (`sm:pl` reading
    a non-zero `--rail-width` again) would push the crumb right by the rail's
    width and fail here — a bare `>= door end` would have accepted it.
    """
    end = door["x"] + door["width"]
    assert end <= breadcrumb["x"] <= end + 9, (breadcrumb, door)


def _rail_box(page: Page) -> dict[str, Any]:
    """The rail's own box and visibility in the viewport — the drawer's proof
    that it left the layout rather than sitting beside the editor."""
    measured: object = page.evaluate(
        """() => {
          const rail = document.getElementById("shell-rail");
          if (rail === null) return null;
          const rect = rail.getBoundingClientRect();
          return {
            x: rect.x,
            width: rect.width,
            visibility: getComputedStyle(rail).visibility,
          };
        }"""
    )
    if not isinstance(measured, dict):
        pytest.fail(f"the rail measurement came back malformed: {measured!r}")
    return cast("dict[str, Any]", measured)


def _switcher_row_geometry(page: Page, title_fragment: str) -> dict[str, Any]:
    """One switcher row's measured geometry (Task 11 fix leg): the active
    dot's right edge against the row's inner right edge, and the row's own
    scroll/client widths — the spill a non-shrinking row shows here."""
    measured: object = page.evaluate(
        """(fragment) => {
          const rows = [...document.querySelectorAll('[role="menuitem"]')];
          const row = rows.find((candidate) => candidate.textContent.includes(fragment));
          if (row === undefined) return null;
          const dot = row.querySelector('span[class*="rounded-full"]');
          const rowRect = row.getBoundingClientRect();
          const style = getComputedStyle(row);
          const innerRight =
            rowRect.right -
            parseFloat(style.borderRightWidth) -
            parseFloat(style.paddingRight);
          return {
            dotRight: dot === null ? null : dot.getBoundingClientRect().right,
            innerRight,
            scrollWidth: row.scrollWidth,
            clientWidth: row.clientWidth,
          };
        }""",
        title_fragment,
    )
    if not isinstance(measured, dict):
        pytest.fail(f"the switcher row measurement came back malformed: {measured!r}")
    return cast("dict[str, Any]", measured)


def _geometry(page: Page) -> dict[str, Any]:
    """The editor and prose boxes in one layout read: a zero-width editor is
    the defect this leg exists to catch, so it is measured, not inferred."""
    measured: object = page.evaluate(
        """() => {
          const box = (selector) => {
            const element = document.querySelector(selector);
            if (element === null) return null;
            const rect = element.getBoundingClientRect();
            return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
          };
          return {
            editor: box('section[aria-label="Editor"]'),
            prose: box('.ProseMirror'),
            viewport: [window.innerWidth, window.innerHeight],
          };
        }"""
    )
    if not isinstance(measured, dict):
        pytest.fail(f"the geometry measurement came back malformed: {measured!r}")
    return cast("dict[str, Any]", measured)


@pytest.mark.parametrize("width", [360, 390])
def test_the_workspace_opens_a_scene_and_types_on_a_phone(
    page: Page, installed: Stack, width: int
) -> None:
    novel_id = _seed()
    page.set_viewport_size({"width": width, "height": 844})

    # The shelf: no editor on screen, the whole page must fit — the topbar's
    # rigid cluster was the measured overflow (~484 px).
    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=t("writing.shelf.title"))).to_be_visible()
    assert_page_fits(page)
    assert_accessible(page)

    # The workspace: the editor holds a real width, and the page still fits.
    page.goto(f"{BASE}/novels/{novel_id}")
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    assert_page_fits(page)
    geometry = _geometry(page)
    editor = geometry["editor"]
    prose = geometry["prose"]
    assert isinstance(editor, dict) and isinstance(prose, dict), geometry
    assert editor["width"] >= width - 70, geometry
    # Below lg the rail is a drawer now (#1138), so the editor owns the
    # viewport here; the touch leg beside this one asserts the prose floor
    # sharply in the coarse-pointer context the defect rode.
    assert prose["width"] > 200, geometry

    # The structure is one visible door away; the drawer covers the editor
    # without widening the page.
    page.get_by_role("button", name=t("writing.workspace.mobile.structure")).click()
    expect(page.locator(EXPLORER)).to_be_visible()
    assert_page_fits(page)
    assert_accessible(page)

    # Open the first scene through the visible tree; selecting closes the
    # drawer, so the prose is on screen again.
    page.get_by_role("button", name=re.compile("Szene 1 · Erste Szene")).click()
    expect(page.get_by_role("heading", name="Erste Szene", exact=True)).to_be_visible()
    expect(page.locator(EXPLORER)).to_be_hidden()
    assert_page_fits(page)

    # The sentence reaches the row through the real autosave, and the
    # reload reads it back from the server.
    with page.expect_response(
        lambda response: (
            "/api/writing/scenes/" in response.url
            and response.request.method == "PUT"
            and response.status == 200
        ),
        timeout=15_000,
    ):
        page.get_by_role("textbox", name=PROSE).click()
        page.keyboard.type("Auf dem Telefon geschrieben.")
    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Auf dem Telefon geschrieben.")

    # The inspector is the second door: it covers, fits and answers Escape.
    page.get_by_role("button", name=t("writing.workspace.mobile.inspector")).click()
    expect(page.locator(DOCK)).to_be_visible()
    assert_page_fits(page)
    assert_accessible(page)
    page.keyboard.press("Escape")
    expect(page.locator(DOCK)).to_be_hidden()
    assert_page_fits(page)


def test_the_rail_is_a_drawer_on_a_touch_phone(phone: Page, installed: Stack) -> None:
    """#1138: `pointer: coarse` used to stand the rail open as a 168 px
    column, so a 390 px phone kept ~222 px of editor and ~164 px of prose.
    DESIGN.md asks for a drawer under 1024 px: the rail leaves the layout,
    the topbar's door opens it over the page, and the editor keeps the width.
    The drawer answers Escape, owns the foreground, and never squeezes the
    editor — the page's own structure drawer keeps working beside it."""
    novel_id = _seed()
    phone.goto(f"{BASE}/novels/{novel_id}")
    expect(phone.get_by_role("textbox", name=PROSE)).to_be_visible()

    # The context really is the phone the defect rode: coarse pointer, touch,
    # the 390 px layout viewport (the `is_mobile` flag needs the meta tag).
    assert phone.evaluate("matchMedia('(pointer: coarse)').matches")
    assert phone.evaluate("matchMedia('(max-width: 64rem)').matches")
    assert phone.evaluate("navigator.maxTouchPoints > 0")
    assert phone.viewport_size == {"width": 390, "height": 844}

    # The editor keeps the phone. RED before the fix: the standing 168 px
    # rail left ~222 px of editor at this viewport — the assertion the
    # fine-pointer legs have always made, now on the context the defect rode.
    geometry = _geometry(phone)
    editor = geometry["editor"]
    assert isinstance(editor, dict), geometry
    assert editor["width"] >= 390 - 70, geometry
    # The prose also clears its 320 px content floor — the sharp check the
    # fine-pointer leg could not make while the 64 px rail took its share.
    assert_page_fits(phone, prose_selector=".ProseMirror")

    # Closed: the rail sits off-canvas outside the layout, not beside the
    # editor; the navigation is not in the reading order until its door opens.
    closed_box = _rail_box(phone)
    assert closed_box["visibility"] == "hidden", closed_box
    assert closed_box["x"] + closed_box["width"] <= 0, closed_box
    assert_accessible(phone)

    door = phone.get_by_role("button", name=t("shell.nav.label"), exact=True)
    rail = phone.locator("#shell-rail")
    door.click()
    expect(rail).to_be_visible()
    # The covered chrome is inert behind the sheet: the header (this door's
    # own home), the release strip and the page landmark leave the a11y tree,
    # so a screen reader cannot browse or activate them while it stands.
    assert phone.evaluate("document.querySelector('header').hasAttribute('inert')")
    assert phone.evaluate("document.querySelector('#main').hasAttribute('inert')")
    # The same rail, open: its nav is the page's navigation, and it covers
    # the editor instead of pushing it (a fixed sheet, no width delta).
    expect(rail.get_by_role("link", name=t("shell.nav.editor"))).to_be_visible()
    assert_page_fits(phone)
    assert_accessible(phone)
    assert_overlay(
        phone, editor_selector='section[aria-label="Editor"]', panel_selector="#shell-rail"
    )

    # Escape closes the sheet and hands focus back to its door.
    phone.keyboard.press("Escape")
    expect(rail).to_be_hidden()
    expect(door).to_be_focused()
    assert not phone.evaluate("document.querySelector('header').hasAttribute('inert')")
    assert_page_fits(phone)

    # The scrim is the touch surface's second exit.
    door.click()
    expect(rail).to_be_visible()
    phone.get_by_test_id("rail-scrim").click()
    expect(rail).to_be_hidden()
    expect(door).to_be_focused()

    # Two drawers, one keyboard: with the workspace's structure drawer open
    # the shell drawer opens above it, Escape folds the shell's first, and
    # the page's drawer still stands for its own close.
    phone.get_by_role("button", name=t("writing.workspace.mobile.structure")).click()
    expect(phone.locator(EXPLORER)).to_be_visible()
    door.click()
    expect(rail).to_be_visible()
    phone.keyboard.press("Escape")
    expect(rail).to_be_hidden()
    expect(phone.locator(EXPLORER)).to_be_visible()
    phone.get_by_role("button", name=t("writing.workspace.mobile.close")).click()
    expect(phone.locator(EXPLORER)).to_be_hidden()
    assert_page_fits(phone)


def test_the_switcher_menu_escapes_the_drawer(phone: Page, installed: Stack) -> None:
    """The switcher's menu, opened from inside the sheet, must render outside
    the aside (#1138 review): the drawer's `translate` makes the aside the
    containing block of a fixed descendant and its `overflow-hidden` clipped
    the 240 px menu to a ~26 px sliver, so no row was hit-testable. The menu
    is portaled to <body>; this leg proves it and holds the whole area."""
    novel = create_novel("Der schmale Raum")
    chapter = create_chapter(str(novel["id"]), "Erstes Kapitel")
    write_scene(str(chapter["id"]), "Ein Wort hier.", title="Erste Szene")
    phone.goto(f"{BASE}/novels/{novel['id']}")
    expect(phone.get_by_role("textbox", name=PROSE)).to_be_visible()

    door = phone.get_by_role("button", name=t("shell.nav.label"), exact=True)
    door.click()
    rail = phone.locator("#shell-rail")
    expect(rail).to_be_visible()

    rail.get_by_role("button", name=re.compile("Aktives Buch")).click()
    menu = phone.get_by_role("menu", name=t("shell.rail.menu.title"))
    expect(menu).to_be_visible()
    box = menu.bounding_box()
    assert box is not None, "the switcher menu did not render"
    # The whole menu is inside the phone's viewport — not a clipped sliver.
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390, box
    # Task 11: the menu docks beside the switcher chip — the rect-based
    # 4px gap off the trigger's right edge, clamped into the viewport on
    # both axes (the shared Menu's portal-right measure).
    trigger_box = rail.get_by_role("button", name=re.compile("Aktives Buch")).bounding_box()
    assert trigger_box is not None, "the switcher trigger did not render"
    viewport = phone.viewport_size
    assert viewport is not None, "the phone viewport did not measure"
    expected_left = max(
        8,
        min(
            trigger_box["x"] + trigger_box["width"] + 4,
            viewport["width"] - 8 - box["width"],
        ),
    )
    assert abs(box["x"] - expected_left) < 2, (box, trigger_box, expected_left)
    expected_top = max(8, min(trigger_box["y"], viewport["height"] - 8 - box["height"]))
    assert abs(box["y"] - expected_top) < 2, (box, trigger_box, expected_top)

    row = menu.get_by_role("menuitem", name=re.compile("Der schmale Raum"))
    row_box = row.bounding_box()
    assert row_box is not None, "the book row did not render"
    # The row is really on top at its own centre: a menuitem answers the
    # hit-test. Before the portal this point hit the scrim (the table's
    # elementFromPoint(250, 157) repro).
    hit = phone.evaluate(
        """([x, y]) => {
          const element = document.elementFromPoint(x, y);
          return element !== null && element.closest('[role="menuitem"]') !== null;
        }""",
        [row_box["x"] + row_box["width"] / 2, row_box["y"] + row_box["height"] / 2],
    )
    assert hit is True, (box, row_box)

    # Task 11 fix: the active dot pins to the row's inner right edge and
    # the row never overflows its own box — both need the min-w-0 flex-1
    # text container as a direct row child (a non-shrinking wrapper span
    # leaves the dot ~28px inside and lets long titles spill).
    geometry = _switcher_row_geometry(phone, "Der schmale Raum")
    assert geometry["dotRight"] is not None, geometry
    assert abs(geometry["dotRight"] - geometry["innerRight"]) <= 1, geometry
    assert geometry["scrollWidth"] <= geometry["clientWidth"], geometry

    # Choosing the active book closes the menu and folds the sheet.
    row.click()
    expect(menu).to_have_count(0)
    expect(rail).to_be_hidden()
    expect(door).to_be_focused()


def test_the_switcher_menu_truncates_a_long_book_title(phone: Page, installed: Stack) -> None:
    """Task 11 fix: a book title longer than the 240 px menu truncates
    inside its switcher row — the row's scrollWidth never exceeds its
    clientWidth, so no title text spills past the panel — and the active
    row's dot still pins to the row's inner right edge."""
    long_title = "Ein sehr langer Buchtitel der die ganze Menuebreite sprengt"
    novel = create_novel(long_title)
    chapter = create_chapter(str(novel["id"]), "Erstes Kapitel")
    write_scene(str(chapter["id"]), "Ein Wort hier.", title="Erste Szene")
    phone.goto(f"{BASE}/novels/{novel['id']}")
    expect(phone.get_by_role("textbox", name=PROSE)).to_be_visible()

    door = phone.get_by_role("button", name=t("shell.nav.label"), exact=True)
    door.click()
    rail = phone.locator("#shell-rail")
    expect(rail).to_be_visible()
    rail.get_by_role("button", name=re.compile("Aktives Buch")).click()
    menu = phone.get_by_role("menu", name=t("shell.rail.menu.title"))
    expect(menu).to_be_visible()

    row = menu.get_by_role("menuitem", name=re.compile("Ein sehr langer Buchtitel"))
    expect(row).to_be_visible()
    geometry = _switcher_row_geometry(phone, "Ein sehr langer Buchtitel")
    assert geometry["scrollWidth"] <= geometry["clientWidth"], geometry
    # The long title was just written, so its row is the active one: the
    # dot pins to the inner right edge there too.
    assert geometry["dotRight"] is not None, geometry
    assert abs(geometry["dotRight"] - geometry["innerRight"]) <= 1, geometry


def test_the_small_tablet_drawers_the_rail_and_folds_the_chips(
    page: Page, installed: Stack
) -> None:
    """700 px is inside sm but below md: the word and save chips are folded
    (#1011), and below lg the rail is a drawer (#1138) — its door stands at
    the topbar's left edge instead of a fixed 64 px indent, and the rail
    itself sits off-canvas until the door opens it."""
    novel_id = _seed()
    page.set_viewport_size({"width": 700, "height": 1000})
    page.goto(f"{BASE}/novels/{novel_id}")
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    assert_page_fits(page)
    door = page.get_by_role("button", name=t("shell.nav.label"), exact=True)
    expect(door).to_be_visible()
    breadcrumb = page.locator('header a[href="/"]').first.bounding_box()
    door_box = door.bounding_box()
    assert breadcrumb is not None, "the topbar breadcrumb did not render"
    assert door_box is not None, "the rail's door did not render"
    _assert_breadcrumb_follows_door(breadcrumb, door_box)
    expect(page.locator("#shell-rail")).to_be_hidden()
    header = page.locator("header")
    expect(header.get_by_test_id("topbar-words")).to_be_hidden()
    expect(header.get_by_test_id("topbar-save")).to_be_hidden()


def test_the_tablet_drawers_the_rail_and_returns_the_chips(page: Page, installed: Stack) -> None:
    """768 px is the md side of the same band: the word and save chips are
    back (the desktop-near counter-check to the 700 px leg), and the rail is
    still a drawer — it only returns to the layout at lg, 1024 px."""
    novel_id = _seed()
    page.set_viewport_size({"width": 768, "height": 1024})
    page.goto(f"{BASE}/novels/{novel_id}")
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    assert_page_fits(page)
    door = page.get_by_role("button", name=t("shell.nav.label"), exact=True)
    expect(door).to_be_visible()
    breadcrumb = page.locator('header a[href="/"]').first.bounding_box()
    door_box = door.bounding_box()
    assert breadcrumb is not None, "the topbar breadcrumb did not render"
    assert door_box is not None, "the rail's door did not render"
    _assert_breadcrumb_follows_door(breadcrumb, door_box)
    expect(page.locator("#shell-rail")).to_be_hidden()
    header = page.locator("header")
    expect(header.get_by_test_id("topbar-words")).to_be_visible()
    expect(header.get_by_test_id("topbar-save")).to_be_visible()


def test_the_desk_returns_the_rail_column_at_1024(page: Page, installed: Stack) -> None:
    """1024 px is `lg`, the line itself: the drawer's door is gone and the
    rail stands as the 64 px column again — the counter-check that the
    drawer is a viewport law and not the new permanent shell."""
    novel_id = _seed()
    page.set_viewport_size({"width": 1024, "height": 800})
    page.goto(f"{BASE}/novels/{novel_id}")
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    assert_page_fits(page)
    # The door is a below-lg control only (located by its ARIA wiring, not by
    # role: a hidden control is outside the role tree, so a role query would
    # pass vacuously). The count first keeps "not vacuous" literal: Playwright
    # passes `to_be_hidden` for a locator that matches nothing.
    door = page.locator('header button[aria-controls="shell-rail"]')
    expect(door).to_have_count(1)
    expect(door).to_be_hidden()
    rail = page.locator("#shell-rail")
    expect(rail).to_be_visible()
    expect(rail.get_by_role("navigation", name=t("shell.nav.label"))).to_be_visible()
    rail_box = rail.bounding_box()
    assert rail_box is not None, "the standing rail did not render"
    assert rail_box["width"] >= 60, rail_box  # the 64 px fine-pointer column
    # The content axis is back: the topbar is indented by the rail's width.
    breadcrumb = page.locator('header a[href="/"]').first.bounding_box()
    assert breadcrumb is not None, "the topbar breadcrumb did not render"
    assert breadcrumb["x"] >= 64, breadcrumb


def test_the_empty_sheet_keeps_the_structure_door(page: Page, installed: Stack) -> None:
    """The empty chapter carries no ribbon — the phone's structure door must
    not depend on one, or a new book cannot be filled from a phone."""
    novel = create_novel("Das leere Telefonbuch")
    create_chapter(str(novel["id"]), "Erstes Kapitel")
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{BASE}/novels/{novel['id']}")
    expect(page.get_by_text(t("writing.workspace.emptyChapter.title")).first).to_be_visible()
    assert_page_fits(page)
    page.get_by_role("button", name=t("writing.workspace.mobile.structure")).click()
    expect(page.locator(EXPLORER)).to_be_visible()
    expect(page.get_by_role("button", name=t("writing.workspace.tree.newScene"))).to_be_visible()
    assert_page_fits(page)


@pytest.mark.parametrize("width", [360, 390])
def test_the_statistics_page_fits_a_phone(page: Page, installed: Stack, width: int) -> None:
    """The statistics page at phone width: the page fits, axe is clean, and
    the 365-day window switches in — the chart scrolls inside its own
    region, the page itself never overflows (#1037, D3-A)."""
    novel = create_novel(
        "Ein sehr langer Buchtitel, der auf einem schmalen Handy nicht überlaufen darf"
    )
    chapter = create_chapter(str(novel["id"]), "Erstes Kapitel")
    write_scene(str(chapter["id"]), word_body(10))
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{BASE}/statistics")
    expect(page.get_by_role("heading", name=t("writing.statistics.title"))).to_be_visible()
    # A long-form report page: it scrolls vertically inside the shell's
    # main by design, so only the width faces judge it — those are the
    # ones a too-wide selector would break.
    assert_page_fits(page, document_scrolls=True)
    page.get_by_role("button", name=t("writing.statistics.window.365"), exact=True).click()
    expect(page.locator("[data-day]")).to_have_count(365)
    assert_page_fits(page, document_scrolls=True)
    assert_accessible(page)


def _mobile_passage(token: str) -> str:
    """One corpus passage carrying the token the question shares with it
    (the chat leg's shape — the fake answers the first source line)."""
    base_text = (
        "Der Leuchtturmwaerter zaehlte " + token + " Boote im Hafen und notierte "
        "jede Ankunft sorgfaeltig im Logbuch der Station"
    )
    text = base_text
    filler = " und pruefte die Liste gegen das Schichtbuch"
    while len(text.split()) < 16:
        text += filler
    return text + "."


def _mobile_scene_body(scene_id: str) -> str:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/writing/scenes/{scene_id}")
    response.raise_for_status()
    return str(response.json()["body"])


def _watch_mobile_puts(page: Page) -> list[dict[str, Any]]:
    """Every scene PUT the phone page sends — the zero-PUT oracle. Callers
    clear the list only after the answer has settled."""
    writes: list[dict[str, Any]] = []

    def record(request: Request) -> None:
        if request.method == "PUT" and "/api/writing/scenes/" in request.url:
            try:
                payload = request.post_data_json
            except Exception:
                payload = None
            writes.append({"url": request.url, "payload": payload})

    page.on("request", record)
    return writes


def test_the_sink_proposal_survives_the_phone_drawer_and_rejects_exactly(
    phone: Page, installed: Stack
) -> None:
    """Stage 2 mobile leg (spec 8.11 item 9, ruling R9): inside the phone
    drawer a door click stands the proposal WITHOUT stealing focus into
    the inert editor beneath (the drawer keeps the floor — Task 2's focus
    guard proven end to end); closing the drawer reveals ghost and bar
    in the prose, and tapping «Verwerfen» restores the exact body with
    zero scene PUTs."""
    body = "Der Nebel kam von See."
    novel = create_novel("Das Telefon-Sink-Buch")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    scene = write_scene(str(chapter["id"]), body, title="Die Szene")
    novel_id, scene_id = str(novel["id"]), str(scene["id"])
    token = uuid4().hex[:8]
    passage = _mobile_passage(token)
    upload_passage(f"Quelle-{token}.md", passage)
    question = f"Wo zaehlte der Leuchtturmwaerter die {token} Boote?"

    phone.goto(f"{BASE}/novels/{novel_id}")
    prose = phone.get_by_role("textbox", name=PROSE)
    expect(prose).to_be_visible()
    writes = _watch_mobile_puts(phone)

    phone.get_by_role("button", name=t("writing.workspace.mobile.inspector")).click()
    expect(phone.locator(DOCK)).to_be_visible()
    # The desktop door, verbatim: the foot chip navigates to the narratrix
    # dock, mounting the chat face. By the time the composer exists the
    # drawer stands closed again (observed on the phone context), so it
    # reopens onto the mounted face before the question is sent.
    phone.get_by_role("button", name=re.compile(t("writing.workspace.dock.assistant"))).click()
    phone.wait_for_selector("#chat-composer-field", state="attached", timeout=15_000)
    if not phone.locator(DOCK).is_visible():
        phone.get_by_role("button", name=t("writing.workspace.mobile.inspector")).click()
    expect(phone.locator(DOCK)).to_be_visible()
    composer = phone.get_by_label(t("writing.chat.placeholder"), exact=True)
    expect(composer).to_be_visible(timeout=15_000)
    composer.fill(question)
    phone.get_by_role("button", name=t("writing.chat.send")).click()
    expect(phone.get_by_test_id("chat-insert-at-cursor")).to_be_visible(timeout=30_000)

    writes.clear()
    phone.get_by_test_id("chat-insert-at-cursor").click()
    # The focus guard (spec 8.7): the proposal stands WITHOUT stealing
    # focus into the inert editor beneath the drawer. The clicked door
    # unmounts with the actions row, so the floor falls to <body> (or
    # stays in the drawer) — never into the prose textbox.
    focus_state = phone.evaluate(
        "() => { const el = document.activeElement; "
        "const closest = el && el.closest ? el.closest.bind(el) : () => null; "
        "return { inEditor: !!closest('[role=\"textbox\"]'), "
        "inDrawer: !!closest('#workspace-dock-panel') }; }"
    )
    assert not focus_state["inEditor"], focus_state
    expect(prose.get_by_test_id("sink-ghost")).to_have_count(1)

    phone.keyboard.press("Escape")
    expect(phone.locator(DOCK)).to_be_hidden()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    expect(phone.get_by_test_id("sink-accept")).to_be_visible()
    expect(phone.get_by_test_id("sink-reject")).to_be_visible()
    assert_accessible(phone)
    phone.wait_for_timeout(1200)
    assert writes == []
    assert _mobile_scene_body(scene_id) == body

    phone.get_by_test_id("sink-reject").tap()
    expect(prose.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(phone.get_by_test_id("sink-bar")).to_have_count(0)
    phone.wait_for_timeout(1200)
    assert writes == []
    assert _mobile_scene_body(scene_id) == body
