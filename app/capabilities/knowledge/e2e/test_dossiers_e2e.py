# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The dossiers on the real stack (W5 Task 7): the browsing surface.

The same seeded canon the graph draws (extraction → accept through the real
API), browsed as the draft's grid: the contract's eight type tabs with their
real counts, the search over name AND body, the shared EntityDossier on
selection — one component, two homes — and the sibling doors that carry only
a LIVING selection across the three surfaces. The invented fields stand as
honest disabled areas in the live browser, and the dark face clears the same
axe floor the light one does.
"""

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, expect

from app.capabilities.knowledge.e2e.helpers import (
    BOOT_TIMEOUT,
    create_chapter,
    create_entity,
    create_novel,
    list_entities,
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


CAST_PROSE = "Mira trifft Kavic auf Vulkan."


def _seed_dossiers() -> tuple[str, dict[str, str]]:
    """The novel and its canon's ids by name — the chain of two edges."""
    novel = create_novel("Das Signal")
    novel_id = str(novel["id"])
    chapter = create_chapter(novel_id, "Ankunft")
    write_scene(str(chapter["id"]), CAST_PROSE)
    seed_canon(novel_id, str(chapter["id"]), accept_order=["Vulkan", "Kavic", "Mira"])
    return novel_id, {row["name"]: str(row["id"]) for row in list_entities(novel_id)}


