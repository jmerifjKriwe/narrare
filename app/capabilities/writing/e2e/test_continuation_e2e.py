"""Scene continuation on the real stack (W4 §5): the SSE door, end to end.

The endpoint ``POST /api/writing/scenes/{id}/continue`` is driven on the real
server and the real Postgres, the fake provider the one permitted boundary
fake (rule 2). The frames, the done event and the audit row are already pinned
in process; this leg proves they survive a real HTTP server — the SSE framing
and the door's own content-type and cache-control headers on the wire, and the
audit row written by the deployed stack. The response is read whole, so it
does not prove incremental delivery. Everything else about the door — the
missing scene's 404, the over-long prompt's 422, the coded refusal frames
(key-unavailable, budget-refused, prompt-refused), the prompt that reaches the
provider byte for byte, and the foreign-user boundary — is pinned by the
integration oracle (``tests/test_continuation.py``). The override legs below
pin attached-passages placement through ``passages_section|trim`` and the
true-omission refusal, both on the real stack, so the prompt-refused frame is
covered here too.

The UI legs (W4 Task 16, design G4) ride the same stack: the prompt bar's ask
streams into the ghost preview at the scene tail, Tab accepts into the
autosave chain (the PUT carries the joined body, the reload reads it back),
Esc and typing dismiss, the pills and the input round-trip their prompts, the
over-long instruction is refused client-side before the wire, and KACHEL 8's
corrected error face names a dead connection with the retry that lands after
recovery. The shell's own menus (the topbar user menu, the rail's book
switcher) own the first Escape while a proposal stands — the shell overlay
registry reaches the page across the chrome boundary (#1135). The leave
guard's stream cell (W4 Task 17) is pinned honestly: a
proposal is not an unsaved edit — the guard reads the autosave alone, so a
reload, a route leave and a scene switch with a standing ghost ask nothing
and owe no write. Every face clears the axe WCAG A/AA floor, light and dark.
"""

import json
import re
import time
from typing import TYPE_CHECKING, cast

import httpx
import pytest
from playwright.sync_api import Dialog, Locator, Page, Request, expect

from app.capabilities.writing.e2e.helpers import (
    DATABASE,
    assign_continuation_to_standin,
    await_stored_body,
    continue_scene,
    create_chapter,
    create_novel,
    set_theme,
    upload_passage,
    write_scene,
)
from app.kernel.llm.fake import (
    MARKED_CONTINUATION_INSTRUCTION,
    STREAM_CHUNK_DELAY_ENV,
    FakeProvider,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.stack import API_URL, ATTACH, WEB_URL
from app.kernel.testing.streams import event_names
from app.kernel.testing.texts import t
from app.kernel.testing.vendor import ChatVendor, chat_vendor

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(120)]


def _deltas(body: str) -> list[str]:
    """The text deltas of the SSE data lines, other event payloads ignored."""
    deltas: list[str] = []
    for line in body.splitlines():
        if line.startswith("data: "):
            payload = json.loads(line[len("data: ") :])
            if "delta" in payload:
                deltas.append(payload["delta"])
    return deltas


def _await_continuation_booking() -> None:
    """Wait for the continuation's shielded finalizer to book its usage row.

    The route releases its DB session before streaming, so a browser response
    that has finished still has a separate booking transaction to commit.
    Poll until the row is visible so the next test's reset cannot race it.
    """
    deadline = time.monotonic() + 10.0
    audit: list[tuple[object, ...]] = []
    while time.monotonic() < deadline:
        audit = rows(DATABASE, "SELECT task_key, calls, errors FROM llm_usage_daily")
        if audit == [("writing.continuation", 1, 0)]:
            return
        time.sleep(0.05)
    raise AssertionError(f"continuation usage booking did not land: {audit!r}")


