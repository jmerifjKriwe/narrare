"""Comments on passages go real (2.4 Task 4): browser, API, Postgres.

The floating bar's comment action carries a keyboard selection (quote
and context, plain characters) behind the flush gate; the panel lists
the remark with both state axes; a reload redraws the decoration at
the checked offsets; resolve persists across reloads while the
decoration remains. The zen room, the ghost continuation and the chat
sink are regression witnesses in the same browser: the decoration
survives all three, and no comment door floats over a standing sink
ghost.
"""

import re
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.writing.e2e.helpers import (
    await_stored_body_containing,
    create_chapter,
    create_novel,
    upload_passage,
    workspace_url,
    write_scene,
)
from app.kernel.llm.fake import FakeProvider
from app.kernel.testing.stack import API_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

PROSE = t("writing.workspace.editor.proseLabel")
BODY = "Alpha bravo charlie delta.\n\nEcho foxtrot golf hotel."
GHOST = "".join(FakeProvider.CHUNKS)
PILL = re.compile("Vorschlag übernehmen")
LOG = "chat-transcript"
PLACEHOLDER = t("writing.chat.placeholder")


def _seed_scene(body: str = BODY) -> tuple[str, str]:
    """One book, one chapter, one scene with `body` -- return (novel_id, scene_id)."""
    novel = create_novel("Das Kommentar-Buch")
    chapter = create_chapter(str(novel["id"]), "Erstes Kapitel")
    scene = write_scene(str(chapter["id"]), body, title="Die Szene")
    return str(novel["id"]), str(scene["id"])


def _open(page: Page, novel_id: str) -> None:
    page.goto(workspace_url(novel_id))
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()


def _open_comments(page: Page) -> None:
    page.get_by_test_id("comment-panel-door").click()
    expect(page.get_by_test_id("comment-panel")).to_be_visible()


def _select_bravo(page: Page) -> None:
    """Select the word "bravo" by character steps (the editor leg's own
    deterministic door): doc-start, six rights past "Alpha ", five
    shifted rights over "bravo"."""
    box = page.get_by_role("textbox", name=PROSE)
    box.click()
    page.keyboard.press("Control+Home")
    for _ in range(6):
        page.keyboard.press("ArrowRight")
    for _ in range(5):
        page.keyboard.press("Shift+ArrowRight")


def _comments(scene_id: str) -> list[dict[str, Any]]:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/writing/scenes/{scene_id}/comments")
    response.raise_for_status()
    return response.json()


def _create_comment_api(scene_id: str) -> dict[str, Any]:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.post(
            f"/api/writing/scenes/{scene_id}/comments",
            json={
                "body": "witness note",
                "quote": "bravo",
                "context_before": "Alpha ",
                "context_after": " charlie",
            },
        )
    response.raise_for_status()
    return response.json()


def test_passage_comment_decoration_and_resolve_persist(installed: Stack, page: Page) -> None:
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    # Select "bravo" and comment from the floating bar's own door.
    _select_bravo(page)
    page.get_by_test_id("comment-on-passage").click()
    expect(page.get_by_test_id("comment-selection-quote")).to_contain_text("bravo")
    page.get_by_placeholder(t("writing.comments.bodyPlaceholder")).fill("this rushes")
    page.get_by_test_id("comment-create").click()

    row = page.get_by_test_id("comment-row")
    expect(row).to_be_visible()
    expect(row).to_contain_text("this rushes")
    expect(row).to_contain_text("bravo")
    expect(page.get_by_test_id("comment-decoration")).to_have_text("bravo")
    stored = _comments(scene_id)
    assert len(stored) == 1
    assert stored[0]["quote"] == "bravo"
    assert stored[0]["anchor_state"] == "current"
    assert stored[0]["state"] == "open"

    # A reload redraws the decoration at the checked offsets and the
    # panel quote still matches the passage.
    _open(page, novel_id)
    expect(page.get_by_test_id("comment-decoration")).to_have_text("bravo")
    _open_comments(page)
    expect(page.get_by_test_id("comment-row")).to_contain_text("bravo")

    # Jump-to-passage seats the editor selection on the passage itself.
    page.get_by_test_id("comment-jump").click()
    page.wait_for_function("() => window.getSelection()?.toString() === 'bravo'", timeout=15_000)
    assert page.evaluate("() => window.getSelection()?.toString() ?? null") == "bravo"

    # Resolve through the panel; reload: the editorial state persists
    # and the decoration remains.
    page.get_by_test_id("comment-resolve-toggle").click()
    expect(page.get_by_test_id("comment-state-badge")).to_contain_text(
        t("writing.comments.state.resolved")
    )
    _open(page, novel_id)
    expect(page.get_by_test_id("comment-decoration")).to_have_text("bravo")
    _open_comments(page)
    expect(page.get_by_test_id("comment-state-badge")).to_contain_text(
        t("writing.comments.state.resolved")
    )
    assert _comments(scene_id)[0]["state"] == "resolved"


