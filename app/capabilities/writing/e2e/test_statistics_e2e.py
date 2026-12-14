"""The statistics page drives the real stack: browser, API and Postgres.

The page is compared with the reading and with the ledger
(``daily_words``), never with hard-coded figures: a row the write path
stamps today is yesterday's row after UTC midnight, so every expected
value is read back from `get_activity()` or the ledger itself. Past days
cannot be seeded here — the helpers write through the real API, and
every row is stamped today — so the multi-day history is proven by the
backend and unit tests (spec §9); this leg proves reachability, the
window switch, the book choice, the goal line and the layout.
"""

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, Route, expect

from app.capabilities.writing.e2e.helpers import (
    DATABASE,
    create_chapter,
    create_novel,
    get_activity,
    set_daily_goal,
    set_theme,
    word_body,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t
from app.kernel.testing.viewport import assert_page_fits

if TYPE_CHECKING:
    from playwright.sync_api import Locator

    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

FIRST = "Dead Signal"
SECOND = "Klang der Gezeiten"


def _goto(page: Page) -> None:
    page.goto(f"{BASE}/statistics")
    expect(page.get_by_role("heading", level=1, name=t("writing.statistics.title"))).to_be_visible()


def _column(page: Page, day: str) -> Locator:
    return page.locator(f"[data-day='{day}']")


def _figure(page: Page, label: str) -> Locator:
    return page.locator(f"[data-atelier-strip] dt:text-is('{label}') + dd")


def _number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _write_book(title: str, words: int) -> str:
    novel = create_novel(title)
    chapter = create_chapter(str(novel["id"]), "Erstes Kapitel")
    write_scene(str(chapter["id"]), word_body(words))
    return str(novel["id"])


def test_the_door_opens_the_statistics_page(page: Page, installed: Stack) -> None:
    page.goto(f"{BASE}/")
    door = page.get_by_role("link", name=t("writing.shelf.banner.stats"))
    expect(door).to_be_enabled()
    door.click()
    expect(page).to_have_url(f"{BASE}/statistics")
    expect(
        page.get_by_role("heading", level=1, name=t("writing.statistics.title")),
    ).to_be_visible()
    expect(page.get_by_role("link", name=t("shell.nav.shelf"))).to_have_attribute(
        "aria-current", "page"
    )
    expect(
        page.get_by_role("banner").get_by_text(t("shell.topbar.statistics"), exact=True)
    ).to_be_visible()
    assert_page_fits(page)
    assert_accessible(page)


def test_the_page_shows_each_books_words_as_the_ledger_keeps_them(
    page: Page, installed: Stack
) -> None:
    _write_book(FIRST, 150)
    _write_book(SECOND, 210)
    _goto(page)
    by_novel = {entry["novel_id"]: entry for entry in get_activity()["novels"]}
    ledger = rows(
        DATABASE,
        "SELECT novel_id::text, SUM(words) FROM daily_words GROUP BY novel_id ORDER BY novel_id",
    )
    assert ledger == [
        (key, value["points"][-1]["words"]) for key, value in sorted(by_novel.items())
    ]
    table = page.get_by_role("table", name=t("writing.statistics.books.label"))
    for title, words in ((FIRST, 150), (SECOND, 210)):
        expect(table.get_by_role("row", name=re.compile(title))).to_contain_text(_number(words))
    today = get_activity()["points"][-1]
    expect(_column(page, today["date"])).to_have_attribute("data-words", str(today["words"]))
    assert_accessible(page)


def test_the_filled_page_clears_the_axe_floor_in_the_dark(page: Page, installed: Stack) -> None:
    """#1386: statistics WITH data on the dark face — the books ledger row
    and the chart's today column stand on the tokens' dark halves and
    clear the same axe floor the light face rides."""
    set_theme("dark")
    _write_book(FIRST, 150)
    _goto(page)
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    table = page.get_by_role("table", name=t("writing.statistics.books.label"))
    expect(table.get_by_role("row", name=re.compile(FIRST))).to_contain_text(_number(150))
    today = get_activity()["points"][-1]
    expect(_column(page, today["date"])).to_have_attribute("data-words", str(today["words"]))
    assert_accessible(page)


def test_the_window_switch_shows_the_window_it_names(page: Page, installed: Stack) -> None:
    _write_book(FIRST, 150)
    _goto(page)
    for days in (7, 365):
        page.get_by_role("button", name=t(f"writing.statistics.window.{days}"), exact=True).click()
        aggregate = get_activity(days=days)
        expect(page.locator("[data-day]")).to_have_count(days)
        expect(_column(page, aggregate["points"][-1]["date"])).to_have_attribute(
            "data-words", str(aggregate["points"][-1]["words"])
        )
        expect(_figure(page, t("writing.statistics.strip.meanPerDay"))).to_have_text(
            _decimal(aggregate["weekly_average"])
        )
        expect(_figure(page, t("writing.statistics.strip.total"))).to_have_text(
            _number(sum(point["words"] for point in aggregate["points"]))
        )
    assert_accessible(page)


def test_choosing_a_book_narrows_the_chart_and_not_the_strip(page: Page, installed: Stack) -> None:
    first_id = _write_book(FIRST, 150)
    _write_book(SECOND, 210)
    _goto(page)
    strip = page.locator("[data-atelier-strip]")
    before = strip.inner_text()
    page.get_by_role("combobox", name=t("writing.statistics.books.pick")).select_option(label=FIRST)
    entry = next(e for e in get_activity()["novels"] if e["novel_id"] == first_id)
    expect(_column(page, entry["points"][-1]["date"])).to_have_attribute(
        "data-words", str(entry["points"][-1]["words"])
    )
    expect(page.locator("[data-goal-line]")).to_have_count(0)
    # The choice is local state, already rendered above: the strip's own
    # text is byte-identical.
    assert strip.inner_text() == before
    assert_accessible(page)


def test_the_goal_line_follows_the_ateliers_goal(page: Page, installed: Stack) -> None:
    set_daily_goal(500)
    _goto(page)
    expect(page.locator("[data-goal-line]")).to_have_count(1)
    expect(page.locator("[data-statistics-chart]")).to_contain_text("Tagesziel 500 Wörter")
    set_daily_goal(None)
    page.reload()
    expect(page.get_by_role("heading", level=1, name=t("writing.statistics.title"))).to_be_visible()
    expect(page.locator("[data-goal-line]")).to_have_count(0)
    assert_accessible(page)


def test_the_page_opens_directly_and_needs_setup(page: Page, uninstalled: Stack) -> None:
    page.goto(f"{BASE}/statistics")
    expect(page).to_have_url(f"{BASE}/setup")
    expect(page.get_by_role("heading", level=1, name=t("setup.welcome.heroTitle"))).to_be_visible()
    assert_accessible(page)


def test_a_fresh_atelier_shows_an_honest_zero_window(page: Page, installed: Stack) -> None:
    _goto(page)
    expect(page.locator("[data-day]")).to_have_count(30)
    expect(_figure(page, t("writing.statistics.strip.total"))).to_have_text("0")
    expect(page.get_by_text(t("writing.statistics.books.empty"))).to_be_visible()
    expect(page.locator("[data-goal-line]")).to_have_count(0)
    assert_accessible(page)


def test_a_failed_reading_shows_the_error_face_and_recovers(page: Page, installed: Stack) -> None:
    def refuse(route: Route) -> None:
        route.fulfill(status=500, content_type="application/json", body='{"detail": []}')

    page.route("**/api/writing/activity*", refuse)
    page.goto(f"{BASE}/statistics")
    expect(page.get_by_role("alert")).to_be_visible()
    expect(page.get_by_text(t("writing.shelf.banner.error.title"))).to_be_visible()
    expect(page.locator("[data-day]")).to_have_count(0)
    page.unroute("**/api/writing/activity*", refuse)
    page.get_by_role("button", name=t("writing.shelf.error.retry")).click()
    expect(page.locator("[data-day]")).to_have_count(30)
    assert_accessible(page)
