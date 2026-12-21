"""The setup wizard drives the real stack: browser, API and Postgres.

Every test opens on an uninstalled instance (``e2e/conftest.py`` empties the
database before each one). The welcome offers the three real demos and an
honestly disabled import; the blank path answers every wizard question and
the persisted novel and user rows carry each answer; the demo path keeps the
archive's own identity while the settings bind onto it; a missing title
blocks continue with the drafted message; and the address keeps the wizard's
state until step five posts it — after which a returning visit, in this
browser or a fresh one, lands on the shelf. Every walkthrough traverses the
connection step honestly: through its real gate, both halves probed green
against the vendor stand-ins this conftest serves (the deep-link walkthrough
through the explicit „Ohne KI fortfahren" exception, whose flag is
address-borne — the subject it walks). The database assertions are the
honest check: the screen and the row must agree. Every face the wizard shows
— the welcome, all five steps and the real shelf — also clears the axe WCAG
A/AA floor (``assert_accessible``).
"""

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Browser, Page, expect

from app.capabilities.setup.e2e.helpers import DATABASE
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import rows as _shared_rows
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t
from app.kernel.testing.viewport import assert_page_fits

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack
    from app.kernel.testing.vendor import ChatVendor, EmbeddingsVendor

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

# The wizard's German face (de-DE context, pinned in app/capabilities/conftest.py).
BASIS_HERO = t("setup.basis.heroTitle")
CONNECTION_HERO = t("setup.connection.heroTitle")
CONTINUE_TO_STRUCTURE = t("setup.basis.continue")
CONTINUE_TO_AI_RULES = t("setup.structure.continue")
CONTINUE_TO_CONNECTION = t("setup.aiRules.continue")
CONTINUE_TO_PROVISIONING = t("setup.connection.continue")
TITLE_MISSING = t("setup.basis.titleError")
BACK_TO_SHELF = t("setup.provisioning.cta.back")
LORE_CTA = t("setup.provisioning.cta.lore")
WORKSPACE_CTA = t("setup.provisioning.cta.workspace")

# The real shelf the writing capability shows at `/` once the instance is
# set up (Task 6's port of the shelf draft family). The welcome moved to
# `/setup` with the W3 handover; the shelf's own contract lives in
# ShelfPage.test and the writing E2E suite.
SHELF_TITLE = t("writing.shelf.title")

# The bundled archive's own facts (app/kernel/interchange/demos/im-stillen-wald):
# the demo path must land exactly these, never the typed ones.
DEMO_TITLE = "Im Stillen Wald"
DEMO_GENRE = "Literary"
DEMO_CHAPTERS = ["Das Flüstern im Wald", "Die Grenze zwischen Welten"]
DEMO_ENTITY_COUNT = 6
DEMO_RELATION_COUNT = 3


def _rows(statement: str, params: dict[str, object] | None = None) -> list[tuple[object, ...]]:
    """Thin wrapper over the shared reader (app/kernel/testing/db_rows)."""
    return _shared_rows(DATABASE, statement, params)


