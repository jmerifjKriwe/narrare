"""Replaced scenes go real: browser, API, Postgres.

A replacing import keeps the live body of every displaced scene -- including
an autosaved B with no version row and an unversioned second scene C. The
workspace's explorer entry appears only when rescue rows exist; the shared
dialog groups them, previews paragraphs on selection, appends a new scene to
the chosen chapter, and selects it. Keyboard trap/Escape/focus return, reload
persistence and the light/dark axe floor are proven against the real stack.
"""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from app.capabilities.writing.e2e.helpers import (
    create_chapter,
    create_novel,
    patch_scene,
    set_theme,
    workspace_url,
    write_scene,
)
from app.kernel.interchange import ChapterFile, NovelArchive, serialize_archive, zip_bytes
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import API_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

PROSE = t("writing.workspace.editor.proseLabel")
AUTOSAVE_B = "Autosave B erster Absatz.\n\nZweiter Absatz für die Rettung."
SCENE_C = "Szene C erster Absatz.\n\nZweiter Absatz der zweiten Szene."


def _client() -> httpx.Client:
    return httpx.Client(base_url=API_URL, timeout=30.0)


def _versions(scene_id: str) -> list[dict[str, Any]]:
    with _client() as client:
        response = client.get(f"/api/writing/scenes/{scene_id}/versions")
    response.raise_for_status()
    return response.json()


def _chapter_scenes(chapter_id: str) -> list[dict[str, Any]]:
    with _client() as client:
        response = client.get(f"/api/writing/chapters/{chapter_id}/scenes")
    response.raise_for_status()
    return response.json()


def _displaced(novel_id: str) -> list[dict[str, Any]]:
    with _client() as client:
        response = client.get(f"/api/writing/novels/{novel_id}/displaced-scenes")
    response.raise_for_status()
    return response.json()


def _replace_chapter(novel_id: str, chapter_id: str) -> None:
    archive = NovelArchive(
        title="Das Rettungs-Buch",
        chapters=[
            ChapterFile(
                title="Quelle",
                position=0,
                body=(
                    "## Neu eins\n\n"
                    "Neu importierter Text.\n\n"
                    "Zweiter neuer Absatz.\n\n"
                    "## Neu zwei\n\n"
                    "Zweiter neuer Text.\n"
                ),
                id=UUID(chapter_id),
                updated=datetime.now(UTC) + timedelta(days=1),
            )
        ],
        entities=[],
    )
    with _client() as client:
        response = client.post(
            "/api/writing/novels/import",
            data={"novel_id": novel_id},
            files={"archive": ("replacement.zip", zip_bytes(serialize_archive(archive)))},
        )
    response.raise_for_status()


def _seed_replacement_book() -> dict[str, Any]:
    novel = create_novel("Das Rettungs-Buch")
    novel_id = str(novel["id"])
    source = create_chapter(novel_id, "Quelle")
    source_id = str(source["id"])
    target = create_chapter(novel_id, "Zielkapitel")
    target_id = str(target["id"])
    existing = write_scene(target_id, "Bestehender Text.", title="Bestand")
    first = write_scene(source_id, "Manual A.", title="Erste Szene")
    first_id = str(first["id"])
    # The autosave lands B beside the unversioned original: no version row.
    patch_scene(first_id, body=AUTOSAVE_B)
    second = write_scene(source_id, SCENE_C, title="Zweite Szene")
    second_id = str(second["id"])
    assert _versions(first_id) == []
    assert _versions(second_id) == []
    _replace_chapter(novel_id, source_id)
    imported = _chapter_scenes(source_id)
    assert len(imported) == 2
    return {
        "novel_id": novel_id,
        "source_id": source_id,
        "target_id": target_id,
        "existing_id": str(existing["id"]),
        "first_id": first_id,
        "second_id": second_id,
        "imported": [
            (scene["id"], scene["title"], scene["body"], scene["position"]) for scene in imported
        ],
    }


def _open(page: Page, novel_id: str) -> None:
    page.goto(workspace_url(novel_id))
    expect(page.get_by_test_id("explorer-tree")).to_be_visible()


def _open_dialog(page: Page) -> Locator:
    door = page.get_by_test_id("displaced-scenes-door")
    expect(door).to_be_visible()
    door.click()
    dialog = page.get_by_test_id("displaced-scenes-dialog")
    expect(dialog).to_be_visible()
    return dialog


