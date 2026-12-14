"""The editor goes real (W4 Task 12): browser, API, Postgres.

The scene's prose is edited through TipTap and debounced into the scene's
PUT; the one save-status owner feeds the editor foot, the topbar chip and
the rail sync dot alike. A refused write is named beside the text and never
worn as „gesichert"; the body it carried stays in memory and a retry lands
it against the recovered service — proven on the real stack, outage included
(``Stack.stop_api`` is the refusal, nothing simulated). Leaving with a body
that never reached the server asks first: a scene switch and a route leave
pass the flush gate and raise the states sheet's Abschiedsschutz (Kachel 10)
after their flush fails, and a reload mid-failure meets the browser's own
unload prompt. Every face clears the axe WCAG A/AA floor, light and dark.
"""

import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest
from playwright.sync_api import Dialog, FloatRect, Locator, Page, expect

from app.capabilities.writing.e2e.helpers import (
    await_stored_body,
    await_stored_body_containing,
    create_chapter,
    create_novel,
    set_theme,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import API_URL, WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL
PROSE = t(
    "writing.workspace.editor.proseLabel"
)  # the textbox's accessible name (editor.proseLabel)
# The E2E checkout drives Linux/Windows chromium: the platform modifier label
# the toggles draw is splitShortcutLabel's non-Apple branch ("Ctrl"), like the
# German UI strings above assume the default locale.
MODIFIER = "Ctrl"


def _seed_scene(title: str = "Die Szene", body: str = "") -> tuple[str, str]:
    """One book, one chapter, one scene — return (novel_id, scene_id)."""
    novel = create_novel("Das Editor-Buch")
    chapter = create_chapter(str(novel["id"]), "Erstes Kapitel")
    scene = write_scene(str(chapter["id"]), body, title=title)
    return str(novel["id"]), str(scene["id"])


CONFLICT_NOTE = t("writing.workspace.foot.conflict")


def _stored_body(scene_id: str) -> str:
    """The scene's row as the server holds it — the race's truth, not the page."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/writing/scenes/{scene_id}")
    response.raise_for_status()
    return response.json()["body"]


def _stored_scene_count(novel_id: str) -> int:
    """The scenes the server holds for the book — the ledger the page's
    cached tree cannot stand in for, read through the real chapter doors."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        chapters = client.get(f"/api/writing/novels/{novel_id}/chapters")
        chapters.raise_for_status()
        total = 0
        for chapter in chapters.json():
            scenes = client.get(f"/api/writing/chapters/{chapter['id']}/scenes")
            scenes.raise_for_status()
            total += len(scenes.json())
    return total


def _scene_by_title(novel_id: str, title: str) -> dict[str, Any]:
    """The novel's scene row with the given title — the server's own fields."""
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        chapters = client.get(f"/api/writing/novels/{novel_id}/chapters")
        chapters.raise_for_status()
        for chapter in chapters.json():
            scenes = client.get(f"/api/writing/chapters/{chapter['id']}/scenes")
            scenes.raise_for_status()
            for scene in scenes.json():
                if scene["title"] == title:
                    return scene
    raise AssertionError(f"no scene titled {title!r} in novel {novel_id}")


def _scene_ids(novel_id: str) -> list[str]:
    """The novel's scene ids in book reading order."""
    ids: list[str] = []
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        chapters = client.get(f"/api/writing/novels/{novel_id}/chapters")
        chapters.raise_for_status()
        for chapter in chapters.json():
            scenes = client.get(f"/api/writing/chapters/{chapter['id']}/scenes")
            scenes.raise_for_status()
            ids.extend(str(scene["id"]) for scene in scenes.json())
    return ids


def _open(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}")
    # The ready editor, not any h1: the loading skeleton's sr-only heading
    # counts as visible (a 1x1 box), and a gate on it races the scene reads
    # — stopping the API before the reads land would strand the skeleton.
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()


def _type(page: Page, text: str) -> None:
    page.get_by_role("textbox", name=PROSE).click()
    page.keyboard.type(text)


def _paste(page: Page, text: str) -> None:
    """Dispatch a clipboard paste on the prose element itself. The event is
    synthetic, but its target is the element the handler is bound to — never
    a selector guess that a class rename would silently strand."""
    page.get_by_role("textbox", name=PROSE).evaluate(
        """(el, text) => {
          const data = new DataTransfer();
          data.setData('text/plain', text);
          el.dispatchEvent(new ClipboardEvent('paste', {
            clipboardData: data, bubbles: true, cancelable: true,
          }));
        }""",
        text,
    )


def _drop(page: Page, text: str, *, at_end: bool = False) -> None:
    """Dispatch a text drop on the prose element: centre by default, the
    bottom-right release point when ``at_end`` asks for it."""
    page.get_by_role("textbox", name=PROSE).evaluate(
        """(el, {text, atEnd}) => {
          const data = new DataTransfer();
          data.setData('text/plain', text);
          const rect = el.getBoundingClientRect();
          el.dispatchEvent(new DragEvent('drop', {
            dataTransfer: data, bubbles: true, cancelable: true,
            clientX: atEnd ? rect.right - 6 : rect.left + rect.width / 2,
            clientY: atEnd ? rect.bottom - 6 : rect.top + rect.height / 2,
          }));
        }""",
        {"text": text, "atEnd": at_end},
    )


def _rail(page: Page) -> Locator:
    """The icon rail's aside — the one that owns the Navigation landmark.
    The sync foot sits beside the nav, not inside it, so the landmark alone
    cannot scope the rail's save face."""
    return page.locator("aside").filter(
        has=page.get_by_role("navigation", name=t("shell.nav.label"))
    )


def _scene_rows(page: Page) -> Locator:
    """The explorer's scene rows in chapter order — the split's own ledger."""
    return page.get_by_test_id(re.compile(r"^tree-scene-"))


def _split_panel(page: Page) -> Locator:
    """The one non-modal Szene-teilen confirmation, under the prose."""
    return page.get_by_test_id("scene-split-panel")


def _start_hash_split(page: Page, before: str = "Vorher.") -> Locator:
    """Type the `## ` accelerator in the empty top-level block after
    ``before``: Enter at the end of that paragraph opens the block, and the
    command fires on the real typed space — never a paste or a node
    insertion. Returns the open panel."""
    box = page.get_by_role("textbox", name=PROSE)
    box.get_by_text(before, exact=True).click()
    page.keyboard.press("End")
    page.keyboard.press("Enter")
    page.keyboard.type("## ")
    panel = _split_panel(page)
    expect(panel).to_be_visible()
    return panel


def _confirm_split(page: Page, scene_id: str, title: str) -> str:
    """Fill the open panel's title, confirm through the one atomic POST, and
    return the created scene's id. The preview is the spec's own face of the
    title, so it is asserted here once for both legs."""
    panel = _split_panel(page)
    panel.get_by_role("textbox").fill(title)
    expect(panel.get_by_test_id("scene-split-preview")).to_contain_text(title)
    with page.expect_response(
        lambda response: (
            response.url.endswith(f"/scenes/{scene_id}/split") and response.request.method == "POST"
        )
    ) as answer:
        panel.get_by_role("button", name=t("writing.workspace.split.confirm")).click()
    assert answer.value.ok
    return str(answer.value.json()["created"]["id"])


def _marker_paragraph(page: Page) -> Locator:
    """The escaped `##` command paragraph, located by its content (not by a
    positional guess) so the assertion names what it pins."""
    return page.get_by_role("textbox", name=PROSE).locator("p").filter(has_text="##")


def test_typing_autosaves_and_survives_a_reload(page: Page, installed: Stack) -> None:
    """type → the engaged indicator → the landed save → the row after reload.
    The foot's live count moves with the writing; the saving face stands on
    all three surfaces the one owner feeds while the debounce runs, and the
    chrome's chip and the rail dot rest green once the server answered."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)

    # A clean workspace rests at the green face before a word is typed.
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()
    expect(page.locator("header").get_by_text(t("shell.rail.saved"))).to_be_visible()

    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}" in r.url and r.request.method == "PUT"
    ) as saved:
        _type(page, "Der erste Satz.")
        # The engaged indicator stands while the debounce runs (Kachel 9's pill).
        expect(page.get_by_text(t("writing.workspace.ribbon.unsaved"))).to_be_visible()
        # The saving face on all three surfaces the one owner feeds — the
        # foot, the topbar chip and the rail's sync label (the collapsed
        # rail keeps its label in the DOM): one status, three faces, never
        # a disagreement, proven in the same debounce window. The foot's
        # key is foot.saving; topbar and rail share shell.rail.saving
        # (identical values in de/en/fr), so one lookup counts all three.
        expect(page.get_by_text(t("writing.workspace.foot.saving"), exact=True)).to_have_count(3)
    assert saved.value.ok

    # The landed save: the foot's live count, the green faces, no failure.
    expect(page.get_by_text("3 Wörter im Gesamtabschnitt")).to_be_visible()
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()
    expect(page.locator("header").get_by_text(t("shell.rail.saved"))).to_be_visible()
    expect(page.get_by_text(t("writing.workspace.ribbon.unsaved"))).to_have_count(0)
    # The rail's sync face rests green beside the chip — its label rides
    # collapsed in the DOM; the hover reveal is styling, not wiring.
    expect(_rail(page).get_by_text(t("shell.rail.saved"), exact=True)).to_have_count(1)
    # The tree's scene count follows the saved row (the invalidation family).
    expect(page.get_by_text("3 W.").first).to_be_visible()

    # The row, not the in-memory body: a reload carries the words.
    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Der erste Satz.")
    assert_accessible(page)


def test_a_refused_save_is_named_and_retries(page: Page, installed: Stack) -> None:
    """The outage names the failure beside the text and in the chrome; the
    body stays in the editor, Wiederholen lands it after recovery, and the
    row survives the reload."""
    novel_id, _scene_id = _seed_scene()
    _open(page, novel_id)

    installed.stop_api()
    try:
        _type(page, "Den niemand speichert.")
        expect(page.get_by_text(t("writing.workspace.foot.failed"))).to_be_visible(timeout=10_000)
        expect(page.get_by_text(t("writing.workspace.foot.retry"))).to_be_visible()
        expect(page.locator("header").get_by_text(t("shell.rail.failed"))).to_be_visible()
        expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_have_count(0)
        # The rail's sync face wears the refusal beside the chip — the
        # third surface of the one owner, on the failure state too.
        expect(_rail(page).get_by_text(t("shell.rail.failed"), exact=True)).to_have_count(1)
        # The failure face clears the axe floor before the retry.
        assert_accessible(page)
    finally:
        installed.start_api()

    # The retry re-sends the body still held in the editor.
    page.get_by_role("button", name=t("writing.workspace.foot.retry")).click()
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible(timeout=10_000)
    expect(page.locator("header").get_by_text(t("shell.rail.saved"))).to_be_visible()

    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Den niemand speichert.")
    assert_accessible(page)


def test_a_second_tabs_save_refuses_the_stale_body_and_the_overwrite_lands(
    page: Page, installed: Stack
) -> None:
    """Two tabs, one scene (#896): the page loaded the empty body; another
    writer saves prose first; the page's next autosave carries the stamp it
    was written from and the server refuses it — the other tab's words stand,
    the page's draft is named as a conflict and stays in the editor, and the
    named overwrite is the one door that lands it."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)
    # The other tab saves behind this page's back: the stamp moves.
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        other = client.put(f"/api/writing/scenes/{scene_id}", json={"body": "Aus dem anderen Tab."})
    assert other.status_code == 200

    with page.expect_response(
        lambda response: (
            f"/api/writing/scenes/{scene_id}" in response.url
            and response.request.method == "PUT"
            and response.status == 409
        )
    ):
        _type(page, "Aus diesem Tab.")
    # The refusal is named beside the text; the generic failure sentence
    # would hide the cause and does not stand in for it.
    expect(page.get_by_text(CONFLICT_NOTE)).to_be_visible(timeout=10_000)
    expect(page.get_by_text(t("writing.workspace.foot.failed"))).to_have_count(0)
    # The draft is still in the editor, the row still the other tab's words.
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Aus diesem Tab.")
    assert _stored_body(scene_id) == "Aus dem anderen Tab."
    assert_accessible(page)

    # The conflict line holds at a 360 px phone: it wraps instead of
    # widening the page (the sentence and the door both stay reachable).
    wide = page.viewport_size
    page.set_viewport_size({"width": 360, "height": 800})
    try:
        # The foot sits at the card's end (the stage scrolls); reach it, then
        # measure: the line must wrap inside the phone's width.
        page.get_by_test_id("save-conflict").scroll_into_view_if_needed()
        probe = page.evaluate(
            """() => {
                const node = document.querySelector('[data-testid="save-conflict"]');
                const rect = node.getBoundingClientRect();
                return { top: rect.top, bottom: rect.bottom, width: rect.width,
                         height: rect.height, viewport: window.innerHeight };
            }"""
        )
        assert probe["height"] > 0, probe
        assert probe["top"] < probe["viewport"] and probe["bottom"] > 0, probe
        # Scoped to the line itself, not the whole 360 px workspace (the
        # desktop-first columns already overflow that phone width on their
        # own): the conflict must wrap inside its box, never widen it.
        measured = page.evaluate(
            """() => {
                const node = document.querySelector('[data-testid="save-conflict"]');
                return node === null
                    ? null
                    : [node.scrollWidth, node.clientWidth];
            }"""
        )
        assert measured is not None, "the conflict line did not render"
        assert measured[0] <= measured[1] + 1, measured
    finally:
        if wide is not None:
            page.set_viewport_size(wide)

    # The one door: the named overwrite lands this page's words.
    page.get_by_role("button", name=t("writing.workspace.foot.overwrite")).click()
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible(timeout=10_000)
    await_stored_body(scene_id, "Aus diesem Tab.")

    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Aus diesem Tab.")
    assert_accessible(page)


def test_leaving_with_a_failed_save_asks_first(page: Page, installed: Stack) -> None:
    """A scene switch and a route leave flush first; only the failed write
    raises the Abschiedsschutz. Bleiben keeps the work, Verwerfen und
    verlassen drops it and goes — the honest second step."""
    novel = create_novel("Das Schutz-Buch")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Erstes Kapitel")
    write_scene(str(chapter["id"]), "", title="Die erste")
    write_scene(str(chapter["id"]), "", title="Die zweite")
    _open(page, novel_id)
    # The last-created scene leads — „Die zweite".
    expect(page.get_by_role("heading", name="Die zweite", exact=True)).to_be_visible()

    installed.stop_api()
    try:
        _type(page, "Bleibt hier.")
        expect(page.get_by_text(t("writing.workspace.foot.failed"))).to_be_visible(timeout=10_000)

        # A scene switch flushes, fails, asks. Bleiben keeps the scene + text.
        page.get_by_role("button", name=re.compile("Szene 1 · Die erste")).click()
        guard = page.get_by_role("alertdialog")
        expect(guard).to_be_visible(timeout=10_000)
        expect(guard.get_by_text(t("writing.workspace.guard.title"))).to_be_visible()
        assert_accessible(page)
        guard.get_by_role("button", name=t("writing.workspace.guard.stay")).click()
        expect(guard).to_have_count(0)
        expect(page.get_by_role("heading", name="Die zweite", exact=True)).to_be_visible()
        expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Bleibt hier.")

        # A route leave (the topbar's brand link, named Atelier on every
        # face — #1027) asks the same way.
        page.locator("header").get_by_role("link", name=t("shell.topbar.atelier")).click()
        guard = page.get_by_role("alertdialog")
        expect(guard).to_be_visible(timeout=10_000)
        guard.get_by_role("button", name=t("writing.workspace.guard.stay")).click()
        expect(guard).to_have_count(0)
        expect(page.get_by_role("heading", name="Die zweite", exact=True)).to_be_visible()

        # Verwerfen und verlassen drops the draft and switches scenes.
        page.get_by_role("button", name=re.compile("Szene 1 · Die erste")).click()
        guard = page.get_by_role("alertdialog")
        expect(guard).to_be_visible(timeout=10_000)
        guard.get_by_role("button", name=t("writing.workspace.guard.discard")).click()
        expect(page.get_by_role("heading", name="Die erste", exact=True)).to_be_visible()
        expect(guard).to_have_count(0)
    finally:
        installed.start_api()

    # The discarded words never reached the server: the first scene is empty.
    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_have_text("")
    assert_accessible(page)


def test_closing_a_tab_with_a_failed_save_asks(page: Page, installed: Stack) -> None:
    """The unload prompt fires only while the scene holds text the server
    lacks — a clean reload asks nothing, a failed body meets the browser's
    own beforeunload dialog (a reload runs the handlers; page.close skips
    them on this build)."""
    novel_id, _scene_id = _seed_scene()
    _open(page, novel_id)

    seen: list[str] = []

    def accept(dialog: Dialog) -> None:
        seen.append(dialog.type)
        dialog.accept()

    page.on("dialog", accept)

    # The negative control: a clean scene reloads with no dialog at all.
    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    assert seen == []

    installed.stop_api()
    try:
        _type(page, "Nicht verlieren.")
        expect(page.get_by_text(t("writing.workspace.foot.failed"))).to_be_visible(timeout=10_000)
        # The reload leaves the page; the browser's own dialog answers for the
        # text that never reached the server. Accepting lets it through; the
        # fresh page loads against the stopped service and names it.
        page.reload()
        expect(page.get_by_role("alert")).to_be_visible(timeout=10_000)
        assert seen == ["beforeunload"]
    finally:
        installed.start_api()


def test_the_dark_editor_face_clears_the_axe_floor(page: Page, installed: Stack) -> None:
    """The dark face edits and saves on the tokens' dark halves and clears
    the same axe floor the light face rides."""
    set_theme("dark")
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")

    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}" in r.url and r.request.method == "PUT"
    ):
        _type(page, "Im Dunkeln geschrieben.")
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()
    assert_accessible(page)

    # The dark failure face and the amber pill clear the same floor.
    installed.stop_api()
    try:
        _type(page, " Und ein Wort zu viel.")
        expect(page.get_by_text(t("writing.workspace.foot.failed"))).to_be_visible(timeout=10_000)
        expect(page.get_by_text(t("writing.workspace.ribbon.unsaved"))).to_be_visible()
        assert_accessible(page)
    finally:
        installed.start_api()