def _connect_the_stand_ins(
    page: Page, chat_vendor: ChatVendor, embed_vendor: EmbeddingsVendor
) -> None:
    """Traverse the connection step's real gate: both halves green against the
    stand-ins.

    The honest walkthrough path (Task 8's review finding): the presets read
    fills the provider select and materializes the first entry, the own entry
    „Benutzerdefiniert" takes the stand-ins' local URLs, and each half's
    „Verbindung prüfen" answers green before the step's „Weiter" unlocks.
    A local stand-in needs no key (127.0.0.1 is private); the key path is the
    connection leg's own subject.
    """
    llm = page.locator("section[aria-labelledby='connection-llm-title']")
    embed = page.locator("section[aria-labelledby='connection-embed-title']")

    # The presets read answers and the first entry is materialized into the
    # form: URL and suggested model ride with it.
    expect(llm.get_by_label(t("setup.connection.llm.baseUrl"))).to_have_value(
        "https://api.openai.com/v1"
    )
    page.get_by_label(t("setup.connection.llm.provider")).select_option("custom")
    llm.get_by_label(t("setup.connection.llm.baseUrl")).fill(chat_vendor.base_url)
    llm.get_by_label(t("setup.connection.llm.model")).fill("vendor-max")
    llm_probe = llm.get_by_role("button", name=t("setup.connection.llm.probe"))
    expect(llm_probe).to_be_enabled()
    llm_probe.click()
    # de-DE groups the milliseconds ("1.234 ms"), so the number part stays
    # open past three digits.
    expect(llm.get_by_text(re.compile(r"Verbindung steht · [\d.,]+ ms"))).to_be_visible()

    # The embedding half: the own endpoint, probed by value.
    embed.get_by_role("button", name=t("setup.connection.embed.mode.endpoint")).click()
    embed.get_by_label(t("setup.connection.embed.endpoint.baseUrl")).fill(embed_vendor.base_url)
    embed.get_by_label(t("setup.connection.embed.endpoint.model")).fill("vendor-embed")
    embed_probe = embed.get_by_test_id("embed-endpoint-probe")
    expect(embed_probe).to_be_enabled()
    embed_probe.click()
    expect(embed.get_by_text(re.compile(r"Verbindung steht · 384 Dimensionen"))).to_be_visible()


