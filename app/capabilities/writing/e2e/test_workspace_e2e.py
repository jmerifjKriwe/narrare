"""The workspace reads the real stack (W4 Task 11): browser, API, Postgres.

Every test opens on a freshly installed instance (``e2e/conftest.py``) and
seeds exactly the population it asserts on through the writing API. The
read-only workspace renders the rows' own facts — the scene tree with its
tabular word counts, the last-edited active scene, the written-out scene
header, the daily ring from the activity aggregate, the tension card's
stage label from planning's storyboard, the dock's real cover miniature —
and every door the further build-out has not reached stays disabled with
its note (the CRUD doors went live in Task 13 — their own suite drives
them). The shelf hero's door resumes the last-edited scene and names
chapter + scene honestly (gap row 3); the empty book and empty chapter
answer per the states sheet; a deleted book degrades to the shelf with the
note; the dark face clears the same axe WCAG A/AA floor the shelf rides.
"""

import math
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import Page, Response, Route, expect

from app.capabilities.writing.e2e.helpers import (
    DATABASE,
    chapter_ids,
    create_chapter,
    create_novel,
    patch_novel,
    patch_scene,
    scene_ids,
    set_daily_goal,
    set_locale,
    set_theme,
    word_body,
    write_scene,
)
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows
from app.kernel.testing.fixtures import api_client
from app.kernel.testing.stack import ATTACH, WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

KLANG = "Der Klang des Eises"
KLANG_GENRE = "Mystery & Noir"
AUTHOR = "H. Calder"
SHELF_TITLE = t("writing.shelf.title")
EMPTY_BOOK_TITLE = t("writing.workspace.emptyBook.editorTitle")
EMPTY_CHAPTER_TITLE = t("writing.workspace.emptyChapter.title")
DELETED_NOTE = t("writing.shelf.deletedElsewhere")


def _seed_klang() -> dict[str, object]:
    """The draft's populated book, on real rows: two chapters, three scenes
    (342 + 1.090 + 423 words — the last-created scene is chapter 1's second,
    so the last-edited rule opens the workspace on „Das Signal im
    Permafrost"), the book's author and target, the atelier's daily goal."""
    novel = create_novel(KLANG, genre=KLANG_GENRE, target_words=85000)
    patch_novel(str(novel["id"]), author=AUTHOR)
    chapter1 = create_chapter(str(novel["id"]), "Der erste Schnee")
    chapter2 = create_chapter(str(novel["id"]), "Nevada Echoes")
    write_scene(str(chapter1["id"]), word_body(342), title="An Bord der Vanguard")
    write_scene(str(chapter2["id"]), word_body(1090), title="Sub-Basement")
    write_scene(
        str(chapter1["id"]),
        word_body(423),
        title="Das Signal im Permafrost",
        setting="Forschungsstation 7",
        story_time="27. Oktober 2094, 03:14 UTC",
    )
    set_daily_goal(2000)
    return novel


def _is_activity_response(response: Response) -> bool:
    """The daily aggregate's one read: the ring's and banner's source."""
    return response.request.method == "GET" and response.url.split("?", 1)[0].endswith(
        "/api/writing/activity"
    )


def _activity_payload(response: Response) -> dict[str, Any]:
    assert response.status == 200, f"activity answered {response.status}"
    activity: dict[str, Any] = response.json()
    return activity


def _grouped(value: int) -> str:
    """The UI's German grouped integer (Intl de-AT in formatNumber)."""
    return f"{value:,}".replace(",", ".")


def _expected_ring(activity: dict[str, Any]) -> tuple[str, str, str]:
    """The ring's visible texts from the aggregate the page received: the
    today/goal pair, the floored clamped percent and the remaining/met line.
    Mirrors DailyRing + progress() so a UTC-midnight crossing between seed
    and read reads the server's zero day without failing the assertion."""
    today = int(activity["today_words"])
    goal = activity["daily_goal_words"]
    today_text = _grouped(today)
    if goal is None:
        pair = today_text + t("writing.workspace.ring.todaySuffix")
        percent = "—"
        note = t("writing.workspace.ring.noGoal")
        return pair, percent, note
    goal_value = int(goal)
    pair = f"{today_text} / {_grouped(goal_value)} W."
    percent = f"{math.floor(min(100, max(0, today / goal_value * 100)))} %"
    if activity["goal_met"]:
        note = t("writing.workspace.ring.met")
    else:
        remaining = _grouped(int(activity["goal_remaining"]))
        note = f"Noch {remaining} Wörter bis zum Etappenziel"
    return pair, percent, note


def _goto_workspace(page: Page, novel_id: str) -> dict[str, Any]:
    with page.expect_response(_is_activity_response) as answer:
        page.goto(f"{BASE}/novels/{novel_id}")
    activity = _activity_payload(answer.value)
    # The ready-state surface, not any h1 — the loading skeleton carries an
    # sr-only heading Playwright counts as visible (a 1x1 box).
    expect(
        page.get_by_test_id("explorer-tree").or_(page.get_by_test_id("explorer-empty-book"))
    ).to_be_visible()
    return activity


def test_the_prose_carries_the_manuscripts_language(page: Page, installed: Stack) -> None:
    novel = _seed_klang()
    patch_novel(str(novel["id"]), language="ja")
    _goto_workspace(page, str(novel["id"]))
    expect(page.locator(".ProseMirror")).to_have_attribute("lang", "ja")


