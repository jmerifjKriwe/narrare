"""Scene versions go real (2.4 Task 2): browser, API, Postgres.

The history face mounted in the scene header snapshots the live body,
the flush guard carries a snapshot clicked inside the autosave
debounce window, and a whole-version restore brings the first text
back through the real editor -- three history moments after the
roundtrip, the restored body after a reload. The stale-stamp restore
is asserted through the API helper the browser's own door uses.
"""

from typing import TYPE_CHECKING, Any

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.writing.e2e.helpers import (
    await_stored_body_containing,
    create_chapter,
    create_novel,
    workspace_url,
    write_scene,
)
from app.kernel.testing.stack import API_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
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
    page.get_by_test_id("version-row").nth(1).get_by_test_id("version-diff-door").click()
    expect(page.get_by_test_id("version-diff")).to_be_visible()
    expect(page.get_by_test_id("version-diff-hunk")).to_have_attribute("data-kind", "equal")
    expect(page.get_by_test_id("version-diff-changed")).to_have_count(0)

    history = _version_rows(scene_id)
    assert len(history) == 2
    assert history[0]["kind"] == "restore"
    assert _version_detail(scene_id, history[0]["id"])["text"] == body

    _open(page, novel_id)
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Second paragraph stays put.")
    expect(page.get_by_role("textbox", name=PROSE)).not_to_contain_text("Bravo follows.")
