"""Comments on passages go real (2.4 Task 4): browser, API, Postgres.

The floating bar's comment action carries a keyboard selection (quote
and context, plain characters) behind the flush gate; the panel lists
the remark with both state axes; a reload redraws the decoration at
the checked offsets; resolve persists across reloads while the
decoration remains. The zen room, the ghost continuation and the chat
sink are regression witnesses in the same browser: the decoration
survives all three, and no comment door floats over a standing sink
ghost. Task 5 adds the drift leg: an edit above the passage shifts the
anchor through the landed autosave, deleting the passage stales it
with no decoration, and restoring the pre-edit version answers
``current`` again through the restore-appended row.
"""

import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.writing.e2e.helpers import (
    await_stored_body,
    await_stored_body_containing,
    create_chapter,
    create_novel,
    upload_passage,
    workspace_url,
    write_scene,
)
from app.capabilities.writing.e2e.test_editor_e2e import (
    _archive_zip,  # pyright: ignore[reportPrivateUsage]  the editor leg's own archive door
    _confirm_split,  # pyright: ignore[reportPrivateUsage]  the editor leg's own split confirm
    _scene_ids,  # pyright: ignore[reportPrivateUsage]  the editor leg's own book ledger
    _scene_rows,  # pyright: ignore[reportPrivateUsage]  the editor leg's own scene rows
    _start_hash_split,  # pyright: ignore[reportPrivateUsage]  the editor leg's own split door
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


def _await_body_without(scene_id: str, needle: str) -> None:
    """Poll the stored scene until ``needle`` leaves it (the helpers'
    own bounded-poll shape, for the deletion half of the drift leg)."""
    deadline = time.monotonic() + 20.0
    body = ""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        while time.monotonic() < deadline:
            body = client.get(f"/api/writing/scenes/{scene_id}").json()["body"]
            if needle not in body:
                return
            time.sleep(0.25)
    raise AssertionError(f"scene {scene_id} body still carries {needle!r}: {body!r}")


def _version_rows(scene_id: str) -> list[dict[str, Any]]:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/writing/scenes/{scene_id}/versions")
    response.raise_for_status()
    return response.json()


def test_anchor_drift_shift_stale_restore_roundtrip(installed: Stack, page: Page) -> None:
    novel_id, scene_id = _seed_scene()
    created = _create_comment_api(scene_id)
    cited_id = created["scene_version_id"]
    _open(page, novel_id)
    expect(page.get_by_test_id("comment-decoration")).to_have_text("bravo")

    # Edit above the passage in the editor and let the autosave land:
    # the anchor shifts with its words, decoration on the same word.
    box = page.get_by_role("textbox", name=PROSE)
    box.click()
    page.keyboard.press("Control+Home")
    page.keyboard.type("Zero ")
    await_stored_body_containing(scene_id, "Zero Alpha bravo")
    _open(page, novel_id)
    _open_comments(page)
    expect(page.get_by_test_id("comment-anchor-badge")).to_contain_text(t("writing.anchor.shifted"))
    expect(page.get_by_test_id("comment-decoration")).to_have_text("bravo")
    stored = _comments(scene_id)
    assert stored[0]["anchor_state"] == "shifted"
    assert stored[0]["checked_start_n"] == "Zero Alpha bravo charlie delta.".index("bravo")

    # Delete the passage in the editor; the landed save stales the
    # anchor and draws nothing.
    box.click()
    page.keyboard.press("Control+Home")
    for _ in range(11):
        page.keyboard.press("ArrowRight")
    for _ in range(5):
        page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Backspace")
    _await_body_without(scene_id, "bravo")
    _open(page, novel_id)
    _open_comments(page)
    expect(page.get_by_test_id("comment-anchor-badge")).to_contain_text(t("writing.anchor.stale"))
    expect(page.get_by_test_id("comment-decoration")).to_have_count(0)
    assert _comments(scene_id)[0]["anchor_state"] == "stale"

    # Restoring the pre-edit version answers current again, through
    # the restore-appended row.
    page.get_by_test_id("version-history-door").click()
    expect(page.get_by_test_id("version-history")).to_be_visible()
    rows = page.get_by_test_id("version-row")
    expect(rows).to_have_count(1)
    rows.nth(0).get_by_test_id("version-restore-door").click()
    expect(page.get_by_test_id("version-restore-confirm")).to_be_visible()
    page.get_by_test_id("version-restore-confirm-button").click()
    _open(page, novel_id)
    expect(page.get_by_test_id("comment-decoration")).to_have_text("bravo")
    _open_comments(page)
    expect(page.get_by_test_id("comment-anchor-badge")).to_contain_text(t("writing.anchor.current"))
    row = _comments(scene_id)[0]
    assert row["anchor_state"] == "current"
    assert row["checked_start_n"] == row["start_n"] == 6
    history = _version_rows(scene_id)
    assert history[0]["kind"] == "restore"
    assert history[0]["restored_from_version_id"] == cited_id


# --- Finding 25a: the verdict fields per step, as tables of 2026-12-26's answers
#
# The anchor code is rebuilt behind one pure seam. These nodes drive a
# comment's life through the editor's own doors and read, after every step,
# the verdict fields the API answers -- anchor state and checked offsets --
# beside the passages the editor draws at those offsets. The rows are what
# the unchanged service answered, read off the running stack and pasted.

VERDICT_FIELDS = ("anchor_state", "checked_start_n", "checked_end_n")
SPLIT_BODY = "Anfang bravo charlie.\n\nEnde delta echo."
SPLIT_HEAD = "Anfang bravo charlie."
SPLIT_TAIL = "Ende delta echo."
SPLIT_TITLE = "Die zweite Szene"

type Verdict = tuple[Any, ...]
type Action = Callable[[Page, dict[str, str]], None]
type Anchors = dict[str, tuple[str, Verdict]]
type Step = tuple[str, Action, Anchors, list[str]]


def _comment_api(scene_id: str, quote: str) -> dict[str, Any]:
    """One passage comment through the API door: the set-up of later steps."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.post(
            f"/api/writing/scenes/{scene_id}/comments",
            json={"body": "witness note", "quote": quote},
        )
    response.raise_for_status()
    return response.json()


def _scene_read(scene_id: str) -> dict[str, Any]:
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/writing/scenes/{scene_id}")
    response.raise_for_status()
    return response.json()


def _verdict(scene_id: str, quote: str) -> Verdict:
    """The comment quoting ``quote``: its verdict fields as the API answers them."""
    (row,) = [row for row in _comments(scene_id) if row["quote"] == quote]
    return tuple(row[field] for field in VERDICT_FIELDS)


def _drawn(page: Page, passages: list[str]) -> None:
    """Wait until the editor draws exactly ``passages`` (an empty list: none)."""
    decoration = page.get_by_test_id("comment-decoration")
    if passages:
        expect(decoration).to_have_text(passages, timeout=15_000)
    else:
        expect(decoration).to_have_count(0, timeout=15_000)


def _open_workspace(page: Page, book: dict[str, str]) -> None:
    _open(page, book["novel_id"])


def _comment_from_bar(page: Page, _book: dict[str, str]) -> None:
    _select_bravo(page)
    page.get_by_test_id("comment-on-passage").click()
    page.get_by_placeholder(t("writing.comments.bodyPlaceholder")).fill("this rushes")
    page.get_by_test_id("comment-create").click()


def _type_above(page: Page, book: dict[str, str]) -> None:
    box = page.get_by_role("textbox", name=PROSE)
    box.click()
    page.keyboard.press("Control+Home")
    page.keyboard.type("Zero ")
    await_stored_body_containing(book["old"], "Zero Alpha bravo")


def _delete_passage(page: Page, book: dict[str, str]) -> None:
    box = page.get_by_role("textbox", name=PROSE)
    box.click()
    page.keyboard.press("Control+Home")
    for _ in range(11):
        page.keyboard.press("ArrowRight")
    for _ in range(5):
        page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Backspace")
    _await_body_without(book["old"], "bravo")


def _restore_pre_edit(page: Page, book: dict[str, str]) -> None:
    page.get_by_test_id("version-history-door").click()
    expect(page.get_by_test_id("version-history")).to_be_visible()
    rows = page.get_by_test_id("version-row")
    expect(rows).to_have_count(1)
    rows.nth(0).get_by_test_id("version-restore-door").click()
    expect(page.get_by_test_id("version-restore-confirm")).to_be_visible()
    page.get_by_test_id("version-restore-confirm-button").click()
    await_stored_body_containing(book["old"], "Alpha bravo charlie")
    # The drift leg's own reading: the restored scene is reopened before its
    # panel face is read.
    _open(page, book["novel_id"])


CREATE_EDIT_STEPS: list[Step] = [
    # step, its action -> {quote: (scene it lives on, verdict fields)}, passages drawn
    (
        "created from the floating bar",
        _comment_from_bar,
        {"bravo": ("old", ("current", 6, 11))},
        ["bravo"],
    ),
    (
        "typed above the passage, autosave landed",
        _type_above,
        {"bravo": ("old", ("shifted", 11, 16))},
        ["bravo"],
    ),
    (
        "passage deleted, autosave landed",
        _delete_passage,
        {"bravo": ("old", ("stale", None, None))},
        [],
    ),
    (
        "pre-edit version restored",
        _restore_pre_edit,
        {"bravo": ("old", ("current", 6, 11))},
        ["bravo"],
    ),
]


def _create_pair(page: Page, book: dict[str, str]) -> None:
    for quote in ("bravo", "delta"):
        _comment_api(book["old"], quote)


def _split(page: Page, book: dict[str, str]) -> None:
    _start_hash_split(page, SPLIT_HEAD)
    book["new"] = _confirm_split(page, book["old"], SPLIT_TITLE)
    await_stored_body(book["old"], SPLIT_HEAD)
    await_stored_body(book["new"], SPLIT_TAIL)


def _undo(page: Page, book: dict[str, str]) -> None:
    offer = page.get_by_test_id("split-undo")
    expect(offer).to_be_visible()
    with page.expect_response(
        lambda response: (
            response.url.endswith(f"/scenes/{book['old']}/split/undo")
            and response.request.method == "POST"
        )
    ) as undone:
        offer.get_by_role("button", name=t("writing.workspace.split.undoAction")).click()
    assert undone.value.ok
    await_stored_body_containing(book["old"], SPLIT_TAIL)
    _open(page, book["novel_id"])


SPLIT_STEPS: list[Step] = [
    (
        "created through the API door",
        _open_workspace,
        {"bravo": ("old", ("current", 7, 12)), "delta": ("old", ("current", 28, 33))},
        ["bravo", "delta"],
    ),
    (
        "scene split at the paragraph break",
        _split,
        {"bravo": ("old", ("current", 7, 12)), "delta": ("new", ("current", 5, 10))},
        ["delta"],
    ),
]
UNDO_STEPS: list[Step] = [
    *SPLIT_STEPS,
    (
        "split undone",
        _undo,
        {"bravo": ("old", ("current", 7, 12)), "delta": ("old", ("current", 32, 37))},
        ["bravo", "delta"],
    ),
]


def _import_revision(page: Page, book: dict[str, str]) -> None:
    """Revise the chapter through the import door the editor leg uses: its one
    scene becomes two, and the workspace shows the first of them."""
    chapter_id = _scene_read(book["old"])["chapter_id"]
    chapter = (
        f"---\ntitle: Erstes Kapitel\nposition: 1\nid: {chapter_id}\n---\n\n"
        "## Erste Szene\n\nGamma bravo hotel.\n\n## Zweite Szene\n\nDelta hotel india.\n"
    )
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.post(
            "/api/writing/novels/import",
            files={
                "archive": (
                    "revision.zip",
                    _archive_zip({"chapters/01-kapitel.md": chapter.encode()}),
                )
            },
            data={"novel_id": book["novel_id"]},
        )
    response.raise_for_status()
    book["unanchored"] = str(response.json()["unanchored_comments"])
    book["first"] = _scene_ids(book["novel_id"])[0]
    _open(page, book["novel_id"])
    expect(_scene_rows(page)).to_have_count(2)
    _scene_rows(page).nth(0).click()


IMPORT_STEPS: list[Step] = [
    (
        "created through the API door",
        _open_workspace,
        {"bravo": ("old", ("current", 6, 11)), "delta": ("old", ("current", 20, 25))},
        ["bravo", "delta"],
    ),
    (
        "chapter revised by an import",
        _import_revision,
        {"bravo": ("first", ("current", 6, 11))},
        ["bravo"],
    ),
]


def _walk(page: Page, book: dict[str, str], steps: list[Step]) -> list[tuple[str, Anchors]]:
    """Run every step and return the verdict fields the API answers after it."""
    seen: list[tuple[str, Anchors]] = []
    for step, act, expected, drawn in steps:
        act(page, book)
        _drawn(page, drawn)
        answered = {
            quote: (where, _verdict(book[where], quote)) for quote, (where, _) in expected.items()
        }
        seen.append((step, answered))
    return seen


def _expected(steps: list[Step]) -> list[tuple[str, Anchors]]:
    return [(step, expected) for step, _act, expected, _drawn in steps]


def test_comment_verdict_fields_after_create_and_edit(installed: Stack, page: Page) -> None:
    """The verdict fields of one comment through the editor's own doors: created
    from the floating bar, shifted by an edit above it, staled by its deletion,
    answered current again by the restore."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)
    book = {"novel_id": novel_id, "old": scene_id}
    assert _walk(page, book, CREATE_EDIT_STEPS) == _expected(CREATE_EDIT_STEPS)


def test_comment_verdict_fields_after_split(installed: Stack, page: Page) -> None:
    """The verdict fields of a comment on each side of the cut after the split:
    the first half's stays, the second half's re-homes onto the new scene."""
    novel_id, scene_id = _seed_scene(SPLIT_BODY)
    _create_pair(page, {"old": scene_id})
    book = {"novel_id": novel_id, "old": scene_id}
    assert _walk(page, book, SPLIT_STEPS) == _expected(SPLIT_STEPS)


def test_comment_verdict_fields_after_undo_split(installed: Stack, page: Page) -> None:
    """The verdict fields after the undo: the survivor's own comment re-checks
    against the merged text, the stranded one re-homes onto the survivor."""
    novel_id, scene_id = _seed_scene(SPLIT_BODY)
    _create_pair(page, {"old": scene_id})
    book = {"novel_id": novel_id, "old": scene_id}
    assert _walk(page, book, UNDO_STEPS) == _expected(UNDO_STEPS)


def test_comment_verdict_fields_after_import_replace(installed: Stack, page: Page) -> None:
    """The verdict fields after an import revises the chapter: the comment with
    one hit re-homes onto the new scene citing it; the other is tallied, never
    dropped -- it sits on the dead scene id, which no route lists."""
    novel_id, scene_id = _seed_scene("Alpha bravo charlie delta.")
    _create_pair(page, {"old": scene_id})
    book = {"novel_id": novel_id, "old": scene_id}
    assert _walk(page, book, IMPORT_STEPS) == _expected(IMPORT_STEPS)
    assert book["unanchored"] == "1"