def test_the_filled_editor_face_clears_axe_at_each_breakpoint(page: Page, installed: Stack) -> None:
    """#1386 + D2/D3: the editor WITH its scene's words (not the
    empty-chapter face) at the DESIGN breakpoints — axe per face, exactly
    one visible h1 and one banner per view — and the tree and ribbon
    doors the D3 pass resized measure their 24px floor rendered."""
    novel_id, _scene_id = _seed_scene(
        body="Der gefüllte Satz steht im Editor und wartet auf Lektüre."
    )
    _open(page, novel_id)
    expect(page.locator(".ProseMirror")).to_contain_text("gefüllte Satz")
    expect(page.get_by_role("heading", level=1)).to_have_count(1)
    expect(page.get_by_role("banner")).to_have_count(1)

    def measures_at_least_24(label: str, box: FloatRect | None) -> None:
        assert box is not None, label
        assert box["width"] >= 24 and box["height"] >= 24, (label, box)

    fold = page.get_by_role("button", name=re.compile("einklappen"))
    measures_at_least_24("tree fold", fold.bounding_box())
    trigger = page.get_by_role("button", name=t("writing.workspace.tree.chapterOptions")).first
    measures_at_least_24("tree menu trigger", trigger.bounding_box())
    pill_door = page.locator("#ribbon-target-door")
    measures_at_least_24("ribbon target door", pill_door.bounding_box())

    wide = page.viewport_size
    try:
        for width in (1100, 800, 320):
            page.set_viewport_size({"width": width, "height": 900})
            expect(page.locator(".ProseMirror")).to_be_visible()
            expect(page.get_by_role("heading", level=1)).to_have_count(1)
            expect(page.get_by_role("banner")).to_have_count(1)
            assert_accessible(page)
        # The filled face's dark half at the floor width (#1386).
        set_theme("dark")
        page.reload()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        expect(page.locator(".ProseMirror")).to_contain_text("gefüllte Satz")
        assert_accessible(page)
    finally:
        if wide is not None:
            page.set_viewport_size(wide)


