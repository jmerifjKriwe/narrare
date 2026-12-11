# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""No AI is explicit (spec §7's row and the phone floor), on the real stack.

The leg binds an atelier the honest way: the connection step's language-model
check dies against a dead endpoint, „Weiter" stays closed, and the
„Ohne KI fortfahren" confirmation with its one acknowledging checkbox is the
only way past it. What the flag then means is proven on the same stack: every
AI door answers the coded ``ai-disabled`` refusal — the driver read the word
``disabled``, the 409 JSON family and the prompts live test the coded
refusal, the two streaming doors the byte-exact SSE error frame — while the
provider-free prompts preview stays out of the door list and keeps working.
The wizard step clears the axe WCAG A/AA floor on every new face and the
phone floor with its document-scroll waiver (the shell's diagnose card and
its dark face live in the AI-rules sibling module
``test_no_ai_ai_rules_e2e.py`` — one ``acquire_stack`` key per module, since
a module-scoped fixture holds its Stack for the whole module and the
handover would leave the other family's API stopped).

The doors' state rides the wizard's own one POST (``POST /api/setup`` with
the flag, no connection): the browser walk that reaches it through the red
probe and the confirmation is the red-probe test's subject, and the doors
need exactly the state it binds — so they ride the same POST directly
instead of re-walking the wizard. The flag shadows every tier, so the fake
floor the app's conftest allows cannot reach these answers.
"""

import re
from typing import TYPE_CHECKING

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from app.capabilities.setup.e2e.helpers import DATABASE
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import reset
from app.kernel.testing.db_rows import rows as _shared_rows
from app.kernel.testing.stack import API_URL, WEB_URL
from app.kernel.testing.texts import t
from app.kernel.testing.viewport import assert_page_fits

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

# The wizard's doors (the connection leg's own words — the walk rides them).
BASIS_HERO = t("setup.basis.heroTitle")
CONNECTION_HERO = t("setup.connection.heroTitle")
CONTINUE_TO_STRUCTURE = t("setup.basis.continue")
CONTINUE_TO_AI_RULES = t("setup.structure.continue")
CONTINUE_TO_CONNECTION = t("setup.aiRules.continue")
CONTINUE_TO_PROVISIONING = t("setup.connection.continue")
GATE_HINT = t("setup.connection.gateHint")

# The test catalog's preselected entry: the embedding face is loaded when the
# card stands, so axe and the fit measure a rendered face, never a half one.
FIRST_ENTRY = "tiny-embedder-test"

# The red probe's face: the discard port — nothing on this machine listens
# there, so the check fails fast with the honest sentence and its retry.
DEAD_URL = "http://127.0.0.1:9"
PROBE_FAILED = "Endpunkt nicht erreichbar"
PROBE_RETRY = t("setup.connection.llm.retry")

# The shared confirmation's words (the shell's app.aiOff.* catalog).
AI_OFF_TITLE = t("app.aiOff.title")

# The code the switch outranks every tier with, the word the driver read
# answers while it stands, and the one SSE error frame the streaming doors
# answer byte-exactly.
CODE = "ai-disabled"
DRIVER_DISABLED = "disabled"
SSE_ERROR_FRAME = 'event: error\ndata: {"code": "ai-disabled"}\n\n'


@pytest.fixture(autouse=True)
def fresh_instance() -> None:
    """No plain stack here: the reset rides ``no_ai_instance``, this module's
    one stack family. The shadow is load-bearing twice over: it keeps the
    conftest's same-named fixture (which pins the plain ``stack``) from
    spawning it, and a plain ``setup`` acquisition would also *stop* this
    module's own API through the handover loop
    (``acquire_stack`` stops every other cached stack) — the shadow is what
    keeps the module's primary stack alive.
    """
    return None


@pytest.fixture
def no_ai_instance(connection_stack: Stack) -> Stack:
    """A fresh database on the wizard's own stack."""
    reset(DATABASE)
    return connection_stack


def _rows(statement: str, params: dict[str, object] | None = None) -> list[tuple[object, ...]]:
    """Thin wrapper over the shared reader (app/kernel/testing/db_rows)."""
    return _shared_rows(DATABASE, statement, params)


def _api() -> httpx.Client:
    """One client per call against this worker's stack — nothing to leak."""
    return httpx.Client(base_url=API_URL, timeout=30.0)


def _bind_without_ai(title: str) -> str:
    """The one POST the wizard's acknowledged „Weiter" leads to: the answers
    ride with ``ai_disabled`` and no connection — and return the novel's id.

    The browser walk that reaches this POST through the red probe and the
    confirmation is the red-probe test's subject; the doors need exactly the
    state it binds, so they ride the same POST directly instead of
    re-walking the wizard.
    """
    with _api() as client:
        response = client.post("/api/setup", json={"novel_title": title, "ai_disabled": True})
        assert response.status_code == 201, response.text
        result = response.json()
    assert result["novel_title"] == title
    return str(result["novel_id"])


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


def test_the_red_probe_yields_only_to_the_acknowledged_confirmation(
    page: Page, no_ai_instance: Stack
) -> None:
    """Spec §7, "No AI is explicit": the walk reaches the connection step and
    its language-model check dies against a dead endpoint — „Weiter" stays
    honestly closed — and the only way past is the shared confirmation's one
    acknowledging checkbox. Step five then binds with the flag, and the state
    behind the bound face is the honest word: no model half provisioned, the
    driver read answering ``disabled``."""
    title = "Die Vermessung der Nacht"
    _walk_to_connection(page, title)

    # The presets read materialized the first preset; its address dies here —
    # a private endpoint (this machine), so the gate asks no key and the
    # probe runs. The red box with its retry is the check's own answer.
    llm = _llm_section(page)
    expect(llm.get_by_label(t("setup.connection.llm.baseUrl"))).to_have_value(
        "https://api.openai.com/v1"
    )
    llm.get_by_label(t("setup.connection.llm.baseUrl")).fill(DEAD_URL)
    probe = llm.get_by_role("button", name=t("setup.connection.llm.probe"))
    expect(probe).to_be_enabled()
    probe.click()
    expect(llm.get_by_text(PROBE_FAILED)).to_be_visible()
    expect(llm.get_by_role("button", name=PROBE_RETRY)).to_be_visible()

    # The gate stays closed on a red half: „Weiter" disabled, the hint's why.
    weiter = page.get_by_role("button", name=CONTINUE_TO_PROVISIONING, exact=True)
    expect(weiter).to_be_disabled()
    expect(page.get_by_text(GATE_HINT)).to_be_visible()
    assert_accessible(page)

    # The phone floor over the red face. The wizard is a chrome-less
    # standalone route that scrolls at document level by design (no shell
    # #main scroll container), so the height face is the caller's to waive —
    # both width faces run unchanged. Restored afterwards, so the walk's
    # later faces keep the desktop view.
    expect(page.get_by_test_id(f"embed-card-{FIRST_ENTRY}")).to_be_visible()
    page.set_viewport_size({"width": 360, "height": 800})
    assert_page_fits(page, document_scrolls=True)
    page.set_viewport_size({"width": 1280, "height": 720})

    # The only way past: the shared confirmation — its checkbox the gate.
    page.get_by_test_id("without-ai").click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text(AI_OFF_TITLE)).to_be_visible()
    expect(dialog.get_by_test_id("ai-off-continue")).to_be_disabled()
    assert_accessible(page)
    dialog.get_by_test_id("ai-off-acknowledge").check()
    expect(dialog.get_by_test_id("ai-off-continue")).to_be_enabled()
    dialog.get_by_test_id("ai-off-continue").click()

    # Step five binds, the checklist is the bound face — and the flag is the
    # state behind it.
    expect(page).to_have_url(re.compile(r"/setup/provisioning"))
    expect(
        page.get_by_role("heading", name=f"Dein Atelier für „{title}“ wird gebunden.")
    ).to_be_visible()
    expect(page.get_by_text(t("setup.provisioning.bound.ready"))).to_be_visible()
    assert_accessible(page)

    assert _rows("SELECT ai_disabled FROM users") == [(True,)]
    assert _rows("SELECT count(*) FROM llm_providers") == [(0,)]
    assert _rows("SELECT count(*) FROM embedding_profiles") == [(0,)]
    with _api() as client:
        driver = client.get("/api/settings/driver")
        assert driver.status_code == 200, driver.text
        assert driver.json()["kind"] == DRIVER_DISABLED