def _save_continuation_override(novel_id: str, content: str) -> None:
    """One novel-scoped continuation override through the prompts save door."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.put(
            "/api/prompts/writing.continuation",
            json={"content": content, "novel_id": novel_id},
        )
    assert response.status_code == 200, response.text


def _attach_passage(scene_id: str, text: str) -> None:
    """Upload one library passage and attach its first chunk to the scene.

    The writing API reads the same knowledge and attach doors the lore dock
    drives."""
    document = upload_passage("Logbuch.md", text)
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        chunks = client.get(f"/api/knowledge/documents/{document['id']}/chunks")
        chunks.raise_for_status()
        attached = client.post(
            f"/api/writing/scenes/{scene_id}/passages",
            json={"chunk_id": chunks.json()[0]["id"]},
        )
    assert attached.status_code == 201, attached.text


TRIMMED_OVERRIDE = (
    "Novel: {{ novel_title }}\nChapter: {{ chapter_title }}\n\n"
    "Text so far:\n{{ tail }}\n\n"
    "{{ entities_section }}{{ predecessors_section }}"
    "{{ passages_section|trim }}"
    "{{ style_section }}"
    "Continue the chapter in the same voice."
)

OMITTING_OVERRIDE = (
    "Novel: {{ novel_title }}\nChapter: {{ chapter_title }}\n\n"
    "Text so far:\n{{ tail }}\n\n"
    "{{ entities_section }}{{ predecessors_section }}{{ style_section }}"
    "Continue the chapter in the same voice."
)


def test_the_scene_continuation_streams_and_audits(installed: object) -> None:
    """The real stack streams the fake's prose in pieces, closes with done, and
    audits the call against the scene's own novel — free, because fake."""
    novel = create_novel("Der Nebel")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    scene = write_scene(str(chapter["id"]), "Der Nebel kam von See.")

    response = continue_scene(str(scene["id"]))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    deltas = _deltas(response.text)
    assert len(deltas) > 1  # framed per chunk, not one data frame
    assert "".join(deltas) == "".join(FakeProvider.CHUNKS)
    names = event_names(response.text)
    assert "done" in names
    assert "error" not in names

    # The honest check: the attempt left its anonymous usage booking.
    audit = rows(
        DATABASE,
        "SELECT task_key, calls, errors, input_tokens, output_tokens, cost_usd"
        " FROM llm_usage_daily",
    )
    assert len(audit) == 1
    task_key, calls, errors, input_tokens, output_tokens, cost_usd = audit[0]
    assert task_key == "writing.continuation"
    assert (calls, errors) == (1, 0)
    assert input_tokens > 0 and output_tokens > 0
    assert cost_usd == 0.0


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


def test_a_trimmed_passages_override_places_the_attached_research(installed: object) -> None:
    """A saved override placing ``passages_section|trim`` renders the attached
    passage into the prompt the real stack sends the provider. The false
    refusal this pins: the section always ends with a blank separator, so the
    verbatim-era check refused a placement that had rendered in full."""
    novel = create_novel("Der Nebel")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    scene = write_scene(str(chapter["id"]), "Der Nebel kam von See.")
    passage = "Der Leuchtturmwärter trug die Nebelhörner ins Logbuch ein."
    _attach_passage(str(scene["id"]), passage)
    _save_continuation_override(str(novel["id"]), TRIMMED_OVERRIDE)

    with chat_vendor() as vendor:
        assign_continuation_to_standin(vendor.base_url)
        response = continue_scene(str(scene["id"]))

        assert response.status_code == 200
        names = event_names(response.text)
        assert "done" in names
        assert "error" not in names
        assert passage in _standin_prompt(vendor)
        assert rows(
            DATABASE,
            "SELECT task_key, calls, errors FROM llm_usage_daily",
        ) == [("writing.continuation", 1, 0)]


def test_an_override_omitting_attached_passages_is_refused(installed: object) -> None:
    """A true omission still surfaces the prompt-refused frame on the real
    stack and writes no audit row — attached research is never dropped silently."""
    novel = create_novel("Der Nebel")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    scene = write_scene(str(chapter["id"]), "Der Nebel kam von See.")
    _attach_passage(str(scene["id"]), "Der Leuchtturmwärter trug die Nebelhörner ein.")
    _save_continuation_override(str(novel["id"]), OMITTING_OVERRIDE)

    response = continue_scene(str(scene["id"]))

    assert response.status_code == 200
    assert event_names(response.text).count("error") == 1
    assert '"code": "prompt-refused"' in response.text
    assert rows(DATABASE, "SELECT count(*) FROM llm_usage_daily") == [(0,)]


