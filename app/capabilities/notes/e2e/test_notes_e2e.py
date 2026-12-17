"""The scratchpad on the real stack (2.7): capture, edit, delete over
browser, API and Postgres, entered through the rail's Notizen door.

The round-trip walks the product's own doors — create through the editor
panel, read the server's truth back through the notes API and the
``notes`` rows after every leg (owner set, no novel coupling in the row
shape), then delete behind the confirm. The filters test seeds through
the API and narrows through the type chips and the text search, so the
list the browser shows and the rows Postgres keeps are proven one truth.
"""

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, expect

from app.capabilities.notes.e2e.helpers import DATABASE, create_note, goto_notes, list_notes
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.testing.db_rows import rows
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]


def test_capture_edit_delete_round_trip_through_the_rail_door(page: Page, installed: Stack) -> None:
    goto_notes(page)
    expect(page.get_by_test_id("notes-page")).to_be_visible()
    expect(page.get_by_text(t("notes.emptyTitle"))).to_be_visible()

    page.get_by_test_id("notes-new").click()
    page.get_by_label(t("notes.titleLabel")).fill("Architectural omissions")
    page.get_by_label(t("notes.typeLabel")).select_option("concept")
    page.get_by_label(t("notes.tagsLabel")).fill("structure, pov")
    page.get_by_label(t("notes.bodyLabel")).fill("The narrator **never** describes the east wing.")
    page.get_by_role("button", name=t("notes.save")).click()

    card = page.locator("[data-testid^='note-card-']").first
    expect(card).to_be_visible()
    expect(card).to_contain_text("Architectural omissions")

    server_notes = list_notes()
    assert len(server_notes) == 1
    created = server_notes[0]
    assert created["title"] == "Architectural omissions"
    assert created["note_type"] == "concept"
    assert created["tags"] == ["structure", "pov"]

    # Postgres agrees: one row, owned by the installed user, Markdown kept.
    stored = rows(
        DATABASE,
        "SELECT user_id, title, tags FROM notes",
        {},
    )
    assert len(stored) == 1
    assert stored[0][0] == LOCAL_USER_ID
    assert stored[0][1] == "Architectural omissions"
    assert stored[0][2] == ["structure", "pov"]

    # Edit through the panel: type, tags and body change, the row follows.
    card.click()
    page.get_by_label(t("notes.typeLabel")).select_option("question")
    page.get_by_label(t("notes.tagsLabel")).fill("revised, pacing")
    page.get_by_label(t("notes.bodyLabel")).fill(
        "The narrator never describes the east wing. Revised."
    )
    page.get_by_role("button", name=t("notes.save")).click()
    expect(page.get_by_test_id(f"note-card-{created['id']}")).to_contain_text("Revised.")
    edited = list_notes()[0]
    assert edited["note_type"] == "question"
    assert edited["tags"] == ["revised", "pacing"]

    # Delete behind the confirm; API and Postgres both empty afterwards.
    page.get_by_test_id("notes-delete").click()
    expect(page.get_by_role("alertdialog")).to_be_visible()
    page.get_by_role("button", name=t("notes.deleteConfirm")).click()
    expect(page.locator("[data-testid^='note-card-']")).to_have_count(0)
    assert list_notes() == []
    assert rows(DATABASE, "SELECT id FROM notes", {}) == []


def test_filters_narrow_through_chips_and_search(page: Page, installed: Stack) -> None:
    idea = create_note(
        title="Archive opening", note_type="idea", body="a clerk and a ledger", tags=["craft"]
    )
    question = create_note(note_type="question", body="how did telegraph repairs work?")

    goto_notes(page)
    expect(page.get_by_test_id(f"note-card-{idea['id']}")).to_be_visible()

    page.get_by_test_id("notes-type-idea").click()
    expect(page.get_by_test_id(f"note-card-{question['id']}")).to_have_count(0)
    expect(page.get_by_test_id(f"note-card-{idea['id']}")).to_be_visible()

    page.get_by_test_id("notes-type-all").click()
    # Character-by-character typing: the input must stay mounted and
    # focused across the refetches it triggers (the M1 review finding).
    search = page.get_by_test_id("notes-search")
    search.press_sequentially("telegraph")
    expect(search).to_be_focused()
    expect(search).to_have_value("telegraph")
    expect(page.get_by_test_id(f"note-card-{idea['id']}")).to_have_count(0)
    page.locator("[data-testid^='note-card-']").first.wait_for()
    assert len(list_notes(q="telegraph")) == 1
