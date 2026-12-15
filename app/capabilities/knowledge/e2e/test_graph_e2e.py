# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The lore graph on the real stack (W5 Task 7): the deterministic web.

The canon is seeded through the real extraction → accept path (the fake
derives three names from the prose; the accept order steers which proposed
relations land), one edge carries a note through the real PATCH. The legs
pin what jsdom could not: the deterministic layout drawing identically across
a remount, the edge's LIVE keyboard focus ring (an outline on the SVG group),
Enter/Escape owning the note popover with the focus return, and the zoom
HUD's honest reset. The dossier panel, the client-side filters and the CRUD
dialog ride the same real API the vitest pins mock at the client boundary.
"""

import contextlib
import re
import threading
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import FloatRect, Page, Route, expect

from app.capabilities.knowledge.e2e.helpers import (
    BOOT_TIMEOUT,
    add_relation,
    create_chapter,
    create_entity,
    create_novel,
    list_entities,
    list_relations,
    patch_relation,
    seed_canon,
    set_theme,
    write_scene,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL


# Three capitalized names — Mira, Kavic, Vulkan — typed character, location,
# faction by the vocabulary cycle. Accepted in reverse, the chain's two
# proposals land: Mira → Kavic and Kavic → Vulkan.
CAST_PROSE = "Mira trifft Kavic auf Vulkan."
EDGE_NOTE = "Sie kennen sich seit Jahren."


def _seed_graph() -> str:
    """The novel whose canon the graph draws; the Mira → Kavic edge carries
    a note, the other stands honest without one."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    write_scene(str(chapter["id"]), CAST_PROSE)
    seed_canon(novel_id, str(chapter["id"]), accept_order=["Vulkan", "Kavic", "Mira"])
    by_name = {row["name"]: row for row in list_entities(novel_id)}
    for relation in list_relations(novel_id):
        if (
            relation["from_entity_id"] == by_name["Mira"]["id"]
            and relation["to_entity_id"] == by_name["Kavic"]["id"]
        ):
            patch_relation(str(relation["id"]), note=EDGE_NOTE)
    return novel_id