# --- The UI legs (W4 Task 16): ghost text + the prompt bar -----------------
#
# The browser drives the real bar and the real ghost on the real stack; the
# fake provider's deterministic prose is the proposal the legs assert on.

BASE = WEB_URL
PROSE = t("writing.workspace.editor.proseLabel")  # the editor textbox's accessible name
PROMPT_INPUT = t("writing.workspace.promptBar.inputLabel")  # the bar input's name
GHOST = "".join(FakeProvider.CHUNKS)  # the proposal the fake streams
SEED_BODY = "Der Nebel kam von See."
JOINED = f"{SEED_BODY}\n\n{GHOST}"
PILL = re.compile("Vorschlag übernehmen")


def _seed_scene() -> tuple[str, str]:
    """One book, one chapter, one scene — return (novel_id, scene_id)."""
    novel = create_novel("Das Ghost-Buch")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    scene = write_scene(str(chapter["id"]), SEED_BODY, title="Die Szene")
    return str(novel["id"]), str(scene["id"])


def _open(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}")
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()


def _continue(page: Page) -> None:
    """The bare ask — the bar's primary with an empty input."""
    page.get_by_role("button", name=t("writing.workspace.promptBar.continue")).click()
    expect(page.get_by_role("button", name=PILL)).to_be_visible(timeout=10_000)


# The streaming face's chip (i18n ``writing.workspace.ghost.writing``): only the
# live phase draws it, so catching it proves the wire is mid-stream.
CHIP = t("writing.workspace.ghost.writing")


def _await_streaming_face(page: Page) -> Locator:
    """The bare ask, caught while it streams; return the ghost preview locator.

    ``_continue`` waits for the pending pill and would measure the resting face
    instead; this waits no further than the first delta so an axe run lands on
    the live one. The writing stack's per-chunk pause
    (``NARRE_FAKE_STREAM_CHUNK_DELAY_MS``) holds the window open long enough for
    the run to finish inside it, and the caller re-asserts the chip after the
    run so a shrunken window fails loudly rather than silently measuring the
    pending face.

    An attached stack cannot serve this face: ``NARRE_E2E_ATTACH`` points the
    suite at an instance already running with its own environment, so the
    delay never reaches the fake and the chip would time out unseen. Fail by
    name instead.
    """
    if ATTACH:
        pytest.fail(
            "the writing streaming face needs a spawned stack: NARRE_E2E_ATTACH "
            f"replays an already-running instance that never receives {STREAM_CHUNK_DELAY_ENV}, "
            "so the stream ends before the chip can be observed"
        )
    page.get_by_role("button", name=t("writing.workspace.promptBar.continue")).click()
    ghost = page.get_by_test_id("ghost-preview")
    expect(ghost).to_be_visible(timeout=10_000)
    expect(ghost).to_contain_text(CHIP, timeout=10_000)
    # The chip mounts before any response text, so it alone leaves axe on an
    # empty face. Wait for the fake's first delta inside the preview: the run
    # then measures the populated streaming paragraph, with the first chunk
    # already placeable.
    expect(ghost).to_contain_text(FakeProvider.CHUNKS[0], timeout=10_000)
    return ghost


def _watch_scene_puts(page: Page) -> list[str]:
    """The scene PUT urls the page sends — the „no write is owed" oracle.
    The continue ask is a POST and the order PUTs name chapters, so a PUT
    under the scenes door is the body save alone."""
    writes: list[str] = []

    def record(request: Request) -> None:
        if request.method == "PUT" and "/api/writing/scenes/" in request.url:
            writes.append(request.url)

    page.on("request", record)
    return writes