def _archive_zip(files: dict[str, bytes]) -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


DEMO_CHAPTER_7 = (
    Path(__file__).resolve().parents[4]
    / "app"
    / "kernel"
    / "interchange"
    / "demos"
    / "dead-signal"
    / "chapters"
    / "07-katharsis.md"
)


def test_the_dead_signal_chapter_seven_imports_as_two_scenes(page: Page, installed: Stack) -> None:
    """The demo's own chapter file becomes its scene sequence: two titled
    scenes, the `---` inside scene two as a house divider, emphasis rendered,
    and no raw authoring syntax in the editor."""
    novel = create_novel("Der Archivroman")
    novel_id = str(novel["id"])
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.post(
            "/api/writing/novels/import",
            files={
                "archive": (
                    "archiv.zip",
                    _archive_zip({"chapters/07-katharsis.md": DEMO_CHAPTER_7.read_bytes()}),
                )
            },
            data={"novel_id": novel_id},
        )
    response.raise_for_status()

    page.goto(f"{BASE}/novels/{novel_id}")
    scene_rows = _scene_rows(page)
    expect(scene_rows).to_have_count(2)
    expect(scene_rows.filter(has_text="Scene 1: Showdown Nevada-Array")).to_be_visible()
    expect(scene_rows.filter(has_text="Scene 2: Verdampfung des Hauptlabors")).to_be_visible()

    scene_rows.filter(has_text="Scene 1: Showdown Nevada-Array").click()
    box = page.get_by_role("textbox", name=PROSE)
    expect(box).to_be_visible()
    expect(box).to_contain_text("The shuttle lifted off from Basin City at dawn.")
    expect(box.locator("hr")).to_have_count(0)
    expect(box).not_to_contain_text("##")
    expect(box).not_to_contain_text("**")

    scene_rows.filter(has_text="Scene 2: Verdampfung des Hauptlabors").click()
    expect(box).to_contain_text("Horizon Station appeared on the sensors after three days.")
    expect(box.locator("hr")).to_have_count(1)
    expect(box.locator("em").first).to_be_visible()
    expect(box).not_to_contain_text("##")
    expect(box).not_to_contain_text("---")
    assert_accessible(page)

    # The reload keeps the marks on the reopened scene: the page reopens the
    # last-edited scene, and a click does not move updated_at, so the
    # reloaded selection is not necessarily scene 2 — click it again. The
    # foot's word figure is the server's own count of the scene's projection.
    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_be_visible()
    _scene_rows(page).filter(has_text="Scene 2: Verdampfung des Hauptlabors").click()
    box = page.get_by_role("textbox", name=PROSE)
    expect(box.locator("em").first).to_be_visible()
    scene_two = _scene_by_title(novel_id, "Scene 2: Verdampfung des Hauptlabors")
    expect(page.get_by_text(f"{scene_two['word_count']} Wörter im Gesamtabschnitt")).to_be_visible()


