# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The wizard connects a real provider and a downloaded model, end to end.

The leg walks spec §7's rows on the real stack: the wizard's fifth step
traversed through its actual gate — the language-model half probed green
against the chat stand-in (its ``http://127.0.0.1:…`` is private, so a key
is allowed and stored), the embedding half switched to the licensed test
entry, whose download unlocks only behind the licence checkbox, runs as a
real installation job against the ``files_vendor`` and settles ``ready``,
and whose catalogue probe loads the tiny model in the API process and
answers with its dimension. „Weiter" then binds the atelier: the one POST
re-proves the whole connection and provisions the default provider profile
and the active embedding profile — read back through the settings API on
the same, never-restarted API process, whose environment still names no
provider. The keys' contract rides along: the address never carries the
key, and a reload at provisioning sends the wizard back to the connection
step asking for it again (the store is memory, the answers are the
address). Every new face clears the axe WCAG A/AA floor.

The embedding endpoint branch („Benutzerdefiniert", probed by value against
the embeddings stand-in) is these tests' own way through the gate where the
catalogue download is not the subject: it keeps the two named key tests
order-independent under pytest-randomly, whatever state the download
walkthrough left the model directory in.
"""

import contextlib
import re
import threading
from collections.abc import Generator  # noqa: TC003  the generator's own return type
from typing import TYPE_CHECKING

import httpx
import pytest
from playwright.sync_api import FloatRect, Locator, Page, Route, expect

from app.capabilities.setup.e2e.helpers import DATABASE
from app.kernel.llm.presets import PRESETS
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import reset
from app.kernel.testing.db_rows import rows as _shared_rows
from app.kernel.testing.stack import API_URL, WEB_URL
from app.kernel.testing.texts import t
from app.kernel.testing.viewport import assert_page_fits

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack
    from app.kernel.testing.vendor import ChatVendor, EmbeddingsVendor, FilesVendor

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

BASIS_HERO = t("setup.basis.heroTitle")
CONNECTION_HERO = t("setup.connection.heroTitle")
CONTINUE_TO_STRUCTURE = t("setup.basis.continue")
CONTINUE_TO_AI_RULES = t("setup.structure.continue")
CONTINUE_TO_CONNECTION = t("setup.aiRules.continue")
CONTINUE_TO_PROVISIONING = t("setup.connection.continue")
GATE_HINT = t("setup.connection.gateHint")
SHELF_TITLE = t("writing.shelf.title")
LORE_CTA = t("setup.provisioning.cta.lore")
WORKSPACE_CTA = t("setup.provisioning.cta.workspace")
BACK_TO_SHELF = t("setup.provisioning.cta.back")

# The test catalog's ids (app/kernel/testing/assets/test-catalog.json): the
# first entry is the face's preselected card, the licensed one is the
# walkthrough's download — the single-file embedder's bytes under a repo of
# its own, behind the licence gate.
FIRST_ENTRY = "tiny-embedder-test"
LICENSED_ID = "tiny-licensed-test"

# A private endpoint's key: allowed (the stand-in is on this machine), typed,
# never sent anywhere but the probe and the one POST.
LLM_KEY = "sk-e2e-private-4242"


@pytest.fixture(autouse=True)
def fresh_instance(connection_stack: Stack) -> None:
    """Every test starts on a database nobody has set up yet.

    The conftest's same-named fixture pins the plain ``stack``; this leg runs
    on ``connection_stack``, so the override keeps the reset on this leg's
    own stack — and keeps the plain stack from spawning at all.
    """
    reset(DATABASE)


def _rows(statement: str, params: dict[str, object] | None = None) -> list[tuple[object, ...]]:
    """Thin wrapper over the shared reader (app/kernel/testing/db_rows)."""
    return _shared_rows(DATABASE, statement, params)


def _api() -> httpx.Client:
    """One client per call against this worker's stack — nothing to leak."""
    return httpx.Client(base_url=API_URL, timeout=30.0)