def test_continue_streams_into_the_ghost_and_tab_inserts_and_saves(
    page: Page, installed: Stack
) -> None:
    """continue → the pending ghost at the tail → Tab inserts the proposal
    as a new paragraph and the autosave chain lands it: the PUT carries the
    joined body, the foot rests green, the reload reads the row back."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}/continue" in r.url and r.request.method == "POST"
    ) as streamed:
        _continue(page)
    assert streamed.value.ok
    # The ghost stands OUTSIDE the document — the textbox holds the scene's
    # own words until Tab accepts.
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)
    # #900: the hidden live region carries the arrival text. The streaming
    # chip's absent role is pinned in the unit suite — the fake crosses
    # localhost too fast to hold the streaming face on this leg.
    expect(page.get_by_test_id("ghost-announcement")).to_have_text(
        t("writing.workspace.ghost.ready")
    )

    # Tab accepts (the streaming start seated the caret in the prose).
    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}" in r.url and r.request.method == "PUT"
    ) as saved:
        page.keyboard.press("Tab")
    assert saved.value.ok
    payload = saved.value.request.post_data_json
    assert payload is not None
    assert payload["body"] == JOINED
    expect(page.get_by_role("button", name=PILL)).to_have_count(0)
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()
    # The live foot count moved with the acceptance (5 + 12 words).
    expect(page.get_by_text("17 Wörter im Gesamtabschnitt")).to_be_visible()
    assert_accessible(page)

    # The row, not the in-memory body: a reload carries the accepted words.
    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text(GHOST)
    assert_accessible(page)


def test_esc_dismisses_the_ghost_and_the_body_stays(page: Page, installed: Stack) -> None:
    """Esc drops the proposal — the scene's own words stand untouched and
    no write is owed (the ghost was never an edit)."""
    novel_id, _scene_id = _seed_scene()
    _open(page, novel_id)
    _continue(page)

    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name=PILL)).to_have_count(0)
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()
    assert_accessible(page)


def test_esc_closes_the_foreground_dialog_before_the_ghost(page: Page, installed: Stack) -> None:
    """#1012: with a proposal standing, Esc belongs to the dialog the writer
    opened. Buch-Einstellungen closes first; the ghost waits for the next
    press, then dismisses — the foreground surface owns the keyboard."""
    novel_id, _scene_id = _seed_scene()
    _open(page, novel_id)
    _continue(page)

    page.get_by_role("button", name=t("writing.workspace.identity.settings"), exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name=t("writing.settings.title"))).to_be_visible()
    # The dialog opens on its busy loading face while the series read stands
    # (a fresh boot, the ["series"] ask is never cached) — that face binds no
    # modal keys, so Esc is a no-op until the form stands. Wait for the ready
    # face before the press (same race as settings test_ai_rules_e2e.py:418-427,
    # #1012).
    expect(dialog.get_by_role("button", name=t("writing.workspace.crud.save"))).to_be_visible()

    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    # The foreground surface answered; the proposal still stands.
    expect(page.get_by_role("button", name=PILL)).to_be_visible()

    # The next Esc is the ghost's own.
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name=PILL)).to_have_count(0)
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)
    assert_accessible(page)


def test_esc_closes_the_shell_menu_before_the_ghost(page: Page, installed: Stack) -> None:
    """#1135: the shell's own menus stand outside the page's tree. With a
    proposal standing, Esc belongs to the topbar user menu (and the rail's
    book switcher) — each closes first, and the ghost waits for the next
    press. Before the shell overlay registry, the ghost's capture listener
    ate that press: the proposal vanished and the menu stayed open."""
    novel_id, _scene_id = _seed_scene()
    _open(page, novel_id)
    _continue(page)

    # The topbar's user menu is one shell overlay.
    page.locator("header").get_by_role("button", name=re.compile("Benutzerprofil")).click()
    expect(page.get_by_role("menu", name=t("shell.rail.user"))).to_be_visible()
    # No wait on the overlay flag before the press: the handover must be done
    # by the time the menu is on screen. Waiting here would hand the async
    # variant exactly the time the defect needed (#1135 review).

    page.keyboard.press("Escape")
    expect(page.get_by_role("menu")).to_have_count(0)
    # The flag is a result check after the close, not a handover wait.
    page.locator('[data-overlay-open="false"]').wait_for()
    # The menu answered; the proposal still stands.
    expect(page.get_by_role("button", name=PILL)).to_be_visible()

    # The rail's book switcher is the second.
    page.get_by_role("button", name=re.compile("Aktives Buch")).click()
    expect(page.get_by_role("menu", name=t("shell.rail.menu.title"))).to_be_visible()

    page.keyboard.press("Escape")
    expect(page.get_by_role("menu")).to_have_count(0)
    page.locator('[data-overlay-open="false"]').wait_for()
    expect(page.get_by_role("button", name=PILL)).to_be_visible()
    assert_accessible(page)

    # The next Esc is the ghost's own.
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name=PILL)).to_have_count(0)
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)


def test_typing_dismisses_the_ghost(page: Page, installed: Stack) -> None:
    """The writer's own words win over the proposal: a keystroke drops the
    ghost and stands in the prose."""
    novel_id, _scene_id = _seed_scene()
    _open(page, novel_id)
    _continue(page)

    page.keyboard.type(" Eigene Worte.")
    expect(page.get_by_role("button", name=PILL)).to_have_count(0)
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Eigene Worte.")
    expect(page.get_by_role("textbox", name=PROSE)).not_to_contain_text(GHOST)


def test_a_leave_with_a_standing_ghost_asks_nothing(page: Page, installed: Stack) -> None:
    """The ghost is not an unsaved edit: the guard reads the autosave alone,
    and a proposal never feeds it. A reload with the standing ghost meets no
    unload prompt, a route leave lands on the shelf without the
    Abschiedsschutz, and no write is owed — the row keeps the scene's own
    words. The running stream asks the same question (the guard never reads
    the continuation); its mid-flight face is #899's boundary, so the resting
    face pins the semantics on the real stack here."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    writes = _watch_scene_puts(page)
    seen: list[str] = []

    def accept(dialog: Dialog) -> None:
        seen.append(dialog.type)
        dialog.accept()

    page.on("dialog", accept)

    _continue(page)
    # The proposal stands OUTSIDE the document — the scene's own words are
    # the textbox's alone, so there is nothing for a guard to protect.
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)

    # The unload face of the same question: a reload asks nothing, and the
    # proposal retires with the page that asked it.
    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    expect(page.get_by_role("button", name=PILL)).to_have_count(0)
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)
    assert seen == []

    # The route leave: the shelf lands, no Abschiedsschutz stands between.
    # The brand link is the atelier on every face (#1027).
    _continue(page)
    page.locator("header").get_by_role("link", name=t("shell.topbar.atelier")).click()
    expect(page).to_have_url(BASE + "/")
    expect(page.get_by_role("heading", name=t("writing.shelf.title"))).to_be_visible()
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    assert seen == []
    assert writes == []
    assert rows(DATABASE, "SELECT body FROM scenes WHERE id = :id", {"id": scene_id}) == [
        (SEED_BODY,)
    ]

    # Back in the book, the scene's own words stand — no ghost survived.
    _open(page, novel_id)
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)
    expect(page.get_by_role("button", name=PILL)).to_have_count(0)
    assert writes == []


