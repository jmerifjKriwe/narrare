"""Scene versions go real (2.4 Task 2): browser, API, Postgres.

The history face mounted in the scene header snapshots the live body,
the flush guard carries a snapshot clicked inside the autosave
debounce window, and a whole-version restore brings the first text
back through the real editor -- three history moments after the
roundtrip, the restored body after a reload. The stale-stamp restore
is asserted through the API helper the browser's own door uses.
"""

import re
import time
from typing import TYPE_CHECKING, Any

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.writing.e2e.helpers import (
    await_stored_body_containing,
    create_chapter,
    create_novel,
    delete_scene,
    patch_scene,
    set_ai_disabled,
    workspace_url,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import API_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from playwright.sync_api import Route

    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

PROSE = t("writing.workspace.editor.proseLabel")
ALPHA = "Alpha scene text."


def _seed_scene(body: str = ALPHA) -> tuple[str, str]:
    """One book, one chapter, one scene with `body` -- return (novel_id, scene_id)."""
    novel = create_novel("Das Versions-Buch")
    chapter = create_chapter(str(novel["id"]), "Erstes Kapitel")
    scene = write_scene(str(chapter["id"]), body, title="Die Szene")
    return str(novel["id"]), str(scene["id"])


def _open(page: Page, novel_id: str) -> None:
    page.goto(workspace_url(novel_id))
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()


def _open_history(page: Page) -> None:
    page.get_by_test_id("version-history-door").click()
    expect(page.get_by_test_id("version-history")).to_be_visible()


def _type_at_end(page: Page, text: str) -> None:
    box = page.get_by_role("textbox", name=PROSE)
    box.click()
    page.keyboard.press("Control+End")
    page.keyboard.type(text)


def _version_detail(scene_id: str, version_id: str) -> dict[str, Any]:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/writing/scenes/{scene_id}/versions/{version_id}")
    response.raise_for_status()
    return response.json()


def _version_rows(scene_id: str) -> list[dict[str, Any]]:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/writing/scenes/{scene_id}/versions")
    response.raise_for_status()
    return response.json()


def test_snapshot_edit_snapshot_restore_roundtrip(installed: Stack, page: Page) -> None:
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)
    _open_history(page)

    # First moment: snapshot the seeded text through the UI door.
    page.get_by_test_id("version-snapshot").click()
    expect(page.get_by_test_id("version-row")).to_have_count(1)
    first = _version_rows(scene_id)[0]
    assert _version_detail(scene_id, first["id"])["text"] == ALPHA

    # Edit the prose, let the autosave land, snapshot the second moment.
    _type_at_end(page, " Bravo follows.")
    await_stored_body_containing(scene_id, "Bravo follows.")
    page.get_by_test_id("version-snapshot").click()
    expect(page.get_by_test_id("version-row")).to_have_count(2)

    # Restore the first version whole through its row's door.
    rows = page.get_by_test_id("version-row")
    rows.nth(1).get_by_test_id("version-restore-door").click()
    expect(page.get_by_test_id("version-restore-confirm")).to_be_visible()
    page.get_by_test_id("version-restore-confirm-button").click()

    prose = page.get_by_role("textbox", name=PROSE)
    expect(prose).to_contain_text(ALPHA)
    expect(prose).not_to_contain_text("Bravo follows.")

    # The restore appended its own row: three moments in the history.
    _open_history(page)
    expect(page.get_by_test_id("version-row")).to_have_count(3)
    history = _version_rows(scene_id)
    assert history[0]["kind"] == "restore"
    assert history[0]["restored_from_version_id"] == first["id"]
    assert _version_detail(scene_id, history[0]["id"])["text"] == ALPHA

    # A reload holds the restored text, and a stale stamp still refuses.
    _open(page, novel_id)
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text(ALPHA)
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        scene = client.get(f"/api/writing/scenes/{scene_id}").json()
        refused = client.post(
            f"/api/writing/scenes/{scene_id}/versions/{first['id']}/restore",
            json={"expected_version": "stale-stamp"},
        )
    assert refused.status_code == 409
    assert refused.json()["detail"]["scene"]["body"] == ALPHA
    assert scene["body"] == ALPHA