def _walk_to_connection(page: Page, title: str) -> None:
    """Basis → structure → ai-rules → connection, the wizard's own doors."""
    page.goto(BASE + "/setup/basis")
    expect(page.get_by_role("heading", name=BASIS_HERO)).to_be_visible()
    page.get_by_label(t("setup.basis.titleLabel")).fill(title)
    page.get_by_role("button", name=CONTINUE_TO_STRUCTURE, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/structure"))
    page.get_by_role("radio", name=t("setup.structure.typology.plantser.label")).check()
    page.get_by_role("radio", name=t("setup.structure.form.herosJourney.label")).check()
    page.get_by_role("button", name=CONTINUE_TO_AI_RULES, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/ai-rules"))
    page.get_by_role("radio", name=t("setup.aiRules.role.lektor.label")).check()
    page.get_by_role("button", name=CONTINUE_TO_CONNECTION, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/connection"))
    expect(page.get_by_role("heading", name=CONNECTION_HERO)).to_be_visible()


def _llm_section(page: Page) -> Locator:
    """The step's language-model card, so a shared control name stays one's."""
    return page.locator("section[aria-labelledby='connection-llm-title']")


def _embed_section(page: Page) -> Locator:
    """The step's embedding card, so a shared control name stays one's."""
    return page.locator("section[aria-labelledby='connection-embed-title']")


@contextlib.contextmanager
def _held_probe(
    page: Page, pattern: str, url_part: str
) -> Generator[tuple[list[Route], threading.Event]]:
    """Hold the probe POST at the route so the busy face can be asserted:
    the request reaches the handler and waits there (``reached``), the test
    asserts the door's spinner + busy word, then releases it with
    ``continue_`` and reads the real answer through ``expect_response``.
    Every other request passes straight through."""
    held: list[Route] = []
    reached = threading.Event()

    def _hold(route: Route) -> None:
        if route.request.method != "POST" or url_part not in route.request.url:
            route.continue_()
            return
        reached.set()
        held.append(route)

    page.route(pattern, _hold)
    try:
        yield held, reached
    finally:
        page.unroute(pattern, _hold)
        for route in held:
            with contextlib.suppress(Exception):
                route.continue_()


def _connect_llm(page: Page, chat_vendor: ChatVendor, *, key: str | None) -> None:
    """The language-model half, green against the chat stand-in.

    The presets read fills the select and materializes the first entry (the
    canon-default pattern) — then the own entry „Benutzerdefiniert" takes the
    stand-in's local URL, the model is typed, the key lives in the store, and
    the by-value probe answers green.
    """
    llm = _llm_section(page)
    provider = page.get_by_label(t("setup.connection.llm.provider"))
    expect(llm.get_by_label(t("setup.connection.llm.baseUrl"))).to_have_value(
        "https://api.openai.com/v1"
    )
    expect(provider).to_have_value("openai")
    assert provider.locator("option").count() == len(PRESETS) + 1
    provider.select_option("custom")
    llm.get_by_label(t("setup.connection.llm.baseUrl")).fill(chat_vendor.base_url)
    llm.get_by_label(t("setup.connection.llm.model")).fill("vendor-max")
    if key is not None:
        llm.get_by_label(t("setup.connection.llm.apiKey")).fill(key)
    probe = llm.get_by_role("button", name=t("setup.connection.llm.probe"))
    expect(probe).to_be_enabled()
    # Task 7: while the probe POST is held at the route, the door shows the
    # busy word with the shared spinner and stays disabled; release reads
    # the real green answer.
    with _held_probe(page, "**/api/settings/providers/probe", "/api/settings/providers/probe") as (
        held,
        reached,
    ):
        probe.click()
        busy = llm.get_by_role("button", name=t("setup.connection.llm.probing"))
        expect(busy).to_be_visible()
        expect(busy).to_be_disabled()
        expect(busy.locator(".animate-spin")).to_have_count(1)
        assert reached.wait(timeout=10), "the probe POST never reached the route handler"
        with page.expect_response(
            lambda answer: (
                answer.request.method == "POST" and "/api/settings/providers/probe" in answer.url
            )
        ) as answered:
            held.pop(0).continue_()
        assert answered.value.status == 200
    # de-DE groups the milliseconds ("1.234 ms"), so the number part stays
    # open past three digits.
    expect(llm.get_by_text(re.compile(r"Verbindung steht · [\d.,]+ ms"))).to_be_visible()


def _connect_embed_endpoint(page: Page, embed_vendor: EmbeddingsVendor) -> None:
    """The embedding half's endpoint branch, green against the stand-in."""
    embed = _embed_section(page)
    embed.get_by_role("button", name=t("setup.connection.embed.mode.endpoint")).click()
    embed.get_by_label(t("setup.connection.embed.endpoint.baseUrl")).fill(embed_vendor.base_url)
    embed.get_by_label(t("setup.connection.embed.endpoint.model")).fill("vendor-embed")
    probe = embed.get_by_test_id("embed-endpoint-probe")
    expect(probe).to_be_enabled()
    # Task 7: the endpoint probe door shows spinner + busy word while its
    # POST is held at the route, then the real green answer lands.
    with _held_probe(
        page,
        "**/api/settings/embedding-profiles/probe",
        "/api/settings/embedding-profiles/probe",
    ) as (held, reached):
        probe.click()
        busy = embed.get_by_test_id("embed-endpoint-probe")
        expect(busy).to_be_visible()
        expect(busy).to_be_disabled()
        expect(busy.locator(".animate-spin")).to_have_count(1)
        expect(busy).to_contain_text(t("setup.connection.embed.probing"))
        assert reached.wait(timeout=10), "the probe POST never reached the route handler"
        with page.expect_response(
            lambda answer: (
                answer.request.method == "POST"
                and "/api/settings/embedding-profiles/probe" in answer.url
            )
        ) as answered:
            held.pop(0).continue_()
        assert answered.value.status == 200
    expect(embed.get_by_text(re.compile(r"Verbindung steht · 384 Dimensionen"))).to_be_visible()


def _download_the_licensed_entry(page: Page, files_vendor: FilesVendor) -> None:
    """The embedding half's catalogue branch: preselected card, licensed
    download behind its checkbox, settled ``ready``, green probe with the
    entry's own dimension."""
    embed = _embed_section(page)
    first = page.get_by_test_id(f"embed-card-{FIRST_ENTRY}")
    expect(first).to_be_visible()
    # The card's radio — the selection dot, not the card itself — carries
    # the state (a radio wrapping the card would nest its controls).
    expect(page.get_by_test_id(f"embed-choice-{FIRST_ENTRY}")).to_have_attribute(
        "aria-checked", "true"
    )

    licensed = page.get_by_test_id(f"embed-card-{LICENSED_ID}")
    licensed.click()
    expect(page.get_by_test_id(f"embed-choice-{LICENSED_ID}")).to_have_attribute(
        "aria-checked", "true"
    )

    # D2's gate: the checkbox always shows on the gated, selected card, and
    # the download says why it is closed until the tick.
    download = page.get_by_test_id(f"embed-download-{LICENSED_ID}")
    licence = page.get_by_test_id(f"embed-licence-{LICENSED_ID}")
    expect(licence).to_be_visible()
    expect(download).to_be_disabled()
    expect(page.get_by_text(t("setup.connection.embed.licenceHint"))).to_be_visible()
    licence.check()
    expect(download).to_be_enabled()

    # The wizard's own door: a real installation job against the files
    # vendor; its face carries the card until the job settles and the
    # re-asked catalog says ``ready``. At 2.2 KB the job may settle between
    # the click and the first expect poll, so the click's effect is waited
    # for as either state: the transient downloading face or the settled
    # chip — the pipeline itself stays proven by the request log, the chip
    # and the probe assertions below.
    download.click()
    expect(download).to_have_count(0)
    downloading = page.get_by_test_id(f"embed-downloading-{LICENSED_ID}")
    verified = page.get_by_text(re.compile(r"Verifiziert · [\d,.]+ KB"))
    expect(downloading.or_(verified)).to_be_visible()
    expect(page.get_by_test_id(f"embed-probe-{LICENSED_ID}")).to_be_enabled(timeout=30_000)
    expect(verified).to_be_visible()
    # The job's word is backed by the wire: the vendor served the entry, its
    # model file and its tokenizer among the requests.
    served = [request.path for request in files_vendor.requests]
    assert any(
        path.endswith("/test/tiny-licensed-embedder/resolve/main/model.onnx") for path in served
    ), "the download never reached the files vendor"
    assert any(
        path.endswith("/test/tiny-licensed-embedder/resolve/main/tokenizer.json") for path in served
    )

    # The catalogue probe: the activation's own check — the tiny model loads
    # in the API process and answers with its dimension, nothing stored.
    probe = page.get_by_test_id(f"embed-probe-{LICENSED_ID}")
    probe.click()
    expect(embed.get_by_text(re.compile(r"Verbindung steht · 8 Dimensionen"))).to_be_visible()


def test_the_wizard_connects_a_provider_and_a_downloaded_model_end_to_end(
    page: Page,
    connection_stack: Stack,
    chat_vendor: ChatVendor,
    files_vendor: FilesVendor,
) -> None:
    """The whole walk: `/` hands to the wizard, the connection gate is
    traversed for real (preset read, custom endpoint, licensed download,
    both probes green), step five binds, the shelf takes the root — and the
    settings API serves the provisioned profiles from the same, never
    restarted API process whose environment still names no provider."""
    page.goto(BASE + "/")
    expect(page).to_have_url(BASE + "/setup")
    page.get_by_role("link", name=t("setup.welcome.card1.cta")).click()
    expect(page).to_have_url(re.compile(r"/setup/basis$"))
    expect(page.get_by_role("heading", name=BASIS_HERO)).to_be_visible()

    title = "Die Kartographin"
    page.get_by_label(t("setup.basis.titleLabel")).fill(title)
    page.get_by_role("button", name=t("setup.basis.genre.mystery"), exact=True).click()
    page.get_by_role("button", name=CONTINUE_TO_STRUCTURE, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/structure"))
    page.get_by_role("radio", name=t("setup.structure.typology.plantser.label")).check()
    page.get_by_role("radio", name=t("setup.structure.form.herosJourney.label")).check()
    page.get_by_role("button", name=CONTINUE_TO_AI_RULES, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/ai-rules"))
    page.get_by_role("radio", name=t("setup.aiRules.role.lektor.label")).check()
    page.get_by_role("button", name=CONTINUE_TO_CONNECTION, exact=True).click()
    expect(page).to_have_url(re.compile(r"/setup/connection"))
    expect(page.get_by_role("heading", name=CONNECTION_HERO)).to_be_visible()
    # The catalogue read's cards are the face's own controls: axe measures
    # the loaded face, never a half-rendered one.
    expect(page.get_by_test_id(f"embed-card-{FIRST_ENTRY}")).to_be_visible()
    assert_accessible(page)
    # The floor the gap doc's F4 row promises for these boards, at the
    # audit's floor-320 cell (Task 10 tightened it from 360: the
    # connection page-scroll cell measured 326px at a 320 viewport). The
    # wizard is a chrome-less standalone route that
    # scrolls at document level by design (no shell #main scroll container),
    # so the height face is the caller's to waive — both width faces run
    # unchanged. Restored afterwards, so the walk's later faces keep the
    # desktop view.
    page.set_viewport_size({"width": 320, "height": 800})
    assert_page_fits(page, document_scrolls=True)
    # Review I1 proof at the floor: exactly one level-1 heading and it is
    # VISIBLE below `md` (the stepper nav is hidden there — the h1 lives
    # in the always-visible brand block, never inside that nav).
    expect(page.get_by_role("heading", level=1)).to_have_count(1)
    expect(page.get_by_role("heading", level=1)).to_be_visible()

    # Task 10 (D3 rendered proof, Tasks 6-7 precedent): the focusable
    # embedding radio carries a 24px hit area at the audit floor — its
    # 16px ring is the dense glyph inside the 24px target.
    def measures_at_least_24(label: str, box: FloatRect | None) -> None:
        assert box is not None, label
        assert box["width"] >= 24 and box["height"] >= 24, (label, box)

    choice = page.get_by_test_id(f"embed-choice-{FIRST_ENTRY}")
    expect(choice).to_be_visible()
    measures_at_least_24("embedding radio at floor 320", choice.bounding_box())
    page.set_viewport_size({"width": 1280, "height": 720})

    _connect_llm(page, chat_vendor, key=LLM_KEY)
    _download_the_licensed_entry(page, files_vendor)
    assert_accessible(page)

    # The gate opened — the hint is gone, „Weiter" answers.
    weiter = page.get_by_role("button", name=CONTINUE_TO_PROVISIONING, exact=True)
    expect(weiter).to_be_enabled()
    expect(page.get_by_text(GATE_HINT)).to_have_count(0)
    weiter.click()
    expect(page).to_have_url(re.compile(r"/setup/provisioning"))

    # The bound checklist is the POST response's facts.
    expect(
        page.get_by_role("heading", name=f"Dein Atelier für „{title}“ wird gebunden.")
    ).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.readyStatus"))).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.item1"))).to_be_visible()
    expect(page.get_by_text("Mystery & Noir • Die Heldenreise")).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.item2Blank"))).to_be_visible()
    expect(page.get_by_text("0 Kapitel bereit")).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.item3"))).to_be_visible()
    expect(page.get_by_text(t("setup.aiRules.role.lektor.label"), exact=True)).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.item4"))).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.ready"))).to_be_visible()
    assert_accessible(page)

    # The bound face's doors scope to the book this POST created, and the
    # way home leads to the real shelf.
    (novel_id,) = _rows("SELECT id FROM novels")[0]
    expect(page.get_by_role("link", name=LORE_CTA)).to_have_attribute(
        "href", f"/novels/{novel_id}/knowledge/graph"
    )
    expect(page.get_by_role("link", name=WORKSPACE_CTA)).to_have_attribute(
        "href", f"/novels/{novel_id}"
    )
    page.get_by_role("link", name=BACK_TO_SHELF).click()
    expect(page).to_have_url(BASE + "/")
    expect(page.get_by_role("heading", name=SHELF_TITLE)).to_be_visible()
    expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
    assert_accessible(page)

    # The profiles serve, without env and without a restart: the same API
    # process reads them out of the rows the POST committed. The driver is
    # the resolution's word for "a real provider answers", the provider and
    # its default model are the LLM half's rows, the embedding profile the
    # catalogue branch's — active, licensed, dimension 8.
    with _api() as client:
        driver = client.get("/api/settings/driver")
        assert driver.status_code == 200, driver.text
        assert driver.json()["kind"] == "configured"
        providers = client.get("/api/settings/providers").json()
        assert len(providers) == 1
        assert providers[0]["kind"] == "openai-chat"
        assert providers[0]["base_url"] == chat_vendor.base_url
        assert providers[0]["api_key_mask"] == f"sk-…{LLM_KEY[-4:]}"
        models = client.get("/api/settings/models").json()
        assert len(models) == 1
        assert models[0]["model"] == "vendor-max"
        assert models[0]["is_default"] is True
        profiles = client.get("/api/settings/embedding-profiles").json()
        assert len(profiles) == 1
        profile = profiles[0]
        assert profile["kind"] == "onnx"
        assert profile["model"] == LICENSED_ID
        assert profile["dimensions"] == 8
        assert profile["is_active"] is True
        assert profile["license_accepted_at"] is not None
        assert profile["last_check_ok"] is True
    assert connection_stack.environment["NARRE_EMBEDDING_PROVIDER"] == ""
    assert connection_stack.environment["NARRE_EMBEDDING_MODEL"] == ""

    # The rows agree with the screen: the wizard's answers and the keyed way
    # forward (no „ohne KI" exception, no embedding profile missing).
    assert _rows(
        "SELECT title, genre, target_words, author_typology, dramatic_form,"
        " ai_role, canon_strictness FROM novels"
    ) == [(title, "Mystery & Noir", 65000, "plantser", "heros-journey", "lektor", 3)]
    assert _rows("SELECT ai_disabled FROM users") == [(False,)]