def test_a_scene_switch_retires_the_ghost_without_asking(page: Page, installed: Stack) -> None:
    """A scene switch is a leave too: with no draft the flush gate passes
    clean, no Abschiedsschutz stands, and the ghost retires with the tail it
    was asked for — the target scene's own words stand, and neither row was
    written."""
    novel = create_novel("Das Ghost-Buch")
    chapter = create_chapter(str(novel["id"]), "Ankunft")
    first = write_scene(str(chapter["id"]), "Worte der ersten Szene.", title="Die erste")
    second = write_scene(str(chapter["id"]), SEED_BODY, title="Die zweite")
    _open(page, str(novel["id"]))
    # The last-created scene leads — „Die zweite".
    expect(page.get_by_role("heading", name="Die zweite", exact=True)).to_be_visible()

    writes = _watch_scene_puts(page)

    _continue(page)
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)

    page.get_by_role("button", name=re.compile("Szene 1 · Die erste")).click()
    expect(page.get_by_role("heading", name="Die erste", exact=True)).to_be_visible()
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    expect(page.get_by_role("button", name=PILL)).to_have_count(0)
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text("Worte der ersten Szene.")
    assert_accessible(page)

    # Back to the asked tail: its own words, no ghost — the retirement was
    # the switch's, not a dismissal the writer chose.
    page.get_by_role("button", name=re.compile("Szene 2 · Die zweite")).click()
    expect(page.get_by_role("heading", name="Die zweite", exact=True)).to_be_visible()
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)
    expect(page.get_by_role("button", name=PILL)).to_have_count(0)
    expect(page.get_by_role("alertdialog")).to_have_count(0)

    assert writes == []
    assert rows(DATABASE, "SELECT body FROM scenes WHERE id = :id", {"id": str(first["id"])}) == [
        ("Worte der ersten Szene.",)
    ]
    assert rows(DATABASE, "SELECT body FROM scenes WHERE id = :id", {"id": str(second["id"])}) == [
        (SEED_BODY,)
    ]