def _goto_graph(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/graph")
    expect(page.get_by_test_id("graph-page")).to_be_visible(timeout=BOOT_TIMEOUT)


HANDMADE_CAST: dict[str, tuple[str, str]] = {
    "Mira": ("character", "Mira appears in the chapter."),
    "Kavic": ("location", "Kavic appears in the chapter."),
    "Vulkan": ("faction", "Vulkan appears in the chapter."),
}
"""The same three rows the extraction seeds, created by hand instead so two
novels can carry identical names, types and prose in opposite creation
orders. Mira and Kavic are linked, Kavic and Vulkan."""


def _seed_handmade_canon(title: str, order: list[str]) -> str:
    """One novel whose three entities enter in ``order``, with a two-edge
    chain. Every seed mints fresh UUIDs, so only a name-keyed layout can put
    the cards in the same seats."""
    novel_id = str(create_novel(title)["id"])
    by_name: dict[str, dict[str, object]] = {}
    for name in order:
        entity_type, content = HANDMADE_CAST[name]
        by_name[name] = create_entity(novel_id, name=name, entity_type=entity_type, content=content)
    add_relation(str(by_name["Mira"]["id"]), str(by_name["Kavic"]["id"]), "related_to")
    add_relation(str(by_name["Kavic"]["id"]), str(by_name["Vulkan"]["id"]), "related_to")
    return novel_id


def _node_positions(page: Page) -> dict[str, str]:
    """Each node card's laid-out seat, named by the card's own text."""
    positions: dict[str, str] = page.get_by_test_id("graph-node").evaluate_all(
        "nodes => Object.fromEntries("
        "nodes.map(n => [n.textContent, n.style.left + '/' + n.style.top]))"
    )
    return positions


def test_the_graph_draws_the_deterministic_web(page: Page, installed: Stack) -> None:
    """The same canon draws the same picture across a remount — the pure
    layout pass, live — and the HUD's reset returns to the fit framing."""
    novel_id = _seed_graph()
    _goto_graph(page, novel_id)

    expect(page.get_by_test_id("graph-node")).to_have_count(3)
    expect(page.get_by_test_id("graph-edge")).to_have_count(2)
    expect(page.get_by_test_id("graph-legend")).to_contain_text("3 Entitäten • 2 Relationen")
    # The cards carry the rows' own facts: name, type, the body's first line.
    mira = page.get_by_test_id("graph-node").filter(has_text="Mira")
    expect(mira).to_contain_text(t("knowledge.type.character"))
    expect(mira).to_contain_text("Mira appears in the chapter.")
    expect(page.get_by_test_id("graph-edge").nth(0)).to_have_attribute(
        "aria-label", "Kavic → Vulkan, Verbunden mit"
    )
    expect(page.get_by_test_id("graph-edge").nth(1)).to_have_attribute(
        "aria-label", "Mira → Kavic, Verbunden mit"
    )

    # Determinism: a full remount seats every card identically.
    before = _node_positions(page)
    assert len(before) == 3
    page.reload()
    expect(page.get_by_test_id("graph-node")).to_have_count(3)
    assert _node_positions(page) == before

    # The zoom HUD scales the world; the honest reset returns to the fit.
    world = page.get_by_test_id("graph-world")
    fit = world.evaluate("el => el.style.transform")
    page.get_by_test_id("zoom-in").click()
    zoomed = world.evaluate("el => el.style.transform")
    assert zoomed != fit
    page.get_by_test_id("reset-view").click()
    assert world.evaluate("el => el.style.transform") == fit
    assert_accessible(page)


def test_the_layout_ignores_fresh_uuids_and_creation_order(page: Page, installed: Stack) -> None:
    """Two seeds of the same cast — identical names, types, prose and edges —
    with the entity rows created in opposite orders. The cards keep their
    seats because the layout keys on the name, never the fresh UUID (#978)."""
    forward = _seed_handmade_canon("Das Signal", ["Mira", "Kavic", "Vulkan"])
    _goto_graph(page, forward)
    expect(page.get_by_test_id("graph-node")).to_have_count(3)
    expect(page.get_by_test_id("graph-edge")).to_have_count(2)
    forward_seats = _node_positions(page)
    assert len(forward_seats) == 3

    reverse = _seed_handmade_canon("Das Echo", ["Vulkan", "Kavic", "Mira"])
    _goto_graph(page, reverse)
    expect(page.get_by_test_id("graph-node")).to_have_count(3)
    expect(page.get_by_test_id("graph-edge")).to_have_count(2)
    # Keyed by each card's own text, so the comparison is the reader's view:
    # same names, same snippets, same seats — fresh ids notwithstanding.
    assert _node_positions(page) == forward_seats


def test_the_type_filter_and_name_search_narrow_the_web(page: Page, installed: Stack) -> None:
    """Filtering hides, never re-seats: the chips and the search compose
    client-side over the loaded web, and the no-results face clears both —
    the clear button's click is its own, never a captured pan (the jsdom
    pin's live proof)."""
    novel_id = _seed_graph()
    _goto_graph(page, novel_id)
    nodes = page.get_by_test_id("graph-node")
    edges = page.get_by_test_id("graph-edge")

    # The type chip narrows to the one character; both edges lose an end.
    page.get_by_test_id("type-chip").filter(has_text="Figur").click()
    expect(nodes).to_have_count(1)
    expect(nodes).to_contain_text("Mira")
    expect(edges).to_have_count(0)
    expect(page.get_by_test_id("graph-legend")).to_contain_text("1 Entität • 0 Relationen")
    # The pressed chip toggles back to the whole web.
    page.get_by_test_id("type-chip").filter(has_text="Figur").click()
    expect(nodes).to_have_count(3)

    # The name search narrows; clearing restores.
    page.get_by_test_id("graph-search").fill("kavic")
    expect(nodes).to_have_count(1)
    expect(nodes).to_contain_text("Kavic")
    page.get_by_test_id("graph-search").fill("")
    expect(nodes).to_have_count(3)

    # A filter that matches nothing answers the no-results face; the clear
    # door resets BOTH filters (the composition is AND).
    page.get_by_test_id("type-chip").filter(has_text="Ort").click()
    page.get_by_test_id("graph-search").fill("mira")
    expect(page.get_by_test_id("graph-no-results")).to_be_visible()
    page.get_by_test_id("graph-no-results").get_by_role(
        "button", name=t("knowledge.graph.clearFilters")
    ).click()
    expect(nodes).to_have_count(3)
    expect(page.get_by_test_id("graph-search")).to_have_value("")

    # Task 7 fix round 1 (D3 rendered proof, Task 6 precedent): at the
    # audit floor-320 cell the search box measures at least 24px high.
    def measures_at_least_24(label: str, box: FloatRect | None) -> None:
        assert box is not None, label
        assert box["width"] >= 24 and box["height"] >= 24, (label, box)

    page.set_viewport_size({"width": 320, "height": 900})
    search = page.get_by_test_id("graph-search")
    expect(search).to_be_visible()
    measures_at_least_24("graph search at floor 320", search.bounding_box())


def test_the_edge_speaks_to_the_keyboard(page: Page, installed: Stack) -> None:
    """The edge is a focusable, named button with a LIVE focus ring (the
    outline jsdom cannot lay out); Enter opens its note popover, Escape
    closes it and returns the focus, the close door returns it too."""
    novel_id = _seed_graph()
    _goto_graph(page, novel_id)
    # The edges render behind the page shell: wait for them to exist before
    # tabbing, or the Tabs run through the loading face while they render.
    expect(page.get_by_test_id("graph-edge")).to_have_count(2)

    # Keyboard navigation from the search box: the subbar's remaining doors,
    # then the canvas's edges. Tab until an edge owns the focus.
    page.get_by_test_id("graph-search").click()
    for _ in range(10):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement?.hasAttribute('data-edge') ?? false"):
            break
    else:
        pytest.fail("no edge reached the focus within ten Tabs")

    edge = page.locator("[data-edge]:focus")
    # The live focus ring: the outline the review fix drew for SVG (a
    # box-shadow ring cannot render there). Keyboard focus matches
    # :focus-visible, so the ring is laid out — style, width, offset.
    ring = edge.evaluate(
        "el => { const s = getComputedStyle(el);"
        " return [s.outlineStyle, s.outlineWidth, s.outlineOffset]; }"
    )
    assert ring == ["solid", "2px", "2px"], ring
    first_id = edge.get_attribute("data-edge-id")

    # Enter opens the popover — the first edge (Kavic → Vulkan) carries no
    # note, so the honest no-note face stands.
    page.keyboard.press("Enter")
    popover = page.get_by_test_id("edge-popover")
    expect(popover).to_be_visible()
    expect(popover).to_contain_text("Kavic → Vulkan")
    expect(popover).to_contain_text(t("knowledge.relation.related_to"))
    expect(popover).to_contain_text(t("knowledge.graph.edgeNoNote"))
    # Opening hands the focus to the dialog's own control, and Tab cannot
    # leave the open dialog (#1018).
    close = popover.get_by_role("button", name=t("knowledge.graph.closeNote"))
    expect(close).to_be_focused()
    page.keyboard.press("Tab")
    expect(close).to_be_focused()
    # Shift+Tab backwards wraps on the same lone control: the handler keeps
    # the focus in the dialog. Without it a real Shift+Tab would step back
    # out of the popover.
    page.keyboard.press("Shift+Tab")
    expect(close).to_be_focused()

    # Escape closes and hands the focus back to the opener edge.
    page.keyboard.press("Escape")
    expect(popover).to_have_count(0)
    assert page.evaluate("document.activeElement?.getAttribute('data-edge-id')") == first_id

    # The next edge carries the seeded note; the close door returns focus too.
    page.keyboard.press("Tab")
    second_id = page.evaluate("document.activeElement?.getAttribute('data-edge-id')")
    assert second_id != first_id
    page.keyboard.press("Enter")
    expect(popover).to_contain_text("Mira → Kavic")
    expect(popover).to_contain_text(EDGE_NOTE)
    page.get_by_role("button", name=t("knowledge.graph.closeNote")).click()
    expect(popover).to_have_count(0)
    assert page.evaluate("document.activeElement?.getAttribute('data-edge-id')") == second_id


def test_a_node_opens_its_dossier_and_the_edit_is_real(page: Page, installed: Stack) -> None:
    """The node click opens the shared dossier on the row's own facts; the
    relation card's door selects the other end; the edit dialog writes
    through the real PATCH and the graph refetches the server's truth.
    The dialog's cross hold (dirty) and busy-label swap ride the held PATCH."""
    novel_id = _seed_graph()
    _goto_graph(page, novel_id)

    page.get_by_test_id("graph-node").filter(has_text="Kavic").get_by_role("button").click()
    dossier = page.get_by_test_id("entity-dossier")
    expect(dossier).to_be_visible()
    expect(dossier.get_by_role("heading", name="Kavic")).to_be_visible()
    expect(dossier).to_contain_text(t("knowledge.type.location"))
    expect(dossier).to_contain_text("Kavic appears in the chapter.")
    # The invented status stays a neutral gap row; the excerpts gap stands.
    expect(dossier).to_contain_text(t("knowledge.dossier.status"))
    expect(dossier.get_by_text(t("knowledge.dossier.excerpts")).locator("..")).to_contain_text(
        t("knowledge.dossier.excerptsGap")
    )
    # Both real edges, both directions — the other end named as a door. The
    # select door's name STARTS with the end's name; the edit/delete
    # affordances beside it carry „Relation …: {name}" — anchor the name so
    # the door alone answers.
    relations = dossier.locator("#dossier-relations")
    expect(relations.get_by_role("button", name=re.compile(r"^Mira"))).to_be_visible()
    expect(relations.get_by_role("button", name=re.compile(r"^Vulkan"))).to_be_visible()

    # The relation card's main door selects the other end.
    relations.get_by_role("button", name=re.compile(r"^Mira")).click()
    expect(dossier.get_by_role("heading", name="Mira")).to_be_visible()
    # The close folds the panel and clears the URL's selection.
    page.get_by_role("button", name=t("knowledge.dossier.close")).click()
    expect(dossier).to_have_count(0)
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}/knowledge/graph")

    # The edit dialog: a real write, the graph refetches the renamed row.
    page.get_by_test_id("graph-node").filter(has_text="Vulkan").get_by_role("button").click()
    expect(dossier.get_by_role("heading", name="Vulkan")).to_be_visible()
    page.locator("#dossier-edit").click()
    dialog = page.get_by_role("dialog", name=t("knowledge.crud.editEntityTitle"))
    expect(dialog).to_be_visible()
    # Task 3 pins on the shared Dialog: the cross stands enabled while the
    # form is pristine and is held the moment an answer stands dirty.
    cross = dialog.get_by_role("button", name=t("knowledge.crud.close"))
    expect(cross).to_be_enabled()
    dialog.get_by_label(t("knowledge.crud.nameLabel")).fill("Vulkanbund")
    expect(cross).to_be_disabled()
    # The busy word swaps in while the PATCH is held at the route (the
    # entity-interview leg's deterministic hold: the handler keeps the
    # request and the test thread releases it), cross and cancel held.
    held: list[Route] = []
    reached = threading.Event()

    def _hold_patch(route: Route) -> None:
        if route.request.method != "PATCH":
            route.continue_()
            return
        reached.set()
        held.append(route)

    page.route("**/api/knowledge/entities/*", _hold_patch)
    try:
        dialog.get_by_role("button", name=t("knowledge.crud.save")).click()
        busy_save = dialog.get_by_role("button", name=t("knowledge.crud.busy"))
        expect(busy_save).to_be_visible()
        expect(busy_save).to_be_disabled()
        expect(cross).to_be_disabled()
        expect(dialog.get_by_role("button", name=t("knowledge.crud.cancel"))).to_be_disabled()
        assert reached.wait(timeout=10), "the PATCH never reached the route handler"
        with page.expect_response(
            lambda answer: (
                answer.request.method == "PATCH" and "/api/knowledge/entities/" in answer.url
            )
        ) as answered:
            held.pop(0).continue_()
        assert answered.value.status == 200
    finally:
        page.unroute("**/api/knowledge/entities/*", _hold_patch)
        for route in held:
            with contextlib.suppress(Exception):
                route.continue_()
    expect(dialog).to_have_count(0)
    expect(dossier.get_by_role("heading", name="Vulkanbund")).to_be_visible()
    expect(page.get_by_test_id("graph-node").filter(has_text="Vulkanbund")).to_be_visible()
    assert_accessible(page)


def test_the_dark_graph_face_clears_the_axe_floor(page: Page, installed: Stack) -> None:
    """The graph and its open dossier on the tokens' dark halves — the same
    WCAG A/AA floor the light face clears."""
    set_theme("dark")
    novel_id = _seed_graph()
    _goto_graph(page, novel_id)
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.get_by_test_id("graph-node").filter(has_text="Mira").get_by_role("button").click()
    expect(page.get_by_test_id("entity-dossier")).to_be_visible()
    assert_accessible(page)