def test_location_search_never_carries_a_key(
    page: Page,
    connection_stack: Stack,
    chat_vendor: ChatVendor,
    embed_vendor: EmbeddingsVendor,
) -> None:
    """Spec §7, "Keys stay out of the URL": the key is typed, the wizard
    navigates on, and the address — the only thing a refresh or a shared
    link carries — never shows a character of it. The row the POST commits
    keeps the masked hint, not the plaintext."""
    title = "Der Zweitanker"
    _walk_to_connection(page, title)
    _connect_llm(page, chat_vendor, key=LLM_KEY)
    assert LLM_KEY not in page.url
    _connect_embed_endpoint(page, embed_vendor)

    weiter = page.get_by_role("button", name=CONTINUE_TO_PROVISIONING, exact=True)
    expect(weiter).to_be_enabled()
    weiter.click()
    expect(page).to_have_url(re.compile(r"/setup/provisioning"))
    assert LLM_KEY not in page.url

    # The bind lands, and the stored row carries the mask — the plaintext
    # rode the store and the POST body, never the address.
    expect(
        page.get_by_role("heading", name=f"Dein Atelier für „{title}“ wird gebunden.")
    ).to_be_visible()
    stored = _rows("SELECT api_key, api_key_hint FROM llm_providers")[0]
    assert stored[1] == LLM_KEY[-4:]
    assert LLM_KEY not in str(stored[0])