def test_a_quick_pill_round_trips_its_prompt(page: Page, installed: Stack) -> None:
    """The pill's localized label rides the prompt parameter on the wire —
    and the proposal it returns accepts like any other."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    with page.expect_request(
        lambda r: f"/api/writing/scenes/{scene_id}/continue" in r.url and r.method == "POST"
    ) as asked:
        page.get_by_role("button", name=t("writing.workspace.promptBar.pillTension")).click()
    assert asked.value.post_data_json == {"prompt": "Spannungsspitze einbauen"}
    expect(page.get_by_role("button", name=PILL)).to_be_visible(timeout=10_000)

    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}" in r.url and r.request.method == "PUT"
    ) as saved:
        page.keyboard.press("Tab")
    payload = saved.value.request.post_data_json
    assert payload is not None
    assert payload["body"] == JOINED
    # The attempt left its anonymous booking — the prompt changed the prompt alone.
    audit = rows(DATABASE, "SELECT task_key, calls, errors FROM llm_usage_daily")
    assert audit == [("writing.continuation", 1, 0)]


def test_the_input_instruction_round_trips(page: Page, installed: Stack) -> None:
    """A typed instruction rides Enter through the same parameter."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    instruction = "Lass Mira am Ufer zögern."
    page.get_by_role("textbox", name=PROMPT_INPUT).fill(instruction)
    with page.expect_request(
        lambda r: f"/api/writing/scenes/{scene_id}/continue" in r.url and r.method == "POST"
    ) as asked:
        page.get_by_role("textbox", name=PROMPT_INPUT).press("Enter")
    assert asked.value.post_data_json == {"prompt": instruction}
    expect(page.get_by_role("button", name=PILL)).to_be_visible(timeout=10_000)
    assert_accessible(page)