def _continue_into_connection(page: Page) -> None:
    """Walk from the AI-rules step into the connection step, and axe it.

    The axe floor runs after the catalogue read has answered — the embed
    cards are the face's own controls, so the check measures the loaded
    face, never a half-rendered one.
    """
    page.get_by_role("button", name=CONTINUE_TO_CONNECTION, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/connection"))
    expect(page.get_by_role("heading", name=CONNECTION_HERO)).to_be_visible()
    # Task 10 (D2): the WizardHeader is the one banner; its brand
    # wordmark is the one level-1 heading on every step face.
    expect(page.get_by_role("banner")).to_have_count(1)
    expect(page.get_by_role("heading", level=1, name=t("setup.welcome.wordmark"))).to_have_count(1)
    expect(
        page.locator("section[aria-labelledby='connection-embed-title']")
        .locator("[role='radio']")
        .first
    ).to_be_visible()
    assert_accessible(page)


def test_welcome_offers_the_three_real_demos_and_an_honest_import(page: Page, stack: Stack) -> None:
    """Spec (a): an uninstalled instance's `/` redirects to `/setup`, where the
    welcome opens — the three bundled demos as real doors into the wizard, the
    import honestly disabled."""
    page.goto(BASE + "/")

    # The unconfigured `/` hands off to setup's door; the welcome renders there.
    expect(page).to_have_url(BASE + "/setup")
    expect(page.get_by_role("heading", name=t("setup.welcome.heroTitle"))).to_be_visible()
    expect(page).to_have_title("Willkommen im Atelier — Narrare")

    # Each demo is the archive's own title and facts, and a door into the
    # wizard with its world preselected.
    for slug, title, genre, chapters in (
        ("dead-signal", "Dead Signal", "Science Fiction", 7),
        ("echoes-of-the-thornwall", "Echoes of the Thornwall", "Fantasy", 4),
        ("im-stillen-wald", "Im Stillen Wald", "Literary", 2),
    ):
        entry = page.get_by_role("link", name=f"»{title}«")
        expect(entry).to_be_visible()
        expect(entry).to_contain_text(f"{genre} • {chapters} Kap.")
        expect(entry).to_have_attribute("href", f"/setup/basis?demo={slug}")

    # The wizard's own door, and the import that does not exist yet.
    expect(page.get_by_role("link", name=t("setup.welcome.card1.cta"))).to_have_attribute(
        "href", "/setup/basis"
    )
    expect(page.get_by_role("button", name=t("setup.welcome.card3.cta"))).to_be_disabled()
    expect(page.get_by_text(t("setup.welcome.comingSoon"))).to_be_visible()

    # Task 10 (D2): the welcome header is the route's one banner and the
    # hero its one level-1 heading.
    expect(page.get_by_role("banner")).to_have_count(1)
    expect(page.get_by_role("heading", level=1)).to_have_count(1)
    # Task 10 (A9 overflow cells): the welcome fits its tablet-800 and
    # floor-320 widths — standalone pages scroll at document level by
    # design, so the height face is waived; both width faces run.
    page.set_viewport_size({"width": 800, "height": 900})
    assert_page_fits(page, document_scrolls=True)
    page.set_viewport_size({"width": 320, "height": 900})
    assert_page_fits(page, document_scrolls=True)
    page.set_viewport_size({"width": 1280, "height": 720})

    assert_accessible(page)


def test_the_blank_path_binds_every_answer_into_the_novel_row(
    page: Page, stack: Stack, chat_vendor: ChatVendor, embed_vendor: EmbeddingsVendor
) -> None:
    """Spec (b): title, two genre pills, target, typology, form, role and canon
    through all five steps — the connection gate traversed against the stand-in
    vendors — the provisioning checklist shows the facts, the way home leads to
    the real shelf, and the persisted novel and user rows carry every
    answer."""
    page.goto(BASE + "/")
    expect(page).to_have_url(BASE + "/setup")
    page.get_by_role("link", name=t("setup.welcome.card1.cta")).click()
    expect(page).to_have_url(re.compile(r"/setup/basis$"))
    expect(page.get_by_role("heading", name=BASIS_HERO)).to_be_visible()

    # Step 1 — the blank canvas: a title, two genres, a word target.
    page.get_by_label(t("setup.basis.titleLabel")).fill("Der Klang des Eises")
    page.get_by_role("button", name=t("setup.basis.genre.mystery"), exact=True).click()
    page.get_by_role("button", name=t("setup.basis.genre.literary"), exact=True).click()
    expect(
        page.get_by_role("button", name=t("setup.basis.genre.mystery"), exact=True)
    ).to_have_attribute("aria-pressed", "true")
    page.get_by_label(t("setup.basis.wordsLabel")).fill("80000")
    page.get_by_role("button", name=CONTINUE_TO_STRUCTURE, exact=True).click()

    # Step 2 — the mental model and the paradigm.
    expect(page).to_have_url(re.compile(r"/setup/structure"))
    page.get_by_role("radio", name=t("setup.structure.typology.plantser.label")).check()
    page.get_by_role("radio", name=t("setup.structure.form.herosJourney.label")).check()
    assert_accessible(page)
    page.get_by_role("button", name=CONTINUE_TO_AI_RULES, exact=True).click()

    # Step 3 — the partner's role and the canon's strictness (3 → 4).
    expect(page).to_have_url(re.compile(r"/setup/ai-rules"))
    page.get_by_role("radio", name=t("setup.aiRules.role.lektor.label")).check()
    canon = page.get_by_role("slider", name=t("setup.aiRules.canon.label"))
    expect(canon).to_have_value("3")
    canon.press("ArrowRight")
    expect(canon).to_have_value("4")
    assert_accessible(page)
    _continue_into_connection(page)

    # Step 4 — the connection: its real gate, both halves probed green
    # against the stand-in vendors (never a bypass, never the old copy).
    _connect_the_stand_ins(page, chat_vendor, embed_vendor)
    page.get_by_role("button", name=CONTINUE_TO_PROVISIONING, exact=True).click()

    # Step 5 — the one POST lands, and the checklist is the response's facts.
    expect(page).to_have_url(re.compile(r"/setup/provisioning"))
    expect(
        page.get_by_role("heading", name="Dein Atelier für „Der Klang des Eises“ wird gebunden.")
    ).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.readyStatus"))).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.item1"))).to_be_visible()
    expect(
        page.get_by_text("Mystery & Noir, Literarische Belletristik • Die Heldenreise")
    ).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.item2Blank"))).to_be_visible()
    expect(page.get_by_text("0 Kapitel bereit")).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.item3"))).to_be_visible()
    expect(page.get_by_text(t("setup.aiRules.role.lektor.label"), exact=True)).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.item4"))).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.ready"))).to_be_visible()
    assert_accessible(page)

    # The bound face's entry doors are the routes their labels name, scoped to
    # the book this POST created — no dead control and no "coming soon" note
    # beside a finish that just reported the book ready.
    (novel_id,) = _rows("SELECT id FROM novels")[0]
    expect(page.get_by_role("link", name=WORKSPACE_CTA)).to_have_attribute(
        "href", f"/novels/{novel_id}"
    )
    expect(page.get_by_role("link", name=LORE_CTA)).to_have_attribute(
        "href", f"/novels/{novel_id}/knowledge/graph"
    )
    expect(page.get_by_text(t("setup.welcome.comingSoon"))).to_have_count(0)

    # The shelf takes the root: the way home leads to the real shelf, and
    # its hero speaks the bound novel's own title and target — the row's
    # facts, never the draft's mock. The row below remains the honest check.
    page.get_by_role("link", name=BACK_TO_SHELF).click()
    expect(page).to_have_url(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    # Exact reads: the activity banner's goal line names the book too
    # (Task 10) — the hero's own heading and word pair are the exact faces.
    expect(page.get_by_role("heading", name="Der Klang des Eises", exact=True)).to_be_visible()
    expect(page.get_by_text("/ 80.000 Wörter", exact=True)).to_be_visible()
    assert_accessible(page)

    # The honest check: the row carries every answer — the joined genres, the
    # target, and all four wizard settings beside them.
    assert _rows(
        "SELECT title, genre, target_words, author_typology, dramatic_form,"
        " ai_role, canon_strictness FROM novels"
    ) == [
        (
            "Der Klang des Eises",
            "Mystery & Noir, Literarische Belletristik",
            80000,
            "plantser",
            "heros-journey",
            "lektor",
            4,
        )
    ]
    # The atelier's defaults are the same answers on the user row (#905).
    assert _rows("SELECT author_typology, dramatic_form, ai_role, canon_strictness FROM users") == [
        ("plantser", "heros-journey", "lektor", 4)
    ]
    # The blank path writes the novel and nothing else.
    assert _rows("SELECT id FROM chapters") == []
    assert _rows("SELECT id FROM entities") == []
    assert len(_rows("SELECT id FROM users")) == 1


def test_the_demo_path_keeps_the_archives_identity_and_binds_the_settings(
    page: Page, stack: Stack, chat_vendor: ChatVendor, embed_vendor: EmbeddingsVendor
) -> None:
    """Spec (c): the demo card locks title and genre to the archive; the POST
    carries the slug, the connection gate is traversed against the stand-in
    vendors, the way home leads to the real shelf, and the settings bind onto
    the imported novel and the user row — chapters and knowledge included."""
    page.goto(BASE + "/")
    expect(page).to_have_url(BASE + "/setup")
    page.get_by_role("link", name=f"»{DEMO_TITLE}«").click()
    expect(page).to_have_url(re.compile(r"/setup/basis\?demo=im-stillen-wald"))

    # Panel 2: the archive's identity, visibly locked — never silently dropped.
    bound_title = page.get_by_label(t("setup.basis.boundTitle"))
    expect(bound_title).to_be_disabled()
    expect(bound_title).to_have_value(DEMO_TITLE)
    bound_genre = page.get_by_label(t("setup.basis.boundGenre"))
    expect(bound_genre).to_be_disabled()
    expect(bound_genre).to_have_value(DEMO_GENRE)
    expect(page.get_by_text(t("setup.basis.lockNote"))).to_be_visible()
    assert_accessible(page)
    page.get_by_role("button", name=CONTINUE_TO_STRUCTURE, exact=True).click()

    # The settings are the user's own, on the demo path too.
    expect(page).to_have_url(re.compile(r"/setup/structure"))
    page.get_by_role("radio", name=t("setup.structure.typology.plotter.label")).check()
    page.get_by_role("radio", name=t("setup.structure.form.threeAct.label")).check()
    assert_accessible(page)
    page.get_by_role("button", name=CONTINUE_TO_AI_RULES, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/ai-rules"))
    page.get_by_role("radio", name=t("setup.aiRules.role.archivar.label")).check()
    canon = page.get_by_role("slider", name=t("setup.aiRules.canon.label"))
    canon.press("End")
    expect(canon).to_have_value("5")
    assert_accessible(page)
    _continue_into_connection(page)
    _connect_the_stand_ins(page, chat_vendor, embed_vendor)
    page.get_by_role("button", name=CONTINUE_TO_PROVISIONING, exact=True).click()

    # The bound checklist: the archive's genre, its chapters, the user's settings.
    expect(page).to_have_url(re.compile(r"/setup/provisioning"))
    expect(
        page.get_by_role("heading", name=f"Dein Atelier für „{DEMO_TITLE}“ wird gebunden.")
    ).to_be_visible()
    expect(page.get_by_text(f"{DEMO_GENRE} • Klassischer 3-Akt-Bogen")).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.item2"))).to_be_visible()
    expect(page.get_by_text("2 Kapitel bereit")).to_be_visible()
    expect(page.get_by_text(t("setup.aiRules.role.archivar.label"), exact=True)).to_be_visible()
    assert_accessible(page)

    # The shelf takes the root: the way home leads to the real shelf, and
    # its hero speaks the archive's own identity. The rows below remain the
    # honest check.
    page.get_by_role("link", name=BACK_TO_SHELF).click()
    expect(page).to_have_url(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    expect(page.get_by_role("heading", name=DEMO_TITLE, exact=True)).to_be_visible()
    assert_accessible(page)

    # The honest check: the archive's identity wins, the settings bind onto it,
    # and the demo's chapters and knowledge landed with it. The word target is
    # the wizard's standing default — the demo path posts it like every path.
    assert _rows(
        "SELECT title, author, genre, language, target_words, author_typology,"
        " dramatic_form, ai_role, canon_strictness FROM novels"
    ) == [
        (DEMO_TITLE, "Narrare Demo", DEMO_GENRE, "de", 65000, "plotter", "three-act", "archivar", 5)
    ]
    # The atelier's defaults are the same answers on the user row (#905).
    assert _rows("SELECT author_typology, dramatic_form, ai_role, canon_strictness FROM users") == [
        ("plotter", "three-act", "archivar", 5)
    ]
    assert _rows("SELECT title, position FROM chapters ORDER BY position") == [
        (DEMO_CHAPTERS[0], 0),
        (DEMO_CHAPTERS[1], 1),
    ]
    assert len(_rows("SELECT id FROM entities")) == DEMO_ENTITY_COUNT
    assert len(_rows("SELECT id FROM entity_relations")) == DEMO_RELATION_COUNT


def test_a_missing_title_blocks_continue_with_the_drafted_message(page: Page, stack: Stack) -> None:
    """Spec (d): no title, no continue — the drafted message says why, and a
    whitespace-only entry is no title either. Nothing is posted meanwhile."""
    page.goto(BASE + "/setup/basis")
    expect(page).to_have_url(re.compile(r"/setup/basis$"))

    # Task 10 (D2/D8): one banner, the WizardHeader's wordmark as the
    # one h1, and the title error wired beside its field by describedby.
    expect(page.get_by_role("banner")).to_have_count(1)
    expect(page.get_by_role("heading", level=1, name=t("setup.welcome.wordmark"))).to_be_visible()
    title = page.get_by_label(t("setup.basis.titleLabel"))
    expect(title).to_have_attribute("aria-invalid", "true")
    expect(title).to_have_attribute("aria-describedby", "basis-title-error")
    expect(page.locator("#basis-title-error")).to_have_text(TITLE_MISSING)
    expect(page.get_by_text(TITLE_MISSING)).to_be_visible()
    continue_button = page.get_by_role("button", name=CONTINUE_TO_STRUCTURE, exact=True)
    expect(continue_button).to_be_disabled()
    assert_accessible(page)

    # Whitespace is not a title: the draft keeps the entry, the block stays.
    title.fill("   ")
    expect(continue_button).to_be_disabled()
    expect(page.get_by_text(TITLE_MISSING)).to_be_visible()
    assert _rows("SELECT id FROM users") == []
    assert _rows("SELECT id FROM novels") == []

    # A real title lifts the block — the message goes, the door opens.
    title.fill("Die Prüferin")
    expect(continue_button).to_be_enabled()
    expect(page.get_by_text(TITLE_MISSING)).to_have_count(0)
    assert_accessible(page)


def test_provisioning_without_a_basis_redirects_and_never_posts(page: Page, stack: Stack) -> None:
    """Spec (e), the honest redirect: the provisioning step with an incomplete
    wizard state falls back to step one — the search rides along, and no POST
    happens."""
    page.goto(BASE + "/setup/provisioning")
    expect(page).to_have_url(re.compile(r"/setup/basis$"))
    expect(page.get_by_role("heading", name=BASIS_HERO)).to_be_visible()
    assert _rows("SELECT id FROM users") == []
    assert _rows("SELECT id FROM novels") == []

    # Settings without a basis are still no basis: the answers survive the
    # redirect, the write does not happen.
    page.goto(BASE + "/setup/provisioning?typology=plotter&form=three-act&role=lektor&canon=4")
    expect(page).to_have_url(re.compile(r"/setup/basis\?"))
    assert "typology=plotter" in page.url
    assert "form=three-act" in page.url
    assert "role=lektor" in page.url
    assert _rows("SELECT id FROM users") == []
    assert _rows("SELECT id FROM novels") == []


def test_the_wizard_state_survives_deep_links_and_a_returning_visit_shows_the_shelf(
    page: Page, stack: Stack, browser: Browser
) -> None:
    """Spec (e): the address is the wizard's memory — a refresh or a deep link
    mid-wizard keeps every answer and posts nothing. The keys are the one
    exception: a fresh load empties the secrets store, so the provisioning
    arrival guard sends a bare deep link back to the connection step, which
    re-asks for the keys while the answers ride the address. The walkthrough's
    way through is the explicit exception whose flag is address-borne —
    „Ohne KI fortfahren" — and step five posts once with it. Once bound, `/`
    shows the real shelf, in this browser and a fresh one; `/setup` and a step
    deep link redirect back to the shelf (an installed instance has no
    wizard)."""
    page.goto(BASE + "/setup/basis")
    page.get_by_label(t("setup.basis.titleLabel")).fill("Die Rückkehrerin")
    page.get_by_role("button", name=CONTINUE_TO_STRUCTURE, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/structure"))
    page.get_by_role("radio", name=t("setup.structure.typology.pantser.label")).check()
    page.get_by_role("radio", name=t("setup.structure.form.saveTheCat.label")).check()

    # A refresh mid-wizard lands on the same step with the same answers.
    page.reload()
    expect(
        page.get_by_role("radio", name=t("setup.structure.typology.pantser.label"))
    ).to_be_checked()
    expect(
        page.get_by_role("radio", name=t("setup.structure.form.saveTheCat.label"))
    ).to_be_checked()
    # Nothing has been posted: the state lives in the address alone.
    assert _rows("SELECT id FROM users") == []
    assert _rows("SELECT id FROM novels") == []

    # A deep link to step three carries the answers; a deep link back to step
    # two still finds them — and the role joined them on the way.
    search = page.url.split("?", 1)[1]
    page.goto(f"{BASE}/setup/ai-rules?{search}")
    page.get_by_role("radio", name=t("setup.aiRules.role.coautor.label")).check()
    search = page.url.split("?", 1)[1]
    page.goto(f"{BASE}/setup/structure?{search}")
    expect(
        page.get_by_role("radio", name=t("setup.structure.typology.pantser.label"))
    ).to_be_checked()
    expect(
        page.get_by_role("radio", name=t("setup.structure.form.saveTheCat.label"))
    ).to_be_checked()
    assert _rows("SELECT id FROM novels") == []

    # A bare deep link to step five no longer binds: without the store's ready
    # mark (a fresh load holds no keys) the arrival guard asks at the
    # connection step — the answers ride along.
    search = page.url.split("?", 1)[1]
    page.goto(f"{BASE}/setup/provisioning?{search}")
    expect(page).to_have_url(re.compile(r"/setup/connection"))
    expect(page.get_by_role("heading", name=CONNECTION_HERO)).to_be_visible()
    assert _rows("SELECT id FROM users") == []
    assert _rows("SELECT id FROM novels") == []

    # The walkthrough's way through is the address-borne exception: board 8's
    # question, the acknowledged checkbox, and „Weiter" with the flag.
    page.get_by_test_id("without-ai").click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text(t("app.aiOff.title"))).to_be_visible()
    expect(dialog.get_by_test_id("ai-off-continue")).to_be_disabled()
    dialog.get_by_test_id("ai-off-acknowledge").check()
    expect(dialog.get_by_test_id("ai-off-continue")).to_be_enabled()
    dialog.get_by_test_id("ai-off-continue").click()

    # Step five is the trigger: arriving with a complete basis and the flag
    # posts once, provisioning without AI (ai_disabled).
    expect(page).to_have_url(re.compile(r"/setup/provisioning"))
    expect(
        page.get_by_role("heading", name="Dein Atelier für „Die Rückkehrerin“ wird gebunden.")
    ).to_be_visible()
    assert _rows(
        "SELECT title, author_typology, dramatic_form, ai_role, canon_strictness FROM novels"
    ) == [("Die Rückkehrerin", "pantser", "save-the-cat", "coautor", 3)]
    assert _rows("SELECT ai_disabled FROM users") == [(True,)]
    assert _rows("SELECT id FROM embedding_profiles") == []

    # The returning visit: the instance remembers, not the browser. The shelf
    # takes the root, and its hero speaks the bound novel on every load.
    page.goto(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    expect(page.get_by_role("heading", name="Die Rückkehrerin", exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()

    # The inverse gate: an installed instance has no wizard. `/setup` and a
    # step deep link both redirect back to the shelf.
    page.goto(BASE + "/setup")
    expect(page).to_have_url(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    page.goto(BASE + "/setup/basis")
    expect(page).to_have_url(BASE + "/")

    # A second browser shares nothing but the API — and lands on the same shelf.
    # The hand-made context repeats the pinned locale (repo convention).
    other_context = browser.new_context(locale="de-DE")
    try:
        other = other_context.new_page()
        other.goto(BASE + "/")
        expect(other.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    finally:
        other_context.close()

    assert_accessible(page)


def test_the_language_contract_rides_one_home_and_the_chrome_frames_only_the_shelf(
    page: Page, stack: Stack, chat_vendor: ChatVendor, embed_vendor: EmbeddingsVendor
) -> None:
    """W4 Task 10 (D17 / D15, shelf rows 12 / 20): the welcome's and the
    wizard's switchers are the shared contract's pre-setup faces — the
    choice applies at once, the structural 409 keeps the mirror, a refresh
    speaks it without a write — and the guided flows stand chrome-less.
    The demo path binds through the connection step's real gate, traversed
    in German against the stand-in vendors; the provisioning seam carries
    the mirror into the row, and the row is the language's record."""
    page.goto(BASE + "/")
    expect(page).to_have_url(BASE + "/setup")

    # The welcome stands alone: no rail nav, no topbar search chip.
    expect(page.get_by_role("navigation", name=t("shell.nav.label"))).to_have_count(0)
    expect(page.get_by_role("button", name=t("shell.topbar.search"))).to_have_count(0)

    # The pre-setup switcher: English applies at once; the row cannot hold
    # it yet (409), the mirror keeps it across a refresh — nothing installed.
    # Await the write's structural 409 before reloading: a refresh that
    # aborts the write still in flight settles on the dying page.
    with page.expect_response(
        lambda r: r.request.method == "PATCH" and "/api/settings" in r.url
    ) as write:
        page.get_by_role("radio", name="English").click()
    expect(page.get_by_role("heading", name="Step in. Your unwritten work awaits.")).to_be_visible()
    assert write.value.status == 409
    page.reload()
    expect(page.get_by_role("heading", name="Step in. Your unwritten work awaits.")).to_be_visible()
    # The English face reads the German archive's English display title; the
    # archive itself keeps its own-language identity for the POST to import.
    expect(page.get_by_text("»In the Silent Forest«")).to_be_visible()
    expect(page.get_by_text("»Im Stillen Wald«")).to_have_count(0)
    assert _rows("SELECT id FROM users") == []

    # The wizard header carries the same contract — the step stands alone
    # too, and the mirrored choice is the step's own language.
    page.get_by_role("link", name="Set up the atelier").click()
    expect(page).to_have_url(re.compile(r"/setup/basis$"))
    expect(page.get_by_role("radio", name="English")).to_have_attribute("aria-checked", "true")
    expect(page.get_by_role("navigation", name=t("shell.nav.label"))).to_have_count(0)
    expect(
        page.get_by_role("heading", name="How would you like to begin your literary work?")
    ).to_be_visible()

    # The wizard's switcher is the same contract: back to German, the step
    # speaks it at once, the mirror holds — still no row.
    page.get_by_role("radio", name=t("locale.name")).click()
    expect(page.get_by_role("heading", name=BASIS_HERO)).to_be_visible()
    assert _rows("SELECT id FROM users") == []

    # The demo path binds with the wizard's answers; the provisioning seam
    # carries the mirror into the fresh row.
    page.goto(BASE + "/setup/basis?demo=im-stillen-wald")
    page.get_by_role("button", name=CONTINUE_TO_STRUCTURE, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/structure"))
    page.get_by_role("radio", name=t("setup.structure.typology.plotter.label")).check()
    page.get_by_role("radio", name=t("setup.structure.form.threeAct.label")).check()
    page.get_by_role("button", name=CONTINUE_TO_AI_RULES, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/ai-rules"))
    page.get_by_role("radio", name=t("setup.aiRules.role.archivar.label")).check()
    _continue_into_connection(page)
    _connect_the_stand_ins(page, chat_vendor, embed_vendor)
    page.get_by_role("button", name=CONTINUE_TO_PROVISIONING, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/provisioning"))
    expect(page.get_by_text(t("setup.provisioning.bound.ready"))).to_be_visible()

    # The bound shelf wears the chrome; the row holds the mirrored language.
    page.get_by_role("link", name=BACK_TO_SHELF).click()
    expect(page).to_have_url(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    expect(page.get_by_role("navigation", name=t("shell.nav.label"))).to_be_visible()
    expect(
        page.locator("header").get_by_role("button", name=t("shell.topbar.search"))
    ).to_be_disabled()
    assert _rows("SELECT locale FROM users") == [("de",)]
    assert_accessible(page)


def test_a_cross_origin_setup_write_is_refused_before_the_handler(page: Page, stack: Stack) -> None:
    """A foreign Origin on the real setup write is the guard's 403, not the
    route's 422.

    The payload is invalid on purpose: a request that reached FastAPI's body
    validation would answer 422. The uniform refusal proves the assembly
    boundary answered first, and the empty novel table proves nothing ran.
    """
    refusal = page.request.post(
        BASE + "/api/setup",
        headers={"Origin": "https://evil.example", "Content-Type": "application/json"},
        data='{"novel_title": ""}',
    )
    assert refusal.status == 403
    assert refusal.json() == {"detail": "cross-origin request refused"}
    assert _rows("SELECT id FROM novels") == []


def test_the_setup_skip_link_bypasses_the_banner(page: Page, stack: Stack) -> None:
    """H2: on the standalone welcome the skip link lands past the banner —
    focus reaches the skip-destination sentinel after the language
    radios, and the next Tab reaches the first content door, never a
    banner control. The one `<main>` landmark is preserved."""
    page.goto(BASE + "/")
    expect(page).to_have_url(BASE + "/setup")
    expect(page.get_by_role("heading", name=t("setup.welcome.heroTitle"))).to_be_visible()
    expect(page.get_by_role("main")).to_have_count(1)
    expect(page.get_by_role("banner")).to_have_count(1)

    skip = page.get_by_role("link", name=t("shell.skipToContent"), exact=True)
    expect(skip).to_have_count(1)
    page.keyboard.press("Tab")
    expect(skip).to_be_visible()
    assert skip.evaluate("el => el === document.activeElement")

    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement?.id") == "skip-destination"

    page.keyboard.press("Tab")
    # The first door after the banner is card 1's CTA (WelcomePage),
    # ahead of the demo links — and crucially not a language radio.
    expect(page.get_by_role("link", name=t("setup.welcome.card1.cta"))).to_be_focused()
    assert_accessible(page)