def test_a_reload_asks_for_the_key_again(
    page: Page,
    connection_stack: Stack,
    chat_vendor: ChatVendor,
    embed_vendor: EmbeddingsVendor,
) -> None:
    """Spec §5.6, literally: a reload at provisioning returns to the
    connection step asking for the key — the store is memory, the answers
    are the address. The one POST is held off the wire so the reload meets
    the arrival guard on an uninstalled instance deterministically, not by
    winning a race against the bind."""
    page.route("**/api/setup", lambda route: route.abort())
    title = "Die Nachtblende"
    _walk_to_connection(page, title)
    _connect_llm(page, chat_vendor, key=LLM_KEY)
    _connect_embed_endpoint(page, embed_vendor)

    weiter = page.get_by_role("button", name=CONTINUE_TO_PROVISIONING, exact=True)
    expect(weiter).to_be_enabled()
    weiter.click()
    expect(page).to_have_url(re.compile(r"/setup/provisioning"))
    page.reload()

    # The guard sent the wizard back to the connection step: key asked again
    # (the field is empty, the strip is back on the probe), the model not
    # re-asked (the address kept it) — and the key is not in the address the
    # reload landed on either (spec §7: never, also after the reload) —,
    # nothing posted.
    expect(page).to_have_url(re.compile(r"/setup/connection"))
    assert LLM_KEY not in page.url
    expect(page.get_by_role("heading", name=CONNECTION_HERO)).to_be_visible()
    llm = _llm_section(page)
    expect(llm.get_by_label(t("setup.connection.llm.apiKey"))).to_have_value("")
    expect(llm.get_by_label(t("setup.connection.llm.baseUrl"))).to_have_value(chat_vendor.base_url)
    expect(llm.get_by_label(t("setup.connection.llm.model"))).to_have_value("vendor-max")
    expect(llm.get_by_role("button", name=t("setup.connection.llm.probe"))).to_be_visible()
    expect(llm.get_by_text(re.compile(r"Verbindung steht"))).to_have_count(0)
    assert _rows("SELECT id FROM users") == []
    assert _rows("SELECT id FROM novels") == []
    # The address kept the endpoint branch, so the face's controls are the
    # endpoint form's — axe measures the loaded face, not a half-rendered one.
    expect(_embed_section(page).get_by_test_id("embed-endpoint-probe")).to_be_visible()
    assert_accessible(page)