def test_an_overlong_instruction_is_refused_before_the_wire(page: Page, installed: Stack) -> None:
    """The client mirrors the schema's bound: 2001 characters name the
    refusal on the field, and no continue request leaves the browser."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    continues: list[str] = []
    page.on(
        "request",
        lambda r: continues.append(r.url) if "/continue" in r.url else None,
    )
    field = page.get_by_role("textbox", name=PROMPT_INPUT)
    field.fill("X" * 2001)
    refusal = page.get_by_role("alert")
    expect(refusal).to_be_visible()
    expect(refusal).to_contain_text("2000")
    page.get_by_role("button", name=t("writing.workspace.promptBar.continue")).click()
    expect(refusal).to_be_visible()
    expect(page.get_by_role("button", name=PILL)).to_have_count(0)
    assert continues == []
    assert rows(DATABASE, "SELECT count(*) FROM llm_usage_daily") == [(0,)]
    assert_accessible(page)

    # Back within the bound, the same field sends — the refusal was honest.
    field.fill("Kurze Anweisung.")
    expect(page.get_by_role("alert")).to_have_count(0)
    with (
        page.expect_response(
            lambda r: (
                f"/api/writing/scenes/{scene_id}/continue" in r.url and r.request.method == "POST"
            )
        ) as streamed,
        page.expect_request(
            lambda r: f"/api/writing/scenes/{scene_id}/continue" in r.url and r.method == "POST"
        ) as asked,
    ):
        page.get_by_role("button", name=t("writing.workspace.promptBar.continue")).click()
    assert asked.value.post_data_json == {"prompt": "Kurze Anweisung."}
    assert streamed.value.ok
    streamed.value.finished()
    _await_continuation_booking()


def test_the_error_face_names_the_failure_and_retry_lands(page: Page, installed: Stack) -> None:
    """A dead connection raises KACHEL 8's corrected face — the Grund chip,
    the calm title, the reassurance — and Erneut versuchen lands the ghost
    after recovery; Verwerfen clears it without a write."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    installed.stop_api()
    try:
        page.get_by_role("button", name=t("writing.workspace.promptBar.continue")).click()
        face = page.get_by_role("alert")
        expect(face).to_be_visible(timeout=10_000)
        expect(face).to_contain_text(t("writing.workspace.ghost.errorTitle"))
        expect(face).to_contain_text(t("writing.workspace.ghost.errorChip"))
        expect(face).to_contain_text("Die Verbindung zur Schreib-Assistenz wurde unterbrochen.")
        # The reassurance is true: the scene's own words stand untouched.
        expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)
        assert_accessible(page)
    finally:
        installed.start_api()

    # Verwerfen clears the face — no write, no ghost.
    page.get_by_role("button", name=t("writing.workspace.ghost.discard"), exact=True).click()
    expect(page.get_by_role("alert")).to_have_count(0)
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text(SEED_BODY)

    # The retry re-runs the very ask against the recovered service.
    page.get_by_role("button", name=t("writing.workspace.promptBar.continue")).click()
    expect(page.get_by_role("button", name=PILL)).to_be_visible(timeout=10_000)
    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}" in r.url and r.request.method == "PUT"
    ) as saved:
        page.keyboard.press("Tab")
    payload = saved.value.request.post_data_json
    assert payload is not None
    assert payload["body"] == JOINED
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()


def test_the_dark_faces_clear_the_axe_floor(page: Page, installed: Stack) -> None:
    """The dark bar, the pending ghost and the error face ride the tokens'
    dark halves and clear the same floor the light faces ride."""
    set_theme("dark")
    novel_id, _scene_id = _seed_scene()
    _open(page, novel_id)
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")

    _continue(page)
    assert_accessible(page)

    installed.stop_api()
    try:
        page.keyboard.press("Escape")  # drop the pending ghost
        page.get_by_role("button", name=t("writing.workspace.promptBar.continue")).click()
        expect(page.get_by_role("alert")).to_be_visible(timeout=10_000)
        assert_accessible(page)
    finally:
        installed.start_api()


def test_the_streaming_face_clears_the_axe_floor(page: Page, installed: Stack) -> None:
    """#899: the live streaming face — the pulsing chip over the growing preview,
    the block cursor at the wire's edge — clears the same WCAG A/AA floor the
    resting faces ride. The stack's per-chunk pause holds the face open while
    axe runs; the chip is still there afterwards, so the run measured this face
    and not the pending one, and the stream then lands the pill as usual."""
    novel_id, _scene_id = _seed_scene()
    _open(page, novel_id)

    ghost = _await_streaming_face(page)
    assert_accessible(page)
    # Still streaming when axe finished — the face it measured is this one.
    expect(ghost).to_contain_text(CHIP, timeout=2_000)

    expect(page.get_by_role("button", name=PILL)).to_be_visible(timeout=10_000)