def test_the_workspace_reads_the_seeded_book(page: Page, installed: Stack) -> None:
    """The three columns on the rows' own data, the chrome's book face, the
    hero door's resume — and every unbuilt door honestly disabled."""
    novel = _seed_klang()
    novel_id = str(novel["id"])

    # The shelf hero's door names the last-edited chapter + scene (row 3).
    # The shelf's aggregate read is cached under ["activity", {days: 30}]
    # (staleTime 30 s) and the workspace ring reads the same cache, so this
    # load's response is what the ring shows after the door click.
    with page.expect_response(_is_activity_response) as answer:
        page.goto(BASE + "/")
    activity = _activity_payload(answer.value)
    door = page.get_by_role("link", name="Weiterschreiben — Kapitel 1 · Szene 2")
    expect(door).to_have_attribute("href", f"/novels/{novel_id}")
    door.click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}")

    # The editor opens on the last-edited scene — the draft's anatomy, the
    # row's own figures: written-out eyebrow, overline, running head, prose,
    # foot. No folio, no page count (row 9).
    expect(page.get_by_role("heading", name="Das Signal im Permafrost", exact=True)).to_be_visible()
    expect(page.get_by_text("Kapitel Eins · Szene Zwei")).to_be_visible()
    expect(page.get_by_text("Forschungsstation 7 · 27. Oktober 2094, 03:14 UTC")).to_be_visible()
    expect(page.get_by_text(f"{KLANG} — {AUTHOR}")).to_be_visible()
    expect(page.get_by_text("423 Wörter im Gesamtabschnitt")).to_be_visible()
    expect(page.get_by_text(t("writing.workspace.foot.saved"))).to_be_visible()
    expect(page.get_by_test_id("workspace-ribbon").get_by_text("K1-S2")).to_be_visible()
    expect(page.get_by_text(re.compile("Seite .* von"))).to_have_count(0)

    # The tree: chapters and scenes in position order, tabular counts, the
    # active marker on the last-edited scene, neutral dots elsewhere (#873).
    expect(page.get_by_text("Kapitel 1 — Der erste Schnee")).to_be_visible()
    expect(page.get_by_text("Kapitel 2 — Nevada Echoes")).to_be_visible()
    expect(page.get_by_text("Szene 1 · An Bord der Vanguard")).to_be_visible()
    expect(page.get_by_text("Szene 1 · Sub-Basement")).to_be_visible()
    expect(page.get_by_text("765 W.")).to_be_visible()
    expect(page.get_by_text("Gesamt: 1.855 W.")).to_be_visible()
    active = page.get_by_role("button", name=re.compile("Szene 2 · Das Signal im Permafrost"))
    expect(active).to_have_attribute("aria-current", "true")

    # The ring reads the aggregate the page received (1.855 today over the
    # 2.000 goal when the day did not turn between seed and read), the
    # tension card the storyboard's own stage label (chapter 1 sits at the
    # three-act structure's setup — „Exposition"), the codes the rows' own.
    ring = page.get_by_test_id("explorer-ring")
    pair, percent, note = _expected_ring(activity)
    expect(ring.get_by_text(pair)).to_be_visible()
    expect(ring.get_by_text(percent)).to_be_visible()
    expect(ring.get_by_text(note)).to_be_visible()
    expect(page.get_by_text(t("storyboard.stage.setup"))).to_be_visible()
    expect(page.get_by_text("K1-S1")).to_be_visible()
    expect(page.get_by_text("K2-S1")).to_be_visible()

    # The dock's one real card: the cover miniature, target, count, progress.
    expect(page.get_by_text("2 % Gesamt")).to_be_visible()
    expect(page.get_by_text(t("writing.workspace.dock.target"))).to_be_visible()
    expect(page.get_by_text("85.000 W.")).to_be_visible()
    expect(page.get_by_text("Erfasst: 1.855 Wörter")).to_be_visible()
    # The knowledge interims retired (W5 #866/#867): the finding card and
    # the entity spotlight are gone — the knowledge region belongs to the
    # Wissen tab's face, and a closed dock owes no placeholder promise.
    # The atmosphere stays neutral (D21, #868).
    expect(page.get_by_text("Wird mit der Wissens-Welle aktiv")).to_have_count(0)
    expect(page.get_by_text("Fokussierte Entität")).to_have_count(0)
    # The dock's own tab (the rail's disabled Wissen door is a namesake).
    expect(
        page.get_by_role("group", name=t("writing.workspace.dock.tabs")).get_by_role(
            "button", name=t("knowledge.dockTitle")
        )
    ).to_be_visible()
    expect(
        page.get_by_role("heading", name=t("writing.workspace.dock.title"), exact=True, level=2)
    ).to_be_visible()

    # Keyboard focus reaches the prompt input and lays out the same ring as
    # the bar's controls. jsdom cannot prove this computed geometry.
    prompt = page.get_by_role("textbox", name=t("writing.workspace.promptBar.inputLabel"))
    page.get_by_role("button", name=t("writing.workspace.promptBar.continue"), exact=True).focus()
    page.keyboard.press("Shift+Tab")
    expect(prompt).to_be_focused()
    expect(prompt).to_have_css("box-shadow", re.compile(r"0px 0px 0px 2px(?:,|$)"))

    # The chrome's book face: the breadcrumb names the route's book, the
    # word chip the book's own count, the rail's editor door current.
    topbar = page.locator("header")
    # The brand link keeps the atelier's name on the book face too (#1027).
    expect(topbar.get_by_role("link", name=t("shell.topbar.atelier"))).to_have_attribute(
        "href", "/"
    )
    expect(topbar.get_by_text(KLANG)).to_be_visible()
    expect(topbar.get_by_text("1.855 Wörter")).to_be_visible()
    rail = page.get_by_role("navigation", name=t("shell.nav.label"))
    expect(rail.get_by_role("link", name=t("shell.nav.editor"))).to_have_attribute(
        "aria-current", "page"
    )

    # Every unbuilt door stays disabled with its note — the ribbon's
    # export (#876) and the layout tune (#881); the ⌘J chip
    # is the live door to the chat dock (#869, no soon badge). The wiki door retired with #867
    # (W5 Task 2 — the dossier is the entity's expanded view, Tasks 3/5).
    # The CRUD doors are LIVE (Task 13) — the create suite drives them;
    # Fokus is LIVE (Task 18) — the zen suite drives it. The ribbon's
    # history door is LIVE since contract 2.4 (the version-history face).
    for name in (
        t("writing.workspace.ribbon.export"),
        t("writing.workspace.dock.layout"),
    ):
        expect(page.get_by_role("button", name=name, exact=True)).to_be_disabled()
    for name in (
        t("writing.workspace.tree.newChapter"),
        t("writing.workspace.tree.newScene"),
        t("writing.workspace.ribbon.focus"),
        t("writing.workspace.ribbon.history"),
    ):
        expect(page.get_by_role("button", name=name, exact=True)).to_be_enabled()
    expect(page.get_by_test_id("dock-soon-badge")).to_have_count(0)
    expect(
        page.get_by_role("button", name=re.compile(t("writing.workspace.dock.assistant")))
    ).to_be_enabled()

    # Selecting another scene moves the editor and the marker — read-only
    # navigation, no write.
    page.get_by_role("button", name=re.compile("Szene 1 · Sub-Basement")).click()
    expect(page.get_by_role("heading", name="Sub-Basement", exact=True)).to_be_visible()
    # The code now stands in the ribbon AND the tension label row.
    expect(page.get_by_text("K2-S1").first).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("Szene 1 · Sub-Basement"))).to_have_attribute(
        "aria-current", "true"
    )
    expect(active).not_to_have_attribute("aria-current", "true")

    assert_accessible(page)


