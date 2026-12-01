"""The writing surface at phone viewport sizes (#1011): browser, API, Postgres.

This leg drives a **fine-pointer desktop window** set to 360 and 390 px — the
same shape the issue's audit measured. It is not a touch device: the coarse
pointer's 168 px rail is the separate shell case #1138 (and the reason the
prose floor below is not asserted sharply yet).

The workspace's three desktop columns used to stand side by side at every
width: at 390 px the 280 px explorer and the 320 px inspector left the
editor at exactly 0 px, and the topbar's rigid right cluster pushed the
document to ~484 px. This leg opens the shelf and the workspace at 360 and
390 px, proves the page fits, opens a scene through the visible structure
door, types through the visible prose and reloads the row's own words.
Every phone face clears the same axe WCAG A/AA floor the desktop faces ride.
"""

import re
from typing import TYPE_CHECKING, Any, cast

import pytest
from playwright.sync_api import Page, expect

from app.capabilities.writing.e2e.conftest import (
    create_chapter,
    create_novel,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.viewport import assert_page_fits

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL
PROSE = "Szenenprosa"

EXPLORER = 'aside[aria-label="Manuskript-Explorer"]'
DOCK = 'aside[aria-label="Inspektor"]'


def _seed() -> str:
    """Two scenes under one chapter: the last-created leads (the workspace's
    last-edited rule), and the first scene is the one opened by hand."""
    novel = create_novel("Der schmale Raum", target_words=50000)
    chapter = create_chapter(str(novel["id"]), "Erstes Kapitel")
    write_scene(str(chapter["id"]), "Ein Wort hier.", title="Erste Szene")
    write_scene(str(chapter["id"]), "Noch ein Wort.", title="Zweite Szene")
    return str(novel["id"])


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
    expect(page.get_by_role("heading", name="Das Bücherregal")).to_be_visible()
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
    # The prose box is 268 px at 390 and ~240 px at 360: the shell's reserved
    # 64 px rail is why the harness's 320 px prose floor cannot be asserted
    # here. The sharp `assert_page_fits(prose_selector=…)` belongs to the
    # shell nav-drawer follow-up (#1138), which frees the rail's width.
    assert prose["width"] > 200, geometry

    # The structure is one visible door away; the drawer covers the editor
    # without widening the page.
    page.get_by_role("button", name="Struktur").click()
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
    page.get_by_role("button", name="Prüfung").click()
    expect(page.locator(DOCK)).to_be_visible()
    assert_page_fits(page)
    assert_accessible(page)
    page.keyboard.press("Escape")
    expect(page.locator(DOCK)).to_be_hidden()
    assert_page_fits(page)


def test_the_small_tablet_holds_the_axis_and_folds_the_chips(page: Page, installed: Stack) -> None:
    """700 px is inside sm but below md: the rail's content axis must already
    hold (`sm:pl`, not `md:pl`), and the word and save chips must still be
    folded — the pair that buys the axis its room (#1011)."""
    novel_id = _seed()
    page.set_viewport_size({"width": 700, "height": 1000})
    page.goto(f"{BASE}/novels/{novel_id}")
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    assert_page_fits(page)
    breadcrumb = page.locator('header a[href="/"]').first.bounding_box()
    assert breadcrumb is not None, "the topbar breadcrumb did not render"
    assert breadcrumb["x"] >= 64, breadcrumb
    header = page.locator("header")
    expect(header.get_by_test_id("topbar-words")).to_be_hidden()
    expect(header.get_by_test_id("topbar-save")).to_be_hidden()


def test_the_tablet_keeps_the_content_axis_and_fits(page: Page, installed: Stack) -> None:
    """768 px is the md side of the same band: the axis holds and the word and
    save chips are back (the desktop-near counter-check to the 700 px leg)."""
    novel_id = _seed()
    page.set_viewport_size({"width": 768, "height": 1024})
    page.goto(f"{BASE}/novels/{novel_id}")
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    assert_page_fits(page)
    breadcrumb = page.locator('header a[href="/"]').first.bounding_box()
    assert breadcrumb is not None, "the topbar breadcrumb did not render"
    assert breadcrumb["x"] >= 64, breadcrumb
    header = page.locator("header")
    expect(header.get_by_test_id("topbar-words")).to_be_visible()
    expect(header.get_by_test_id("topbar-save")).to_be_visible()


def test_the_empty_sheet_keeps_the_structure_door(page: Page, installed: Stack) -> None:
    """The empty chapter carries no ribbon — the phone's structure door must
    not depend on one, or a new book cannot be filled from a phone."""
    novel = create_novel("Das leere Telefonbuch")
    create_chapter(str(novel["id"]), "Erstes Kapitel")
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{BASE}/novels/{novel['id']}")
    expect(page.get_by_text("Erste Szene starten").first).to_be_visible()
    assert_page_fits(page)
    page.get_by_role("button", name="Struktur").click()
    expect(page.locator(EXPLORER)).to_be_visible()
    expect(page.get_by_role("button", name="Neue Szene")).to_be_visible()
    assert_page_fits(page)
