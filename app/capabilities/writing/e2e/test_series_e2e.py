# The German face's own quotes and dashes are catalog text asserted
# literally — intentional characters, not confusable typos.
"""The series canvas drives the real stack: browser, API and Postgres.

Contract 2.6 Task 1's leg: a series and two volumes are seeded through the
writing API, the shelf's series badge opens `/series/$seriesId`, the
canvas renames the series and writes its description (the reload proves
the write landed), a duplicate volume number is refused on screen, and
deleting the series leaves both books standalone on the shelf — no link,
no volume number — with the axe floor over the canvas.
"""

import re
from typing import TYPE_CHECKING

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.writing.e2e.helpers import (
    DATABASE,
    create_chapter,
    create_novel,
    get_novel,
    patch_novel,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows as _shared_rows
from app.kernel.testing.stack import API_URL, WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

SERIES_TITLE = "Die Nebel-Chroniken"
SERIES_RENAMED = "Die Nebel-Chroniken II"
SERIES_DESCRIPTION = "Eine Reihe über Nebel und Tiefe."
VOL_ONE = "Band Eins"
VOL_TWO = "Band Zwei"

SHELF_TITLE = t("writing.shelf.title")
HERO_EYEBROW = t("writing.shelf.hero.eyebrow")
TITLE_LABEL = t("writing.series.titleLabel")
DESCRIPTION_LABEL = t("writing.series.descriptionLabel")
SAVE = t("writing.workspace.crud.save")
VOLUME_LABEL = t("writing.settings.volumeLabel")
DUPLICATE_VOLUME = t("writing.series.errorDuplicateVolume")
DELETE = t("writing.series.delete")
DELETE_TITLE = t("writing.series.delete.title")
DELETE_CONFIRM = t("writing.series.deleteConfirm")


def _rows(statement: str, params: dict[str, object] | None = None) -> list[tuple[object, ...]]:
    return _shared_rows(DATABASE, statement, params)


def _create_series(title: str) -> dict[str, object]:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.post("/api/writing/series", json={"title": title})
    response.raise_for_status()
    series: dict[str, object] = response.json()
    return series


def test_series_canvas_lifecycle_and_volume_ordering(page: Page, installed: Stack) -> None:
    series = _create_series(SERIES_TITLE)
    series_id = str(series["id"])
    first = create_novel(VOL_ONE, target_words=65000)
    second = create_novel(VOL_TWO, target_words=65000)
    patch_novel(str(first["id"]), series_id=series_id, series_volume=1)
    patch_novel(str(second["id"]), series_id=series_id, series_volume=2)
    chapter = create_chapter(str(first["id"]), "Der erste Schnee")
    write_scene(str(chapter["id"]), "eins zwei drei")

    # From the shelf, both series doors open the canvas: first the hero's
    # series line, then — back on the shelf — the grid card's badge.
    series_link = re.compile(re.escape(SERIES_TITLE))
    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    hero = page.locator("section").filter(has=page.get_by_text(HERO_EYEBROW, exact=True))
    hero.get_by_role("link", name=series_link).click()
    expect(page).to_have_url(re.compile(rf"/series/{re.escape(series_id)}$"))
    expect(page.get_by_label(TITLE_LABEL)).to_have_value(SERIES_TITLE)

    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    page.get_by_role("article").get_by_role("link", name=series_link).click()
    expect(page).to_have_url(re.compile(rf"/series/{re.escape(series_id)}$"))
    title_input = page.get_by_label(TITLE_LABEL)
    expect(title_input).to_have_value(SERIES_TITLE)
    expect(page.get_by_role("link", name=VOL_ONE, exact=True)).to_be_visible()
    expect(page.get_by_role("link", name=VOL_TWO, exact=True)).to_be_visible()
    assert_accessible(page)

    # Rename + describe inline; the reload proves the write persisted.
    title_input.fill(SERIES_RENAMED)
    page.get_by_label(DESCRIPTION_LABEL).fill(SERIES_DESCRIPTION)
    page.get_by_role("button", name=SAVE, exact=True).click()
    page.reload()
    expect(page.get_by_label(TITLE_LABEL)).to_have_value(SERIES_RENAMED)
    expect(page.get_by_label(DESCRIPTION_LABEL)).to_have_value(SERIES_DESCRIPTION)

    # A duplicate volume number is refused on screen, honestly.
    page.get_by_label(f"{VOLUME_LABEL}: {VOL_TWO}").fill("1")
    page.get_by_role("button", name=f"Bandnummer für {VOL_TWO} speichern").click()
    expect(page.get_by_text(DUPLICATE_VOLUME)).to_be_visible()
    assert get_novel(str(second["id"]))["series_volume"] == 2

    # Delete through the confirm: the books stay, standalone.
    page.get_by_role("button", name=DELETE, exact=True).click()
    dialog = page.get_by_role("alertdialog", name=DELETE_TITLE)
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text(SERIES_RENAMED)
    assert_accessible(page)
    dialog.get_by_role("button", name=DELETE_CONFIRM, exact=True).click()

    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    # One book leads as the hero (h2), the other stands in the grid (h3):
    # exactly one heading carries each title.
    for title in (VOL_ONE, VOL_TWO):
        expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
    expect(page.get_by_role("link", name=re.compile(re.escape(SERIES_RENAMED)))).to_have_count(0)

    stored = _rows(
        "SELECT series_id, series_volume FROM novels WHERE title IN (:one, :two) ORDER BY title",
        {"one": VOL_ONE, "two": VOL_TWO},
    )
    assert stored == [(None, None), (None, None)]
    for novel in (first, second):
        row = get_novel(str(novel["id"]))
        assert row["series_id"] is None
        assert row["series_volume"] is None

    assert_accessible(page)
