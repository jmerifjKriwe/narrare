# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The manuscript scenes on the storyboard and in its drill-in (issue #1017):
the two sources — written prose scenes and scene plans — proven over browser,
API and Postgres.

A scene written through the writing API is a storyboard fact even without a
plan: the card counts it, the drill-in lists it as unplanned, and the dock
turns it into a plan or hands it to a planned-only plan. Every write is asked
back through the API after the browser's save, so the test proves the server's
rows, never the surface's optimism.
"""

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Locator, Page, expect

from app.capabilities.planning.e2e.helpers import (
    create_chapter,
    create_event,
    create_novel,
    goto_causality,
    goto_storyboard,
    goto_timeline,
    read_scenes,
    save_scenes,
    scene,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]


def _unplanned_scenes(dock: Locator) -> Locator:
    """The dock's unplanned written rows — one per scene, test id suffixed
    with the scene id, so several scenes stay distinguishable."""
    return dock.locator('[data-testid^="drill-in-unplanned-"]')


def _open_dock(page: Page, novel_id: str, chapter_title: str):
    """The storyboard with one chapter's drill-in standing — the preamble the
    manuscript-scene legs share."""
    goto_storyboard(page, novel_id)
    card = page.get_by_test_id("storyboard-card").filter(has_text=chapter_title)
    card.get_by_text(chapter_title).click()
    dock = page.get_by_test_id("drill-in")
    expect(dock).to_be_visible()
    return dock


def test_the_storyboard_counts_a_written_scene_without_a_plan(page: Page, installed: Stack) -> None:
    """A written scene without a plan is a card fact: one written scene, no
    plan behind it, and the chapter reads "unplanned"."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    write_scene(str(chapter["id"]), "Der Schnee fiel seit Tagen.", title="Ankunft im Schnee")
    goto_storyboard(page, novel_id)

    card = page.get_by_test_id("storyboard-card").filter(has_text="Ankunft")
    expect(card).to_contain_text("1 Szene")
    expect(card).to_contain_text("0 von 1 geplant")
    expect(card).to_contain_text(t("planning.sync.unplanned"))
    expect(page.get_by_test_id("storyboard-progress")).to_contain_text("1 Szene gesamt")