def _passage(token: str, words: int = 16) -> str:
    """One corpus passage carrying the token the question shares with it
    (the chat dock leg's own corpus shape)."""
    base = (
        "Der Leuchtturmwaerter zaehlte " + token + " Boote im Hafen und notierte "
        "jede Ankunft sorgfaeltig im Logbuch der Station"
    )
    text = base
    while len(text.split()) < words:
        text += " und pruefte die Liste gegen das Schichtbuch"
    return text + "."


def test_zen_ghost_and_sink_witnesses_keep_decorations(installed: Stack, page: Page) -> None:
    novel_id, scene_id = _seed_scene()
    created = _create_comment_api(scene_id)
    assert created["quote"] == "bravo"

    _open(page, novel_id)
    expect(page.get_by_test_id("comment-decoration")).to_have_text("bravo")

    # Zen witness: F9 into the room and back -- no crash, and the desk's
    # decoration stands again afterwards.
    page.keyboard.press("F9")
    expect(page.get_by_test_id("zen-mode")).to_be_visible()
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("bravo")
    page.keyboard.press("Escape")
    expect(page.get_by_test_id("zen-mode")).to_have_count(0)
    expect(page.get_by_test_id("comment-decoration")).to_have_text("bravo")

    # Ghost witness: continue at the tail, Tab accepts into the autosave;
    # the tail append moves no checked offset of the first paragraph.
    page.get_by_role("button", name=t("writing.workspace.promptBar.continue")).click()
    expect(page.get_by_test_id("ghost-announcement")).to_have_text(
        t("writing.workspace.ghost.ready"), timeout=15_000
    )
    page.keyboard.press("Tab")
    await_stored_body_containing(scene_id, GHOST[:24])
    expect(page.get_by_test_id("comment-decoration")).to_have_text("bravo")

    # Sink witness: a standing sink ghost stands the comment door down
    # (the bar's eligibility includes no active sink proposal), and
    # rejecting it leaves the decoration intact.
    token = uuid4().hex[:8]
    upload_passage(f"Quelle-{token}.md", _passage(token))
    chip = page.get_by_role("button", name=re.compile(t("writing.workspace.dock.assistant")))
    chip.click()
    expect(page.get_by_test_id(LOG)).to_be_visible()
    composer = page.get_by_label(PLACEHOLDER, exact=True)
    composer.fill(f"Wo zaehlte der Leuchtturmwaerter die {token} Boote?")
    page.get_by_role("button", name=t("writing.chat.send")).click()
    expect(page.get_by_test_id("chat-regenerate")).to_be_visible(timeout=30_000)

    prose = page.get_by_role("textbox", name=PROSE)
    prose.click()
    page.keyboard.press("Control+Home")
    for _ in range(4):
        page.keyboard.press("ArrowRight")
    page.get_by_test_id("chat-insert-at-cursor").click()
    expect(prose.get_by_test_id("sink-ghost")).to_be_visible(timeout=15_000)
    for _ in range(3):
        page.keyboard.press("Shift+ArrowRight")
    expect(page.get_by_test_id("comment-on-passage")).to_have_count(0)
    page.get_by_test_id("sink-reject").click()
    expect(prose.get_by_test_id("sink-ghost")).to_have_count(0)
    expect(page.get_by_test_id("comment-decoration")).to_have_text("bravo")