def _goto_dossiers(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/dossiers")
    expect(page.get_by_test_id("dossiers-page")).to_be_visible(timeout=BOOT_TIMEOUT)


def test_the_dossiers_browse_the_real_cast(page: Page, installed: Stack) -> None:
    """The grid on the rows' own facts, the contract's nine tabs with real
    counts (a type the canon does not carry stands at zero), the live create
    door, and the no-selection prompt — never an invented dossier."""
    novel_id, _ = _seed_dossiers()
    _goto_dossiers(page, novel_id)

    cards = page.get_by_test_id("dossier-card")
    expect(cards).to_have_count(3)
    expect(cards.filter(has_text="Kavic")).to_contain_text(t("knowledge.type.location"))
    expect(cards.filter(has_text="Kavic")).to_contain_text("Kavic appears in the chapter.")
    expect(cards.filter(has_text="Kavic")).to_contain_text("2 verknüpfte Relationen")
    expect(cards.filter(has_text="Mira")).to_contain_text("1 verknüpfte Relation")
    expect(cards.filter(has_text="Vulkan")).to_contain_text("1 verknüpfte Relation")
    # Every card names itself with its entity and type; the excerpt stays
    # out of the accessible name (#1021).
    for name, kind in [("Mira", "Figur"), ("Kavic", "Ort"), ("Vulkan", "Fraktion")]:
        expect(page.get_by_role("button", name=f"{name}, {kind}", exact=True)).to_be_visible()

    # The card's keyboard focus ring is laid out on the container, not lost
    # on the transparent overlay button (#1021). Keyboard focus makes
    # :focus-visible match, so the ring is computed.
    kavic_card = cards.filter(has_text="Kavic")
    ring_before = kavic_card.evaluate("el => getComputedStyle(el).boxShadow")
    page.get_by_test_id("dossier-search").focus()
    for _ in range(20):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement?.getAttribute('aria-label') === 'Kavic, Ort'"):
            break
    else:
        pytest.fail("the Kavic card button never took keyboard focus")
    # The card's box-shadow transitions (150ms): poll until the ring has
    # painted, then read the settled value — an instant read can still
    # catch the transition's start frame, byte-identical to the rest
    # state now that the resting card shadow itself paints (shadow-card
    # utility registration, PR #1418 HeyDeer G).
    ring_after = ring_before
    for _ in range(40):
        ring_after = kavic_card.evaluate("el => getComputedStyle(el).boxShadow")
        if ring_after != ring_before:
            break
        page.wait_for_timeout(25)
    assert ring_after != ring_before, (ring_before, ring_after)
    # The settled ring slot carries the focus token's light colour.
    assert "143, 70, 34" in ring_after, ring_after

    # The draft's invented „Aktiv" status is not rendered.
    expect(cards.filter(has_text="Kavic")).not_to_contain_text("Aktiv")

    tabs = page.get_by_test_id("dossier-type-tab")
    expect(tabs).to_have_count(9)
    expect(tabs.filter(has_text="Alle Typen")).to_contain_text("3")
    expect(tabs.filter(has_text="Figur")).to_contain_text("1")
    expect(tabs.filter(has_text="Fraktion")).to_contain_text("1")
    expect(tabs.filter(has_text="Objekt")).to_contain_text("0")

    # The create door: live since W9 — it opens the hand-made create.
    create = page.get_by_role("button", name=t("knowledge.dossiers.newDossier"))
    expect(create).to_be_enabled()
    expect(page.get_by_test_id("dossiers-no-selection")).to_be_visible()
    assert_accessible(page)


def test_the_tabs_and_search_filter_the_cast(page: Page, installed: Stack) -> None:
    """The type tabs and the search compose (AND); the search reads name AND
    body; the no-results face clears both."""
    novel_id, _ = _seed_dossiers()
    _goto_dossiers(page, novel_id)
    cards = page.get_by_test_id("dossier-card")

    page.get_by_test_id("dossier-type-tab").filter(has_text="Figur").click()
    expect(cards).to_have_count(1)
    expect(cards).to_contain_text("Mira")
    page.get_by_test_id("dossier-type-tab").filter(has_text="Ort").click()
    expect(cards).to_have_count(1)
    expect(cards).to_contain_text("Kavic")
    page.get_by_test_id("dossier-type-tab").filter(has_text="Alle Typen").click()
    expect(cards).to_have_count(3)

    # The name search, then the body search — the description's own words.
    page.get_by_test_id("dossier-search").fill("kavic")
    expect(cards).to_have_count(1)
    page.get_by_test_id("dossier-search").fill("appears")
    expect(cards).to_have_count(3)
    page.get_by_test_id("dossier-search").fill("")

    # The composition matches nothing; the clear door resets both.
    page.get_by_test_id("dossier-type-tab").filter(has_text="Fraktion").click()
    page.get_by_test_id("dossier-search").fill("mira")
    expect(page.get_by_test_id("dossiers-no-results")).to_be_visible()
    page.get_by_role("button", name=t("knowledge.graph.clearFilters")).click()
    expect(cards).to_have_count(3)
    expect(page.get_by_test_id("dossier-search")).to_have_value("")


def test_a_card_opens_the_shared_dossier(page: Page, installed: Stack) -> None:
    """The selection mounts the SAME dossier the graph shows — real fields,
    the overview rail's real model fields, the live graph door and the
    AI-sparring gap. Kavic is a location: the voice-profile cards are
    ABSENT (contract 2.3, D9). Mira the character carries them editable:
    blank until written, then persisted across a reload."""
    novel_id, ids = _seed_dossiers()
    _goto_dossiers(page, novel_id)

    card = page.get_by_test_id("dossier-card").filter(has_text="Kavic")
    card.get_by_role("button", name="Kavic, Ort").click()
    expect(card.get_by_role("button")).to_have_attribute("aria-pressed", "true")
    dossier = page.get_by_test_id("entity-dossier")
    expect(dossier).to_be_visible()
    expect(dossier.get_by_role("heading", name="Kavic")).to_be_visible()
    expect(dossier).to_contain_text("Kavic appears in the chapter.")
    expect(dossier).to_contain_text("Verknüpfte Relationen (2)")
    # The shared component's own honesty: the status gap row, the excerpts.
    expect(dossier.get_by_text(t("knowledge.dossier.excerpts")).locator("..")).to_contain_text(
        t("knowledge.dossier.excerptsGap")
    )

    # D9: Kavic is a location — no voice-profile cards at all, and the
    # retired gap areas are gone with them.
    for testid in (
        "dossier-voice-psych",
        "dossier-voice-linguistic",
        "dossier-psych-gap",
        "dossier-linguistic-gap",
    ):
        expect(page.get_by_test_id(testid)).to_have_count(0)
    expect(dossier.get_by_label(t("knowledge.voiceProfile.want"))).to_have_count(0)

    # The overview rail: the selection's REAL model fields.
    overview = page.get_by_test_id("dossier-overview")
    expect(overview).to_contain_text("Kavic")
    expect(overview).to_contain_text(t("knowledge.type.location"))
    expect(overview).to_contain_text("2 verknüpft")
    expect(page.get_by_test_id("dossier-open-graph")).to_be_enabled()
    ai_gap = page.get_by_test_id("dossier-ai-gap")
    expect(ai_gap).to_have_attribute("aria-disabled", "true")
    expect(ai_gap).to_contain_text(t("knowledge.dossiers.aiSparring"))

    # Mira is a character: the profile cards render editable and blank —
    # empty means empty, never example content (G5).
    page.get_by_test_id("dossier-card").filter(has_text="Mira").get_by_role("button").click()
    mira_dossier = page.get_by_test_id("entity-dossier")
    expect(page.get_by_test_id("dossier-voice-psych")).to_be_visible()
    expect(page.get_by_test_id("dossier-voice-linguistic")).to_be_visible()
    expect(page.get_by_test_id("dossier-voice-psych")).to_contain_text(
        t("knowledge.dossiers.psychProfile")
    )
    expect(page.get_by_test_id("dossier-voice-linguistic")).to_contain_text(
        t("knowledge.dossiers.linguisticProfile")
    )
    want = mira_dossier.get_by_label(t("knowledge.voiceProfile.want"))
    need = mira_dossier.get_by_label(t("knowledge.voiceProfile.need"))
    lie = mira_dossier.get_by_label(t("knowledge.voiceProfile.lie"))
    catchphrases = mira_dossier.get_by_label(t("knowledge.voiceProfile.catchphrases"))
    for field in (want, need, lie, catchphrases):
        expect(field).to_have_value("")
    want.fill("Heimkehren")
    need.fill("Vertrauen finden")
    lie.fill("Ich brauche niemanden.")
    catchphrases.fill("Hör zu.")
    # The save waits for the PATCH itself: the form's own state proves
    # nothing (it already held these words), the answered request does.
    with page.expect_response(
        lambda response: (
            response.request.method == "PATCH" and response.url.endswith("/voice-profile")
        )
    ) as patch_info:
        page.get_by_test_id("dossier-voice-profile-save").click()
    assert patch_info.value.ok, f"voice-profile PATCH answered {patch_info.value.status}"

    # Reload: the values persist from the server's row, not local state.
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/dossiers?entity={ids['Mira']}")
    expect(page.get_by_test_id("entity-dossier")).to_be_visible()
    persisted = page.get_by_test_id("entity-dossier")
    expect(persisted.get_by_label(t("knowledge.voiceProfile.want"))).to_have_value("Heimkehren")
    expect(persisted.get_by_label(t("knowledge.voiceProfile.need"))).to_have_value(
        "Vertrauen finden"
    )
    expect(persisted.get_by_label(t("knowledge.voiceProfile.lie"))).to_have_value(
        "Ich brauche niemanden."
    )
    expect(persisted.get_by_label(t("knowledge.voiceProfile.catchphrases"))).to_have_value(
        "Hör zu."
    )
    assert_accessible(page)

    # The close returns the honest prompt face.
    page.get_by_role("button", name=t("knowledge.dossier.close")).click()
    expect(page.get_by_test_id("dossiers-no-selection")).to_be_visible()


def test_the_sibling_doors_carry_living_selections(page: Page, installed: Stack) -> None:
    """One consistent mechanism across the three surfaces: a living selection
    travels graph ↔ dossiers, the sources doors carry none (the documents
    are the library's), and a dead id never crosses."""
    novel_id, ids = _seed_dossiers()
    _goto_dossiers(page, novel_id)

    # dossiers → graph with the selection; the graph's dossier opens on it.
    page.get_by_test_id("dossier-card").filter(has_text="Kavic").get_by_role("button").click()
    page.get_by_test_id("dossiers-graph-door").click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}/knowledge/graph?entity={ids['Kavic']}")
    dossier = page.get_by_test_id("entity-dossier")
    expect(dossier.get_by_role("heading", name="Kavic")).to_be_visible()

    # graph → dossiers back, the same entity selected.
    page.get_by_test_id("graph-dossiers-door").click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}/knowledge/dossiers?entity={ids['Kavic']}")
    expect(dossier.get_by_role("heading", name="Kavic")).to_be_visible()

    # The rail's graph area is the entity-scoped second crossing.
    page.get_by_test_id("dossier-open-graph").click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}/knowledge/graph?entity={ids['Kavic']}")
    page.get_by_test_id("graph-dossiers-door").click()
    expect(page.get_by_test_id("dossiers-page")).to_be_visible(timeout=BOOT_TIMEOUT)

    # The sources doors carry no selection — documents are the library's.
    page.get_by_test_id("dossiers-sources-door").click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}/knowledge/sources")
    expect(page.get_by_test_id("sources-page")).to_be_visible()
    page.get_by_test_id("sources-dossiers-door").click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}/knowledge/dossiers")
    expect(page.get_by_test_id("dossiers-no-selection")).to_be_visible()

    # A dead id on the URL resolves to no dossier and never crosses.
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/dossiers?entity=ghost")
    expect(page.get_by_test_id("dossiers-no-selection")).to_be_visible()
    page.get_by_test_id("dossiers-graph-door").click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}/knowledge/graph")
    expect(page.get_by_test_id("entity-dossier")).to_have_count(0)