def test_the_drill_in_creates_a_plan_from_a_written_scene(page: Page, installed: Stack) -> None:
    """The unplanned row's "Plan anlegen" mints a plan carrying the scene's
    id and manuscript title; after one save and a reload the scene is a plan
    and no unplanned row remains."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    chapter_id = str(chapter["id"])
    written = write_scene(chapter_id, "Der Schnee fiel seit Tagen.", title="Ankunft im Schnee")

    dock = _open_dock(page, novel_id, "Ankunft")
    unplanned = _unplanned_scenes(dock)
    expect(unplanned).to_contain_text("Ankunft im Schnee")
    expect(unplanned).to_contain_text(t("planning.storyboard.unplannedScene"))
    unplanned.get_by_role("button", name=t("planning.storyboard.addPlanForScene")).click()
    expect(_unplanned_scenes(dock)).to_have_count(0)

    row = dock.get_by_test_id("drill-in-scene")
    expect(row).to_contain_text("Ankunft im Schnee")
    row.get_by_role("button", name=t("planning.storyboard.editScene")).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label(t("planning.storyboard.conflict")).fill("Die Station verliert den Kontakt.")
    dialog.get_by_label(t("planning.storyboard.resolutionField")).fill("Mira findet den Fehler.")
    dialog.get_by_role("button", name=t("planning.crud.saveChanges")).click()
    dock.get_by_role("button", name=t("planning.storyboard.saveAggregate")).click()
    expect(dock.get_by_role("button", name=t("planning.storyboard.saveAggregate"))).to_have_count(0)

    aggregate = read_scenes(novel_id, chapter_id)
    assert len(aggregate["scenes"]) == 1
    assert aggregate["scenes"][0]["scene_id"] == str(written["id"])
    assert aggregate["scenes"][0]["conflict"] == "Die Station verliert den Kontakt."
    assert aggregate["scenes"][0]["resolution"] == "Mira findet den Fehler."
    assert aggregate["counts"]["planned"] == 1
    assert aggregate["counts"]["unplanned"] == 0

    # The reload reads the same truth: no unplanned row stands.
    dock = _open_dock(page, novel_id, "Ankunft")
    expect(_unplanned_scenes(dock)).to_have_count(0)
    expect(dock.get_by_test_id("drill-in-scene")).to_contain_text("Ankunft im Schnee")


def test_the_drill_in_links_a_plan_to_a_written_scene(page: Page, installed: Stack) -> None:
    """A planned-only plan links to the written scene through the dock's
    picker: the save writes the scene id, the row displays the manuscript's
    title, and the plan's own title stays in the stored row for an unlink."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    chapter_id = str(chapter["id"])
    save_scenes(novel_id, chapter_id, [scene("Plan ohne Szene")])
    written = write_scene(chapter_id, "Der Ausfall.", title="Der Ausfall")

    dock = _open_dock(page, novel_id, "Ankunft")
    planned_only = dock.get_by_test_id("drill-in-scene")
    expect(planned_only).to_contain_text(t("planning.storyboard.plannedOnly"))
    planned_only.get_by_role("button", name=t("planning.storyboard.linkScene")).click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text(t("planning.storyboard.linkSceneTitle"))
    dialog.get_by_role("button", name="Der Ausfall").click()
    # The pick closes the dialog onto the row's edit door (Task 4
    # pick-dependent return): the pick changed the row's shape under
    # its opener, so focus lands on the stable edit control behind it.
    expect(page.get_by_role("dialog")).to_have_count(0)
    focused = page.evaluate("document.activeElement.id")
    assert focused.startswith("drill-scene-") and focused.endswith("-edit")
    expect(page.locator(f"#{focused}")).to_be_visible()
    dock.get_by_role("button", name=t("planning.storyboard.saveAggregate")).click()
    expect(dock.get_by_role("button", name=t("planning.storyboard.saveAggregate"))).to_have_count(0)

    aggregate = read_scenes(novel_id, chapter_id)
    assert aggregate["scenes"][0]["scene_id"] == str(written["id"])
    # The display rule never writes back: the plan's own title survives.
    assert aggregate["scenes"][0]["title"] == "Plan ohne Szene"
    assert aggregate["counts"]["planned"] == 1
    assert aggregate["counts"]["planned_only"] == 0

    # The reload shows the manuscript's title, not the plan's.
    dock = _open_dock(page, novel_id, "Ankunft")
    expect(dock.get_by_test_id("drill-in-scene")).to_contain_text("Der Ausfall")
    expect(dock.get_by_test_id("drill-in-scene")).not_to_contain_text("Plan ohne Szene")


def test_the_causality_chain_marks_an_unplanned_scene_without_a_gap(
    page: Page, installed: Stack
) -> None:
    """The strip's chain carries a written scene without a plan: the card
    names it unplanned and carries the honest note, the chain reads gapless
    (an unplanned scene is never a causality finding), and the counts still
    speak the written truth."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    write_scene(str(chapter["id"]), "Der Schnee fiel seit Tagen.", title="Ankunft im Schnee")
    goto_causality(page, novel_id)

    card = page.get_by_test_id("causality-scene").filter(has_text="Ankunft im Schnee")
    expect(card).to_be_visible()
    expect(card).to_contain_text(t("planning.causality.unplanned"))
    expect(card).to_contain_text(t("planning.causality.unplannedNote"))
    expect(page.get_by_test_id("causality-chain")).to_contain_text(
        t("planning.causality.chainWhole")
    )
    expect(page.get_by_test_id("causality-counts")).to_contain_text("1 Szene gesamt")
    assert_accessible(page)


def test_the_timeline_counts_a_scene_without_a_plan(page: Page, installed: Stack) -> None:
    """The chronology's counters name a written scene without a plan in the
    unplanned bucket — written work is never dressed as a planned scene."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    write_scene(str(chapter["id"]), "Der Schnee fiel seit Tagen.", title="Ankunft im Schnee")
    create_event(novel_id, title="Der Große Bruch", date_label="2278", position=1)
    goto_timeline(page, novel_id)

    counters = page.get_by_test_id("timeline-counters")
    expect(counters).to_contain_text("1 Szene ohne Plan")
    expect(counters).to_contain_text("0 geplante Szenen")


def test_the_storyboard_clears_the_axe_floor(page: Page, installed: Stack) -> None:
    """The two-source board with a written scene and its drill-in open — the
    same WCAG A/AA floor the plan-only board clears."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    write_scene(str(chapter["id"]), "Der Schnee fiel seit Tagen.", title="Ankunft im Schnee")

    _open_dock(page, novel_id, "Ankunft")
    assert_accessible(page)