def test_the_tree_grips_describe_the_move_hint_and_reorder_by_keyboard(
    page: Page, installed: Stack
) -> None:
    """The tree grips' positional names stand and the catalog move hint is
    each grip's linked description — never a `title` tooltip — and the
    ArrowUp/ArrowDown step persists at both levels, leaving focus on the
    moved grip with its updated name and the hint in de, en and fr."""
    novel = create_novel("Das Tastatur-Buch")
    novel_id = str(novel["id"])
    chapter1 = create_chapter(novel_id, "Erstes")
    chapter2 = create_chapter(novel_id, "Zweites")
    c1, c2 = str(chapter1["id"]), str(chapter2["id"])
    alpha = write_scene(c1, word_body(3), title="Alpha")
    beta = write_scene(c1, word_body(4), title="Beta")
    alpha_id, beta_id = str(alpha["id"]), str(beta["id"])
    _goto_workspace(page, novel_id)
    hint_de = t("writing.workspace.tree.moveHint")

    # The initial names and descriptions at both levels; no tooltip label.
    scene_grip = page.locator(f'[data-tree-grip="scene:{alpha_id}"]')
    expect(scene_grip).to_have_accessible_name("Szene 1 in Kapitel 1 verschieben")
    expect(scene_grip).to_have_accessible_description(hint_de)
    expect(scene_grip).not_to_have_attribute("title", re.compile(".+"))
    chapter_grip = page.locator(f'[data-tree-grip="chapter:{c1}"]')
    expect(chapter_grip).to_have_accessible_name("Kapitel 1 verschieben")
    expect(chapter_grip).to_have_accessible_description(hint_de)
    expect(chapter_grip).not_to_have_attribute("title", re.compile(".+"))

    # The linked description target is HTML-hidden and out of the reading
    # order; Chromium's AccName still resolves the referenced hidden node.
    hint_id = scene_grip.get_attribute("aria-describedby")
    assert hint_id
    hint_target = page.locator(f'[id="{hint_id}"]')
    expect(hint_target).to_have_count(1)
    expect(hint_target).to_have_attribute("hidden", "")
    expect(hint_target).to_be_hidden()
    expect(hint_target).to_have_text(hint_de)
    assert hint_target.evaluate("element => element.hidden") is True

    # Scene level: ArrowDown on Alpha's focused grip PUTs the whole order;
    # the same grip keeps focus, reads its new position and stays described.
    scene_grip.focus()
    expect(scene_grip).to_be_focused()
    with page.expect_response(
        lambda r: f"/api/writing/chapters/{c1}/scene-order" in r.url and r.request.method == "PUT"
    ) as moved_scenes:
        page.keyboard.press("ArrowDown")
    assert moved_scenes.value.status == 204
    assert scene_ids(c1) == [beta_id, alpha_id]
    expect(
        page.get_by_test_id(f"tree-scene-{beta_id}").get_by_text("Szene 1 · Beta")
    ).to_be_visible()
    expect(
        page.get_by_test_id(f"tree-scene-{alpha_id}").get_by_text("Szene 2 · Alpha")
    ).to_be_visible()
    moved_scene_grip = page.locator(f'[data-tree-grip="scene:{alpha_id}"]')
    expect(moved_scene_grip).to_be_focused()
    expect(moved_scene_grip).to_have_accessible_name("Szene 2 in Kapitel 1 verschieben")
    expect(moved_scene_grip).to_have_accessible_description(hint_de)
    expect(moved_scene_grip).not_to_have_attribute("title", re.compile(".+"))

    # ArrowUp on the same still-focused grip restores the scene order; focus,
    # positional name and description follow the step back.
    with page.expect_response(
        lambda r: f"/api/writing/chapters/{c1}/scene-order" in r.url and r.request.method == "PUT"
    ) as restored_scenes:
        page.keyboard.press("ArrowUp")
    assert restored_scenes.value.status == 204
    assert scene_ids(c1) == [alpha_id, beta_id]
    expect(
        page.get_by_test_id(f"tree-scene-{alpha_id}").get_by_text("Szene 1 · Alpha")
    ).to_be_visible()
    expect(
        page.get_by_test_id(f"tree-scene-{beta_id}").get_by_text("Szene 2 · Beta")
    ).to_be_visible()
    restored_scene_grip = page.locator(f'[data-tree-grip="scene:{alpha_id}"]')
    expect(restored_scene_grip).to_be_focused()
    expect(restored_scene_grip).to_have_accessible_name("Szene 1 in Kapitel 1 verschieben")
    expect(restored_scene_grip).to_have_accessible_description(hint_de)
    expect(restored_scene_grip).not_to_have_attribute("title", re.compile(".+"))

    # Chapter level: ArrowDown on Chapter 1's focused grip PUTs the rail;
    # focus stays on the same grip with its new ordinal and the hint.
    chapter_grip.focus()
    expect(chapter_grip).to_be_focused()
    with page.expect_response(
        lambda r: (
            f"/api/writing/novels/{novel_id}/chapter-order" in r.url and r.request.method == "PUT"
        )
    ) as moved_chapters:
        page.keyboard.press("ArrowDown")
    assert moved_chapters.value.status == 204
    assert chapter_ids(novel_id) == [c2, c1]
    expect(page.get_by_text("Kapitel 1 — Zweites")).to_be_visible()
    expect(page.get_by_text("Kapitel 2 — Erstes")).to_be_visible()
    moved_chapter_grip = page.locator(f'[data-tree-grip="chapter:{c1}"]')
    expect(moved_chapter_grip).to_be_focused()
    expect(moved_chapter_grip).to_have_accessible_name("Kapitel 2 verschieben")
    expect(moved_chapter_grip).to_have_accessible_description(hint_de)
    expect(moved_chapter_grip).not_to_have_attribute("title", re.compile(".+"))

    # Both arrangements are the server's rows — the reload carries them.
    page.reload()
    expect(page.get_by_test_id("explorer-tree")).to_be_visible()
    expect(page.get_by_text("Kapitel 1 — Zweites")).to_be_visible()
    expect(page.get_by_text("Kapitel 2 — Erstes")).to_be_visible()
    expect(page.get_by_test_id(f"tree-chapter-{c1}").get_by_text("Szene 1 · Alpha")).to_be_visible()
    expect(page.get_by_test_id(f"tree-chapter-{c1}").get_by_text("Szene 2 · Beta")).to_be_visible()
    assert chapter_ids(novel_id) == [c2, c1]
    assert scene_ids(c1) == [alpha_id, beta_id]

    # The linked description speaks each stored catalog separately.
    expected_names = {
        "de": ("Szene 1 in Kapitel 2 verschieben", "Kapitel 2 verschieben"),
        "en": ("Move scene 1 in chapter 2", "Move chapter 2"),
        "fr": ("Déplacer la scène 1 du chapitre 2", "Déplacer le chapitre 2"),
    }
    for locale, (scene_name, chapter_name) in expected_names.items():
        set_locale(locale)
        _goto_workspace(page, novel_id)
        scene_grip = page.locator(f'[data-tree-grip="scene:{alpha_id}"]')
        expect(scene_grip).to_have_accessible_name(scene_name)
        expect(scene_grip).to_have_accessible_description(
            t("writing.workspace.tree.moveHint", locale=locale)
        )
        expect(scene_grip).not_to_have_attribute("title", re.compile(".+"))
        chapter_grip = page.locator(f'[data-tree-grip="chapter:{c1}"]')
        expect(chapter_grip).to_have_accessible_name(chapter_name)
        expect(chapter_grip).to_have_accessible_description(
            t("writing.workspace.tree.moveHint", locale=locale)
        )
        expect(chapter_grip).not_to_have_attribute("title", re.compile(".+"))
        assert_accessible(page)
    set_locale("de")


