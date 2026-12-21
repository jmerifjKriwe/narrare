"""The proposal leg on the real stack (contract 2.2): select → rewrite → accept.

A three-paragraph passage is selected whole, rewritten under the fake
provider (each paragraph gains the same trailing marker, so the proposal
diffs into one hunk per paragraph), and two hunks are accepted. A reload
reads both replacements back from the row while the third paragraph stays
untouched. The scene is then edited (autosaved), and accepting the still
pending third hunk refuses as stale — the honest face, the scene byte-equal
to the edit — before the stale proposal is discarded.

The fake provider is the one permitted boundary fake (rule 2); everything
else is the real browser, API and Postgres. Faces clear the axe floor.
"""

import re
from typing import TYPE_CHECKING

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.writing.e2e.helpers import (
    await_stored_body_containing,
    create_chapter,
    create_novel,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import API_URL, WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(120)]

BASE = WEB_URL
PROSE = t("writing.workspace.editor.proseLabel")
MARKER = " (überarbeitet)"

PARA_1 = "Der Wind kam von See und roch nach Salz."
PARA_2 = "Lena hielt den Atem an und lauschte dem Klopfen."
PARA_3 = "Das Kabel lag frei unter dem gefrorenen Schutt."
SEED_BODY = "\n\n".join([PARA_1, PARA_2, PARA_3])

ACCEPT = t("writing.workspace.proposals.accept")
# The per-hunk buttons carry an aria-label that opens with the visible word,
# so the accessible name is matched by prefix, never exactly.
ACCEPT_NAME = re.compile("^" + re.escape(ACCEPT))
GENERATE = t("writing.workspace.proposals.generate")
EMPTY_HINT = t("writing.workspace.proposals.emptyHint")
HUNK_ACCEPTED = t("writing.workspace.proposals.hunkAccepted")


def _seed_scene() -> tuple[str, str]:
    """One book, one chapter, one three-paragraph scene."""
    novel = create_novel("Das Vorschlag-Buch")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    scene = write_scene(str(chapter["id"]), SEED_BODY, title="Die Szene")
    return str(novel["id"]), str(scene["id"])


def _open(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}")
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    # The panel stands in the right column from the first load — empty.
    panel = page.get_by_test_id("proposals-panel")
    expect(panel).to_be_visible()
    expect(panel.get_by_text(EMPTY_HINT)).to_be_visible()


def _stored_body(scene_id: str) -> str:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/writing/scenes/{scene_id}")
    response.raise_for_status()
    return str(response.json()["body"])


def _select_whole_scene(page: Page) -> None:
    page.get_by_role("textbox", name=PROSE).click()
    page.keyboard.press("Control+a")
    expect(page.get_by_test_id("rewrite-door")).to_be_visible(timeout=10_000)


def test_rewrite_accept_per_hunk_then_stale_refusal(page: Page, installed: Stack) -> None:
    """Select → tone+instruction → three hunks → accept two → reload proves
    exactly those two; edit → the third refuses stale, untouched; discard
    clears the panel."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    # Select the whole passage and open the rewrite popover.
    _select_whole_scene(page)
    page.get_by_test_id("rewrite-door").click()
    popover = page.get_by_test_id("rewrite-popover")
    expect(popover).to_be_visible()
    popover.get_by_test_id("rewrite-tone-poetic").click()
    assert_accessible(page)
    popover.get_by_test_id("rewrite-instruction").fill("knapper formulieren")
    popover.get_by_role("button", name=GENERATE).click()

    # The fake rewrites per paragraph: three hunks land in the panel.
    cards = page.get_by_test_id("proposal-hunk-card")
    expect(cards).to_have_count(3, timeout=15_000)
    expect(cards.nth(0)).to_contain_text(PARA_1)
    expect(cards.nth(0)).to_contain_text(PARA_1 + MARKER)
    assert_accessible(page)

    # Accept hunks 1 and 2 — explicitly, one by one. No accept-all exists.
    for index in (0, 1):
        card = cards.nth(index)
        card.get_by_role("button", name=ACCEPT_NAME).click()
        expect(card.get_by_text(HUNK_ACCEPTED)).to_be_visible(timeout=15_000)

    # Reload: both replacements are in the row, the third paragraph is not.
    page.reload()
    prose = page.get_by_role("textbox", name=PROSE)
    expect(prose).to_be_visible()
    expect(prose).to_contain_text(PARA_1 + MARKER)
    expect(prose).to_contain_text(PARA_2 + MARKER)
    expect(prose).to_contain_text(PARA_3)
    stored = _stored_body(scene_id)
    assert stored.count(MARKER) == 2
    assert PARA_3 + MARKER not in stored

    # Edit the scene (autosaved): the proposal's stamp no longer matches.
    prose.click()
    page.keyboard.press("Control+a")
    page.keyboard.press("ArrowRight")
    page.keyboard.type(" Der Wind dreht inzwischen.")
    await_stored_body_containing(scene_id, "Der Wind dreht inzwischen")
    edited = _stored_body(scene_id)

    # Accepting the pending third hunk now refuses stale — the scene stays
    # byte-identical to the edit, and the panel wears the stale face.
    expect(page.get_by_test_id("proposal-hunk-card")).to_have_count(3, timeout=10_000)
    page.get_by_test_id("proposal-hunk-card").nth(2).get_by_role("button", name=ACCEPT_NAME).click()
    panel = page.get_by_test_id("proposals-panel")
    expect(page.get_by_test_id("proposal-stale")).to_be_visible(timeout=15_000)
    assert _stored_body(scene_id) == edited
    assert_accessible(page)

    # Discard the last pending hunk per-hunk, on the stale card itself
    # (spec §10: discard hunk 3). With two hunks accepted the server's
    # recompute lands the proposal `applied` — the panel lists no applied
    # state, so the card leaves and the empty hint stands; the applied
    # list proves the landing honestly beyond the disappearance.
    page.get_by_test_id("proposal-hunk-card").nth(2).get_by_test_id("proposal-hunk-discard").click()
    expect(panel.get_by_text(EMPTY_HINT)).to_be_visible(timeout=15_000)
    expect(page.get_by_test_id("proposal-hunk-card")).to_have_count(0)
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        applied_response = client.get(
            f"/api/writing/novels/{novel_id}/scenes/{scene_id}/proposals",
            params={"status": "applied"},
        )
    applied_response.raise_for_status()
    applied_rows = applied_response.json()
    assert len(applied_rows) == 1
    assert applied_rows[0]["status"] == "applied"
    hunk_statuses = [
        hunk["status"] for hunk in sorted(applied_rows[0]["hunks"], key=lambda h: h["ordinal"])
    ]
    assert hunk_statuses == ["accepted", "accepted", "discarded"]
    assert _stored_body(scene_id) == edited
    assert_accessible(page)