FORMS_CHAPTER = """## Die Formen

*Wort* ist kursiv, **Wort** ist stark.

***Beides*** auf einem Spann.

Ein \\* Stern und 2 * 3 * 4 bleiben literal.

---

Und nach dem Strich geht es weiter.
"""


def test_an_archive_with_every_form_imports_reloads_and_exports_byte_identical(
    page: Page, installed: Stack
) -> None:
    """One small archive carrying every §8 form: emphasis, strong, both marks
    on one span, an escaped star, the inline literal multiplication and the
    mid-prose divider. Import canonicalizes (`***…***` lands as `_**…**_`, the
    probed import form), the editor shows every mark, the reload keeps them,
    and the export's scene body is byte-identical to the stored one."""
    novel = create_novel("Das Formen-Buch")
    novel_id = str(novel["id"])
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.post(
            "/api/writing/novels/import",
            files={
                "archive": (
                    "archiv.zip",
                    _archive_zip({"chapters/01-formen.md": FORMS_CHAPTER.encode("utf-8")}),
                )
            },
            data={"novel_id": novel_id},
        )
    response.raise_for_status()
    scene_id = _scene_ids(novel_id)[0]
    stored = _stored_body(scene_id)
    # The import form, probed: the both-marks span re-laid-out, the literal
    # stars escaped, the divider canonical.
    assert "_**Beides**_" in stored
    assert "2 \\* 3 \\* 4" in stored

    page.goto(f"{BASE}/novels/{novel_id}")
    box = page.get_by_role("textbox", name=PROSE)
    expect(box).to_be_visible()
    expect(box.locator("em").first).to_be_visible()
    expect(box.locator("strong").first).to_be_visible()
    # Both marks on one span: the canonical `_**` form's span renders
    # strong-outer (ProseMirror nests by schema order), never literal
    # underscores.
    both = box.locator("strong:has(em)")
    expect(both).to_have_count(1)
    expect(both.first).to_contain_text("Beides")
    expect(box).to_contain_text("Ein * Stern")
    expect(box).to_contain_text("2 * 3 * 4")
    expect(box).not_to_contain_text("\\*")
    expect(box.locator("hr")).to_have_count(1)
    scene = _scene_by_title(novel_id, "Die Formen")
    expect(page.get_by_text(f"{scene['word_count']} Wörter im Gesamtabschnitt")).to_be_visible()
    assert_accessible(page)

    # The reload reads the same stored bytes back into the same marks.
    page.reload()
    box = page.get_by_role("textbox", name=PROSE)
    expect(box.locator("strong:has(em)").first).to_contain_text("Beides")
    expect(box).to_contain_text("2 * 3 * 4")
    expect(box.locator("hr")).to_have_count(1)
    expect(page.get_by_text(f"{scene['word_count']} Wörter im Gesamtabschnitt")).to_be_visible()
    assert_accessible(page)

    # The export writes the stored bodies, not a re-layout: the chapter's
    # scene section is byte-identical to the stored body.
    with tempfile.TemporaryDirectory() as target:
        with httpx.Client(base_url=API_URL, timeout=30.0) as client:
            receipt = client.post(
                f"/api/writing/novels/{novel_id}/export",
                json={"mode": "path", "path": target},
            )
        receipt.raise_for_status()
        chapter_files = sorted((Path(target) / "chapters").glob("*.md"))
        assert len(chapter_files) == 1
        exported = chapter_files[0].read_text(encoding="utf-8")
    _, _, section = exported.partition("---\n\n")
    assert section == f"## Die Formen\n\n{stored}"