def test_restore_and_recover_autosaved_text(installed: Stack, page: Page) -> None:
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)
    _open_history(page)
    page.get_by_test_id("version-snapshot").click()
    rows = page.get_by_test_id("version-row")
    expect(rows).to_have_count(1)

    # Wait for both persistence and the clean confirmation path. No second snapshot.
    bravo = f"{ALPHA} Bravo follows."
    _type_at_end(page, " Bravo follows.")
    await_stored_body_containing(scene_id, bravo)
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()
    assert len(_version_rows(scene_id)) == 1
    rows.get_by_test_id("version-restore-door").click()
    page.get_by_test_id("version-restore-confirm-button").click()
    prose = page.get_by_role("textbox", name=PROSE)
    expect(prose).to_have_text(ALPHA)

    _open_history(page)
    expect(rows).to_have_count(3)
    history = _version_rows(scene_id)
    assert _version_detail(scene_id, history[1]["id"])["text"] == bravo
    saved = page.locator(f'[data-version-id="{history[1]["id"]}"]')
    saved.get_by_test_id("version-restore-door").click()
    page.get_by_test_id("version-restore-confirm-button").click()
    expect(prose).to_have_text(bravo)
    await_stored_body_containing(scene_id, bravo)
    _open(page, novel_id)
    expect(prose).to_have_text(bravo)


def test_restore_runs_with_ai_switched_off_and_survives_a_reload(
    installed: Stack, page: Page
) -> None:
    novel_id, scene_id = _seed_scene()
    set_ai_disabled(True)
    _open(page, novel_id)
    _open_history(page)
    page.get_by_test_id("version-snapshot").click()
    rows = page.get_by_test_id("version-row")
    expect(rows).to_have_count(1)

    # Leave a clean edited state so the confirmation takes the clean-case text.
    _type_at_end(page, " Bravo follows.")
    await_stored_body_containing(scene_id, f"{ALPHA} Bravo follows.")
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()

    door = rows.get_by_test_id("version-restore-door")
    expect(door).to_have_accessible_name(t("writing.restore-scene-version.title"))
    door.click()
    confirm = page.get_by_test_id("version-restore-confirm")
    expect(confirm).to_contain_text(t("writing.restore-scene-version.purpose"))
    assert_accessible(page)
    page.get_by_test_id("version-restore-confirm-button").click()

    prose = page.get_by_role("textbox", name=PROSE)
    expect(prose).to_have_text(ALPHA)

    _open(page, novel_id)
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(ALPHA)
    _open_history(page)
    expect(page.get_by_test_id("version-row").first).to_be_visible()
    assert_accessible(page)


def test_snapshot_immediately_after_typing_flushes_first(installed: Stack, page: Page) -> None:
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    # Type inside the debounce window and snapshot at once: the flush
    # guard lands the autosave first, so the snapshot carries the
    # just-typed words, not the previous saved text.
    _type_at_end(page, " Gamma follows.")
    _open_history(page)
    page.get_by_test_id("version-snapshot").click()

    expect(page.get_by_test_id("version-row")).to_have_count(1)
    rows = _version_rows(scene_id)
    text = _version_detail(scene_id, rows[0]["id"])["text"]
    assert text.startswith(ALPHA)
    assert "Gamma follows." in text


def test_scene_restore_stays_locked_after_switching_away_and_back(
    installed: Stack, page: Page
) -> None:
    novel = create_novel("Das Versions-Buch")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Erstes Kapitel")
    chapter_id = str(chapter["id"])
    scene_a = write_scene(chapter_id, ALPHA, title="Szene Alpha")
    write_scene(chapter_id, "Beta scene text.", title="Szene Beta")
    scene_id = str(scene_a["id"])

    _open(page, novel_id)
    tree = page.get_by_test_id("explorer-tree")
    alpha_row = tree.get_by_role("button", name=re.compile("Szene Alpha"))
    beta_row = tree.get_by_role("button", name=re.compile("Szene Beta"))
    alpha_row.click()
    _open_history(page)
    page.get_by_test_id("version-snapshot").click()
    expect(page.get_by_test_id("version-row")).to_have_count(1)
    _type_at_end(page, " Newer draft.")
    await_stored_body_containing(scene_id, "Newer draft.")
    # The restore door snapshots the browser's dirty state; wait for the save
    # face to settle before opening the confirm, or it shows the dirty branch.
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()

    held: list[Route] = []
    restore_url = f"**/api/writing/scenes/{scene_id}/versions/*/restore"

    def hold_restore(route: Route) -> None:
        if route.request.method == "POST":
            held.append(route)
            return
        route.continue_()

    page.route(restore_url, hold_restore)
    prose = page.get_by_role("textbox", name=PROSE)
    try:
        page.get_by_test_id("version-row").get_by_test_id("version-restore-door").click()
        page.get_by_test_id("version-restore-confirm-button").click()
        deadline = time.monotonic() + 10
        while not held and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert held, "the restore POST never reached the route handler"

        beta_row.click()
        expect(prose).to_have_text("Beta scene text.")
        # The editable scene editor carries no aria-readonly; the held restore
        # locks it and the attribute states the read-only state to assistive tech.
        expect(prose).to_have_attribute("contenteditable", "true")
        expect(prose).not_to_have_attribute("aria-readonly", "true")
        alpha_row.click()
        expect(prose).to_have_text(f"{ALPHA} Newer draft.")
        expect(prose).to_have_attribute("contenteditable", "false")
        expect(prose).to_have_attribute("aria-readonly", "true")
        _type_at_end(page, " Lost keystrokes.")
        expect(prose).to_have_text(f"{ALPHA} Newer draft.")

        # The Zen refusal is synchronous: the Fokus door must never wear the
        # busy face. Holding the chapter's scenes read keeps the busy window
        # a missing guard would open standing, so the idle-label expect
        # cannot pass over a label that flips and returns within one round
        # trip of the transition it should never have started.
        held_reads: list[Route] = []

        def hold_reads(route: Route) -> None:
            if route.request.method == "GET":
                held_reads.append(route)
                return
            route.continue_()

        chapter_scenes_read = "**/api/writing/chapters/*/scenes"
        focus_door = page.locator("#workspace-focus-door")
        page.route(chapter_scenes_read, hold_reads)
        try:
            page.keyboard.press("F9")
            expect(focus_door).to_have_text(t("writing.workspace.ribbon.focus"))
            assert not held_reads, "the Zen transition started although the scene is restoring"
            expect(tree).to_be_visible()
            expect(page.get_by_test_id("zen-mode")).to_have_count(0)
        finally:
            try:
                for route in held_reads:
                    route.continue_()
            finally:
                page.unroute(chapter_scenes_read, hold_reads)
    finally:
        try:
            for route in held:
                route.continue_()
        finally:
            page.unroute(restore_url, hold_restore)

    expect(prose).to_have_text(ALPHA)
    expect(prose).to_have_attribute("contenteditable", "true")
    expect(prose).not_to_have_attribute("aria-readonly", "true")
    _type_at_end(page, " Saved after restore.")
    await_stored_body_containing(scene_id, f"{ALPHA} Saved after restore.")