def _create_canon_entity(novel_id: str, name: str, entity_type: str) -> dict[str, Any]:
    """One canon row through the knowledge API — the HTTP composition the
    dock face reads (the storyboard read's own precedent: no capability
    import across the e2e seam)."""
    with api_client() as client:
        response = client.post(
            "/api/knowledge/entities",
            json={"novel_id": novel_id, "name": name, "type": entity_type, "content": ""},
        )
    response.raise_for_status()
    entity: dict[str, Any] = response.json()
    return entity


def _link_canon(entity_id: str, to_entity_id: str, relation_type: str) -> None:
    """One directed edge through the entity's own relations door."""
    with api_client() as client:
        response = client.post(
            f"/api/knowledge/entities/{entity_id}/relations",
            json={"to_entity_id": to_entity_id, "relation_type": relation_type},
        )
    response.raise_for_status()


def _seed_document(title: str, text: str) -> dict[str, Any]:
    """One library document through the knowledge API multipart door —
    the same file field the sources page picker sends."""
    with api_client() as client:
        response = client.post(
            "/api/knowledge/documents",
            files={"file": (title, text.encode("utf-8"), "text/plain")},
        )
    response.raise_for_status()
    document: dict[str, Any] = response.json()
    return document


def test_the_lore_graph_tab_centres_the_entity_and_opens_the_graph(
    page: Page, installed: Stack
) -> None:
    """#870: the inspector's second tab — the shared scene-context line over
    the tabs, the mini-graph centred on the first entity with its real
    neighbour chipped, a real passage attach/detach flow in the context
    sources card over the standing slots, and "Graph öffnen" landing on
    the graph page with the centre selected."""
    novel = _seed_klang()
    novel_id = str(novel["id"])
    station = _create_canon_entity(novel_id, "Forschungsstation 7", "location")
    maya = _create_canon_entity(novel_id, "Maya Chen", "character")
    _link_canon(str(maya["id"]), str(station["id"]), "related_to")

    _goto_workspace(page, novel_id)
    # The shared context line names the last-edited scene — K1-S2, written
    # out — above the dock tabs.
    context_line = page.get_by_test_id("dock-context-line")
    expect(context_line).to_contain_text("K1-S2")
    expect(context_line).to_contain_text("Kapitel 1, Szene 2")

    group = page.get_by_role("group", name=t("writing.workspace.dock.tabs"))
    lore_tab = group.get_by_role("button", name=t("writing.loreDockTitle"))
    expect(lore_tab).to_be_visible()
    expect(lore_tab).to_have_attribute("aria-pressed", "false")
    lore_tab.click()
    expect(page).to_have_url(re.compile(rf"/novels/{novel_id}/lore\?scene="))
    expect(lore_tab).to_have_attribute("aria-pressed", "true")

    # The mini-graph centres the station (the canon's first row) with Maya
    # as its chipped neighbour; the writing-owned slots stand behind it.
    graph = page.get_by_test_id("lore-graph")
    expect(graph).to_be_visible()
    expect(graph.get_by_text("Forschungsstation 7", exact=True)).to_be_visible()
    chip = page.get_by_test_id("lore-neighbour-chip").filter(has_text="Maya Chen")
    expect(chip).to_be_visible()
    expect(page.get_by_test_id("dock-atmosphere")).to_be_visible()
    expect(page.get_by_test_id("dock-cover")).to_be_visible()
    expect(page.get_by_test_id("dock-foot")).to_be_visible()

    # The context sources (#1312): a library document seeded through the
    # knowledge API with a unique phrase; the attach door stands open,
    # the picker browses into the document's chunk list, the chip lands
    # in the card, and detach goes through its confirm (cancel keeps the
    # chip, confirm removes only the link).
    phrase = "Zorvikleuchten über dem Fjord bei Nacht"
    document_title = "Reisebericht Zorvik.txt"
    _seed_document(document_title, f"Notizen. {phrase}. Ende der Notizen.")
    contexts = page.get_by_test_id("lore-contexts")
    expect(contexts).to_be_visible()
    attach = contexts.get_by_role("button", name=t("writing.loreDock.attachSource"))
    expect(attach).to_be_enabled()
    attach.click()
    picker = page.get_by_role("dialog")
    expect(picker.get_by_text(t("writing.loreDock.pickPassageTitle"))).to_be_visible()

    # Issue #1397 Task 8: the picker lands on its search field, its panel
    # carries the computed overscroll containment (§3(e)), and Escape
    # returns focus to the attach door that opened it.
    expect(picker.get_by_label(t("writing.loreDock.passageSearchLabel"))).to_be_focused()
    assert picker.evaluate("el => getComputedStyle(el).overscrollBehavior") == "contain"
    page.keyboard.press("Escape")
    expect(picker).to_be_hidden()
    expect(attach).to_be_focused()

    attach.click()
    picker = page.get_by_role("dialog")
    expect(picker.get_by_text(t("writing.loreDock.pickPassageTitle"))).to_be_visible()
    document_button = picker.get_by_role("button", name=document_title)
    expect(document_button).to_be_visible()
    document_button.click()
    chunk = picker.get_by_test_id("passage-chunk").filter(has_text=phrase)
    expect(chunk).to_be_visible()
    chunk.get_by_role("button", name=t("writing.loreDock.attachSource")).click()
    passage_chip = contexts.get_by_test_id("lore-passage-chip")
    expect(passage_chip).to_be_visible()
    expect(passage_chip).to_contain_text(document_title)

    passage_chip.get_by_test_id("lore-passage-detach").click()
    confirm_dialog = page.get_by_role("alertdialog")
    expect(confirm_dialog).to_be_visible()
    expect(confirm_dialog).to_contain_text(document_title)
    # The confirm also names the scene by its written-out label.
    expect(confirm_dialog).to_contain_text("K1-S2")
    confirm_dialog.get_by_role("button", name=t("writing.workspace.crud.cancel")).click()
    expect(confirm_dialog).to_be_hidden()
    expect(passage_chip).to_be_visible()

    passage_chip.get_by_test_id("lore-passage-detach").click()
    confirm_dialog = page.get_by_role("alertdialog")
    expect(confirm_dialog).to_be_visible()
    confirm_dialog.get_by_role("button", name=t("writing.loreDock.passageDetachConfirm")).click()
    expect(confirm_dialog).to_be_hidden()
    expect(passage_chip).to_have_count(0)
    # The populated lore face itself clears the axe floor (not only the
    # graph page it deep-links to, audited below).
    assert_accessible(page)

    # A neighbour chip recentres through the search param.
    chip.click()
    expect(page).to_have_url(re.compile(rf"entity={maya['id']}"))
    expect(page.get_by_test_id("lore-graph").get_by_text("Maya Chen", exact=True)).to_be_visible()

    # "Graph öffnen" deep-links to the graph page, centre selected.
    page.get_by_test_id("lore-graph").get_by_role(
        "button", name=t("writing.loreDock.openGraph")
    ).click()
    expect(page).to_have_url(
        re.compile(rf"/novels/{novel_id}/knowledge/graph\?entity={maya['id']}")
    )
    expect(page.get_by_test_id("graph-page")).to_be_visible(timeout=15_000)
    assert_accessible(page)