def test_keyboard_toggles_save_marks_and_survive_a_reload(page: Page, installed: Stack) -> None:
    """Type two words, select all, Ctrl+I then Ctrl+B: the stored body carries
    the both-marks span in the serializer's canonical select-all form
    (`__*…*__`, never `***…***`), the reload shows both marks on the span,
    and neither word figure moves."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)
    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}" in r.url and r.request.method == "PUT"
    ) as saved:
        _type(page, "Wort zwei")
    assert saved.value.ok
    expect(page.get_by_text("2 Wörter im Gesamtabschnitt")).to_be_visible()

    page.keyboard.press("Control+a")
    page.keyboard.press("Control+i")
    page.keyboard.press("Control+b")
    await_stored_body(scene_id, "__*Wort zwei*__")

    page.reload()
    box = page.get_by_role("textbox", name=PROSE)
    # `__*…*__` renders strong-outer: the span is a strong carrying the em.
    expect(box.locator("strong:has(em)")).to_have_text("Wort zwei")
    expect(page.get_by_text("2 Wörter im Gesamtabschnitt")).to_be_visible()
    with httpx.Client(base_url=API_URL, timeout=30.0) as client:
        response = client.get(f"/api/writing/scenes/{scene_id}")
    response.raise_for_status()
    assert response.json()["word_count"] == 2
    assert_accessible(page)


def test_typed_stars_stay_literal_through_a_reload(page: Page, installed: Stack) -> None:
    """`* * *` typed into the prose fires no mark rule — the lookaheads block
    every whitespace-adjacent run — so the autosave lands the serializer's
    escaped stars and a reload shows three literal asterisks, never a divider.
    (The stars are typed mid-prose: at a block start `* ` is the bullet
    list's own input rule, a different rule the mark lookaheads do not
    govern.)"""
    novel_id, scene_id = _seed_scene(body="Vorher.")
    _open(page, novel_id)
    box = page.get_by_role("textbox", name=PROSE)
    box.get_by_text("Vorher.", exact=True).click()
    page.keyboard.press("End")
    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}" in r.url and r.request.method == "PUT"
    ) as saved:
        page.keyboard.type(" * * *")
    assert saved.value.ok
    await_stored_body(scene_id, "Vorher. \\* \\* \\*")
    expect(box.locator("hr")).to_have_count(0)

    page.reload()
    box = page.get_by_role("textbox", name=PROSE)
    expect(box).to_contain_text("Vorher. * * *")
    expect(box.locator("hr")).to_have_count(0)
    assert_accessible(page)


def test_an_escape_stays_literal_through_a_reload(page: Page, installed: Stack) -> None:
    """A body seeded with an escape shows the literal star; a typed word and
    the landed autosave keep the escape in the stored body, and a reload
    reads it back as the character."""
    novel_id, scene_id = _seed_scene(body="Ein \\* Stern.")
    _open(page, novel_id)
    box = page.get_by_role("textbox", name=PROSE)
    expect(box).to_contain_text("Ein * Stern.")
    expect(box).not_to_contain_text("\\*")

    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}" in r.url and r.request.method == "PUT"
    ) as saved:
        _type(page, " Endewort")
    assert saved.value.ok
    await_stored_body(scene_id, "Ein \\* Stern. Endewort")

    page.reload()
    expect(page.get_by_role("textbox", name=PROSE)).to_contain_text("Ein * Stern. Endewort")
    assert_accessible(page)


def test_paste_and_drop_normalize_with_a_visible_report(page: Page, installed: Stack) -> None:
    """Clipboard content goes through the scene profile: unsupported
    constructs degrade, a list stays a list, the report is visible and
    dismissible, and the stored body is canonical — no raw `#` or backtick."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)
    box = page.get_by_role("textbox", name=PROSE)
    box.click()
    _paste(page, "# Kapitel\n\n- eins\n- zwei\n\n`code`\n\n[Site](https://example.com)")
    report = page.get_by_test_id("paste-report")
    expect(report).to_be_visible()
    for label in (
        t("writing.workspace.editor.pasteConstruct.heading"),
        t("writing.workspace.editor.pasteConstruct.code"),
        t("writing.workspace.editor.pasteConstruct.link"),
    ):
        expect(report).to_contain_text(label)
    expect(report).not_to_contain_text("Liste")
    expect(box).not_to_contain_text("#")
    expect(box).not_to_contain_text("```")
    expect(box).to_contain_text("Kapitel")
    expect(box.locator("ul > li")).to_have_count(2)
    await_stored_body(scene_id, "Kapitel\n\n- eins\n- zwei\n\ncode\n\nSite")

    report.get_by_role("button").click()
    expect(page.get_by_test_id("paste-report")).to_have_count(0)
    assert_accessible(page)

    # A drop takes the same road; the report names the heading it flattened.
    _drop(page, "## Szene\n\nText.")
    drop_report = page.get_by_test_id("paste-report")
    expect(drop_report).to_be_visible()
    expect(drop_report).to_contain_text(t("writing.workspace.editor.pasteConstruct.heading"))
    expect(box).not_to_contain_text("##")
    expect(box).to_contain_text("Szene")
    await_stored_body_containing(scene_id, "Szene")
    assert "##" not in _stored_body(scene_id)