def test_the_empty_canon_keeps_the_sibling_doors(page: Page, installed: Stack) -> None:
    """PR #923's review fix: the subbar stands in every honest state. An
    empty canon still offers the sibling doors beside its empty face — and
    each crossed surface answers with its own empty face and its doors
    back, the one mechanism across all three pages."""
    novel = create_novel("Das leere Buch")
    novel_id = str(novel["id"])
    _goto_dossiers(page, novel_id)
    expect(page.get_by_test_id("dossiers-empty")).to_be_visible()

    # The doors stand beside the honest face and carry no selection.
    page.get_by_test_id("dossiers-graph-door").click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}/knowledge/graph")
    expect(page.get_by_test_id("graph-empty")).to_be_visible()
    page.get_by_test_id("graph-sources-door").click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}/knowledge/sources")
    expect(page.get_by_test_id("sources-empty")).to_be_visible()
    page.get_by_test_id("sources-dossiers-door").click()
    expect(page).to_have_url(f"{BASE}/novels/{novel_id}/knowledge/dossiers")
    expect(page.get_by_test_id("dossiers-empty")).to_be_visible()


def test_the_dark_dossiers_face_clears_the_axe_floor(page: Page, installed: Stack) -> None:
    """The grid and the open dossier on the tokens' dark halves — the same
    WCAG A/AA floor the light face clears."""
    set_theme("dark")
    novel_id, _ = _seed_dossiers()
    _goto_dossiers(page, novel_id)
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.get_by_test_id("dossier-card").filter(has_text="Mira").get_by_role("button").click()
    expect(page.get_by_test_id("entity-dossier")).to_be_visible()
    assert_accessible(page)