def test_every_door_answers_ai_disabled(no_ai_instance: Stack) -> None:
    """Spec §7's door list, driven against the spawned API: bound through the
    walk's own POST with the flag standing, the driver read answers
    ``disabled`` and every AI door names the user's own switch, never a
    missing model — the 409 JSON family, the prompts live test, and the two
    streaming doors byte-exactly. The prompts preview is provider-free and
    stays out of the door list: it answers while AI is off."""
    novel_id = _bind_without_ai("Der Zweitanker")
    with _api() as client:
        # The chapter and scene the two writing doors ride — none of it AI.
        chapter = client.post(f"/api/writing/novels/{novel_id}/chapters", json={"title": "Ankunft"})
        assert chapter.status_code == 201, chapter.text
        chapter_id = str(chapter.json()["id"])
        scene = client.post(f"/api/writing/chapters/{chapter_id}/scenes", json={"body": ""})
        assert scene.status_code == 201, scene.text
        scene_id = str(scene.json()["id"])

        driver = client.get("/api/settings/driver")
        assert driver.status_code == 200, driver.text
        assert driver.json()["kind"] == DRIVER_DISABLED

        refused = [
            client.post(
                "/api/knowledge/documents",
                files={"file": ("Notiz.md", b"Erster Text.", "text/plain")},
            ),
            client.post("/api/knowledge/reembed"),
            client.post("/api/knowledge/search", json={"query": "Leuchtturm"}),
            client.post(f"/api/knowledge/extraction/{novel_id}", json={"chapter_id": chapter_id}),
            client.post(f"/api/knowledge/consistency/{novel_id}"),
            client.post("/api/prompts/writing.continuation/live-test"),
        ]
        for response in refused:
            assert response.status_code == 409, response.text
            assert response.json()["detail"]["code"] == CODE
            assert "llm-not-configured" not in response.text

        streamed = [
            client.post(f"/api/writing/scenes/{scene_id}/continue", json={}),
            client.post("/api/chat/ask", json={"question": "Wo war der Leuchtturm?"}),
        ]
        for response in streamed:
            assert response.status_code == 200, response.text
            assert response.text == SSE_ERROR_FRAME

        # The preview renders with no provider behind it — the door list's
        # honest exception, not an omission.
        preview = client.post("/api/prompts/writing.continuation/preview")
        assert preview.status_code == 200, preview.text
