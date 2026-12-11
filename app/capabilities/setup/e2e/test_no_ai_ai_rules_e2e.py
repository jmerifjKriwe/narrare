# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The AI rules diagnose card on a switched-off instance, on the real stack.

Task 10's face on the real stack: the off face („KI ist ausgeschaltet")
names the master switch, the switch turns AI on with one PATCH (no
confirmation) and the card falls back to the unconfigured face with its
provider-form link; turning it off again opens the shared confirmation —
„Zurück" is the safe answer and writes nothing, the acknowledged „Weiter"
is the only write. The phone floor runs all three fit faces (the page lives
in the shell), and the dark boot keeps the same axe WCAG A/AA floor, the
shared confirmation on it included.

These faces ride their own blanked-fake stack (``acquire_stack
("setup", …, env=…)`` with the fake floor blanked in its ``env``): the
app's conftest allows the development fake for every E2E run, so on the
wizard's own connection stack a
switched-on, unconfigured instance answers the driver read with the fake
floor's word — a true sentence on a dev stack, but not the spec sentence
this leg owes (``unconfigured`` with the provider-form link). One
``acquire_stack`` key per module, deliberately: a module-scoped fixture
holds its Stack for the whole module, and ``acquire_stack`` stops every
other cached stack on each acquisition — two keys in one shuffled module
would leave one family's API stopped or swapped mid-module (the settings
suite's one-key-per-module shape is the pattern this follows; its bare
``stack`` proves the same unconfigured face there).
"""

from collections.abc import Iterator  # noqa: TC003
from typing import TYPE_CHECKING

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.capabilities.setup.e2e.helpers import DATABASE
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.db_rows import reset
from app.kernel.testing.db_rows import rows as _shared_rows
from app.kernel.testing.stack import API_URL, ATTACH, WEB_URL, acquire_stack
from app.kernel.testing.texts import t
from app.kernel.testing.viewport import assert_page_fits

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

# The shared confirmation's words (the shell's app.aiOff.* catalog).
AI_OFF_TITLE = t("app.aiOff.title")
AI_OFF_BACK = t("app.aiOff.back")

# The AI rules page's and the diagnose card's own words (de-DE context).
AI_RULES_HEADING = t("settings.ai.heading")
PROVIDER_SECTION = t("settings.ai.section.providers")
OFF_FACE_TITLE = t("settings.ai.diag.disabledTitle")
SWITCH_ON = t("settings.ai.diag.switchOn")
SWITCH_OFF = t("settings.ai.diag.switchOff")
UNCONFIGURED_TITLE = t("settings.ai.diag.unconfiguredTitle")


@pytest.fixture(autouse=True)
def fresh_instance() -> None:
    """No plain stack here: the reset rides ``ai_rules_instance``, this
    module's one stack family. The shadow is load-bearing twice over: it
    keeps the conftest's same-named fixture (which pins the plain ``stack``)
    from spawning it, and a plain ``setup`` acquisition would also *stop*
    this module's own API through the handover loop (``acquire_stack``
    stops every other cached stack) — the shadow is what keeps the module's
    primary stack alive.
    """
    return None


@pytest.fixture(scope="module")
def ai_rules_stack() -> Iterator[Stack]:
    """The AI-rules faces' stack: the setup stack with the development fake
    floor off (the docstring above carries the why)."""
    if ATTACH:
        pytest.skip(
            "the AI-rules leg needs the spawned stack's own environment"
            " (the fake floor off); an attached instance brings its own"
            " configuration"
        )
    running = acquire_stack(
        "setup",
        database=DATABASE,
        seed_user=False,
        env={
            "NARRE_ALLOW_FAKE": "",
            "NARRE_LLM_PROVIDER": "",
            "NARRE_EMBEDDING_PROVIDER": "",
        },
    )
    yield running


@pytest.fixture
def ai_rules_instance(ai_rules_stack: Stack) -> Stack:
    """A fresh database on the fake-floor-off stack, so the driver read's
    word for a bound, unconfigured instance is ``unconfigured``."""
    reset(DATABASE)
    return ai_rules_stack


def _rows(statement: str, params: dict[str, object] | None = None) -> list[tuple[object, ...]]:
    """Thin wrapper over the shared reader (app/kernel/testing/db_rows)."""
    return _shared_rows(DATABASE, statement, params)


def _api() -> httpx.Client:
    """One client per call against this worker's stack — nothing to leak."""
    return httpx.Client(base_url=API_URL, timeout=30.0)


def _bind_without_ai(title: str) -> str:
    """The one POST the wizard's acknowledged „Weiter" leads to: the answers
    ride with ``ai_disabled`` and no connection — the state the card faces
    need. The browser walk that reaches this POST is the red-probe test's
    subject in ``test_no_ai_e2e.py``."""
    with _api() as client:
        response = client.post("/api/setup", json={"novel_title": title, "ai_disabled": True})
        assert response.status_code == 201, response.text
        result = response.json()
    assert result["novel_title"] == title
    return str(result["novel_id"])


def _patch_theme(theme: str) -> None:
    """The settings row's theme — the shell adopts it at boot (dark face)."""
    with _api() as client:
        response = client.patch("/api/settings/theme", json={"theme": theme})
    response.raise_for_status()


def _expect_ai_rules_ready(page: Page) -> None:
    """The AI rules page's ready face: the testid stood, the strict reads
    answered (the provider section's heading is behind the read gate)."""
    expect(page.get_by_test_id("ai-rules-page")).to_be_visible()
    expect(page.get_by_role("heading", name=AI_RULES_HEADING)).to_be_visible()
    expect(page.get_by_role("heading", name=PROVIDER_SECTION)).to_be_visible()


