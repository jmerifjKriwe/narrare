# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""Creating an entity by hand on the real stack (W9): the create dialog's
two doors.

The canon is seeded through the real extraction → accept path, and the
location's name is then corrected to the brief's «Forschungsstation 7» through
the real PATCH — the fake derives «Forschungsstation» from the prose, and the
test's relation target must be a row the writer can resolve. Every leg drives
the real dialog: a name and type gate the save, a tag rides its Enter key, a
relation row resolves by name, a duplicate name is a notice that still saves,
and a saved row is selected at once in the graph or the dossiers.
"""

from typing import TYPE_CHECKING

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from app.capabilities.knowledge.e2e.conftest import (
    create_chapter,
    create_novel,
    list_entities,
    seed_canon,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import API_URL, WEB_URL

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

# The shell's first paint waits for the settings row and its catalog, so a
# cold stack can legitimately take longer than expect()'s five seconds. The
# boot's named wait stands meanwhile; the navigation waits for the page
# behind it.
BOOT_TIMEOUT = 15_000

# The fake derives the capitalized names, in order: Mira (character), Kavic
# (location), Forschungsstation (faction). The correction names the location
# the brief asks for.
CAST_PROSE = "Mira trifft Kavic auf Forschungsstation."
STATION_NAME = "Forschungsstation 7"


def _rename_entity(entity_id: str, name: str) -> None:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.patch(f"/api/knowledge/entities/{entity_id}", json={"name": name})
    response.raise_for_status()


def _delete_entity(entity_id: str) -> None:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.delete(f"/api/knowledge/entities/{entity_id}")
    response.raise_for_status()


def _seed_canon_with_station() -> str:
    """The novel whose canon the dialog resolves against; the station's row is
    renamed through the real correction path."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    write_scene(str(chapter["id"]), CAST_PROSE)
    seed_canon(novel_id, str(chapter["id"]))
    by_name = {row["name"]: row for row in list_entities(novel_id)}
    _rename_entity(str(by_name["Forschungsstation"]["id"]), STATION_NAME)
    return novel_id


