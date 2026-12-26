# The German face's own quotes and dashes are catalog text asserted
# literally — intentional characters, not confusable typos.
"""The series canvas drives the real stack: browser, API and Postgres.

Contract 2.6 Task 1's leg: a series and two volumes are seeded through the
writing API, the shelf's series badge opens `/series/$seriesId`, the
canvas renames the series and writes its description (the reload proves
the write landed), a duplicate volume number is refused on screen, and
deleting the series leaves both books standalone on the shelf — no link,
no volume number — with the axe floor over the canvas.

Task 5's leg adds the voice seam: a series-level continuation prompt
written on the canvas reaches Volume 2's continuation, a volume
override outranks it for its own book, and the per-volume opt-out in
the book settings skips the series tier.
"""

import re
from typing import TYPE_CHECKING, cast

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.writing.e2e.helpers import (
    DATABASE,
    assign_continuation_to_standin,
    continue_scene,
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
from app.kernel.testing.vendor import ChatVendor, chat_vendor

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
VOICE_LABEL = t("writing.series.voice.label")
VOICE_SAVE = t("writing.series.voice.save")
VOICE_SAVED = t("writing.series.voice.saved")
INHERIT_VOICE = t("writing.settings.inheritSeriesVoice")
SETTINGS_DOOR = t("writing.workspace.identity.settings")
SETTINGS_TITLE = t("writing.settings.title")
SERIES_TEMPLATE = "SERIENSTIMME {{ novel_title }}\n{{ tail }}"
VOLUME_TEMPLATE = "BANDSTIMME {{ novel_title }}\n{{ tail }}"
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


def _continue_ok(scene_id: str) -> None:
    """One continuation stream against the real stack completes clean."""
    streamed = continue_scene(scene_id)
    assert streamed.status_code == 200, streamed.text
    assert "event: done" in streamed.text
    assert "event: error" not in streamed.text


def _standin_prompt(vendor: ChatVendor) -> str:
    """The prompt text the configured stand-in received in its latest call."""
    body = cast("dict[str, object] | None", vendor.last["body"])
    if body is None:
        return ""
    contents: list[str] = []
    for message in cast("list[object]", body.get("messages", [])):
        if isinstance(message, dict):
            content = cast("dict[str, object]", message).get("content")
            if isinstance(content, str):
                contents.append(content)
    return "\n".join(contents)


def _continuation_bookings() -> int:
    """The anonymous usage bookings of continuation attempts so far."""
    [(calls,)] = _rows(
        "SELECT COALESCE(SUM(calls), 0) FROM llm_usage_daily"
        " WHERE task_key = 'writing.continuation'"
    )
    assert isinstance(calls, int)
    return calls


def test_series_voice_and_prompt_inheritance_with_volume_opt_out(
    page: Page, installed: Stack
) -> None:
    """Task 5: the series prompt tier reaches continuations, volume row wins,
    and the opt-out skips the series tier for that volume alone.

    The series override is written on the canvas's voice panel; Volume 2's
    continuation (real stream, fake provider) carries it in the audited
    prompt. A novel-level override on Volume 1 then outranks the series
    tier for Volume 1. Switching Volume 2's *Inherit the series voice* off
    in its book settings makes its next continuation skip the series
    prompt entirely.
    """
    series = _create_series(SERIES_TITLE)
    series_id = str(series["id"])
    first = create_novel(VOL_ONE, target_words=65000)
    second = create_novel(VOL_TWO, target_words=65000)
    patch_novel(str(first["id"]), series_id=series_id, series_volume=1)
    patch_novel(str(second["id"]), series_id=series_id, series_volume=2)
    chapter_two = create_chapter(str(second["id"]), "Der zweite Schnee")
    scene_two = write_scene(str(chapter_two["id"]), "Der Nebel wird dichter.")
    chapter_one = create_chapter(str(first["id"]), "Der erste Schnee")
    scene_one = write_scene(str(chapter_one["id"]), "Es schneit leise.")

    # The series voice panel writes the series-level override.
    page.goto(BASE + f"/series/{series_id}")
    expect(page.get_by_label(VOICE_LABEL)).to_be_visible()
    page.get_by_label(VOICE_LABEL).fill(SERIES_TEMPLATE)
    page.get_by_role("button", name=VOICE_SAVE, exact=True).click()
    expect(page.get_by_text(VOICE_SAVED)).to_be_visible()
    assert_accessible(page)

    with chat_vendor() as vendor:
        assign_continuation_to_standin(vendor.base_url)

        # Volume 2 inherits it: its continuation stream completes, books once,
        # and the provider-boundary request carries the series voice.
        before = _continuation_bookings()
        _continue_ok(str(scene_two["id"]))
        assert _continuation_bookings() == before + 1
        inherited = _standin_prompt(vendor)
        assert "SERIENSTIMME" in inherited
        assert "BANDSTIMME" not in inherited

        # Volume 1's own override outranks the series tier for Volume 1.
        with httpx.Client(base_url=API_URL, timeout=30.0) as client:
            saved = client.put(
                "/api/prompts/writing.continuation",
                json={"content": VOLUME_TEMPLATE, "novel_id": str(first["id"])},
            )
        assert saved.status_code == 200, saved.text
        before = _continuation_bookings()
        _continue_ok(str(scene_one["id"]))
        assert _continuation_bookings() == before + 1
        overridden = _standin_prompt(vendor)
        assert "BANDSTIMME" in overridden
        assert "SERIENSTIMME" not in overridden

        # Volume 2 opts out in its book settings; the series tier is skipped.
        page.goto(BASE + f"/novels/{second['id']}")
        expect(page.get_by_test_id("explorer-tree")).to_be_visible()
        page.get_by_role("button", name=SETTINGS_DOOR, exact=True).click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("heading", name=SETTINGS_TITLE)).to_be_visible()
        expect(dialog.get_by_role("button", name=SAVE, exact=True)).to_be_visible()
        toggle = dialog.get_by_role("switch", name=INHERIT_VOICE)
        expect(toggle).to_have_attribute("aria-checked", "true")
        toggle.click()
        expect(toggle).to_have_attribute("aria-checked", "false")
        dialog.get_by_role("button", name=SAVE, exact=True).click()
        expect(page.get_by_role("dialog")).to_have_count(0)
        assert get_novel(str(second["id"]))["inherit_series_voice"] is False

        before = _continuation_bookings()
        _continue_ok(str(scene_two["id"]))
        assert _continuation_bookings() == before + 1
        opted_out = _standin_prompt(vendor)
        assert "SERIENSTIMME" not in opted_out
        assert "BANDSTIMME" not in opted_out
    assert_accessible(page)