def test_the_dossier_renders_the_content_profile(page: Page, installed: Stack) -> None:
    """Entity content is rendered, not shown as source: headings join the
    dossier outline, lists are real lists, links are sanitized, and the card
    excerpt and search read the plain-text projection."""
    novel = create_novel("Das Profil")
    novel_id = str(novel["id"])
    create_entity(
        novel_id,
        name="Maya Chen",
        entity_type="character",
        content=(
            "# Maya Chen\n\n## Background\n\nA **bold** claim and *soft* one.\n\n"
            "- one\n- two\n\n> quoted\n\n[Site](https://example.com)\n\n---"
        ),
    )
    _goto_dossiers(page, novel_id)

    card = page.get_by_test_id("dossier-card").filter(has_text="Maya Chen")
    expect(card).to_be_visible()
    expect(card).not_to_contain_text("##")
    expect(card).not_to_contain_text("**")

    card.get_by_role("button", name="Maya Chen, Figur").click()
    dossier = page.get_by_test_id("entity-dossier")
    expect(dossier).to_be_visible()
    # The duplicate H1 is gone; the content's own heading maps to H3.
    expect(dossier.get_by_role("heading", level=3, name="Background")).to_be_visible()
    expect(dossier.locator("ul li")).to_have_count(2)
    expect(dossier.locator("blockquote")).to_contain_text("quoted")
    expect(dossier.get_by_role("link", name="Site")).to_have_attribute("rel", "noopener noreferrer")
    expect(dossier).not_to_contain_text("##")
    expect(dossier).not_to_contain_text("**")
    assert_accessible(page)

    # Search matches the projection's words, never a marker.
    search = page.get_by_test_id("dossier-search")
    search.fill("##")
    expect(page.get_by_test_id("dossiers-no-results")).to_be_visible()
    search.fill("Background")
    expect(page.get_by_test_id("dossier-card").filter(has_text="Maya Chen")).to_be_visible()


def test_the_filled_dossier_stands_under_the_page_h1(page: Page, installed: Stack) -> None:
    """Task 7 (#1386, A5): the entity-filled dossier is a named face — the
    page carries exactly one visible h1 (the subbar chip naming the
    dossiers), the entity's name is its h2 beneath it, and the filled face
    clears the axe floor on its own. Reuses the seeded canon above; no leg
    is rebuilt."""
    novel_id, _ = _seed_dossiers()
    _goto_dossiers(page, novel_id)

    page.get_by_test_id("dossier-card").filter(has_text="Kavic").get_by_role("button").click()
    expect(page.get_by_test_id("entity-dossier")).to_be_visible()

    h1 = page.get_by_role("heading", level=1)
    expect(h1).to_have_count(1)
    expect(h1).to_have_text(t("knowledge.dossiers.title"))
    expect(page.get_by_role("heading", level=2, name="Kavic")).to_be_visible()
    assert_accessible(page)