def test_the_empty_book_and_empty_chapter_faces(page: Page, installed: Stack) -> None:
    """The states sheet's Kacheln 3 and 4: the invitation and the first-scene
    explanation, their create doors live (Task 13 — the create suite drives
    the full flow; here the faces stand on the seeded rows)."""
    novel = create_novel("Leeres Buch")
    novel_id = str(novel["id"])

    _goto_workspace(page, novel_id)
    expect(page.get_by_role("heading", name=EMPTY_BOOK_TITLE)).to_be_visible()
    expect(page.get_by_text(t("writing.workspace.emptyBook.title"))).to_be_visible()
    expect(page.get_by_text(t("writing.workspace.emptyBook.body"))).to_be_visible()
    expect(page.get_by_role("button", name=t("writing.workspace.emptyBook.action"))).to_be_enabled()
    # The book is real, only empty: identity card and dock stand.
    expect(page.get_by_text("Leeres Buch").first).to_be_visible()
    expect(page.get_by_text("Erfasst: 0 Wörter")).to_be_visible()
    assert_accessible(page)

    # A chapter with zero scenes is D16's real state — the tree says so,
    # the editor explains the scene, the create door stands ready.
    create_chapter(novel_id, "Erstes Kapitel")
    page.reload()
    expect(page.get_by_role("heading", name=EMPTY_CHAPTER_TITLE)).to_be_visible()
    expect(page.get_by_text(t("writing.workspace.emptyChapter.body"))).to_be_visible()
    expect(page.get_by_text(t("writing.workspace.tree.emptyChapter"))).to_be_visible()
    expect(
        page.get_by_role("button", name=t("writing.workspace.emptyChapter.action"))
    ).to_be_enabled()
    assert_accessible(page)