def test_a_marked_ask_streams_stars_and_accepts_marks(page: Page, installed: Stack) -> None:
    """The marked contract end to end: the typed instruction rides the ask,
    the streaming face shows the first piece's unpaired opener as a literal
    star, the pending face renders the parsed marks, and Tab accepts them
    into the stored body — byte for byte, reload included."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    marked_ghost = "".join(FakeProvider.MARKED_CHUNKS)
    joined = f"{SEED_BODY}\n\n{marked_ghost}"
    ghost = page.get_by_test_id("ghost-preview")
    page.get_by_role("textbox", name=PROMPT_INPUT).fill(MARKED_CONTINUATION_INSTRUCTION)
    page.get_by_role("button", name=t("writing.workspace.promptBar.continue")).click()
    # The streaming face caught mid-flight: the first piece ends mid-pair —
    # the opener is on the wire, the closer is not yet — and the tolerant
    # projection shows it as the literal star it still is.
    expect(ghost).to_be_visible(timeout=10_000)
    expect(ghost).to_contain_text(CHIP, timeout=10_000)
    expect(ghost).to_contain_text(FakeProvider.MARKED_CHUNKS[0], timeout=10_000)

    # The pending face parses: the closed `*…*` pair wears em, the `**…**`
    # pair strong — markers, never stars.
    expect(page.get_by_role("button", name=PILL)).to_be_visible(timeout=10_000)
    expect(ghost.locator("em").first).to_have_text("Mira flüstert.")
    expect(ghost.locator("strong").first).to_have_text("Kavic")
    # The drafted pending faces (D4), pinned as the browser computes them —
    # inside the preview's own scope, so the accepted prose's rules are not
    # the witness: em upright in the slanted voice, strong the heavier
    # italic (600).
    faces = page.evaluate(
        """() => {
            const scope = document.querySelector(
                '[data-testid="ghost-preview"] .scene-ghost-prose',
            );
            const em = scope && scope.querySelector('em');
            const strong = scope && scope.querySelector('strong');
            if (!em || !strong) return null;
            const emStyle = getComputedStyle(em);
            const strongStyle = getComputedStyle(strong);
            return {
                em: { style: emStyle.fontStyle, weight: emStyle.fontWeight },
                strong: { style: strongStyle.fontStyle, weight: strongStyle.fontWeight },
            };
        }"""
    )
    assert faces is not None, "the pending preview's scoped em/strong did not render"
    assert faces["em"] == {"style": "normal", "weight": "400"}, faces
    assert faces["strong"] == {"style": "italic", "weight": "600"}, faces
    # The combined span's face (HeyDeer finding 2): the fake's fixed text
    # pairs the marks separately, so the combined order is pinned by probing
    # the pending container with the exact DOM shape the renderer builds for
    # a combined span (strong-outer, the schema's own order) — same scope,
    # same stylesheet, same selectors the real span will hit. The reset rule
    # must lose here: 600 italic, never the upright 400.
    combined = page.evaluate(
        """() => {
            const scope = document.querySelector(
                '[data-testid="ghost-preview"] .scene-ghost-prose',
            );
            if (!scope) return null;
            const probe = document.createElement('strong');
            const inner = document.createElement('em');
            inner.textContent = 'Beides';
            probe.appendChild(inner);
            scope.appendChild(probe);
            const style = getComputedStyle(inner);
            const face = { style: style.fontStyle, weight: style.fontWeight };
            probe.remove();
            return face;
        }"""
    )
    assert combined is not None, "the pending preview's scoped container did not render"
    assert combined == {"style": "italic", "weight": "600"}, combined

    # Tab accepts; the autosave carries the markers byte for byte.
    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}" in r.url and r.request.method == "PUT"
    ) as saved:
        page.keyboard.press("Tab")
    assert saved.value.ok
    payload = saved.value.request.post_data_json
    assert payload is not None
    assert payload["body"] == joined
    await_stored_body(scene_id, joined)

    # The row, not the in-memory body: a reload renders both pairs as marks.
    page.reload()
    box = page.get_by_role("textbox", name=PROSE)
    expect(box.locator("em").first).to_have_text("Mira flüstert.")
    expect(box.locator("strong").first).to_have_text("Kavic")
    assert_accessible(page)


def test_the_dark_streaming_face_clears_the_axe_floor(page: Page, installed: Stack) -> None:
    """The streaming chip and its preview ride the tokens' dark halves: the
    same live face, measured under the dark theme, clears the same floor — and
    is still live after the run, as in the light leg."""
    set_theme("dark")
    novel_id, _scene_id = _seed_scene()
    _open(page, novel_id)
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")

    ghost = _await_streaming_face(page)
    assert_accessible(page)
    expect(ghost).to_contain_text(CHIP, timeout=2_000)

    expect(page.get_by_role("button", name=PILL)).to_be_visible(timeout=10_000)