def test_refused_restore_notice_survives_panel_reopen(installed: Stack, page: Page) -> None:
    novel = create_novel("Das Versions-Buch")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Erstes Kapitel")
    chapter_id = str(chapter["id"])
    scene_a = write_scene(chapter_id, ALPHA, title="Szene Alpha")
    write_scene(chapter_id, "Beta scene text.", title="Szene Beta")
    scene_id = str(scene_a["id"])

    _open(page, novel_id)
    tree = page.get_by_test_id("explorer-tree")
    tree.get_by_role("button", name=re.compile("Szene Alpha")).click()
    _open_history(page)
    page.get_by_test_id("version-snapshot").click()
    expect(page.get_by_test_id("version-row")).to_have_count(1)
    # A snapshot equal to the live body reads live; a landed draft makes
    # the row stale, so its restore door stands. The editor must be
    # CLEAN before the delete below -- otherwise the restore's flush
    # gate fails on the deleted scene and the notice reads flushFailed.
    _type_at_end(page, " Newer draft.")
    await_stored_body_containing(scene_id, "Newer draft.")
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()

    # A genuine refusal: the scene is gone from the backend, so the
    # restore answers the endpoint's real 404 -- no route stands in.
    delete_scene(scene_id)
    prose = page.get_by_role("textbox", name=PROSE)
    page.get_by_test_id("version-row").get_by_test_id("version-restore-door").click()
    page.get_by_test_id("version-restore-confirm-button").click()
    notice = page.get_by_test_id("version-history").get_by_text(t("writing.versions.restoreFailed"))
    expect(notice).to_be_visible()
    expect(prose).to_have_attribute("contenteditable", "true")

    # Closing and reopening the panel is no dismissal: the persisted
    # notice stands again, kept with its scene by the page.
    page.get_by_test_id("version-history-door").click()
    expect(page.get_by_test_id("version-history")).to_have_count(0)
    page.get_by_test_id("version-history-door").click()
    expect(notice).to_be_visible()