def test_a_drop_lands_where_it_is_released(page: Page, installed: Stack) -> None:
    """A drop from outside lands at the release point, not the old caret: the
    seeded opening text stays first and the dropped scene follows it."""
    novel_id, scene_id = _seed_scene(body="Anfang.")
    _open(page, novel_id)
    box = page.get_by_role("textbox", name=PROSE)
    box.click(position={"x": 4, "y": 6})
    _drop(page, "## Szene\n\nText.", at_end=True)
    expect(page.get_by_test_id("paste-report")).to_be_visible()
    await_stored_body_containing(scene_id, "Szene")
    stored = _stored_body(scene_id)
    assert stored.index("Anfang") < stored.index("Szene"), stored
    assert "##" not in stored


def test_a_scene_list_round_trips_in_the_editor(page: Page, installed: Stack) -> None:
    """A typed bullet list is a real semantic list, nesting included: the
    markers never become prose, the row carries the canonical `- ` form with
    its indented child, and a reload rebuilds the same two-level list."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)
    box = page.get_by_role("textbox", name=PROSE)
    box.click()
    page.keyboard.type("- eins")
    # Enter opens the second bullet; the marker belongs to the list, so the
    # item itself is typed as plain words.
    page.keyboard.press("Enter")
    page.keyboard.type("zwei")
    # Tab inside a list item is the list's indent key, never the ghost's
    # acceptance: the second item sinks under the first, and Enter opens the
    # nested sibling that the last typed word fills.
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    page.keyboard.type("drei")

    expect(box.locator("ul")).to_have_count(2)
    expect(box.locator("ul ul > li")).to_have_count(2)
    expect(box.locator("ul ul > li").nth(0)).to_contain_text("zwei")
    expect(box.locator("ul ul > li").nth(1)).to_contain_text("drei")
    # The markers are the list's own rendering, never the prose's text.
    expect(box).not_to_contain_text("-")
    await_stored_body(scene_id, "- eins\n\n    - zwei\n    - drei")
    assert_accessible(page)

    page.reload()
    box = page.get_by_role("textbox", name=PROSE)
    expect(box.locator("ul")).to_have_count(2)
    expect(box.locator("ul ul > li")).to_have_count(2)
    expect(box.locator("ul ul > li").nth(0)).to_contain_text("zwei")
    expect(box.locator("ul ul > li").nth(1)).to_contain_text("drei")
    expect(box).not_to_contain_text("-")
    await_stored_body(scene_id, "- eins\n\n    - zwei\n    - drei")
    assert_accessible(page)


def test_the_hash_accelerator_previews_and_creates_nothing_until_confirmed(
    page: Page, installed: Stack
) -> None:
    """`## ` opens the command and writes nothing: the preview names the new
    scene, the tree keeps its one row, and Cancel leaves the typed marker as
    literal prose — escaped in the row so a reload cannot invent a scene."""
    novel_id, scene_id = _seed_scene(body="Vorher.\n\nNachher.")
    _open(page, novel_id)
    rows = _scene_rows(page)
    expect(rows).to_have_count(1)

    panel = _start_hash_split(page)
    expect(panel).to_have_attribute("aria-label", "Szene teilen")
    expect(panel.get_by_test_id("scene-split-preview")).to_contain_text(
        t("writing.workspace.split.titlePlaceholder")
    )
    expect(rows).to_have_count(1)

    panel.get_by_role("button", name=t("writing.workspace.split.cancel")).click()
    expect(panel).to_have_count(0)
    box = page.get_by_role("textbox", name=PROSE)
    marker = _marker_paragraph(page)
    expect(marker).to_have_count(1)
    assert marker.evaluate("node => node.textContent") == "## "
    expect(rows).to_have_count(1)
    # The command paragraph is literal user input: the serializer escapes the
    # marker so the row cannot reparse as a heading.
    await_stored_body(scene_id, "Vorher.\n\n\\##\n\nNachher.")
    assert _stored_scene_count(novel_id) == 1

    # The parser side of the same promise: the escaped row reloads as plain
    # prose — no heading, no backslash, no scene. Canonical text trims the
    # marker's trailing space, so the paragraph reads exactly “##”.
    page.reload()
    expect(box).to_be_visible()
    marker = _marker_paragraph(page)
    expect(marker).to_have_count(1)
    assert marker.evaluate("node => node.textContent") == "##"
    expect(box).not_to_contain_text("\\")
    expect(_split_panel(page)).to_have_count(0)
    assert _stored_scene_count(novel_id) == 1
    assert_accessible(page)


def test_escape_cancels_the_split_and_returns_focus_to_the_prose(
    page: Page, installed: Stack
) -> None:
    """Escape is the cancel: the panel closes, nothing is cut, and the caret
    is back in the prose — not stranded on `<body>` behind the lifted lock."""
    novel_id, scene_id = _seed_scene(body="Vorher.\n\nNachher.")
    _open(page, novel_id)
    panel = _start_hash_split(page)
    expect(panel.get_by_label(t("writing.workspace.split.titleLabel"))).to_be_focused()

    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)
    box = page.get_by_role("textbox", name=PROSE)
    expect(box).to_be_focused()
    # Cancel changed nothing but the typed marker, which stays literal prose.
    expect(_scene_rows(page)).to_have_count(1)
    await_stored_body(scene_id, "Vorher.\n\n\\##\n\nNachher.")
    assert _stored_scene_count(novel_id) == 1
    assert_accessible(page)


def test_confirming_the_split_moves_the_tail_and_focuses_the_new_scene(
    page: Page, installed: Stack
) -> None:
    """Confirm is the one write: the old scene keeps the head, the new scene
    follows with the typed title and the tail, takes the caret, and the tree
    shows the resulting order."""
    novel_id, scene_id = _seed_scene(body="Vorher.\n\nNachher.")
    _open(page, novel_id)
    _start_hash_split(page)
    created_id = _confirm_split(page, scene_id, "Die neue Szene")

    await_stored_body(scene_id, "Vorher.")
    await_stored_body(created_id, "Nachher.")
    assert _stored_scene_count(novel_id) == 2

    box = page.get_by_role("textbox", name=PROSE)
    expect(box).to_be_focused()
    expect(box).to_contain_text("Nachher.")
    expect(box).not_to_contain_text("Vorher.")
    expect(page.get_by_role("heading", name="Die neue Szene", exact=True)).to_be_visible()

    rows = _scene_rows(page)
    expect(rows).to_have_count(2)
    expect(rows.nth(0)).to_contain_text("Szene 1 · Die Szene")
    expect(rows.nth(1)).to_contain_text("Szene 2 · Die neue Szene")
    assert_accessible(page)


def test_the_split_undo_restores_the_original_scene(page: Page, installed: Stack) -> None:
    """The session's one undo removes the created row and puts back the exact
    body the writer confirmed — the command paragraph returns as literal,
    escaped text — and the original scene takes the focus again."""
    novel_id, scene_id = _seed_scene(body="Vorher.\n\nNachher.")
    _open(page, novel_id)
    _start_hash_split(page)
    created_id = _confirm_split(page, scene_id, "Die neue Szene")
    await_stored_body(scene_id, "Vorher.")
    assert _stored_scene_count(novel_id) == 2

    offer = page.get_by_test_id("split-undo")
    expect(offer).to_be_visible()
    expect(offer).to_contain_text("Szene geteilt")
    with page.expect_response(
        lambda response: (
            response.url.endswith(f"/scenes/{scene_id}/split/undo")
            and response.request.method == "POST"
        )
    ) as undone:
        offer.get_by_role("button", name=t("writing.workspace.split.undoAction")).click()
    assert undone.value.ok

    expect(offer).to_have_count(0)
    expect(page.get_by_test_id(f"tree-scene-{created_id}")).to_have_count(0)
    expect(_scene_rows(page)).to_have_count(1)
    # The server holds one scene again, not only the page's cached tree.
    assert _stored_scene_count(novel_id) == 1
    expect(page.get_by_role("heading", name="Die Szene", exact=True)).to_be_visible()
    box = page.get_by_role("textbox", name=PROSE)
    expect(box).to_be_focused()
    expect(box).to_contain_text("Nachher.")
    await_stored_body(scene_id, "Vorher.\n\n\\##\n\nNachher.")
    # The restored marker is prose in the editor too: two hashes, no escape.
    marker = _marker_paragraph(page)
    expect(marker).to_have_count(1)
    assert marker.evaluate("node => node.textContent") == "##"
    expect(box).not_to_contain_text("\\")
    assert_accessible(page)


def test_the_scene_menu_and_shortcut_reach_the_split(page: Page, installed: Stack) -> None:
    """The command has three doors: the accelerator above, the row menu and
    Mod-Shift-Enter. The menu is the end-of-scene seat (no caret title and
    the whole body stays); the shortcut keeps the caret's block."""
    novel_id, scene_id = _seed_scene(body="Vorher.\n\nNachher.")
    _open(page, novel_id)

    row = page.get_by_test_id(f"tree-scene-{scene_id}")
    row.get_by_role("button", name=t("writing.workspace.tree.sceneOptions")).click()
    menu = page.get_by_role("dialog", name=t("writing.workspace.tree.sceneOptions"))
    expect(menu).to_be_visible()
    menu.get_by_role("button", name=t("writing.workspace.tree.splitScene")).click()
    panel = _split_panel(page)
    expect(panel).to_be_visible()
    expect(panel.get_by_test_id("scene-split-preview")).to_contain_text(
        t("writing.workspace.split.titlePlaceholder")
    )
    assert_accessible(page)
    panel.get_by_role("button", name=t("writing.workspace.split.cancel")).click()
    expect(panel).to_have_count(0)

    box = page.get_by_role("textbox", name=PROSE)
    box.get_by_text("Vorher.", exact=True).click()
    page.keyboard.press("Control+Shift+Enter")
    panel = _split_panel(page)
    expect(panel).to_be_visible()
    # The shortcut carries the caret's block into the command, but the spec
    # fixes only the title input as the preview's source — not a visual
    # default — so the leg pins the panel/input state.
    expect(panel.get_by_label(t("writing.workspace.split.titleLabel"))).to_be_visible()
    assert_accessible(page)
    panel.get_by_role("button", name=t("writing.workspace.split.cancel")).click()
    expect(panel).to_have_count(0)
    expect(_scene_rows(page)).to_have_count(1)
    assert _stored_scene_count(novel_id) == 1