def test_the_door_resumes_the_last_edited_scene(page: Page, installed: Stack) -> None:
    """Row 3's rule end to end: a body touch advances updated_at, the door's
    label follows, and the workspace opens on the touched scene."""
    novel = create_novel(KLANG, genre=KLANG_GENRE)
    novel_id = str(novel["id"])
    chapter1 = create_chapter(novel_id, "Der erste Schnee")
    chapter2 = create_chapter(novel_id, "Nevada Echoes")
    first = write_scene(str(chapter1["id"]), word_body(10), title="An Bord der Vanguard")
    write_scene(str(chapter2["id"]), word_body(20), title="Sub-Basement")

    # The last-created scene leads — chapter 2's first.
    page.goto(BASE + "/")
    expect(page.get_by_role("link", name="Weiterschreiben — Kapitel 2 · Szene 1")).to_be_visible()

    # A touch on chapter 1's scene advances its updated_at — the door follows.
    patch_scene(str(first["id"]), body=word_body(15))
    page.reload()
    door = page.get_by_role("link", name="Weiterschreiben — Kapitel 1 · Szene 1")
    expect(door).to_be_visible()
    door.click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}")
    expect(page.get_by_role("heading", name="An Bord der Vanguard", exact=True)).to_be_visible()
    touched = page.get_by_role("button", name=re.compile("Szene 1 · An Bord der Vanguard"))
    expect(touched).to_have_attribute("aria-current", "true")
    assert_accessible(page)


def test_a_deleted_book_degrades_to_the_shelf_with_the_note(page: Page, installed: Stack) -> None:
    """The 404 degrade: the workspace never shows a dead book — the shelf
    answers with the current truth and the one-shot note."""
    create_novel(KLANG)
    page.goto(f"{BASE}/novels/00000000-0000-0000-0000-000000000000")
    expect(page).to_have_url(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    expect(page.get_by_text(DELETED_NOTE)).to_be_visible()
    # The note is one-shot: a reload does not carry it.
    page.reload()
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    expect(page.get_by_text(DELETED_NOTE)).to_have_count(0)
    assert_accessible(page)


def test_the_dark_workspace_face_clears_the_axe_floor(page: Page, installed: Stack) -> None:
    """Spec 11: the settings row's dark theme, adopted at boot — the
    workspace renders on the tokens' dark halves and clears the axe floor."""
    set_theme("dark")
    novel = _seed_klang()
    activity = _goto_workspace(page, str(novel["id"]))
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(22, 20, 15)"
    expect(page.get_by_role("heading", name="Das Signal im Permafrost", exact=True)).to_be_visible()
    pair, _, _ = _expected_ring(activity)
    expect(page.get_by_test_id("explorer-ring").get_by_text(pair)).to_be_visible()
    assert_accessible(page)


def test_the_book_settings_edit_the_real_family(page: Page, installed: Stack) -> None:
    """Task 19: the identity door opens the dialog on the real rows; the
    save carries the diff (target, status), the series create lands inline
    and the link + volume ride the save — the shelf's hero line speaks it.
    The dialog's inheritance note tells the truth both ways: these answers
    are this book's overrides, new books inherit the atelier standard."""
    novel = _seed_klang()
    patch_novel(str(novel["id"]), status="draft")
    _goto_workspace(page, str(novel["id"]))

    page.get_by_role("button", name=t("writing.workspace.identity.settings"), exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name=t("writing.settings.title"))).to_be_visible()
    expect(dialog.get_by_label(t("writing.settings.titleLabel"), exact=True)).to_have_value(KLANG)
    expect(dialog.get_by_label(t("writing.settings.authorLabel"), exact=True)).to_have_value(AUTHOR)
    expect(dialog.get_by_label(t("writing.settings.targetLabel"), exact=True)).to_have_value(
        "85.000"
    )
    expect(
        dialog.get_by_role("radio", name=t("writing.shelf.status.draft"), exact=True)
    ).to_be_checked()
    # The atelier section retired (W7): the profile's fields live on
    # /settings — the retired section's door stands in its place.
    expect(
        dialog.get_by_role("button", name=t("writing.settings.profileDoor.action"))
    ).to_be_visible()

    # The diff rides the save — the target and the status change.
    dialog.get_by_label(t("writing.settings.targetLabel"), exact=True).fill("90000")
    dialog.get_by_role("radio", name=t("writing.shelf.status.revision"), exact=True).click()
    dialog.get_by_role("button", name=t("writing.workspace.crud.save"), exact=True).click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    # The dock's planned length reads the new target.
    expect(page.get_by_text("90.000 W.")).to_be_visible()

    # Reopen — the stored answers stand, the series create lands inline.
    page.get_by_role("button", name=t("writing.workspace.identity.settings"), exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_label(t("writing.settings.targetLabel"), exact=True)).to_have_value(
        "90.000"
    )
    expect(
        dialog.get_by_role("radio", name=t("writing.shelf.status.revision"), exact=True)
    ).to_be_checked()
    dialog.get_by_role("button", name=t("writing.settings.seriesCreate"), exact=True).click()
    dialog.get_by_label(t("writing.settings.seriesCreateLabel"), exact=True).fill(
        "Tiefsee-Chroniken"
    )
    dialog.get_by_role("button", name=t("writing.settings.seriesCreateConfirm"), exact=True).click()
    series_select = dialog.get_by_label(t("writing.settings.seriesLabel"), exact=True)
    expect(series_select.locator("option:checked")).to_have_text("Tiefsee-Chroniken")
    dialog.get_by_label(t("writing.settings.volumeLabel"), exact=True).fill("2")
    dialog.get_by_role("button", name=t("writing.workspace.crud.save"), exact=True).click()
    expect(page.get_by_role("dialog")).to_have_count(0)

    # The shelf's hero series line speaks the link and the volume.
    page.goto(BASE + "/")
    expect(page.get_by_text("Tiefsee-Chroniken, Band 2")).to_be_visible()
    assert_accessible(page)


