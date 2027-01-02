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

import json
import re
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import (
    BrowserContext,
    BrowserType,
    Dialog,
    Error,
    FloatRect,
    Locator,
    Page,
    Request,
    Route,
    expect,
)

from app.capabilities.writing.e2e.helpers import (
    await_stored_body,
    await_stored_body_containing,
    create_chapter,
    create_novel,
    set_theme,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.fixtures import api_client
from app.kernel.testing.stack import ATTACH, WEB_URL, attached_interchange_roots
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from playwright.sync_api import CDPSession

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

# The one reason every node that imports the draft store module over the Vite
# dev server skips under an attached instance — named once, so the wording
# cannot drift apart between the nodes.
ATTACH_SKIP_DRAFT_STORE = "the node imports the draft store module over the Vite dev server"
# The Zen and strip nodes boot the app inside a sandboxed iframe — an opaque
# origin, which only the dev server's null-origin CORS lets load at all.
ATTACH_SKIP_SANDBOXED_APP = (
    "the sandboxed app boots only over the Vite dev server's null-origin CORS"
)


def _interchange_roots(stack: Stack) -> tuple[Path, Path]:
    """The host and API interchange roots of the running E2E stack.

    A spawned stack uses one filesystem for both sides. An attached image sees
    only its container mount: the runner bind-mounts a host directory at the
    API root and names both sides explicitly (the container side defaults to
    the image's /archives). Without that shared mount a path-mode test skips
    rather than sending a host path the running API never sees.
    """
    if ATTACH:
        mounted = attached_interchange_roots(stack.environment)
        if mounted is None:
            pytest.skip(
                "an attached stack needs NARRE_E2E_INTERCHANGE_HOST_ROOT naming the"
                " host directory bind-mounted at its interchange root"
            )
        host_root, api_root = mounted
        assert host_root.is_absolute() and host_root.is_dir(), str(host_root)
        assert api_root.is_absolute(), str(api_root)
        return host_root, api_root
    configured = stack.environment.get("NARRE_INTERCHANGE_ROOT", "")
    assert configured, "the E2E stack must configure NARRE_INTERCHANGE_ROOT"
    root = Path(configured)
    assert root.is_absolute() and root.is_dir(), configured
    return root, root


def _api_path(host_path: Path, host_root: Path, api_root: Path) -> Path:
    """Map a path below the host interchange root into the API's view."""
    return api_root / host_path.relative_to(host_root)


def _stored_body(scene_id: str) -> str:
    """The scene's row as the server holds it — the race's truth, not the page."""
    with api_client() as client:
        response = client.get(f"/api/writing/scenes/{scene_id}")
    response.raise_for_status()
    return response.json()["body"]


def _stored_scene_count(novel_id: str) -> int:
    """The scenes the server holds for the book — the ledger the page's
    cached tree cannot stand in for, read through the real chapter doors."""
    with api_client() as client:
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
    with api_client() as client:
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
    with api_client() as client:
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
    with api_client() as client:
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
    with api_client() as client:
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
    with api_client() as client:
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
    # scene section is byte-identical to the stored body. It lands under the
    # stack's configured interchange root.
    host_root, api_root = _interchange_roots(installed)
    with tempfile.TemporaryDirectory(dir=host_root, ignore_cleanup_errors=ATTACH) as staging_name:
        staging = Path(staging_name)
        if ATTACH:
            # The attached API runs as the image's UID and writes below the
            # shared mount; the host test process owns the staging directory.
            staging.chmod(0o777)
        target = staging / "export"
        api_target = _api_path(target, host_root, api_root)
        with api_client() as client:
            receipt = client.post(
                f"/api/writing/novels/{novel_id}/export",
                json={"mode": "path", "path": str(api_target)},
            )
        receipt.raise_for_status()
        assert Path(receipt.json()["path"]) == api_target
        chapter_files = sorted((target / "chapters").glob("*.md"))
        assert len(chapter_files) == 1
        exported = chapter_files[0].read_text(encoding="utf-8")
    _, _, section = exported.partition("---\n\n")
    assert section == f"## Die Formen\n\n{stored}"


def test_path_mode_is_confined_to_the_stack_root(installed: Stack) -> None:
    """The running API refuses an outside path and a symlink escape with 422
    on field `path`; the external directory keeps its bytes and gains no
    files. The export test above proves the in-root path succeeds."""
    host_root, api_root = _interchange_roots(installed)
    novel_id, _ = _seed_scene()
    with tempfile.TemporaryDirectory() as external_name:
        external = Path(external_name)
        sentinel = external / "sentinel.txt"
        sentinel.write_bytes(b"keep")
        link = host_root / "external-link"
        link.symlink_to(external, target_is_directory=True)
        api_link = _api_path(link, host_root, api_root)
        try:
            with api_client() as client:
                for target in (external / "export", api_link / "export"):
                    response = client.post(
                        f"/api/writing/novels/{novel_id}/export",
                        json={"mode": "path", "path": str(target)},
                    )
                    assert response.status_code == 422, response.text
                    detail = response.json()["detail"]
                    assert [entry["loc"] for entry in detail] == [["body", "path"]]
                    assert detail[0]["msg"] == "path is not allowed under the interchange root"
                    assert str(external) not in str(detail)
                for source in (str(external), str(api_link)):
                    imported = client.post("/api/writing/novels/import", data={"path": source})
                    assert imported.status_code == 422, imported.text
                    import_detail = imported.json()["detail"]
                    assert [entry["loc"] for entry in import_detail] == [["body", "path"]]
        finally:
            link.unlink(missing_ok=True)
        assert sentinel.read_bytes() == b"keep"
        assert sorted(entry.name for entry in external.iterdir()) == ["sentinel.txt"]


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
    with api_client() as client:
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


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_draft_store_transactions(page: Page, stack: Stack) -> None:
    """Independent tabs share the real store; late operations must respect cleanup."""
    sibling = page.context.new_page()
    module = Path(__file__).resolve().parents[1] / "web" / "draftStore.ts"
    for tab in (page, sibling):
        tab.goto(BASE)
        tab.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")

    def call(tab: Page, name: str, *args: object) -> Any:
        return tab.evaluate("([name, args]) => window.store[name](...args)", [name, args])

    def edit(tab: Page, book: str, text: str) -> dict[str, Any]:
        session = call(tab, "openDraftSession", book, "scene")
        return dict(session, sequence=1, text=text, baseRevision="rev", capturedAt=123)

    a = edit(page, "book", "old")
    b = edit(sibling, "book", "same")
    assert a["sessionId"] != b["sessionId"]
    assert a["installationId"] == b["installationId"]
    newer = dict(a, sequence=2, text="same")
    call(page, "writeDraft", a)
    call(sibling, "writeDraft", b)
    call(page, "writeDraft", newer)
    call(sibling, "acknowledgeDraft", a)
    call(page, "writeDraft", a)
    assert sorted(call(page, "listDrafts"), key=lambda d: d["sequence"]) == [b, newer]

    latest = dict(newer, sequence=3, text=" \r\né🙂e\u0301\n")
    call(page, "writeDraft", latest)
    assert not call(sibling, "discardDraft", newer)
    assert not call(sibling, "discardDraftGroup", [b, newer])
    assert sorted(call(page, "listDrafts"), key=lambda d: d["sequence"]) == [b, latest]
    match = dict(b, sequence=2, text=latest["text"])
    call(sibling, "writeDraft", match)
    assert call(page, "discardDraftGroup", [match, latest])
    call(sibling, "writeDraft", match)
    assert call(page, "listDrafts") == []

    existing = edit(page, "book", "obsolete")
    assert call(page, "writeDraft", existing)
    saved = dict(existing, sequence=2, text="saved")
    assert call(sibling, "acknowledgeDraft", saved)
    assert not call(page, "writeDraft", saved)
    after_save = call(page, "listDrafts")

    # Let the capture accept a new edit while the real discard is suspended.
    capture_url = f"/@fs/{module.with_name('draftCapture.ts')}"
    continued = page.evaluate(
        """async url => {
        const { createDraftCapture } = await import(url);
        const session = await store.openDraftSession("book", "scene");
        let resume;
        const delay = new Promise(resolve => { resume = resolve; });
        const capture = createDraftCapture(session, () => {}, {
            ...store,
            async discardDraft(snapshot) {
                await delay;
                return store.discardDraft(snapshot);
            }
        });
        const old = capture.change("discard", null);
        await capture.flush();
        const discarding = capture.discard(old);
        const next = capture.change("intervening", null);
        resume();
        const discarded = await discarding;
        const written = await capture.flush();
        const found = (await store.listDrafts()).some(item =>
            item.sessionId === next.sessionId && item.sequence === next.sequence &&
            item.text === next.text);
        const fenced = !(await store.writeDraft(old));
        await capture.acknowledge(next);
        await capture.teardown();
        return [discarded, written, found, fenced];
    }""",
        capture_url,
    )
    assert (after_save, continued) == ([], [True, True, True, True])

    early = edit(page, "book", "early")
    call(sibling, "acknowledgeDraft", early)
    call(page, "writeDraft", early)
    delayed = edit(page, "book", "delayed")
    assert call(sibling, "discardDraft", delayed)
    call(page, "writeDraft", delayed)
    assert call(page, "listDrafts") == []

    other = edit(sibling, "other", "")
    doomed = edit(page, "book", "purge-me")
    call(page, "writeDraft", doomed)
    call(sibling, "writeDraft", other)
    call(sibling, "purgeBookDrafts", "book")
    call(page, "writeDraft", dict(doomed, sequence=2))
    assert call(page, "listDrafts") == [other]
    assert page.evaluate("""async () => {
        const db = await new Promise(resolve => {
            const req = indexedDB.open('narrare-writing-drafts');
            req.onsuccess = () => resolve(req.result);
        });
        const rows = await Promise.all([...db.objectStoreNames].map(name =>
            new Promise(resolve => {
                const req = db.transaction(name).objectStore(name).getAll();
                req.onsuccess = () => resolve(req.result);
            })));
        db.close();
        return !JSON.stringify(rows).includes('purge-me');
    }""")
    call(page, "setDraftProtection", False)
    assert call(sibling, "openDraftSession", "book", "scene") is None
    assert not call(sibling, "readDraftPolicy")["enabled"]
    assert call(sibling, "listDrafts") == []
    call(page, "setDraftProtection", True)
    call(sibling, "writeDraft", dict(other, sequence=2))
    assert call(page, "listDrafts") == []
    fresh = edit(page, "book", "fresh")
    call(page, "writeDraft", fresh)
    assert call(sibling, "listDrafts") == [fresh]
    call(sibling, "closeDraftSession", fresh)
    assert not call(page, "writeDraft", dict(fresh, sequence=2))
    assert call(page, "acknowledgeDraft", fresh)
    assert call(sibling, "listDrafts") == []
    assert call(page, "probeDraftStorage")
    sibling.close()

    # An explicit discard may retire an OLDER stored generation of the same
    # writer (the writer's own late write), fencing at the discarded
    # sequence; only a NEWER stored copy refuses.
    elder = call(page, "openDraftSession", "book", "late")
    stored = dict(elder, sequence=1, text="Alt", baseRevision="rev", capturedAt=1)
    assert call(page, "writeDraft", stored)
    newer = dict(elder, sequence=2, text="Neu", baseRevision="rev", capturedAt=2)
    assert call(page, "discardDraft", newer) is True
    assert call(page, "listDrafts") == []
    assert not call(page, "writeDraft", dict(newer))  # fenced at 2
    third = dict(elder, sequence=3, text="Dritte", baseRevision="rev", capturedAt=3)
    assert call(page, "writeDraft", third)
    # A newer stored copy still refuses an older selection.
    assert not call(page, "discardDraft", dict(elder, sequence=2))
    call(page, "closeDraftSession", elder)
    # A save landing after the scene switch reaches the closed writer: the
    # newer generation supersedes the stored one and retires the tombstone.
    landed = dict(elder, sequence=3, text="Gelandet", baseRevision="rev", capturedAt=4)
    assert call(page, "acknowledgeDraft", landed) is True
    assert call(page, "listDrafts") == []


def _canonical(typed: str) -> str:
    """The prose serializer's canonical form of plain typed text: a literal
    < is stored escaped — the same escape contract that keeps typed stars
    literal. The draft text is the serializer's output, so the reader
    comparison escapes the expectation the same way."""
    return typed.replace("<", "\\" + "<")


def _kill(page: Page) -> None:
    """The tab dies without running its leave guards, as a crashed renderer
    would: a real renderer crash fires no beforeunload, pagehide or
    visibilitychange, and the profile — the drafts database and the worker
    generation — survives for the relaunch. Playwright's page.close() is not a
    crash: Chromium hides the page and fires pagehide/visibilitychange, the
    autosave's hidden-tab flush sends the pending PUT, and while the target
    tears down that request can escape offline emulation (or a route) and land
    on the real API (#1707). chrome://crash kills the renderer dead in a few
    milliseconds; Playwright reports the aborted navigation and the target
    reports „Target crashed" on any later call. The raw CDP „Page.crash"
    kills the renderer just as dead, but its protocol answer never arrives in
    this Playwright, so a sync test cannot await it (measured 2026-12-20: the
    send hangs forever, the target reports „crashed" on the next call)."""
    with suppress(Error):
        page.goto("chrome://crash")
    with pytest.raises(Error, match="Target crashed"):
        page.evaluate("1")
    with suppress(Error):
        page.close()


def _recovery_ready(page: Page) -> None:
    """The reader generation the editor prepared must be active before the
    profile may go offline: the spec never promises recovery on an
    unprepared device, so the test asserts the preparation itself."""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if page.evaluate(
            "navigator.serviceWorker.getRegistration('/recovery/')"
            ".then(r => Boolean(r && r.active))"
        ):
            return
        page.wait_for_timeout(100)
    raise AssertionError("the recovery generation never activated")


def _await_offline(page: Page, scene: str) -> None:
    """Prove offline emulation really refuses this page's wire before typing:
    a save is only known to be refused when a real request fails."""
    page.wait_for_function(
        """async (url) => {
            if (navigator.onLine) return false;
            try {
                await fetch(url, { cache: "no-store" });
                return false;
            } catch {
                return true;
            }
        }""",
        arg=f"/api/writing/scenes/{scene}",
    )


@pytest.mark.parametrize("duration", [0, 10.1, 10.37])
def test_recovery_restart(
    browser_type: BrowserType, installed: Stack, tmp_path: Path, duration: float
) -> None:
    """Kill the renderer with the connection already down; restart the browser offline."""
    novel, scene = _seed_scene()
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    page.get_by_role("textbox", name=PROSE).click()
    context.set_offline(True)
    started = time.monotonic()
    events: list[tuple[float, str]] = []
    # § is the non-ASCII probe Chromium's insertText lands into TipTap
    # intact — astral chars drop or reorder there (measured) — and <img> is
    # the untrusted-content probe: it must come back as text, never a node.
    while True:
        part = f"Ä{len(events)}<img>§" if duration else "ß"
        page.keyboard.insert_text(part)
        events.append((time.monotonic(), part))
        if time.monotonic() - started >= duration:
            break
        page.wait_for_timeout(75)
    if not duration:
        page.wait_for_timeout(1050)
    cutoff = time.monotonic() - 1
    _kill(page)
    context.close()
    assert _stored_body(scene) == ""
    context = browser_type.launch_persistent_context(profile, locale="de-DE", offline=True)
    try:
        reader = context.pages[0]
        reader.goto(f"{BASE}/recovery/")
        row = reader.get_by_role("button", name=re.compile("Entwurf lesen"))
        row.focus()
        reader.keyboard.press("Enter")
        text = reader.locator("article pre").first
        expect(text).to_be_focused()
        recovered = text.text_content() or ""
        assert _canonical("".join(value for _, value in events)).startswith(recovered)
        assert recovered.startswith(
            _canonical("".join(value for when, value in events if when <= cutoff))
        )
        assert recovered and reader.locator("article img").count() == 0
        with reader.expect_download() as download:
            reader.get_by_role("button", name="Szenentext exportieren").click()
        assert download.value.path().read_bytes() == recovered.encode("utf-8")
        reader.reload()
        row.click()
        assert text.text_content() == recovered
        reader.set_viewport_size({"width": 320, "height": 680})
        assert reader.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert_accessible(reader)
    finally:
        context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_recovery_compare_equal_and_deleted_states(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """Equal text is suppressed — nothing to decide; a deleted scene is named
    and its draft is preserved, never recreated."""
    novel, equal_scene = _seed_scene(title="Gleich", body="")
    novel2, gone_scene = _seed_scene(title="Weg", body="Alter Stand.")
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    page.get_by_role("textbox", name=PROSE).click()
    # The deleted scene's draft never had an editor session: the store is
    # fed through its own module, as the store-contract test does. The
    # import runs over the dev server, so it happens while still online.
    module = Path(__file__).resolve().parents[1] / "web" / "draftStore.ts"
    page.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")

    def call(tab: Page, name: str, *args: object) -> Any:
        return tab.evaluate("([name, args]) => window.store[name](...args)", [name, args])

    context.set_offline(True)
    page.keyboard.insert_text("Identischer Text auf beiden Seiten.")
    page.wait_for_timeout(700)
    session = call(page, "openDraftSession", novel2, gone_scene)
    gone_draft = dict(
        session,
        sequence=1,
        text="Der Entwurf der gelöschten Szene.",
        baseRevision="rev",
        capturedAt=123,
    )
    call(page, "writeDraft", gone_draft)
    _kill(page)
    context.close()
    # While this profile is dead the server changes both scenes: one gains
    # the text the draft holds, the other loses the scene entirely.
    with api_client() as api:
        landed = api.put(
            f"/api/writing/scenes/{equal_scene}",
            json={"body": "Identischer Text auf beiden Seiten."},
        )
        landed.raise_for_status()
        removed = api.delete(f"/api/writing/scenes/{gone_scene}")
        removed.raise_for_status()
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    try:
        reader = context.pages[0]
        reader.goto(f"{BASE}/recovery/")
        cards = reader.locator("article")
        expect(cards).to_have_count(2)
        equal_card = reader.locator("article", has_text="Identischer Text")
        equal_card.get_by_role("button", name="Mit dem Server vergleichen").click()
        expect(reader.locator("#reader-note")).to_contain_text("Identisch mit dem Server")
        expect(equal_card.get_by_role("button", name="Übernehmen")).to_have_count(0)
        gone_card = reader.locator("article", has_text="gelöschten Szene")
        gone_card.get_by_role("button", name="Mit dem Server vergleichen").click()
        expect(reader.locator("#reader-note")).to_contain_text(
            "Szene wurde auf dem Server gelöscht"
        )
        expect(cards).to_have_count(2)
        with api_client() as api:
            assert api.get(f"/api/writing/scenes/{gone_scene}").status_code == 404
    finally:
        context.close()


def test_the_recovery_reader_face_clears_the_axe_floor(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """The reader's own floor, keyboard only: one pass through every door
    without a pointer, the focus order named in advance, axe light and dark,
    and no sideways overflow at a phone's width."""
    novel, scene = _seed_scene()
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    page.get_by_role("textbox", name=PROSE).click()
    context.set_offline(True)
    page.keyboard.insert_text("Der barrierefreie Entwurf.")
    page.wait_for_timeout(700)
    _kill(page)
    context.close()
    assert _stored_body(scene) == ""
    context = browser_type.launch_persistent_context(profile, locale="de-DE", offline=True)
    try:
        reader = context.pages[0]
        reader.goto(f"{BASE}/recovery/")
        card = reader.locator("article")
        expect(card).to_have_count(1)
        # The focus order, named in advance: the draft text first, then the
        # card's own doors — read, export, discard, compare.
        reader.evaluate("document.activeElement && document.activeElement.blur()")
        steps: list[str] = []
        for _ in range(5):
            reader.keyboard.press("Tab")
            steps.append(
                reader.evaluate(
                    "() => { const el = document.activeElement;"
                    " return el.tagName + ':'"
                    " + (el.getAttribute('aria-label') ?? el.textContent ?? '').trim(); }",
                )
            )
        assert steps == [
            "PRE:Entwurf lesen",
            "BUTTON:Entwurf lesen",
            "BUTTON:Szenentext exportieren",
            "BUTTON:Verwerfen",
            "BUTTON:Mit dem Server vergleichen",
        ], steps
        # The keyboard-only journey: back to the text, open it, export it and
        # compare it — every door reached and worked without a pointer.
        for _ in range(4):
            reader.keyboard.press("Shift+Tab")
        text = card.locator("pre")
        expect(text).to_be_focused()
        reader.keyboard.press("Tab")
        reader.keyboard.press("Enter")
        expect(text).to_be_focused()
        reader.keyboard.press("Tab")
        reader.keyboard.press("Tab")
        expect(card.get_by_role("button").nth(1)).to_be_focused()
        with reader.expect_download() as download:
            reader.keyboard.press("Enter")
        assert download.value.path().read_bytes() == b"Der barrierefreie Entwurf."
        reader.keyboard.press("Tab")
        reader.keyboard.press("Tab")
        expect(card.get_by_role("button").nth(3)).to_be_focused()
        reader.keyboard.press("Enter")
        note = reader.locator("#reader-note")
        expect(note).to_be_visible()
        expect(note).to_contain_text("Der Server ist nicht erreichbar")
        # The list itself is no live region: the note is the one announcer.
        assert reader.locator("#reader-list").get_attribute("aria-live") is None
        # A keyboard discard moves focus to the next door — here the
        # heading, the list being empty — never onto the removed button.
        reader.keyboard.press("Shift+Tab")  # compare → discard
        expect(card.get_by_role("button").nth(2)).to_be_focused()
        reader.keyboard.press("Enter")
        expect(reader.locator("#reader-heading")).to_be_focused()
        expect(reader.locator("#reader-list")).to_contain_text("Keine Entwürfe")
        assert_accessible(reader)
        reader.emulate_media(color_scheme="dark")
        assert_accessible(reader)
        reader.emulate_media(color_scheme="light")
        reader.set_viewport_size({"width": 320, "height": 680})
        assert reader.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert_accessible(reader)
    finally:
        context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_recovery_two_tabs_and_a_delayed_save(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """Two tabs hold their own sessions and the reader keeps both
    identities; a save that lands after the capture acknowledges exactly the
    covered generation, so the reader never offers what the server holds."""
    novel, scene = _seed_scene()

    def saved_scene(request: Request) -> bool:
        return request.method == "PUT" and request.url.endswith(f"/api/writing/scenes/{scene}")

    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    first = context.pages[0]
    _open(first, novel)
    _recovery_ready(first)
    second = context.new_page()
    _open(second, novel)
    first.get_by_role("textbox", name=PROSE).click()
    second.get_by_role("textbox", name=PROSE).click()
    context.set_offline(True)
    _await_offline(first, scene)
    _await_offline(second, scene)
    # Both debounced saves must settle as offline failures before the tabs
    # die: closing while one is in flight let the wire race the teardown.
    with (
        first.expect_event("requestfailed", predicate=saved_scene) as first_save,
        second.expect_event("requestfailed", predicate=saved_scene) as second_save,
    ):
        first.keyboard.insert_text("Der Entwurf des ersten Tabs.")
        second.keyboard.insert_text("Der Entwurf des zweiten Tabs.")
    assert first_save.value.failure == "net::ERR_INTERNET_DISCONNECTED"
    assert second_save.value.failure == "net::ERR_INTERNET_DISCONNECTED"
    _kill(first)
    _kill(second)
    context.close()
    assert _stored_body(scene) == ""
    context = browser_type.launch_persistent_context(profile, locale="de-DE", offline=True)
    try:
        reader = context.pages[0]
        reader.goto(f"{BASE}/recovery/")
        cards = reader.locator("article")
        expect(cards).to_have_count(2)
        # The list sorts by capture time, newest first — select by content.
        first_card = reader.locator("article", has_text="ersten Tabs")
        second_card = reader.locator("article", has_text="zweiten Tabs")
        expect(first_card).to_have_count(1)
        expect(second_card).to_have_count(1)
        # The exact bytes of one card leave; each card is its own session.
        with reader.expect_download() as download:
            first_card.get_by_role("button", name="Szenentext exportieren").click()
        assert download.value.path().read_bytes() == b"Der Entwurf des ersten Tabs."
        second_card.get_by_role("button", name="Verwerfen").click()
        expect(cards).to_have_count(1)
        first_card.get_by_role("button", name="Verwerfen").click()
        expect(cards).to_have_count(0)
        expect(reader.locator("#reader-list")).to_contain_text("Keine Entwürfe")
    finally:
        context.close()

    # The delayed save: the capture writes while the server round trip is
    # still owed — the 500 ms write bound against the 800 ms debounce plus
    # wire — and the landing save acknowledges exactly the covered
    # generation, so the draft list empties. Then the profile goes offline:
    # the suffix is typed with no wire, its own save fails, and a graceful
    # close's leave flush fails with it — nothing offline can land — so
    # only the draft store keeps the suffix.
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    try:
        page = context.pages[0]
        _open(page, novel)
        page.get_by_role("textbox", name=PROSE).click()
        page.keyboard.insert_text("Die verspätete Bestätigung.")
        page.wait_for_timeout(1200)  # debounce plus wire: the save lands after the capture
        await_stored_body(scene, "Die verspätete Bestätigung.")
        module = Path(__file__).resolve().parents[1] / "web" / "draftStore.ts"
        page.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")
        remaining = None
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            remaining = page.evaluate(
                "([sceneId]) => window.store.listDrafts()"
                ".then(rows => rows.filter(row => row.sceneId === sceneId))",
                [scene],
            )
            if remaining == []:
                break
            page.wait_for_timeout(200)
        assert remaining == [], remaining
        context.set_offline(True)
        _await_offline(page, scene)
        with page.expect_event("requestfailed", predicate=saved_scene) as suffix_save:
            page.keyboard.insert_text(" Und der Nachsatz bleibt lokal.")
        assert suffix_save.value.failure == "net::ERR_INTERNET_DISCONNECTED"
        # The capture bound keeps the suffix local; its save failed offline.
        _kill(page)
    finally:
        context.close()
    assert _stored_body(scene) == "Die verspätete Bestätigung."
    context = browser_type.launch_persistent_context(profile, locale="de-DE", offline=True)
    try:
        reader = context.pages[0]
        reader.goto(f"{BASE}/recovery/")
        card = reader.locator("article")
        expect(card).to_have_count(1)
        expect(card.locator("pre")).to_have_text(
            "Die verspätete Bestätigung. Und der Nachsatz bleibt lokal."
        )
    finally:
        context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_recovery_group_removal_is_atomic_and_keeps_live_writers(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """The reader's group discard is the store's contract, not a copy of it:
    one transaction, every row re-verified before anything moves, and a live
    writer binding survives so the editor's next write still lands."""
    novel, scene = _seed_scene()
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    module = Path(__file__).resolve().parents[1] / "web" / "draftStore.ts"
    page.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")

    def call(tab: Page, name: str, *args: object) -> Any:
        return tab.evaluate("([name, args]) => window.store[name](...args)", [name, args])

    one = call(page, "openDraftSession", novel, scene)
    two = call(page, "openDraftSession", novel, scene)
    first = dict(one, sequence=1, text="Geteilter Text.", baseRevision="rev", capturedAt=123)
    second = dict(two, sequence=1, text="Geteilter Text.", baseRevision="rev", capturedAt=456)
    assert call(page, "writeDraft", first)
    assert call(page, "writeDraft", second)
    # The reader boots and collapses the identical texts into one card
    # naming both sessions; the drift happens while it is open.
    reader = context.new_page()
    reader.goto(f"{BASE}/recovery/")
    card = reader.locator("article")
    expect(card).to_have_count(1)
    expect(card.locator(".draft__sessions")).to_contain_text("2")
    # One session gains a newer generation while the card stands: the
    # discard must refuse whole, never half.
    stale = dict(two, sequence=2, text="Geteilter Text.", baseRevision="rev", capturedAt=789)
    assert call(page, "writeDraft", stale)
    card.get_by_role("button", name="Gruppe verwerfen").click()
    expect(reader.locator("#reader-note")).to_contain_text("fehlgeschlagen")
    rows = call(page, "listDrafts")
    assert sorted(row["sequence"] for row in rows) == [1, 2], rows
    # Reload: the displayed rows are the stored truth now, so the same
    # card discards whole — and the live writer keeps writing.
    reader.reload()
    card = reader.locator("article")
    expect(card).to_have_count(1)
    card.get_by_role("button", name="Gruppe verwerfen").click()
    expect(reader.locator("#reader-list")).to_contain_text("Keine Entwürfe")
    reader.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")
    assert (
        call(
            reader,
            "writeDraft",
            dict(
                one,
                sequence=2,
                text="Die zweite Generation.",
                baseRevision="rev",
                capturedAt=999,
            ),
        )
        is True
    )
    assert (
        call(
            reader,
            "acknowledgeDraft",
            dict(
                one,
                sequence=2,
                text="Die zweite Generation.",
                baseRevision="rev",
                capturedAt=999,
            ),
        )
        is True
    )
    assert call(reader, "listDrafts") == []
    context.close()


@pytest.mark.skipif(
    ATTACH,
    reason=(
        "under NARRE_E2E_ATTACH the stack owns no API process: the real outage"
        " needs stack.stop_api(), and an attached stack cannot stop what it"
        " does not own"
    ),
)
def test_recovery_compares_name_a_real_outage(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """The compare's failure is a real outage — the API stopped, nothing
    simulated: the reader names the comparison impossible and keeps every
    draft, orphaning nothing on a network error."""
    novel, _scene = _seed_scene(body="Die gespeicherte Fassung.")
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    page.get_by_role("textbox", name=PROSE).click()
    context.set_offline(True)
    page.keyboard.insert_text("Der verlorene Entwurf.")
    page.wait_for_timeout(700)
    _kill(page)
    context.close()
    stack = installed
    stack.stop_api()
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    try:
        reader = context.pages[0]
        reader.goto(f"{BASE}/recovery/")
        card = reader.locator("article")
        expect(card).to_have_count(1)
        card.get_by_role("button", name="Mit dem Server vergleichen").click()
        expect(reader.locator("#reader-note")).to_contain_text("Der Vergleich ist nicht möglich")
        expect(card).to_have_count(1)
    finally:
        context.close()
        stack.start_api()


def _open_sandboxed_app(
    browser_type: BrowserType, profile: Path, target: str
) -> tuple[BrowserContext, Page]:
    """The app inside a sandboxed iframe — an opaque origin, whose IndexedDB
    Chromium denies for real, no substituted storage API anywhere. The parent
    is a page on the app's own origin ({BASE}/recovery/): Chromium refuses a
    loopback iframe under a non-local parent outright (local network access
    checks), so about:blank would never even navigate. The child still lacks
    the same-origin flag — that is the refusal under test. Both callers get
    the context and the parent page; the app runs in the context's one
    iframe."""
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    page.goto(f"{BASE}/recovery/")
    page.evaluate(
        "src => {"
        "  const frame = document.createElement('iframe');"
        "  frame.setAttribute('sandbox', 'allow-scripts allow-forms');"
        "  frame.style.width = '1280px';"
        "  frame.style.height = '900px';"
        "  frame.src = src;"
        "  document.body.append(frame);"
        "}",
        target,
    )
    return context, page


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_SANDBOXED_APP)
def test_the_recovery_strip_serves_the_degraded_face(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """The recovery strip is the degraded face only: a healthy writer sees
    none of it — typing never raises or flips it — and a refused store
    raises it with the honest text and styled doors. The refusal is real:
    the app at an opaque origin (the sandboxed frame), the way the Zen node
    proves it — never a replaced indexedDB.open."""
    novel, _scene = _seed_scene()
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    link = page.get_by_role("link", name=t("writing.workspace.recovery.readerLink"))
    expect(link).to_have_count(0)
    page.get_by_role("textbox", name=PROSE).click()
    page.keyboard.insert_text("Ein Satz.")
    page.wait_for_timeout(900)
    expect(link).to_have_count(0)
    context.close()

    context, page = _open_sandboxed_app(
        browser_type, tmp_path / "blocked", f"{BASE}/novels/{novel}"
    )
    try:
        frame = page.frame_locator("iframe")
        expect(frame.get_by_role("textbox", name=PROSE)).to_be_visible(timeout=30000)
        strip_text = frame.locator("div[role='status']")
        # "unavailable" is the session-open refusal: the opaque-origin frame
        # cannot open a draft session, and useAutosave renders the degraded
        # face only once that attempt has failed — wait for the app to make
        # the attempt and name it.
        expect(strip_text).to_contain_text(
            t("writing.workspace.recovery.unavailable"), timeout=20000
        )
        expect(
            frame.get_by_role("link", name=t("writing.workspace.recovery.readerLink"))
        ).to_be_visible()
        export = frame.get_by_role("button", name=t("writing.workspace.recovery.export"))
        expect(export).to_be_visible()
        assert "rounded" in (export.get_attribute("class") or "")
    finally:
        context.close()


def test_the_reader_owns_the_protection_switch(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """The reader carries the writing-owned protection switch: switching
    off explains the removal, requires the confirmation, purges this
    profile's copies — and a stale session can never write again. The card
    names book and scene the way the writer knows them."""
    novel, _scene = _seed_scene()
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    page.get_by_role("textbox", name=PROSE).click()
    context.set_offline(True)
    page.keyboard.insert_text("Der benannte Entwurf.")
    page.wait_for_timeout(700)
    _kill(page)
    context.close()
    context = browser_type.launch_persistent_context(profile, locale="de-DE", offline=True)
    try:
        reader = context.pages[0]
        reader.goto(f"{BASE}/recovery/")
        card = reader.locator("article")
        expect(card).to_have_count(1)
        expect(card.locator(".draft__meta")).to_contain_text("Das Editor-Buch")
        expect(card.locator(".draft__meta")).to_contain_text("Die Szene")
        switch = reader.get_by_role("switch", name=t("writing.workspace.recovery.policy"))
        expect(switch).to_be_visible()
        switch.click()
        dialog = reader.locator("[role='alertdialog']")
        expect(dialog).to_contain_text(t("writing.workspace.recovery.disable"))
        expect(dialog).to_contain_text(t("writing.workspace.recovery.sharedDevice"))
        dialog.get_by_role("button", name=t("writing.workspace.recovery.confirmDisable")).click()
        expect(card).to_have_count(0)
        expect(reader.locator("#reader-list")).to_contain_text("Keine Entwürfe")
        # The store is bundled into this document; verify its state through
        # the database directly — the profile is offline, /@fs imports are not.
        state = reader.evaluate(
            """async () => {
              const db = await new Promise((resolve, reject) => {
                const q = indexedDB.open('narrare-writing-drafts');
                q.onsuccess = () => resolve(q.result); q.onerror = () => reject(q.error);
              });
              const tx = db.transaction(['meta', 'drafts'], 'readonly');
              const policy = await new Promise((resolve) => {
                const r = tx.objectStore('meta').get('policy');
                r.onsuccess = () => resolve(r.result);
              });
              const drafts = await new Promise((resolve) => {
                const r = tx.objectStore('drafts').getAll();
                r.onsuccess = () => resolve(r.result);
              });
              db.close();
              return { enabled: policy && policy.enabled, drafts };
            }""",
        )
        assert state["drafts"] == []
        assert state["enabled"] is False  # the confirmed purge cleared the policy
    finally:
        context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_SANDBOXED_APP)
def test_zen_names_the_degraded_local_protection(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """Zen hides the desk's strip but never the truth: the room's floating
    bar names degraded local protection and keeps the export door."""
    novel, _scene = _seed_scene()
    context, page = _open_sandboxed_app(
        browser_type, tmp_path / "zen-blocked", f"{BASE}/novels/{novel}"
    )
    try:
        frame = page.frame_locator("iframe")
        expect(frame.get_by_role("textbox", name=PROSE)).to_be_visible(timeout=30000)
        frame.get_by_role("textbox", name=PROSE).click()
        page.keyboard.press("F9")
        bar = frame.locator("header.fixed")
        expect(bar).to_contain_text(t("writing.workspace.recovery.unavailable"))
        expect(
            bar.get_by_role("button", name=t("writing.workspace.recovery.export"))
        ).to_be_visible()
        page.keyboard.press("Escape")
    finally:
        context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_zen_cleanup_notice_clears_the_fixed_bar(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """A failed local cleanup stays reachable in the zen room at narrow and
    desktop width, with and without the degraded warning: the notice and its
    retry sit clear of the fixed status bar and a real pointer click retries
    it. Prints the measured boxes for every case."""
    novel, _scene = _seed_scene()
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    try:
        page = context.pages[0]
        _open(page, novel)
        _recovery_ready(page)
        module = Path(__file__).resolve().parents[1] / "web" / "recoveryPrepare.ts"
        # The single-slash /@fs URL is the module id WorkspacePage imports:
        # the cleanup queue is module state, so the instance must be the same.
        fs_module = f"/@fs{module}"
        queue_failure = """async url => {
          window.cleanupFails = true;
          window.cleanupModule = window.cleanupModule || await import(url);
          window.cleanupModule.queueCleanup(async () => window.cleanupFails ? false : true);
        }"""
        measure_js = """([cleanupText, retryText]) => {
          const box = (el) => {
            const r = el.getBoundingClientRect();
            return {
              x: Math.round(r.x), y: Math.round(r.y),
              w: Math.round(r.width), h: Math.round(r.height),
              right: Math.round(r.right), bottom: Math.round(r.bottom),
            };
          };
          const zen = document.querySelector("[data-testid='zen-mode']");
          const all = (sel) => [...zen.querySelectorAll(sel)];
          const notice = all("[role='status']")
            .find(el => (el.textContent || "").includes(cleanupText));
          const retry = all("button")
            .find(el => (el.textContent || "").trim() === retryText);
          const header = zen.querySelector("header.fixed");
          const blockers = [...header.querySelectorAll("*")]
            .filter(el => {
              const cs = getComputedStyle(el);
              const r = el.getBoundingClientRect();
              return cs.pointerEvents !== "none" && r.width > 0 && r.height > 0;
            })
            .map(el => box(el));
          const hit = (() => {
            if (!retry) return null;
            const r = retry.getBoundingClientRect();
            const at = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return at === retry || retry.contains(at);
          })();
          return {
            notice: notice ? box(notice) : null,
            retry: retry ? box(retry) : null,
            blockers,
            hit,
            zenLocal: Boolean(zen.querySelector("[data-testid='zen-local']")),
          };
        }"""
        clear_js = """([cleanupText, retryText]) => {
          const box = (el) => el.getBoundingClientRect();
          const overlap = (a, b) =>
            !(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top);
          const zen = document.querySelector("[data-testid='zen-mode']");
          if (!zen) return false;
          const all = (sel) => [...zen.querySelectorAll(sel)];
          const notice = all("[role='status']")
            .find(el => (el.textContent || "").includes(cleanupText));
          const retry = all("button")
            .find(el => (el.textContent || "").trim() === retryText);
          const header = zen.querySelector("header.fixed");
          if (!notice || !retry || !header) return false;
          const noticeBox = box(notice);
          const retryBox = box(retry);
          const blockers = [...header.querySelectorAll("*")].filter(el => {
            const cs = getComputedStyle(el);
            const r = el.getBoundingClientRect();
            return cs.pointerEvents !== "none" && r.width > 0 && r.height > 0;
          }).map(box);
          if (blockers.some(b => overlap(noticeBox, b) || overlap(retryBox, b))) return false;
          const r = retryBox;
          const at = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
          return at === retry || retry.contains(at);
        }"""
        cleanup_text = t("writing.workspace.recovery.cleanup")
        retry_text = t("writing.workspace.recovery.retry")
        switched_off = False

        def switch_off() -> None:
            reader = context.new_page()
            try:
                reader.goto(f"{BASE}/recovery/")
                switch = reader.locator("input[role='switch']")
                expect(switch).to_be_visible(timeout=15000)
                switch.click()
                reader.get_by_role(
                    "button", name=t("writing.workspace.recovery.confirmDisable")
                ).click()
                expect(reader.locator(".reader__confirm")).to_be_hidden()
            finally:
                reader.close()

        for width, height, degraded in [
            (1280, 900, False),
            (360, 780, False),
            (1280, 900, True),
            (360, 780, True),
        ]:
            page.set_viewport_size({"width": width, "height": height})
            if degraded and not switched_off:
                switch_off()
                switched_off = True
            page.evaluate(queue_failure, fs_module)
            expect(page.get_by_role("status").filter(has_text=cleanup_text).first).to_be_visible()
            page.keyboard.press("F9")
            zen = page.get_by_test_id("zen-mode")
            expect(zen).to_be_visible()
            expect(zen.get_by_text(cleanup_text)).to_be_visible()
            if degraded:
                expect(zen.get_by_test_id("zen-local")).to_contain_text(
                    t("writing.workspace.recovery.switchedOff")
                )
            # A wrapping header resizes after its observer's frame: wait for
            # the settled layout before measuring and clicking.
            page.wait_for_function(clear_js, arg=[cleanup_text, retry_text])
            measured = page.evaluate(measure_js, [cleanup_text, retry_text])
            print(
                f"ZEN NOTICE {width}x{height} degraded={degraded}: "
                + json.dumps(measured, sort_keys=True)
            )
            assert measured["notice"] is not None and measured["retry"] is not None, measured
            for key in ("notice", "retry"):
                a = measured[key]
                for b in measured["blockers"]:
                    overlap = not (
                        a["right"] <= b["x"]
                        or b["right"] <= a["x"]
                        or a["bottom"] <= b["y"]
                        or b["bottom"] <= a["y"]
                    )
                    assert not overlap, (
                        f"{key} {a} overlapped by header control {b} "
                        f"at {width}x{height} degraded={degraded}"
                    )
            assert measured["hit"] is True, measured
            page.evaluate("() => { window.cleanupFails = false; }")
            zen.get_by_role("button", name=retry_text).click()
            expect(zen.get_by_text(cleanup_text)).to_have_count(0)
            page.keyboard.press("Escape")
            expect(page.get_by_test_id("zen-mode")).to_have_count(0)
    finally:
        context.close()


def test_recovery_names_full_storage_and_keeps_the_text(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """With the origin's real quota bounded through the browser's own CDP
    quota override and packed by real IndexedDB writes until a genuine
    QuotaExceededError refuses one, a real online event re-runs the reader's
    readiness probe: the strip names the limit, the prose keeps every word
    and the export door hands out the exact UTF-8 bytes. A platform that
    failed to refuse would fail the node — no packing budget, no skip."""
    novel, _scene = _seed_scene()
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    cdp: CDPSession | None = None
    try:
        page = context.pages[0]
        # A bounded, reachable browser quota for this origin, named before
        # the app ever touches storage (Chromium applies the override to an
        # origin whose storage state is not yet initialised): the real
        # storage engine enforces it, the test only names its size.
        cdp = context.new_cdp_session(page)
        cdp.send(  # pyright: ignore[reportUnknownMemberType]
            "Storage.overrideQuotaForOrigin", {"origin": BASE, "quotaSize": 12 * 1024 * 1024}
        )
        _open(page, novel)
        _recovery_ready(page)
        page.get_by_role("textbox", name=PROSE).click()
        text = "Der Text bleibt trotz vollem Speicher."
        page.keyboard.insert_text(text)
        filled = page.evaluate(
            """async () => {
              const request = indexedDB.open('narrare-quota-probe', 1);
              request.onupgradeneeded = () => request.result.createObjectStore('blobs');
              const db = await new Promise((resolve, reject) => {
                request.onsuccess = () => resolve(request.result);
                request.onerror = () => reject(request.error);
              });
              const put = (key, bytes) => new Promise((resolve, reject) => {
                const tx = db.transaction('blobs', 'readwrite');
                // The bytes go into IndexedDB directly: Chromium stores
                // Blob bodies outside the origin quota, plain arrays count.
                tx.objectStore('blobs').put(bytes, key);
                tx.oncomplete = () => resolve();
                tx.onabort = () => reject(tx.error || new Error('aborted'));
              });
              const piece = (size) => {
                const chunk = new Uint8Array(size);
                for (let o = 0; o < chunk.length; o += 65536) {
                  crypto.getRandomValues(chunk.subarray(o, Math.min(o + 65536, chunk.length)));
                }
                return chunk;
              };
              // Pack from large chunks down to tiny records until even a
              // small write is refused: the quota is then exhausted for the
              // reader's own storage probe too.
              const phases = [[1048576, 32], [65536, 64], [4096, 64], [256, 256], [16, 512]];
              let spent = 0;
              let last = null;
              try {
                for (let p = 0; p < phases.length; p++) {
                  const [size, count] = phases[p];
                  for (let i = 0; i < count; i++) {
                    try {
                      await put('c-' + p + '-' + i, piece(size));
                      spent += size;
                    } catch (error) {
                      last = String((error && error.name) || error);
                      if (p === phases.length - 1) return { refused: true, name: last, spent };
                      break;
                    }
                  }
                }
                return { refused: last !== null, name: last, spent };
              } finally {
                try { db.close(); } catch {}
              }
            }""",
        )
        assert filled.get("refused") is True, {
            "error": "the bounded quota never refused a real write",
            "result": filled,
        }
        assert filled.get("name") == "QuotaExceededError", filled
        # A real supported event re-runs the reader's readiness probe: the
        # online event (offline then online) reaches useReader's refresh.
        context.set_offline(True)
        context.set_offline(False)
        strip = page.locator("div[role='status']")
        expect(strip).to_contain_text(t("writing.workspace.recovery.limit"), timeout=20000)
        expect(page.get_by_role("textbox", name=PROSE)).to_contain_text(text)
        with page.expect_download() as download:
            page.get_by_role("button", name=t("writing.workspace.recovery.export")).click()
        assert download.value.path().read_bytes() == text.encode("utf-8")
    finally:
        if cdp is not None:
            with suppress(Exception):
                cdp.detach()
        context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_recovery_covers_typing_while_the_save_hangs(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """While the PUT hangs, the capture stores the typed text, and the
    response, whenever it lands, covers exactly the saved generation and
    nothing newer."""
    novel, scene = _seed_scene()
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    module = Path(__file__).resolve().parents[1] / "web" / "draftStore.ts"
    page.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")

    def call(name: str, *args: object) -> Any:
        return page.evaluate("([name, args]) => window.store[name](...args)", [name, args])

    held: list[Route] = []
    released = [False]

    def gate(route: Route) -> None:
        if route.request.method == "PUT" and not released[0]:
            held.append(route)
        else:
            route.continue_()

    page.route("**/api/writing/scenes/*", gate)
    page.get_by_role("textbox", name=PROSE).click()
    page.keyboard.insert_text("Der hängende Anfang.")
    deadline = time.monotonic() + 10
    while not held and time.monotonic() < deadline:
        page.wait_for_timeout(100)
    assert held, "the save never went out"
    # Type while the answer is owed. Wait for the capture's debounce and
    # local write to land rather than timing its 500 ms bound on a loaded CI
    # runner; the unit test pins the bound.
    page.keyboard.insert_text(" Und der Nachsatz.")
    rows = page.evaluate(
        """async () => {
            const deadline = performance.now() + 10000;
            while (performance.now() < deadline) {
                const rows = await window.store.listDrafts();
                if (rows.length > 0
                    && rows[0].text === "Der hängende Anfang. Und der Nachsatz.") {
                    return rows;
                }
                await new Promise(resolve => requestAnimationFrame(resolve));
            }
            return await window.store.listDrafts();
        }"""
    )
    assert rows and rows[0]["text"] == "Der hängende Anfang. Und der Nachsatz.", rows
    # Release only the held prefix save: the saved prefix lands on the
    # server, its acknowledgement retires exactly that generation, and the
    # newer local text survives it. The gate keeps holding the suffix's own
    # save, which the flush loop fires as soon as the first ack lands —
    # letting it through here would retire the draft before the assertion
    # below can observe it survived.
    held[0].continue_()
    await_stored_body(scene, "Der hängende Anfang.")
    rows = call("listDrafts")
    assert rows and rows[0]["text"] == "Der hängende Anfang. Und der Nachsatz.", rows
    # The suffix's own save fires now that the wire is free, lands, and the
    # chain of acknowledgements retires every local copy.
    released[0] = True
    for route in held[1:]:
        route.continue_()
    deadline = time.monotonic() + 10
    while call("listDrafts") and time.monotonic() < deadline:
        page.wait_for_timeout(200)
    assert call("listDrafts") == []
    await_stored_body(scene, "Der hängende Anfang. Und der Nachsatz.")
    context.close()


def test_recovery_apply_meets_a_real_server_conflict(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """Between compare and apply the server really moves — a real PUT over
    httpx, no route theatre. The refused half: the apply carries the
    compare's fresh expected_version, the real server answers the real 409,
    nothing is overwritten and both texts stay reachable. The landed half:
    on the explicit second choice the apply carries the fresh compare's
    revision, the draft's whole text reaches the scene, the card is
    consumed and the list names its empty state."""
    novel, scene = _seed_scene(body="Die gespeicherte Fassung.")
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    page.get_by_role("textbox", name=PROSE).click()
    page.keyboard.press("End")
    context.set_offline(True)
    page.keyboard.insert_text("Der verlorene Entwurf.")
    page.wait_for_timeout(700)
    _kill(page)
    context.close()
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    try:
        reader = context.pages[0]
        reader.goto(f"{BASE}/recovery/")
        card = reader.locator("article")
        expect(card).to_have_count(1)
        card.get_by_role("button", name="Mit dem Server vergleichen").click()
        expect(card.locator(".draft__diff")).to_contain_text("Die gespeicherte Fassung.")
        # The apply's body is observed and passed through to the real
        # server — the 409 comes from the server, not from a stub. The
        # recovery apply is its own POST route, never the ordinary PUT.
        bodies: list[dict[str, Any]] = []
        apply_urls: list[str] = []

        def spy(route: Route) -> None:
            if route.request.method == "POST" and route.request.url.endswith("/recovery-apply"):
                bodies.append(json.loads(route.request.post_data or "{}"))
                apply_urls.append(route.request.url)
            route.continue_()

        reader.route("**/api/writing/scenes/**", spy)
        with api_client() as api:
            moved = api.put(
                f"/api/writing/scenes/{scene}", json={"body": "Der Server wurde inzwischen bewegt."}
            )
            moved.raise_for_status()
        card.get_by_role("button", name="Übernehmen").click()
        expect(reader.locator("#reader-note")).to_contain_text(
            "Der Server hat die Übernahme abgelehnt"
        )
        assert bodies and bodies[0].get("expected_version"), bodies
        assert "preserve_replaced" not in bodies[0], bodies
        assert apply_urls[0].endswith("/recovery-apply"), apply_urls
        assert _stored_body(scene) == "Der Server wurde inzwischen bewegt."
        expect(card).to_have_count(1)
        # Both texts stay reachable: the compare again shows the moved
        # server copy and the kept draft side by side.
        card.get_by_role("button", name="Mit dem Server vergleichen").click()
        expect(card.locator(".draft__diff")).to_contain_text("Der Server wurde inzwischen bewegt.")
        expect(card.locator(".draft__diff")).to_contain_text("Der verlorene Entwurf.")
        # The explicit second choice: the apply carries the fresh compare's
        # revision and lands. The landing waits on the reader itself — the
        # card is consumed only after the server accepted the write, and the
        # expect keeps Playwright pumping so the pass-through spy route
        # forwards the PUT (a bare httpx poll alone would starve it).
        card.get_by_role("button", name="Übernehmen").click()
        expect(card).to_have_count(0)
        # The applied body is the draft's whole text — the editor's saved
        # prefix followed by the typed sentence, the reader never merges.
        assert bodies[1].get("expected_version"), bodies
        assert bodies[1].get("body") == "Die gespeicherte Fassung.Der verlorene Entwurf.", bodies
        await_stored_body(scene, "Die gespeicherte Fassung.Der verlorene Entwurf.")
        expect(reader.locator("#reader-list")).to_contain_text(
            t("writing.workspace.recovery.readerEmpty")
        )
    finally:
        context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_the_protection_switch_round_trips(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """Off purges and fences, on re-arms: the editor follows the reader's
    switch, a fresh edit is captured again, and the old writer stays
    fenced across the cycle."""
    novel, scene = _seed_scene()
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    module = Path(__file__).resolve().parents[1] / "web" / "draftStore.ts"
    page.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")

    def call(tab: Page, name: str, *args: object) -> Any:
        return tab.evaluate("([name, args]) => window.store[name](...args)", [name, args])

    session = call(page, "openDraftSession", novel, scene)
    first = dict(session, sequence=1, text="Erste Runde.", baseRevision="rev", capturedAt=1)
    assert call(page, "writeDraft", first)
    # The reader's switch, OFF: confirmation, purge — and the editor names
    # the switched-off state instead of a broken store.
    reader = context.new_page()
    reader.goto(f"{BASE}/recovery/")
    card = reader.locator("article")
    expect(card).to_have_count(1)
    switch = reader.get_by_role("switch", name=t("writing.workspace.recovery.policy"))
    switch.click()
    dialog = reader.locator("[role='alertdialog']")
    dialog.get_by_role("button", name=t("writing.workspace.recovery.confirmDisable")).click()
    expect(card).to_have_count(0)
    strip = page.locator("div[role='status']")
    expect(strip).to_contain_text(t("writing.workspace.recovery.switchedOff"), timeout=15000)
    # The old writer is fenced: no write under the pre-off session.
    assert (
        call(
            page,
            "writeDraft",
            dict(
                session, sequence=2, text="Nach dem Ausschalten.", baseRevision="rev", capturedAt=2
            ),
        )
        is False
    )
    # ON again through the reader's own door — no confirmation for on. Wait
    # for the storage transaction and announcement to settle, and for the
    # editor to follow the re-enabled policy before editing.
    switch.click()
    expect(switch).to_be_checked()
    expect(switch).to_be_enabled()
    expect(strip).to_have_count(0)

    # The editor re-opens its capture: a fresh edit is captured again,
    # under a NEW session identity — the old writer stays fenced even
    # across the cycle. The recovery assertion needs that capture to
    # survive: abort the editor's autosave PUT so a landed save cannot
    # acknowledge the draft away while the reader reloads it.
    def block_scene_save(route: Route) -> None:
        if route.request.method == "PUT":
            route.abort()
        else:
            route.continue_()

    page.route("**/api/writing/scenes/*", block_scene_save)
    page.get_by_role("textbox", name=PROSE).click()
    page.keyboard.insert_text("Zweite Runde.")
    rows = page.evaluate(
        """async (oldSessionId) => {
            const deadline = performance.now() + 10000;
            while (performance.now() < deadline) {
                const rows = await window.store.listDrafts();
                if (rows.length > 0
                    && rows[0].text.endsWith("Zweite Runde.")
                    && rows[0].sessionId !== oldSessionId) return rows;
                await new Promise(resolve => requestAnimationFrame(resolve));
            }
            return await window.store.listDrafts();
        }""",
        session["sessionId"],
    )
    assert rows and rows[0]["text"].endswith("Zweite Runde."), rows
    assert rows[0]["sessionId"] != session["sessionId"], rows
    assert (
        call(
            page,
            "writeDraft",
            dict(session, sequence=2, text="Alte Feder.", baseRevision="rev", capturedAt=3),
        )
        is False
    )
    reader.reload()
    expect(reader.locator("article")).to_have_count(1)
    context.close()


def test_the_reader_follows_the_stored_language(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """The reader speaks the language the editor stored for this profile:
    en and fr render their own catalogs, not a fixed German copy."""
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    reader = context.pages[0]
    reader.goto(f"{BASE}/recovery/")
    for code, title, intro_text, empty in [
        (
            "en",
            "Rescue drafts — no server needed",
            "Only in this browser profile. Comparing requires a connection.",
            "No drafts on this device.",
        ),
        (
            "fr",
            "Sauver les brouillons — sans serveur",
            "Uniquement dans ce profil de navigateur. La comparaison nécessite une connexion.",
            "Aucun brouillon sur cet appareil.",
        ),
    ]:
        reader.evaluate("key => localStorage.setItem('writing-reader-language', key)", code)
        reader.reload()
        heading = reader.locator("#reader-heading")
        expect(heading).to_have_text(title)
        assert reader.evaluate("document.documentElement.lang") == code
        assert (reader.locator("#reader-intro").text_content() or "").strip() == intro_text
        # The heading paints synchronously at boot; the list renders only
        # after the store read and the policy read: wait for it to settle
        # on the localized empty text instead of reading it synchronously.
        expect(reader.locator("#reader-list")).to_have_text(empty)
    context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_a_pending_live_edit_holds_the_reader_apply_until_the_editor_saves(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """The pending-edit precondition across tabs, real browser: a live
    editor holding an unsaved edit (its PUT delayed on the wire) holds the
    per-scene Web Lock; the reader's apply on that scene refuses with the
    pending-edit note and sends nothing; once the editor's save lands the
    lock is released and a fresh comparison and the apply succeed."""
    novel, scene = _seed_scene(body="Die gespeicherte Fassung.")
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    try:
        editor = context.pages[0]
        _open(editor, novel)
        _recovery_ready(editor)
        editor.get_by_role("textbox", name=PROSE).click()
        editor.keyboard.press("End")
        context.set_offline(True)
        editor.keyboard.insert_text("Der alte Entwurf.")
        editor.wait_for_timeout(700)
        _kill(editor)
        context.close()

        context = browser_type.launch_persistent_context(profile, locale="de-DE")
        editor = context.pages[0]
        _open(editor, novel)
        _recovery_ready(editor)
        reader = context.new_page()
        reader.goto(f"{BASE}/recovery/")
        card = reader.locator("article")
        expect(card).to_have_count(1)

        held: list[Route] = []

        def gate(route: Route) -> None:
            if route.request.method == "PUT":
                held.append(route)
            else:
                route.continue_()

        editor.route("**/api/writing/scenes/*", gate)
        editor.get_by_role("textbox", name=PROSE).click()
        editor.keyboard.press("End")
        editor.keyboard.insert_text(" Der gehaltene Satz.")
        deadline = time.monotonic() + 15
        while not held and time.monotonic() < deadline:
            editor.wait_for_timeout(100)
        assert held, "the editor's save never reached the wire"

        posts: list[str] = []

        def watch(route: Route) -> None:
            if route.request.method == "POST":
                posts.append(route.request.url)
            route.continue_()

        reader.route("**/api/writing/scenes/**", watch)
        card.get_by_role("button", name="Mit dem Server vergleichen").click()
        expect(card.locator(".draft__diff")).to_contain_text("Die gespeicherte Fassung.")
        card.get_by_role("button", name="Übernehmen").click()
        expect(reader.locator("#reader-note")).to_contain_text(
            "Eine ungesicherte Bearbeitung ist noch offen"
        )
        assert posts == [], posts
        expect(card).to_have_count(1)

        # The held save lands: the editor's pending edit clears and its lock
        # is released; a fresh comparison and the apply now succeed.
        held[0].continue_()
        await_stored_body(scene, "Die gespeicherte Fassung. Der gehaltene Satz.")
        editor.wait_for_timeout(300)
        card.get_by_role("button", name="Mit dem Server vergleichen").click()
        expect(card.locator(".draft__diff")).to_contain_text("Der gehaltene Satz.")
        card.get_by_role("button", name="Übernehmen").click()
        expect(card).to_have_count(0)
        assert posts and posts[0].endswith("/recovery-apply"), posts
        await_stored_body(scene, "Die gespeicherte Fassung.Der alte Entwurf.")
    finally:
        context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_recovery_apply_names_a_failed_cleanup(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """When the apply's local cleanup refuses after the landed server
    write, the reader names THAT failure — never „identical text" — and
    refreshes the cards from the store's truth for a fresh selection."""
    novel, scene = _seed_scene(body="Die gespeicherte Fassung.")
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    module = Path(__file__).resolve().parents[1] / "web" / "draftStore.ts"
    page.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")

    def call(name: str, *args: object) -> Any:
        return page.evaluate("([name, args]) => window.store[name](...args)", [name, args])

    one = call("openDraftSession", novel, scene)
    two = call("openDraftSession", novel, scene)
    for session, at in ((one, 1), (two, 2)):
        assert call(
            "writeDraft",
            dict(session, sequence=1, text="Geteilter Text.", baseRevision="rev", capturedAt=at),
        )
    reader = context.new_page()
    reader.goto(f"{BASE}/recovery/")
    card = reader.locator("article")
    expect(card).to_have_count(1)
    expect(card.locator(".draft__sessions")).to_contain_text("2")
    card.get_by_role("button", name="Mit dem Server vergleichen").click()
    expect(card.locator(".draft__diff")).to_contain_text("Die gespeicherte Fassung.")

    held: list[Route] = []

    def gate(route: Route) -> None:
        if route.request.method == "POST" and route.request.url.endswith("/recovery-apply"):
            held.append(route)
        else:
            route.continue_()

    reader.route("**/api/writing/scenes/**", gate)
    card.get_by_role("button", name="Übernehmen").click()
    deadline = time.monotonic() + 10
    while not held and time.monotonic() < deadline:
        reader.wait_for_timeout(100)
    assert held, "the apply never went out"
    # While the apply waits on the wire, one stored row changes underneath
    # through the writer's own door — a newer draft the store really
    # holds, never a raw row mutation into a state the writer cannot
    # write. The guarded cleanup will refuse — the landed write stays,
    # the store keeps both rows, and the reader must NAME that, not
    # „identical“.
    assert call("writeDraft", dict(one, sequence=2, text="Der Zwischenstand.", capturedAt=2))
    held[0].continue_()
    # The apply's wire contract: the recovery apply is its own POST route —
    # no preserve_replaced marker on an ordinary PUT — and the replaced text
    # keeps its version in the write's own transaction server-side.
    assert held[0].request.url.endswith("/recovery-apply"), held[0].request.url
    apply_body = json.loads(held[0].request.post_data or "{}")
    assert "preserve_replaced" not in apply_body, apply_body
    expect(reader.locator("#reader-note")).to_contain_text("das lokale Aufräumen scheiterte")
    # The cards refreshed from the store's truth: the changed row is its
    # own card now, both texts remain reviewable.
    expect(reader.locator("article")).to_have_count(2)
    # The failure re-render never strands keyboard focus on <body>: the
    # reader moves it to the refreshed selection's first text.
    assert reader.evaluate("document.activeElement && document.activeElement.tagName") == "PRE"
    assert _stored_body(scene) == "Geteilter Text."
    # The landed apply preserved the replaced server text: the history,
    # read through the real API, holds exactly one manual row and its
    # stored text is the text the apply replaced.
    with api_client() as client:
        history = client.get(f"/api/writing/scenes/{scene}/versions")
        history.raise_for_status()
        rows = history.json()
    assert [row["kind"] for row in rows] == ["manual"]
    with api_client() as client:
        preserved = client.get(f"/api/writing/scenes/{scene}/versions/{rows[0]['id']}")
        preserved.raise_for_status()
    assert preserved.json()["text"] == "Die gespeicherte Fassung."
    context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_a_stale_reader_never_applies_a_discarded_draft(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """After another reader discards the card's drafts, this reader's
    guarded apply is refused with the refresh note — the watermark alone
    cannot vouch for a selection whose rows are already gone."""
    novel, scene = _seed_scene(body="Die gespeicherte Fassung.")
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    module = Path(__file__).resolve().parents[1] / "web" / "draftStore.ts"
    page.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")

    def call(name: str, *args: object) -> Any:
        return page.evaluate("([name, args]) => window.store[name](...args)", [name, args])

    session = call("openDraftSession", novel, scene)
    assert call(
        "writeDraft",
        dict(session, sequence=1, text="Der geteilte Entwurf.", baseRevision="rev", capturedAt=1),
    )
    reader_a = context.new_page()
    reader_a.goto(f"{BASE}/recovery/")
    reader_b = context.new_page()
    reader_b.goto(f"{BASE}/recovery/")
    for reader in (reader_a, reader_b):
        expect(reader.locator("article")).to_have_count(1)
    # Reader A discards; reader B's card is now stale.
    reader_a.get_by_role("button", name="Verwerfen").click()
    expect(reader_a.locator("#reader-list")).to_contain_text("Keine Entwürfe")
    card_b = reader_b.locator("article")
    card_b.get_by_role("button", name="Mit dem Server vergleichen").click()
    expect(card_b.locator(".draft__diff")).to_contain_text("Die gespeicherte Fassung.")
    card_b.get_by_role("button", name="Übernehmen").click()
    # The refusal names the drift and re-reads the store's truth: the
    # removed draft's stale card is replaced by the empty list, and a fresh
    # comparison (not the stale card) is required before applying.
    expect(reader_b.locator("#reader-note")).to_contain_text("Bitte neu auswählen")
    assert _stored_body(scene) == "Die gespeicherte Fassung."
    expect(reader_b.locator("article")).to_have_count(0)
    expect(reader_b.locator("#reader-list")).to_contain_text(
        t("writing.workspace.recovery.readerEmpty")
    )
    context.close()


@pytest.mark.skipif(ATTACH, reason=ATTACH_SKIP_DRAFT_STORE)
def test_a_stale_reader_names_an_already_removed_draft(
    browser_type: BrowserType, installed: Stack, tmp_path: Path
) -> None:
    """After another reader discarded the card's drafts, this reader's
    discard door is refused — the already-removed note names the removal
    that already happened, the refresh drops the stale card and focus
    lands on the heading, never stranded on the removed button."""
    novel, scene = _seed_scene(body="Die gespeicherte Fassung.")
    profile = tmp_path / "profile"
    context = browser_type.launch_persistent_context(profile, locale="de-DE")
    page = context.pages[0]
    _open(page, novel)
    _recovery_ready(page)
    module = Path(__file__).resolve().parents[1] / "web" / "draftStore.ts"
    page.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")

    def call(name: str, *args: object) -> Any:
        return page.evaluate("([name, args]) => window.store[name](...args)", [name, args])

    session = call("openDraftSession", novel, scene)
    assert call(
        "writeDraft",
        dict(session, sequence=1, text="Der geteilte Entwurf.", baseRevision="rev", capturedAt=1),
    )
    reader_a = context.new_page()
    reader_a.goto(f"{BASE}/recovery/")
    reader_b = context.new_page()
    reader_b.goto(f"{BASE}/recovery/")
    for reader in (reader_a, reader_b):
        expect(reader.locator("article")).to_have_count(1)
    # Reader A discards; reader B's card is stale before its own door.
    reader_a.get_by_role("button", name="Verwerfen").click()
    expect(reader_a.locator("#reader-list")).to_contain_text("Keine Entwürfe")
    # Reader B's discard meets the store's refusal: every selected row is
    # already gone, so the note names the removal that happened — not a
    # failed discard — and the refresh re-renders the store's truth.
    reader_b.get_by_role("button", name="Verwerfen").click()
    expect(reader_b.locator("#reader-note")).to_contain_text("Entwurf bereits entfernt")
    expect(reader_b.locator("article")).to_have_count(0)
    # The empty list hands focus to the heading — nothing is stranded on
    # the removed button.
    expect(reader_b.locator("#reader-heading")).to_be_focused()
    context.close()