def test_displaced_scenes_preview_restore_keyboard_and_persistence(
    installed: Stack, page: Page
) -> None:
    seed = _seed_replacement_book()
    novel_id = seed["novel_id"]
    _open(page, novel_id)
    dialog = _open_dialog(page)
    expect(dialog.get_by_test_id("displaced-entry")).to_have_count(2)
    expect(dialog.get_by_test_id("displaced-import-group")).to_have_count(1)
    expect(dialog.get_by_test_id("displaced-import-group")).to_contain_text("2 Szenen")
    by_version = dialog.get_by_test_id("displaced-entry")
    expect(by_version.nth(0)).to_contain_text("Erste Szene")
    expect(by_version.nth(0)).to_contain_text("Quelle")
    expect(by_version.nth(0)).to_contain_text("Position 1")
    expect(by_version.nth(1)).to_contain_text("Zweite Szene")
    expect(by_version.nth(1)).to_contain_text("Position 2")

    # Initial focus lands on the first rescue entry; Tab moves to the next
    # entry and Shift+Tab back (the real document focus order).
    expect(by_version.nth(0)).to_be_focused()
    page.keyboard.press("Tab")
    expect(by_version.nth(1)).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(by_version.nth(0)).to_be_focused()

    # Tab wraps at both ends of the modal panel, and Escape closes while
    # returning focus to the explorer opener.
    cross = dialog.get_by_role("button", name=t("writing.workspace.crud.close"))
    cancel = dialog.get_by_role("button", name=t("writing.workspace.crud.cancel"))
    cross.focus()
    page.keyboard.press("Shift+Tab")
    expect(cancel).to_be_focused()
    cancel.focus()
    page.keyboard.press("Tab")
    expect(cross).to_be_focused()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(page.get_by_test_id("displaced-scenes-door")).to_be_focused()

    # Reopen: selecting the autosaved scene loads its stored paragraphs.
    dialog = _open_dialog(page)
    dialog.get_by_test_id("displaced-entry").nth(0).click()
    preview = dialog.get_by_test_id("displaced-preview")
    expect(preview).to_be_visible()
    paragraphs = dialog.get_by_test_id("displaced-preview-paragraph")
    expect(paragraphs).to_have_count(2)
    expect(paragraphs.nth(0)).to_have_text("Autosave B erster Absatz.")
    expect(paragraphs.nth(1)).to_have_text("Zweiter Absatz für die Rettung.")
    assert_accessible(page)

    # The target chapter defaults to the active chapter and offers the book's
    # current chapters; choosing the target chapter and restoring appends the
    # new scene there and selects it.
    select = dialog.get_by_label(t("writing.displaced.targetChapter"))
    expect(select).to_have_value(seed["source_id"])
    select.select_option(seed["target_id"])
    restore = dialog.get_by_test_id("displaced-restore-button")
    expect(restore).to_be_enabled()
    with page.expect_response(
        lambda response: (
            "/displaced-scenes/" in response.url
            and response.url.endswith("/restore")
            and response.request.method == "POST"
        )
    ) as restored_response:
        restore.click()
    assert restored_response.value.status == 201
    expect(dialog).to_be_hidden()

    prose = page.get_by_role("textbox", name=PROSE)
    expect(page.get_by_role("heading", level=1, name="Erste Szene")).to_be_visible()
    expect(prose).to_contain_text("Autosave B erster Absatz.")
    expect(prose).to_contain_text("Zweiter Absatz für die Rettung.")
    restored_row = page.get_by_role("button", name="Szene 2 · Erste Szene")
    expect(restored_row).to_have_attribute("aria-current", "true")

    # Stored truth: target chapter order is existing then restored exact copy;
    # the imported new scenes stay unchanged; rescue rows remain.
    target_scenes = _chapter_scenes(seed["target_id"])
    assert [scene["title"] for scene in target_scenes] == ["Bestand", "Erste Szene"]
    assert target_scenes[1]["body"] == AUTOSAVE_B
    assert target_scenes[1]["position"] == 2
    assert target_scenes[1]["id"] not in {seed["first_id"], seed["second_id"]}
    imported_after = [
        (scene["id"], scene["title"], scene["body"], scene["position"])
        for scene in _chapter_scenes(seed["source_id"])
    ]
    assert imported_after == seed["imported"]
    assert len(_displaced(novel_id)) == 2

    # Reload persistence: the new scene is still selectable and shows the
    # restored paragraphs; the rescue entry remains available.
    page.reload()
    expect(page.get_by_test_id("explorer-tree")).to_be_visible()
    page.get_by_role("button", name="Szene 2 · Erste Szene").click()
    expect(page.get_by_role("heading", level=1, name="Erste Szene")).to_be_visible()
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Autosave B erster Absatz.")
    expect(page.get_by_test_id("displaced-scenes-door")).to_be_visible()


def test_displaced_scenes_list_failure_is_retryable(installed: Stack, page: Page) -> None:
    seed = _seed_replacement_book()
    novel_id = seed["novel_id"]
    pattern = f"**/api/writing/novels/{novel_id}/displaced-scenes"
    failed = {"count": 0}

    def fail_once(route: Any) -> None:
        if (
            route.request.method == "GET"
            and route.request.url.split("?")[0].endswith(
                f"/api/writing/novels/{novel_id}/displaced-scenes"
            )
            and failed["count"] == 0
        ):
            failed["count"] += 1
            route.fulfill(
                status=500,
                content_type="application/json",
                body='{"detail":"displaced scenes unavailable"}',
            )
            return
        route.continue_()

    page.route(pattern, fail_once)
    try:
        _open(page, novel_id)
        error = page.get_by_test_id("displaced-scenes-error")
        expect(error).to_be_visible()
        expect(error).to_contain_text(t("writing.displaced.listFailed"))
        expect(page.get_by_test_id("displaced-scenes-door")).to_have_count(0)
        assert failed["count"] == 1
        assert_accessible(page)

        error.get_by_role("button", name=t("writing.displaced.retry")).click()
        expect(page.get_by_test_id("displaced-scenes-door")).to_be_visible()
        expect(error).to_have_count(0)
    finally:
        page.unroute(pattern, fail_once)
    dialog = _open_dialog(page)
    expect(dialog.get_by_test_id("displaced-entry")).to_have_count(2)


def test_displaced_scenes_dialog_clears_axe_in_the_dark(installed: Stack, page: Page) -> None:
    set_theme("dark")
    seed = _seed_replacement_book()
    _open(page, seed["novel_id"])
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    dialog = _open_dialog(page)
    dialog.get_by_test_id("displaced-entry").nth(0).click()
    expect(dialog.get_by_test_id("displaced-preview-paragraph")).to_have_count(2)
    assert_accessible(page)