def test_conflict_body_survives_switching_scenes(installed: Stack, page: Page) -> None:
    novel = create_novel("Das Versions-Buch")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Erstes Kapitel")
    chapter_id = str(chapter["id"])
    scene_a = write_scene(chapter_id, ALPHA, title="Szene Alpha")
    write_scene(chapter_id, "Beta scene text.", title="Szene Beta")
    scene_id = str(scene_a["id"])

    _open(page, novel_id)
    tree = page.get_by_test_id("explorer-tree")
    alpha_row = tree.get_by_role("button", name=re.compile("Szene Alpha"))
    beta_row = tree.get_by_role("button", name=re.compile("Szene Beta"))
    alpha_row.click()
    _open_history(page)
    page.get_by_test_id("version-snapshot").click()
    expect(page.get_by_test_id("version-row")).to_have_count(1)
    # A snapshot equal to the live body reads live; a landed draft makes
    # the row stale, so its restore door stands.
    _type_at_end(page, " Newer draft.")
    await_stored_body_containing(scene_id, "Newer draft.")
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()

    # The restore POST is held; while it flies, another writer saves
    # Alpha for real (the current stamp, so the write lands) and the
    # stored body changes under the held restore's stale one.
    held: list[Route] = []
    restore_url = f"**/api/writing/scenes/{scene_id}/versions/*/restore"

    def hold_restore(route: Route) -> None:
        if route.request.method == "POST":
            held.append(route)
            return
        route.continue_()

    page.route(restore_url, hold_restore)
    competing = "Der Konkurrent hat zuerst gespeichert."
    try:
        page.get_by_test_id("version-row").get_by_test_id("version-restore-door").click()
        page.get_by_test_id("version-restore-confirm-button").click()
        deadline = time.monotonic() + 10
        while not held and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert held, "the restore POST never reached the route handler"
        with httpx.Client(base_url=API_URL, timeout=30.0) as client:
            scene = client.get(f"/api/writing/scenes/{scene_id}").json()
        patch_scene(scene_id, body=competing, expected_version=scene["body_version"])

        # Released, the server answers the held restore with a real 409
        # whose stored scene carries the competing body.
        held[0].continue_()
        held.clear()
        conflict = page.get_by_test_id("version-restore-conflict")
        expect(conflict).to_be_visible()
        expect(conflict).to_contain_text(competing)

        # The panel unmounts on a scene switch; the conflict must not
        # die with it: coming back and reopening shows the same body.
        beta_row.click()
        alpha_row.click()
        _open_history(page)
        expect(page.get_by_test_id("version-restore-conflict")).to_contain_text(competing)
    finally:
        try:
            for route in held:
                route.continue_()
        finally:
            page.unroute(restore_url, hold_restore)


def test_diff_from_history_highlights_and_restores_from_diff_view(
    installed: Stack, page: Page
) -> None:
    body = ALPHA + "\n\nSecond paragraph stays put."
    novel_id, scene_id = _seed_scene(body)
    _open(page, novel_id)
    _open_history(page)

    # Snapshot the seeded text through the UI door.
    page.get_by_test_id("version-snapshot").click()
    expect(page.get_by_test_id("version-row")).to_have_count(1)

    # Edit the prose and let the autosave land -- no new snapshot, so
    # the diff against live (saved text) carries the edit.
    _type_at_end(page, " Bravo follows.")
    await_stored_body_containing(scene_id, "Bravo follows.")

    # Open the diff from the history row: the pane compares the version
    # (left) against the saved live text (right, labelled as such).
    page.get_by_test_id("version-row").nth(0).get_by_test_id("version-diff-door").click()
    pane = page.get_by_test_id("version-diff")
    expect(pane).to_be_visible()
    expect(pane).to_contain_text(t("writing.diff.savedText"))

    # Only the appended words render highlighted; the unchanged words
    # and the untouched first paragraph carry no mark.
    changed = page.get_by_test_id("version-diff-changed")
    expect(changed).to_have_count(2)
    expect(changed.nth(0)).to_have_text("Bravo")
    expect(changed.nth(1)).to_have_text("follows.")
    expect(pane.get_by_text(ALPHA, exact=True)).to_have_count(2)

    # Restore from the diff view hands back to the history face's
    # confirmation (design 6.2): the pane itself restores nothing.
    page.get_by_test_id("version-diff-restore").click()
    expect(page.get_by_test_id("version-restore-confirm")).to_be_visible()
    page.get_by_test_id("version-restore-confirm-button").click()
    prose = page.get_by_role("textbox", name=PROSE)
    expect(prose).to_contain_text(ALPHA)
    expect(prose).not_to_contain_text("Bravo follows.")
    # The restore invalidated the diff cache: against=live now reads
    # equal to the restored text, so no word stands marked any more.
    expect(page.get_by_test_id("version-diff-changed")).to_have_count(0)

    # Re-opening from the first version's row reads the invalidated
    # cache's fresh answer: an equal hunk, nothing marked. (The
    # restore's epoch remount closed the history panel, so the door
    # opens it again first.)
    _open_history(page)
    expect(page.get_by_test_id("version-row")).to_have_count(3)
    page.get_by_test_id("version-row").nth(2).get_by_test_id("version-diff-door").click()
    expect(page.get_by_test_id("version-diff")).to_be_visible()
    expect(page.get_by_test_id("version-diff-hunk")).to_have_attribute("data-kind", "equal")
    expect(page.get_by_test_id("version-diff-changed")).to_have_count(0)

    history = _version_rows(scene_id)
    assert len(history) == 3
    assert history[0]["restored_from_version_id"] == history[2]["id"]
    assert history[0]["kind"] == "restore"
    assert _version_detail(scene_id, history[0]["id"])["text"] == body

    _open(page, novel_id)
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Second paragraph stays put.")
    expect(page.get_by_role("textbox", name=PROSE)).not_to_contain_text("Bravo follows.")