def _goto_ai_rules(page: Page) -> None:
    """Open the shell's AI rules page and wait for its ready face."""
    page.goto(f"{BASE}/settings/ai-regeln")
    _expect_ai_rules_ready(page)


def test_the_diagnose_card_switches_ai_on_at_once_and_off_through_the_dialog(
    page: Page, ai_rules_instance: Stack
) -> None:
    """Task 10's face on the real stack: the off face names the switch, the
    switch turns AI on with one PATCH (no confirmation) and the card falls
    back to the unconfigured face with its provider-form link; turning it off
    again opens the shared confirmation — „Zurück" is the safe answer and
    writes nothing, the acknowledged „Weiter" is the only write."""
    _bind_without_ai("Die Kartographin der Nacht")
    _goto_ai_rules(page)

    card = page.get_by_test_id("driver-card")
    expect(card).to_have_attribute("data-driver-kind", "disabled")
    expect(card.get_by_role("heading", name=OFF_FACE_TITLE)).to_be_visible()
    switch = card.get_by_role("switch", name=SWITCH_ON)
    expect(switch).to_have_attribute("aria-checked", "false")
    assert_accessible(page)

    # Off → on: the PATCH lands at once, and the driver refetch brings the
    # unconfigured face — the provider-form link is the way forward.
    switch.click()
    card = page.get_by_test_id("driver-card")
    expect(card).to_have_attribute("data-driver-kind", "unconfigured")
    # The on-state cards speak their title in a span, not a heading (only the
    # off face's warning card owns an h3).
    expect(card.get_by_text(UNCONFIGURED_TITLE)).to_be_visible()
    expect(card.get_by_role("link", name=PROVIDER_SECTION)).to_have_attribute(
        "href", "#sektion-provider"
    )
    expect(card.get_by_role("switch", name=SWITCH_OFF)).to_have_attribute("aria-checked", "true")
    # The card swap re-mounted the row; the keyboard keeps its place.
    expect(card.get_by_role("switch", name=SWITCH_OFF)).to_be_focused()
    with _api() as client:
        driver = client.get("/api/settings/driver")
        assert driver.status_code == 200, driver.text
        assert driver.json()["kind"] == "unconfigured"
    assert _rows("SELECT ai_disabled FROM users") == [(False,)]
    assert_accessible(page)

    # On → off: the shared confirmation first; „Zurück" writes nothing.
    card.get_by_role("switch", name=SWITCH_OFF).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text(AI_OFF_TITLE)).to_be_visible()
    expect(dialog.get_by_test_id("ai-off-continue")).to_be_disabled()
    assert_accessible(page)
    dialog.get_by_role("button", name=AI_OFF_BACK).click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert _rows("SELECT ai_disabled FROM users") == [(False,)]

    # The acknowledged „Weiter" is the only door to the off write: the flag
    # lands on the wire, and the card speaks the driver read's word again.
    card.get_by_role("switch", name=SWITCH_OFF).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text(AI_OFF_TITLE)).to_be_visible()
    dialog.get_by_test_id("ai-off-acknowledge").check()
    expect(dialog.get_by_test_id("ai-off-continue")).to_be_enabled()
    dialog.get_by_test_id("ai-off-continue").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    card = page.get_by_test_id("driver-card")
    expect(card).to_have_attribute("data-driver-kind", "disabled")
    expect(card.get_by_role("heading", name=OFF_FACE_TITLE)).to_be_visible()
    # Same hand-back on the way off: the new switch owns the focus.
    expect(card.get_by_role("switch", name=SWITCH_ON)).to_be_focused()
    assert _rows("SELECT ai_disabled FROM users") == [(True,)]
    assert_accessible(page)


def test_the_changed_faces_fit_360_px_and_the_dark_rules_keep_the_axe_floor(
    page: Page, ai_rules_instance: Stack
) -> None:
    """The phone floor and the dark tokens for the faces this leg adds: the
    AI rules page lives in the shell, so all three fit faces run over the
    changed diagnose card — no waiver — and the dark boot keeps the same
    WCAG A/AA floor, the shared confirmation on it included."""
    _bind_without_ai("Der Leuchtturm im Nebel")
    _goto_ai_rules(page)

    # The shell page: document, main box and height — no waiver anywhere.
    page.set_viewport_size({"width": 360, "height": 800})
    assert_page_fits(page)
    page.set_viewport_size({"width": 1280, "height": 720})

    # The dark boot: the off face on the dark tokens first, then the round
    # trip to the confirmation — the sibling contrast defect that put the
    # dark leg beside the light one would hide in a light-only run.
    _patch_theme("dark")
    page.reload()
    _expect_ai_rules_ready(page)
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    card = page.get_by_test_id("driver-card")
    expect(card).to_have_attribute("data-driver-kind", "disabled")
    expect(card.get_by_role("heading", name=OFF_FACE_TITLE)).to_be_visible()
    assert_accessible(page)

    # To the confirmation the honest way: on with the one PATCH (the card
    # falls back to the unconfigured face), then the shared confirmation's
    # open face on the dark tokens. Escape is the safe answer here — the
    # write is proven on the light face above.
    card.get_by_role("switch", name=SWITCH_ON).click()
    expect(page.get_by_test_id("driver-card")).to_have_attribute("data-driver-kind", "unconfigured")
    assert_accessible(page)
    page.get_by_test_id("driver-card").get_by_role("switch", name=SWITCH_OFF).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text(AI_OFF_TITLE)).to_be_visible()
    assert_accessible(page)
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert_accessible(page)