def test_the_inline_goal_setters_write_the_real_rows(page: Page, installed: Stack) -> None:
    """Task 19, D20: the ring's affordance writes the atelier's daily goal
    (the ring reads it back), the pill's writes the chapter's own target
    (the pair and the fill read it back)."""
    novel = _seed_klang()
    _goto_workspace(page, str(novel["id"]))

    # The daily goal: 2.000 → 2.500, the ring's pair follows.
    ring = page.get_by_test_id("explorer-ring")
    ring.get_by_role("button", name=t("writing.workspace.ring.edit"), exact=True).click()
    goal = page.get_by_role("dialog")
    expect(goal.get_by_label(t("writing.workspace.goal.dailyLabel"), exact=True)).to_have_value(
        "2.000"
    )
    goal.get_by_label(t("writing.workspace.goal.dailyLabel"), exact=True).fill("2500")
    # The settings write invalidates ["activity"], so the ring's own refetch
    # answers with the new goal — derive the pair from that answer.
    with page.expect_response(_is_activity_response) as answer:
        goal.get_by_role("button", name=t("writing.workspace.crud.save"), exact=True).click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    saved = _activity_payload(answer.value)
    assert saved["daily_goal_words"] == 2500
    pair, _, _ = _expected_ring(saved)
    expect(ring.get_by_text(pair)).to_be_visible()

    # The chapter goal: the neutral „—" becomes the real pair and fill.
    ribbon = page.get_by_test_id("workspace-ribbon")
    ribbon.get_by_role("button", name=t("writing.workspace.ribbon.targetEdit"), exact=True).click()
    goal = page.get_by_role("dialog")
    goal.get_by_label(t("writing.workspace.goal.chapterLabel"), exact=True).fill("1000")
    goal.get_by_role("button", name=t("writing.workspace.crud.save"), exact=True).click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(ribbon.get_by_text("765 / 1.000 Wörter")).to_be_visible()
    assert_accessible(page)


def test_the_dark_book_settings_clear_the_axe_floor(page: Page, installed: Stack) -> None:
    """The dialog on the tokens' dark halves — the same WCAG A/AA floor
    the workspace rides, with the form open."""
    set_theme("dark")
    novel = _seed_klang()
    _goto_workspace(page, str(novel["id"]))
    page.get_by_role("button", name=t("writing.workspace.identity.settings"), exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name=t("writing.settings.title"))).to_be_visible()
    assert_accessible(page)


def test_the_light_book_settings_clear_the_axe_floor(page: Page, installed: Stack) -> None:
    """The dialog's light face with the form open — the same WCAG A/AA floor
    the dark face rides (Task 21's fidelity gate, both themes)."""
    novel = _seed_klang()
    _goto_workspace(page, str(novel["id"]))
    page.get_by_role("button", name=t("writing.workspace.identity.settings"), exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name=t("writing.settings.title"))).to_be_visible()
    assert_accessible(page)


def test_the_settings_save_lands_on_the_db_rows(page: Page, installed: Stack) -> None:
    """Task 21's fidelity gate, W7's split: the dialog's save is not a UI
    echo — it lands on the real rows. The status, target and per-book
    author ride the novel PATCH; the series create lands its own user-owned
    row and the link + volume ride the novel. The atelier's author name and
    daily goal retired from the dialog (W7): they walk the settings surface
    through the dialog's own door, at the profile section's address, and
    land on the users row there. Every field is read back from Postgres,
    not the form."""
    novel = _seed_klang()
    novel_id = str(novel["id"])
    patch_novel(novel_id, status="draft")
    _goto_workspace(page, novel_id)

    page.get_by_role("button", name=t("writing.workspace.identity.settings"), exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name=t("writing.settings.title"))).to_be_visible()

    # The novel's own fields: author, target, status.
    dialog.get_by_label(t("writing.settings.authorLabel"), exact=True).fill("M. Reyes")
    dialog.get_by_label(t("writing.settings.targetLabel"), exact=True).fill("90000")
    dialog.get_by_role("radio", name=t("writing.shelf.status.revision"), exact=True).click()

    # The series create lands inline, the link and volume ride the save.
    dialog.get_by_role("button", name=t("writing.settings.seriesCreate"), exact=True).click()
    dialog.get_by_label(t("writing.settings.seriesCreateLabel"), exact=True).fill(
        "Tiefsee-Chroniken"
    )
    dialog.get_by_role("button", name=t("writing.settings.seriesCreateConfirm"), exact=True).click()
    expect(
        dialog.get_by_label(t("writing.settings.seriesLabel"), exact=True).locator("option:checked")
    ).to_have_text("Tiefsee-Chroniken")
    dialog.get_by_label(t("writing.settings.volumeLabel"), exact=True).fill("2")

    dialog.get_by_role("button", name=t("writing.workspace.crud.save"), exact=True).click()
    expect(page.get_by_role("dialog")).to_have_count(0)

    # The novel row: the diff landed, the series link and volume with it.
    novel_row = rows(
        DATABASE,
        "SELECT status, target_words, author, series_id, series_volume FROM novels WHERE id = :id",
        {"id": novel_id},
    )
    assert len(novel_row) == 1
    status, target_words, author, series_id, series_volume = novel_row[0]
    assert status == "revision"
    assert target_words == 90000
    assert author == "M. Reyes"
    assert series_id is not None
    assert series_volume == 2

    # The series row: created, user-owned (rule 4), named as the dialog asked.
    series_row = rows(
        DATABASE,
        "SELECT title, user_id FROM series WHERE id = :id",
        {"id": str(series_id)},
    )
    assert series_row == [("Tiefsee-Chroniken", LOCAL_USER_ID)]

    # The profile (W7): the dialog's door routes to the settings surface at
    # the profile section's address — the landing is the name field — and
    # the atelier's author name and daily goal land on the users row there.
    page.get_by_role("button", name=t("writing.workspace.identity.settings"), exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name=t("writing.settings.profileDoor.action")).click()
    expect(page).to_have_url(re.compile(r"/settings#profil-sektion"))
    author_name = page.get_by_label(t("settings.author.label"), exact=True)
    expect(author_name).to_be_focused()
    author_name.fill("M. Reyes Atelier")
    page.get_by_label(t("settings.goal.label"), exact=True).fill("2500")
    page.get_by_role("button", name=t("settings.save"), exact=True).click()
    # The saved truth stands in the fields: the dirty badge retires once the
    # invalidated row answered, and the goal reads back the grouped figure —
    # the local PATCH answers inside one frame, so a busy-window wait would
    # race it.
    expect(page.get_by_text(t("settings.profile.dirty"))).to_have_count(0)
    expect(page.get_by_label(t("settings.goal.label"), exact=True)).to_have_value("2.500")

    # The atelier row: the profile's author name and the daily goal landed.
    user_row = rows(
        DATABASE,
        "SELECT author_name, daily_goal_words FROM users WHERE id = :id",
        {"id": LOCAL_USER_ID},
    )
    assert user_row == [("M. Reyes Atelier", 2500)]