def _goto_graph(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/graph")
    expect(page.get_by_test_id("graph-page")).to_be_visible(timeout=BOOT_TIMEOUT)


def _goto_dossiers(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/dossiers")
    expect(page.get_by_test_id("dossiers-page")).to_be_visible(timeout=BOOT_TIMEOUT)


def _open_create(page: Page, door: str) -> Locator:
    page.get_by_test_id(door).click()
    if door == "graph-new-entity":
        # W9 Task 10: the graph's door opens the interview; the chooser's quiet
        # second path is the hand-made create this leg drives.
        expect(page.get_by_test_id("entity-interview")).to_be_visible()
        page.get_by_test_id("entity-interview-manual").click()
    dialog = page.get_by_test_id("entity-create-dialog")
    expect(dialog).to_be_visible()
    return dialog


def test_create_by_hand_from_the_graph(page: Page, installed: Stack) -> None:
    """The graph's «Neue Entität» opens the interview; the chooser's quiet
    second path, «Von Hand anlegen», reaches the create dialog. Name, type, a
    tag and one resolved relation save together, and the new row is selected
    at once."""
    novel_id = _seed_canon_with_station()
    _goto_graph(page, novel_id)

    dialog = _open_create(page, "graph-new-entity")
    # The dialog itself is a face: axe sees it while it is open, not only the
    # page left behind after it closes.
    assert_accessible(page)
    dialog.get_by_test_id("entity-create-name").fill("Nevada-Trümmerfeld")
    dialog.get_by_test_id("entity-create-type").select_option("location")
    tags = dialog.get_by_test_id("entity-create-tags")
    tags.fill("Ruine")
    tags.press("Enter")
    expect(dialog.get_by_text("Ruine")).to_be_visible()

    dialog.get_by_test_id("entity-create-add-relation").click()
    dialog.get_by_test_id("entity-create-relation-0-entity").fill(STATION_NAME)
    dialog.get_by_test_id("entity-create-relation-0-label").fill("Liegt in")
    dialog.get_by_test_id("entity-create-save").click()
    expect(dialog).not_to_be_visible()

    # The save confirms in the shell's toast with the edges that landed;
    # the toast's close control must clear the same a11y floor.
    expect(page.get_by_test_id("toast")).to_contain_text("Entität angelegt · 1 Beziehung verknüpft")
    assert_accessible(page)

    # The save selects the new row: its dossier names the entity and the edge.
    dossier = page.get_by_test_id("entity-dossier")
    expect(dossier).to_be_visible()
    expect(dossier).to_contain_text("Nevada-Trümmerfeld")
    expect(dossier).to_contain_text(STATION_NAME)
    expect(dossier).to_contain_text("Liegt in")
    assert_accessible(page)


def test_create_by_hand_from_the_dossiers(page: Page, installed: Stack) -> None:
    """The dossiers page's «Neues Dossier» opens the same dialog; a saved row
    appears in the list and opens its dossier."""
    novel = create_novel("Das leere Buch")
    novel_id = str(novel["id"])
    _goto_dossiers(page, novel_id)

    dialog = _open_create(page, "dossiers-new-dossier")
    dialog.get_by_test_id("entity-create-name").fill("Nebelhaus")
    dialog.get_by_test_id("entity-create-type").select_option("location")
    dialog.get_by_test_id("entity-create-save").click()
    expect(dialog).not_to_be_visible()

    # The dossiers door confirms the same way, with no edge landed.
    expect(page.get_by_test_id("toast")).to_contain_text(
        "Entität angelegt · 0 Beziehungen verknüpft"
    )

    card = page.get_by_test_id("dossier-card").filter(has_text="Nebelhaus")
    expect(card).to_be_visible()
    expect(page.get_by_test_id("entity-dossier")).to_contain_text("Nebelhaus")
    assert_accessible(page)


def test_duplicate_name_is_a_notice_not_a_refusal(page: Page, installed: Stack) -> None:
    """An existing name shows the quiet notice and still saves: the canon may
    hold two rows the writer will merge later."""
    novel_id = _seed_canon_with_station()
    _goto_graph(page, novel_id)

    dialog = _open_create(page, "graph-new-entity")
    dialog.get_by_test_id("entity-create-name").fill("  Mira  ")
    dialog.get_by_test_id("entity-create-type").select_option("character")

    expect(dialog.get_by_test_id("entity-create-duplicate-note")).to_contain_text(
        "Eine Entität mit diesem Namen gibt es schon. Speichern ist trotzdem möglich."
    )
    # The notice is a state of its own and must clear the same floor.
    assert_accessible(page)
    save = dialog.get_by_test_id("entity-create-save")
    expect(save).to_be_enabled()
    save.click()
    expect(dialog).not_to_be_visible()

    # The refusal never fired; the new duplicate stands beside the old row.
    expect(page.get_by_test_id("graph-node").filter(has_text="Mira")).to_have_count(2)
    assert_accessible(page)


def test_unresolved_note_and_refusal_are_accessible(page: Page, installed: Stack) -> None:
    """The dialog's two warning states clear the a11y floor: the unresolved-row
    note, and the coded refusal a stale relation target forces."""
    novel_id = _seed_canon_with_station()
    entities = {row["name"]: row for row in list_entities(novel_id)}
    _goto_graph(page, novel_id)

    dialog = _open_create(page, "graph-new-entity")
    dialog.get_by_test_id("entity-create-name").fill("Nevada-Trümmerfeld")
    dialog.get_by_test_id("entity-create-type").select_option("location")

    dialog.get_by_test_id("entity-create-add-relation").click()
    target = dialog.get_by_test_id("entity-create-relation-0-entity")
    target.fill("Nebel")
    dialog.get_by_test_id("entity-create-relation-0-label").fill("Liegt in")
    expect(dialog.get_by_test_id("entity-create-unresolved-note")).to_be_visible()
    assert_accessible(page)

    # The row resolved on screen, then its target was deleted through the API
    # before the save: the server's coded refusal is the face under axe.
    target.fill("Mira")
    expect(dialog.get_by_test_id("entity-create-unresolved-note")).to_have_count(0)
    _delete_entity(str(entities["Mira"]["id"]))
    dialog.get_by_test_id("entity-create-save").click()
    alert = dialog.get_by_role("alert")
    expect(alert).to_be_visible()
    expect(alert).to_contain_text("relation-target-invalid")
    assert_accessible(page)


def test_required_fields_keep_save_disabled(page: Page, installed: Stack) -> None:
    """Name and type gate the save: neither alone enables it, and cancelling
    writes nothing."""
    novel_id = _seed_canon_with_station()
    before = len(list_entities(novel_id))
    _goto_graph(page, novel_id)

    dialog = _open_create(page, "graph-new-entity")
    save = dialog.get_by_test_id("entity-create-save")
    expect(save).to_be_disabled()
    dialog.get_by_test_id("entity-create-name").fill("Nur ein Name")
    expect(save).to_be_disabled()
    dialog.get_by_test_id("entity-create-type").select_option("location")
    expect(save).to_be_enabled()

    dialog.get_by_test_id("entity-create-cancel").click()
    expect(dialog).not_to_be_visible()
    assert len(list_entities(novel_id)) == before
    assert_accessible(page)


def test_escape_on_a_dirty_create_names_why_it_holds(page: Page, installed: Stack) -> None:
    """#1024: a typed name holds Escape, and the dialog says why in its own
    live region instead of swallowing the key. The region stands empty until
    the press (a region mounted populated never speaks), then speaks the
    catalog's hold sentence; the named discard still leaves with the answer
    standing."""
    novel_id = _seed_canon_with_station()
    _goto_graph(page, novel_id)

    dialog = _open_create(page, "graph-new-entity")
    dialog.get_by_test_id("entity-create-name").fill("Nevada-Trümmerfeld")
    hold = dialog.get_by_test_id("modal-hold")
    # The region exists while the refusal stands, still empty.
    expect(hold).to_have_text("")
    page.keyboard.press("Escape")
    expect(dialog).to_be_visible()
    expect(hold).to_have_text(
        "Escape schließt nicht: Es gibt ungespeicherte Änderungen. Speichern oder abbrechen."
    )
    # The spoken hold is itself an accessible face.
    assert_accessible(page)

    # Abbrechen is the named discard: it leaves with the typed name.
    dialog.get_by_test_id("entity-create-cancel").click()
    expect(dialog).not_to_be_visible()