def test_pasting_a_hash_line_never_opens_the_split(page: Page, installed: Stack) -> None:
    """A pasted `## ` line is imported syntax, not the live command: it is
    normalized to a paragraph with the usual report, and no panel opens."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)
    box = page.get_by_role("textbox", name=PROSE)
    box.click()
    _paste(page, "## Titel")
    expect(_split_panel(page)).to_have_count(0)
    report = page.get_by_test_id("paste-report")
    expect(report).to_be_visible()
    expect(report).to_contain_text(t("writing.workspace.editor.pasteConstruct.heading"))
    expect(box).to_contain_text("Titel")
    expect(box).not_to_contain_text("##")
    await_stored_body(scene_id, "Titel")
    # The paste has fully settled on the server; the negative must still hold
    # on that settled state, not only on the first frame after the event.
    expect(_split_panel(page)).to_have_count(0)
    expect(_scene_rows(page)).to_have_count(1)
    assert _stored_scene_count(novel_id) == 1
    assert_accessible(page)


def test_the_floating_control_toggles_presses_and_clears_axe_in_both_themes(
    page: Page, installed: Stack
) -> None:
    """The drafting round's control (leg 5): the bar floats above a keyboard
    selection — its bottom at or above the selection's top, near it
    horizontally — queried by its own catalog name (the static row answers to
    Blockformatierung, never by role alone). Ctrl+I and a pointer click on
    Fett join both marks over the span (stored `__*…*__`, the form Task 1's
    unit test pins), the pressed faces follow the caret onto unmarked words
    and release, keyboard focus shows the drafted tooltip, axe holds with bar
    and tooltip visible in light and dark. A locked scene (the split panel)
    shows the read-only note instead of any chrome; zen draws none of it in
    all three presets while the shortcuts still save marks."""
    novel_id, scene_id = _seed_scene()
    _open(page, novel_id)
    box = page.get_by_role("textbox", name=PROSE)
    bar = page.get_by_role("toolbar", name=t("writing.workspace.editor.formatting"))
    block_row = page.get_by_role("group", name=t("writing.workspace.editor.blockFormatting"))
    note = page.get_by_test_id("editor-read-only-note")

    # The sentence, caret at its end: an empty selection floats no bar, and
    # the static list/divider row stands under its own name.
    with page.expect_response(
        lambda r: f"/api/writing/scenes/{scene_id}" in r.url and r.request.method == "PUT"
    ):
        _type(page, "Der späte Nebel kam vom See.")
    expect(bar).to_have_count(0)
    expect(block_row).to_be_visible()
    expect(note).to_have_count(0)

    # Select the middle words by keyboard, so the bar's geometry is real —
    # character steps only (word-jumps stop at word ends, one short of the
    # word start): nine lefts put the caret after „kam", nine shifted lefts
    # select the span „Nebel kam", bounded by spaces.
    for _ in range(9):
        box.press("ArrowLeft")
    for _ in range(9):
        box.press("Shift+ArrowLeft")
    expect(bar).to_be_visible()

    # Placement A: the bar's bottom sits at or above the selection's top (a
    # few pixels' tolerance) and nears it horizontally — the bar is centred
    # on the selection's own midpoint.
    selection = page.evaluate(
        """() => {
            const rect = window.getSelection().getRangeAt(0).getBoundingClientRect();
            return { top: rect.top, left: rect.left, right: rect.right };
        }"""
    )
    bar_box = bar.bounding_box()
    assert bar_box is not None
    bar_bottom = bar_box["y"] + bar_box["height"]
    # The anchor sits the bar's bottom 10px above the selection's top: the
    # upper bound fails a bar pinned to the viewport's top edge, the lower
    # one a bar dipping into the selection.
    assert bar_bottom <= selection["top"] + 4, (bar_box, selection)
    assert selection["top"] - bar_bottom <= 20, (bar_box, selection)
    selection_mid = (selection["left"] + selection["right"]) / 2
    bar_mid = bar_box["x"] + bar_box["width"] / 2
    assert abs(bar_mid - selection_mid) < 60, (bar_box, selection)

    # Ctrl+I presses the drafted face; the pointer click on Fett joins bold
    # without dropping the selection (the bar takes the mousedown, the prose
    # keeps it). The stored span is the underscore-safe both-marks form.
    italic_button = bar.get_by_role("button", name=t("writing.workspace.editor.italic"))
    bold_button = bar.get_by_role("button", name=t("writing.workspace.editor.bold"))
    page.keyboard.press("Control+i")
    expect(italic_button).to_have_attribute("aria-pressed", "true")
    bold_button.click()
    expect(bold_button).to_have_attribute("aria-pressed", "true")
    await_stored_body(scene_id, "Der späte __*Nebel kam*__ vom See.")

    # The pressed state follows the caret: the selection collapses to its
    # right end and steps onto the plain word „vom" (caret 19 → 20, three
    # shifted rights select v-o-m) — both toggles release.
    box.press("ArrowRight")
    box.press("ArrowRight")
    for _ in range(3):
        box.press("Shift+ArrowRight")
    expect(bar).to_be_visible()
    expect(bold_button).to_have_attribute("aria-pressed", "false")
    expect(italic_button).to_have_attribute("aria-pressed", "false")

    # Keyboard focus on a toggle shows the drafted tooltip (row 7): Tab
    # reaches the bar from the prose, the arrow walk (page-level keys — the
    # focus stays on the bar, locator presses would re-seat the prose and
    # collapse the selection) moves it between the toggles, and each tooltip
    # names its own label and keycap.
    box.press("Tab")
    expect(bold_button).to_be_focused()
    expect(page.get_by_role("tooltip", name=f"Fett ({MODIFIER} + B)")).to_be_visible()
    page.keyboard.press("ArrowRight")
    expect(italic_button).to_be_focused()
    expect(page.get_by_role("tooltip", name=f"Kursiv ({MODIFIER} + I)")).to_be_visible()
    expect(page.get_by_role("tooltip", name=f"Fett ({MODIFIER} + B)")).not_to_be_visible()
    # The axe floor holds with the bar and the tooltip standing (light face).
    assert_accessible(page)

    # The dark face: the shell adopts the theme at boot, so the flip rides a
    # reload; the same selection, tooltip and axe floor hold on the tokens'
    # dark halves (the pressed face is the massive amber pair there, D3).
    set_theme("dark")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    box = page.get_by_role("textbox", name=PROSE)
    bar = page.get_by_role("toolbar", name=t("writing.workspace.editor.formatting"))
    italic_button = bar.get_by_role("button", name=t("writing.workspace.editor.italic"))
    bold_button = bar.get_by_role("button", name=t("writing.workspace.editor.bold"))
    # The reloaded document reads the marks back; the same span takes the
    # same character steps from the caret's fresh start.
    for _ in range(10):
        box.press("ArrowRight")
    for _ in range(9):
        box.press("Shift+ArrowRight")
    expect(bar).to_be_visible()
    box.press("Tab")
    expect(bold_button).to_be_focused()
    expect(page.get_by_role("tooltip", name=f"Fett ({MODIFIER} + B)")).to_be_visible()
    assert_accessible(page)

    # A locked scene shows the note, never the chrome (D6): the split panel's
    # lock takes the prose, the note stands where the bars would, and neither
    # bar answers in any theme.
    box = page.get_by_role("textbox", name=PROSE)
    box.click()
    page.keyboard.press("Control+End")
    page.keyboard.press("Enter")
    page.keyboard.type("## ")
    panel = _split_panel(page)
    expect(panel).to_be_visible()
    expect(note).to_be_visible()
    expect(note).to_have_text(t("writing.workspace.editor.readOnly"))
    expect(bar).to_have_count(0)
    expect(block_row).to_have_count(0)
    panel.get_by_role("button", name=t("writing.workspace.split.cancel")).click()
    expect(panel).to_have_count(0)

    # Zen draws no formatting chrome in all three presets — no toolbar role
    # and no static row — and the shortcuts still save marks (the owner's
    # shortcuts-only decision for the room).
    page.keyboard.press("F9")
    room = page.get_by_test_id("zen-mode")
    expect(room).to_be_visible()
    for preset in (
        t("writing.workspace.zen.focus.paragraph"),
        t("writing.workspace.zen.focus.sentence"),
        t("writing.workspace.zen.focus.normal"),
    ):
        room.get_by_role("button", name=preset, exact=True).click()
        expect(
            page.get_by_role("toolbar", name=t("writing.workspace.editor.formatting"))
        ).to_have_count(0)
        expect(
            page.get_by_role("group", name=t("writing.workspace.editor.blockFormatting"))
        ).to_have_count(0)
    zen_box = room.get_by_role("textbox", name=PROSE)
    zen_box.click()
    page.keyboard.press("Control+End")
    page.keyboard.press("Enter")
    page.keyboard.type("Zwei Wörter")
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    page.keyboard.press("Control+i")
    page.keyboard.press("Control+b")
    await_stored_body(
        scene_id,
        "Der späte __*Nebel kam*__ vom See.\n\n\\##\n\n__*Zwei Wörter*__",
    )