def test_the_last_line_scrolls_clear_of_the_floating_prompt_bar(
    page: Page, installed: Stack
) -> None:
    """A long scene's last line can scroll fully above the floating bar.

    The stage is a row flex container: its scene paper must size to its prose
    (`self-start`), or the prose overflows the stretched paper box and the
    scroller's bottom padding sits after the short box. Then the last line can
    never clear the bar that floats over the stage's foot.
    """
    novel = create_novel("Das lange Buch")
    chapter = create_chapter(str(novel["id"]), "Kapitel")
    write_scene(str(chapter["id"]), word_body(2000), title="Der Schluss")
    _goto_workspace(page, str(novel["id"]))
    expect(
        page.get_by_role("textbox", name=t("writing.workspace.editor.proseLabel"))
    ).to_be_visible()

    page.evaluate(
        """() => {
          const prose = document.querySelector('[data-testid="workspace-prose"]');
          let scroll = prose;
          while (scroll) {
            const style = getComputedStyle(scroll);
            if (style.overflowY === "auto" || style.overflowY === "scroll") {
              scroll.scrollTop = scroll.scrollHeight;
              return;
            }
            scroll = scroll.parentElement;
          }
        }"""
    )
    gap = page.evaluate(
        """() => {
          const prose = document.querySelector('[data-testid="workspace-prose"]');
          const editable = prose.querySelector('[contenteditable]');
          const last = editable.lastElementChild;
          const input = document.querySelector(
            '[aria-label="Anweisung für die Fortsetzung"]'
          );
          const bar = input.closest('div.absolute');
          return {
            lastBottom: last.getBoundingClientRect().bottom,
            barTop: bar.getBoundingClientRect().top,
          };
        }"""
    )
    assert gap["lastBottom"] < gap["barTop"]


def test_the_editor_error_face_clears_the_axe_floor(page: Page, installed: Stack) -> None:
    """The workspace error face (D10/D9): every writing read refused, the
    page-state failure stands inline as the one alert face — and the whole
    face clears the axe floor. The audit's single axe violation lived
    here (the reassurance line in muted ink on the danger tint); the
    sentence now rides the foreground ink, and this leg pins it."""
    novel = create_novel("Fehler-Buch")
    chapter = create_chapter(str(novel["id"]), "Erstes Kapitel")
    write_scene(str(chapter["id"]), "Ein Satz zum Verlieren.")

    def refuse(route: Route) -> None:
        route.fulfill(status=500, content_type="application/json", body='{"detail": []}')

    page.route("**/api/writing/**", refuse)
    page.goto(f"{BASE}/novels/{novel['id']}")
    expect(page.get_by_role("alert")).to_be_visible()
    expect(
        page.get_by_role("heading", level=1, name=t("writing.workspace.error.title"))
    ).to_be_visible()
    expect(page.get_by_role("banner")).to_have_count(1)
    assert_accessible(page)


@pytest.mark.skipif(ATTACH, reason="Draft module contract requires the Vite development server")
def test_drafts_survive_a_delete_from_elsewhere(page: Page, installed: Stack) -> None:
    """A novel deleted outside this profile cannot purge its local drafts:
    only an observed successful delete through THIS app fences and purges,
    and the reader never recreates what the server no longer has."""
    novel = create_novel("Anderswo gelöscht")
    chapter = create_chapter(str(novel["id"]), "Kapitel")
    scene = write_scene(str(chapter["id"]), "Der gespeicherte Stand.", title="Szene")
    module = Path(__file__).resolve().parents[1] / "web" / "draftStore.ts"
    page.goto(BASE)
    page.evaluate("async url => { window.store = await import(url) }", f"/@fs/{module}")

    def call(name: str, *args: object) -> Any:
        return page.evaluate("([name, args]) => window.store[name](...args)", [name, args])

    session = call("openDraftSession", str(novel["id"]), str(scene["id"]))
    assert session is not None
    draft = dict(
        session,
        sequence=1,
        text="Ein Entwurf, den das Überleben hier zeigt.",
        baseRevision="rev",
        capturedAt=123,
    )
    assert call("writeDraft", draft)

    # The delete happens outside this profile: the API door, no UI event.
    with api_client() as api:
        removed = api.delete(f"/api/writing/novels/{novel['id']}")
        removed.raise_for_status()
        gone = api.get(f"/api/writing/scenes/{scene['id']}")
        assert gone.status_code == 404

    page.goto(f"{BASE}/recovery/")
    card = page.locator("article")
    expect(card).to_have_count(1)
    expect(card.locator(".draft__text")).to_contain_text(
        "Ein Entwurf, den das Überleben hier zeigt."
    )
    card.get_by_role("button", name="Mit dem Server vergleichen").click()
    expect(page.locator("#reader-note")).to_contain_text("Das Buch wurde auf dem Server gelöscht")
    expect(card).to_have_count(1)
    with api_client() as api:
        assert api.get(f"/api/writing/scenes/{scene['id']}").status_code == 404
