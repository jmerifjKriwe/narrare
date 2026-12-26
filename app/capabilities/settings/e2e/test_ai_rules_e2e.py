# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The AI-Regeln surface on the real stack (W8 Task 9): the settings
capability's second page, proven over browser, API and Postgres.

The provider create round-trip walks the key-once contract — the face shows
the typed key exactly once from local state while no response carries the
plaintext (the wire absence is pinned in the settings API tests), and every
read after (the grid, the API asked directly, a fresh
boot) answers the mask. The model test face runs through a fake-kind provider
(the fake answers locally, audited as ``settings.test`` — no network ever
leaves). The assignment leg walks the Aufgaben row's two selects on the real
cascade: a model assigned, a profile chosen, the resolved number rendered as
the backend answers it — capped at the stored ceiling when one bounds the
target, the cap noted, the custom number above the ceiling refused by the
wire and the answers kept. ``settings.test`` renders as the audit row it is:
never a dropdown. The pointer door walks to the book's workspace with the
dialog's deep link and the Buch-Einstellungen dialog stands open — the
ruling-1 record, no second editor. The hub chrome carries the settings
area's four routes on every settings page, the active face exact, and the
direct AI-Regeln load names Atelier / Einstellungen in the topbar, never the
shelf crumb. Every rendered face also clears the axe WCAG A/AA floor, light
and dark.
"""

import contextlib
import re
import threading
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, Route, expect

from app.capabilities.settings.e2e.helpers import (
    await_assignments,
    await_tasks,
    create_default_model,
    create_fake_provider,
    create_model,
    create_novel,
    create_provider,
    expect_ai_rules,
    goto_ai_rules,
    goto_settings,
    read_assignments,
    read_models,
    read_providers,
    set_theme,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t
from app.kernel.testing.viewport import assert_page_fits

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

# The catalog's own words, pinned where a leg leans on them (de-DE context).
HUB_LABEL = t("shell.hub.label")
GENERAL = t("shell.hub.general")
AI_RULES = t("shell.hub.aiRules")
ATELIER = t("shell.topbar.atelier")
SHELF_LABEL = t("shell.topbar.shelf")
PROVIDERS_HEADING = t("settings.ai.section.providers")
CREATE_SUBMIT = t("settings.ai.create.submit")
KEY_ONCE_NOTE = re.compile(r"nur jetzt sichtbar")
DONE = t("settings.ai.created.done")
FAKE_TILE = t("settings.ai.stat.localValue")
OFFLINE_TITLE = t("settings.ai.diag.fakeTitle")
NO_ACTION = t("settings.ai.diag.noAction")
TEST_BUTTON = t("settings.ai.models.test")
TEST_OK = re.compile(r"Test bestanden · \d[\d.]* ms")
FAKE_MARK = t("settings.ai.task.fakeMark")
EFFECTIVE_4096 = "Effektiv: 4.096 Tok."
EFFECTIVE_8192 = "Effektiv: 8.192 Tok."
CAPPED_NOTE = t("settings.ai.task.capped")
MODEL_LABEL = t("settings.ai.task.model")
PROFILE_LABEL = t("settings.ai.task.profile")
PROFILE_DISABLED_NOTE = re.compile(r"Ein Ausgabe-Profil speichert mit der Modell-Zuweisung")
AUDIT_BADGE = t("settings.ai.task.audit.badge")
REFUSED = t("settings.refused")
CUSTOM_INVALID = t("settings.ai.profile.customInvalid")
KEY = "sk-test-keyonce-7a3f"


def _task_row(page: Page, task_key: str):
    return page.locator(f'[data-testid="task-row"][data-task-key="{task_key}"]')


def test_the_hub_chrome_carries_the_area_routes_on_both_pages(page: Page, installed: Stack) -> None:
    """The shared nav: Allgemein + KI-Regeln + Prompts + Usage (each door went
    live with its surface in the same commit), the active face exact on the
    route each page stands on, the Allgemein content standing below it."""
    goto_settings(page)
    nav = page.get_by_role("navigation", name=HUB_LABEL)
    links = nav.get_by_role("link")
    expect(links).to_have_count(4)
    expect(nav.get_by_role("link", name=GENERAL)).to_have_attribute("aria-current", "page")
    expect(nav.get_by_role("link", name=AI_RULES)).not_to_have_attribute("aria-current", "page")
    expect(nav.get_by_role("link", name=t("shell.hub.prompts"))).not_to_have_attribute(
        "aria-current", "page"
    )
    expect(nav.get_by_role("link", name=t("shell.hub.usage"))).not_to_have_attribute(
        "aria-current", "page"
    )
    # The Allgemein content stands below the chrome (the chrome sits above it,
    # never inside the content): the strict read answered, the form opened
    # (the W7 legs' own ready face).
    expect(page.get_by_test_id("settings-page")).to_be_visible()
    expect(page.locator("#settings-author-name")).to_be_visible()

    # The door walks; the active face flips exactly.
    nav.get_by_role("link", name=AI_RULES).click()
    page.wait_for_url(f"{BASE}/settings/ai-regeln")
    expect_ai_rules(page)
    nav = page.get_by_role("navigation", name=HUB_LABEL)
    expect(nav.get_by_role("link", name=AI_RULES)).to_have_attribute("aria-current", "page")
    expect(nav.get_by_role("link", name=GENERAL)).not_to_have_attribute("aria-current", "page")

    # A direct load of the subroute carries the same topbar — the browser's
    # own entry, not only the hub's client-side door. The crumb's place is
    # the published page title (D1's hook consolidation): the AI-rules page
    # publishes its name, so the bar reads KI-Regeln — the subpage's own
    # published name, never the shelf (#981).
    goto_ai_rules(page)
    topbar = page.get_by_role("banner")
    expect(topbar.get_by_role("link", name=ATELIER)).to_have_attribute("href", "/")
    expect(topbar.get_by_text(t("settings.ai.pageTitle"))).to_be_visible()
    expect(topbar).not_to_contain_text(SHELF_LABEL)
    assert_accessible(page)

    # Task 9 (catalog A9): the composed document fits its width — the task
    # rows' selects wrap instead of widening the page (the audit's clipped
    # 1604px cells), at the standing width and at the 320px floor.
    assert_page_fits(page)
    page.set_viewport_size({"width": 320, "height": 900})
    assert_page_fits(page)


def test_the_provider_create_keeps_the_key_exactly_once(page: Page, installed: Stack) -> None:
    """The key-once contract: the face shows the key the form carried,
    exactly once on the page, while the create's response carries
    no plaintext (the wire absence is pinned in the API tests); every
    read after — the
    grid's refetch, the API asked directly, a fresh boot — answers the mask
    ``sk-…`` plus the last four characters."""
    goto_ai_rules(page)

    # The create form's answers: the preset fills the endpoint, the name and
    # the key ride the save. The lookups scope to the provider section's own
    # structural anchor — the Einbettung section's endpoint form carries an
    # „API-Schlüssel“ field of its own, and a page-global label answers both
    # whenever that section has mounted (the strict-mode refusal the CI run
    # caught). The section id is the page's own region, never a position and
    # never a wait.
    provider_section = page.locator("#sektion-provider")
    provider_section.get_by_label(t("settings.ai.create.name")).fill("Cloud E2E")
    provider_section.get_by_label(t("settings.ai.create.apiKey"), exact=True).fill(KEY)
    # Task 6 (ai-rules leg): the create door shows the busy word + shared
    # spinner while the POST is held at the route.
    held: list[Route] = []
    reached = threading.Event()

    def _hold_post(route: Route) -> None:
        if route.request.method != "POST":
            route.continue_()
            return
        reached.set()
        held.append(route)

    page.route("**/api/settings/providers", _hold_post)
    try:
        provider_section.get_by_role("button", name=CREATE_SUBMIT).click()
        busy_create = provider_section.get_by_role("button", name=t("settings.saving"))
        expect(busy_create).to_be_visible()
        expect(busy_create).to_be_disabled()
        expect(busy_create.locator(".animate-spin")).to_have_count(1)
        assert reached.wait(timeout=10), "the POST never reached the route handler"
        with page.expect_response(
            lambda answer: (
                answer.request.method == "POST" and "/api/settings/providers" in answer.url
            )
        ) as answered:
            held.pop(0).continue_()
        assert answered.value.status == 201
    finally:
        page.unroute("**/api/settings/providers", _hold_post)
        for route in held:
            with contextlib.suppress(Exception):
                route.continue_()

    # The face holds the plaintext — exactly once on the whole page.
    face = page.get_by_test_id("created-key")
    expect(face).to_have_text(KEY)
    assert page.content().count(KEY) == 1, "the key appeared more than once"
    expect(page.get_by_text(KEY_ONCE_NOTE)).to_be_visible()
    # The grid already answers with the mask beside the face.
    card = page.locator('[data-testid="provider-card"]', has_text="Cloud E2E")
    expect(card.get_by_text("sk-…7a3f")).to_be_visible()

    # Fertig retires the face — the plaintext is gone from the page, the
    # mask keeps standing.
    page.get_by_role("button", name=DONE).click()
    expect(page.get_by_test_id("created-key")).to_have_count(0)
    assert KEY not in page.content(), "the plaintext outlived the one face"

    # The API's own read answers the mask, never the key.
    providers = read_providers()
    assert len(providers) == 1
    assert providers[0]["api_key_mask"] == "sk-…7a3f"

    # A fresh boot: still only the mask.
    page.reload()
    expect_ai_rules(page)
    expect(
        page.locator('[data-testid="provider-card"]', has_text="Cloud E2E").get_by_text("sk-…7a3f")
    ).to_be_visible()
    assert KEY not in page.content()
    assert_accessible(page)


def test_the_provider_edit_binds_a_key_to_its_origin(page: Page, installed: Stack) -> None:
    provider_id = create_provider("Origin-Umzug", "sk-e2e-origin-1")
    goto_ai_rules(page)
    card = page.locator('[data-testid="provider-card"]', has_text="Origin-Umzug")
    card.get_by_role("button", name=t("settings.ai.provider.edit")).click()
    base_url = card.get_by_label(t("settings.ai.create.baseUrl"))
    base_url.fill("https://other.example.com/v1")
    card.get_by_role("button", name=t("settings.ai.save")).click()
    expect(card.get_by_text(t("settings.refused"))).to_be_visible()
    row = next(entry for entry in read_providers() if entry["id"] == provider_id)
    assert (row["base_url"], row["api_key_mask"]) == ("https://llm.example.com/v1", "sk-…in-1")
    base_url.fill("https://llm.example.com/v2")
    card.get_by_role("button", name=t("settings.ai.save")).click()
    expect(card.get_by_text("https://llm.example.com/v2")).to_be_visible()
    row = next(entry for entry in read_providers() if entry["id"] == provider_id)
    assert (row["base_url"], row["api_key_mask"]) == ("https://llm.example.com/v2", "sk-…in-1")
    card.get_by_role("button", name=t("settings.ai.provider.edit")).click()
    card.get_by_label(t("settings.ai.create.baseUrl")).fill("https://third.example.com/v1")
    card.get_by_label(t("settings.ai.provider.editKey")).fill("sk-fresh-9z9z")
    card.get_by_role("button", name=t("settings.ai.save")).click()
    expect(card.get_by_text("https://third.example.com/v1")).to_be_visible()
    row = next(entry for entry in read_providers() if entry["id"] == provider_id)
    assert (row["base_url"], row["api_key_mask"]) == ("https://third.example.com/v1", "sk-…9z9z")
    assert_accessible(page)


def test_the_model_test_face_answers_through_the_fake(page: Page, installed: Stack) -> None:
    """A fake-kind provider's model answers locally: the card's tiles read
    the stored columns (the inference tile's honest 100 % lokal), the test
    face runs and passes with the wire's latency, the cascade's chips show
    the resolved number with the fake driver's mark — and the audit key is
    the row that is never a dropdown."""
    provider_id = create_fake_provider()
    create_model(provider_id, name="Lokal-Schreiber", model_id="llama3:8b")
    goto_ai_rules(page)

    card = page.locator('[data-testid="model-card"]', has_text="Lokal-Schreiber")
    expect(card.get_by_text(t("settings.ai.stat.localValue"))).to_be_visible()
    expect(
        card.get_by_text(t("settings.ai.models.default"))
    ).to_be_visible()  # the first model is the default

    # The diagnose section speaks the driver read's word: offline, active.
    expect(page.get_by_text(OFFLINE_TITLE)).to_be_visible()
    expect(page.get_by_text(NO_ACTION)).to_be_visible()

    # The connection test runs through the fake — audited, answered, ok.
    card.get_by_role("button", name=TEST_BUTTON).click()
    expect(card.get_by_text(TEST_OK)).to_be_visible()

    # The cascade's chips: the resolved number as is, the fake's own mark —
    # never the draft's invented „0 Tok. (Offline)“.
    for task_key in (
        "writing.continuation",
        "chat.ask",
        "knowledge.extract-entities",
        "knowledge.check-consistency",
    ):
        row = _task_row(page, task_key)
        expect(row.get_by_text(EFFECTIVE_4096)).to_be_visible()
        expect(row.get_by_text(FAKE_MARK)).to_be_visible()
        assert "0 Tok." not in (row.text_content() or "")

    # The audit row: stated, not assignable — no select anywhere in it.
    audit = _task_row(page, "settings.test")
    expect(audit.get_by_text(AUDIT_BADGE, exact=True)).to_be_visible()
    assert audit.locator("select").count() == 0
    assert_accessible(page)


def test_the_delete_asks_first_and_cancel_writes_nothing(page: Page, installed: Stack) -> None:
    """The provider remove opens the calm confirm before any write: the
    dialog names the provider, the safe answer holds the focus, a press on
    the scrim is no answer, and Escape closes it with the provider still
    listed."""
    # A fake provider holds no models, so a stray DELETE would land — this
    # leg's "no write" is a real absence, not the 409 guard's refusal.
    provider_id = create_fake_provider()
    goto_ai_rules(page)

    card = page.locator('[data-testid="provider-card"]', has_text="Lokal-E2E")
    opener = card.get_by_role("button", name=t("settings.ai.provider.remove"))
    opener.focus()
    opener.click()

    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("Lokal-E2E")
    expect(dialog.get_by_role("button", name=t("settings.ai.cancel"))).to_be_focused()
    assert_accessible(page)

    # A press outside the question is not an answer: the scrim click leaves
    # the dialog standing and writes nothing (Issue #1397 Task 5).
    page.mouse.click(10, 10)
    expect(page.get_by_role("alertdialog")).to_have_count(1)
    expect(dialog).to_be_visible()

    # Escape is the same calm answer: no write, the focus returns to the
    # button that asked.
    page.keyboard.press("Escape")
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    expect(opener).to_be_focused()
    assert provider_id in {str(row["id"]) for row in read_providers()}


def test_the_model_delete_asks_first_and_names_its_consequence(
    page: Page, installed: Stack
) -> None:
    """The model remove asks too: the dialog names the model and the cascade
    consequence, and only its confirm sends the write."""
    provider_id = create_provider()
    create_default_model(provider_id, name="Cloud-Schreiber")
    create_model(provider_id, name="Zweit-Modell", model_id="second-model")
    goto_ai_rules(page)

    card = page.locator('[data-testid="model-card"]', has_text="Zweit-Modell")
    card.get_by_role("button", name=t("settings.ai.models.remove")).click()

    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("Zweit-Modell")
    expect(dialog).to_contain_text("Kaskade")
    assert_accessible(page)

    dialog.get_by_role("button", name=t("settings.ai.deleteConfirm")).click()
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    # The card is gone; focus lands on the section heading (its tabindex is
    # what makes it focusable), never back on body.
    expect(page.locator("#ai-rules-models-heading")).to_be_focused()
    expect(page.locator('[data-testid="model-card"]', has_text="Zweit-Modell")).to_have_count(0)


def test_a_refused_provider_delete_names_the_models_and_the_remedy(
    page: Page, installed: Stack
) -> None:
    """The provider delete guard names the models still pointed at it and the
    way out, in the reader's language — and the provider stays listed."""
    provider_id = create_provider()
    create_model(provider_id, name="Cloud-Schreiber", model_id="test-model")
    goto_ai_rules(page)

    card = page.locator('[data-testid="provider-card"]', has_text="Cloud")
    card.get_by_role("button", name=t("settings.ai.provider.remove")).click()
    dialog = page.get_by_role("alertdialog")
    dialog.get_by_role("button", name=t("settings.ai.deleteConfirm")).click()
    alert = card.get_by_role("alert")
    expect(alert).to_contain_text("test-model")
    expect(alert).to_contain_text("Richte sie auf einen anderen Provider aus")
    expect(card).to_be_visible()

    # A second visit answered with Abbrechen writes nothing, so the guard's
    # explanation must stay on the card rather than vanish behind the close.
    card.get_by_role("button", name=t("settings.ai.provider.remove")).click()
    page.get_by_role("alertdialog").get_by_role("button", name=t("settings.ai.cancel")).click()
    expect(alert).to_contain_text("test-model")
    assert_accessible(page)


def test_the_assignment_rides_with_its_profile_and_the_resolved_number(
    page: Page, installed: Stack
) -> None:
    """The Aufgaben row's two selects on the real cascade: the model assigned
    (the PUT carries the model AND the profile), the profile chosen, the
    resolved number rendered as the backend answers it — capped at the
    model's stored ceiling with the cap noted, a custom number above the
    ceiling refused with the answers kept."""
    provider_id = create_provider()
    model_id = create_model(
        provider_id, name="Cloud-Schreiber", model_id="test-model", max_output_tokens=8_192
    )
    goto_ai_rules(page)

    row = _task_row(page, "writing.continuation")
    model_select = row.get_by_label(MODEL_LABEL)
    profile_select = row.get_by_label(PROFILE_LABEL)

    # On the cascade floor the profile select rests with its note — the
    # backend stores no profile without an assignment.
    expect(profile_select).to_be_disabled()
    expect(row.get_by_text(PROFILE_DISABLED_NOTE)).to_be_visible()
    expect(row.get_by_text(EFFECTIVE_4096)).to_be_visible()  # the default tier, uncapped at 4.096

    # The model assignment: the PUT carries the model AND the profile.
    model_select.select_option(label="Cloud-Schreiber")
    # The stored-row proof lands first: the assignment row itself must carry
    # the model and the profile, not merely a cascade that satisfies them.
    assignments = await_assignments("writing.continuation")
    (assignment,) = [row for row in assignments if row["task_key"] == "writing.continuation"]
    assert assignment["profile_id"] == model_id
    assert assignment["output_profile"] == "balanced"

    stored = await_tasks("writing.continuation", profile_id=model_id, output_profile="balanced")
    assert stored["profile_name"] == "Cloud-Schreiber"
    assert stored["kind"] == "openai-chat"

    # The profile select woke with the assignment; „Lange Texte“ rides and
    # the resolved number is the honest min: 12.288 at the stored ceiling of
    # 8.192 → 8.192, the cap noted.
    expect(profile_select).to_be_enabled()
    profile_select.select_option(label="Lange Texte (12.288 Tokens)")
    await_tasks("writing.continuation", output_profile="long_texts", resolved_output_tokens=8_192)
    expect(row.get_by_text(EFFECTIVE_8192)).to_be_visible()
    expect(row.get_by_text(CAPPED_NOTE)).to_be_visible()

    # The custom choice above the stored ceiling: the EDITOR refuses it
    # before any PUT (the stored 8.192 is the effective cap) — the field's
    # own over-limit face stands, the stored truth keeps the last landed
    # choice. A server-side refusal needs an in-cap value the API rejects;
    # that family is pinned in the unit suite.
    profile_select.select_option(label="Benutzerdefiniert (eigener Wert)")
    custom = row.get_by_label(t("settings.ai.profile.customInput"))

    # An unparseable value names the expected whole-number range beside the
    # field and wires that error into the input's accessible description.
    custom.fill("abc")
    expect(custom).to_have_attribute("aria-invalid", "true")
    error_id = "ai-rules-task-custom-error-writing.continuation"
    assert error_id in (custom.get_attribute("aria-describedby") or "")
    error = row.locator(f'[id="{error_id}"]')
    expect(error).to_be_visible()
    expect(error).to_have_role("alert")
    expect(error).to_have_text(CUSTOM_INVALID)

    # A valid value clears the invalid face and retires the error from both
    # the description and the row.
    custom.fill("7000")
    expect(custom).to_have_attribute("aria-invalid", "false")
    assert error_id not in (custom.get_attribute("aria-describedby") or "")
    expect(row.locator(f'[id="{error_id}"]')).to_have_count(0)
    expect(row.get_by_text(CUSTOM_INVALID)).to_have_count(0)

    custom.fill("999999")
    custom.blur()
    expect(
        row.get_by_text("Über dem bekannten Ausgabe-Limit des Modells (8.192 Tokens)")
    ).to_be_visible()
    expect(custom).to_have_value("999999")  # a refusal never eats the answer
    # The stored truth keeps the last landed choice.
    assert await_tasks(
        "writing.continuation", output_profile="long_texts", resolved_output_tokens=8_192
    )
    assert_accessible(page)


def test_a_small_output_model_refusal_names_the_limit_and_the_way_out(
    page: Page, installed: Stack
) -> None:
    """The #945 gate's refusal is actionable in the editor: a catalogued model
    whose output limit sits below the balanced 4.096 profile refuses the save,
    the row names the limit the models read carries, and the shorter profile
    it points to then stores."""
    provider_id = create_provider()
    model_id = create_model(provider_id, name="Kurze Ausgabe", model_id="cohere/command-r-08-2024")
    model = next(row for row in read_models() if row["id"] == model_id)
    limit = model["catalog_max_output_tokens"]
    assert isinstance(limit, int)
    assert limit < 4_096  # balanced must exceed it, or the leg proves nothing
    formatted = f"{limit:,}".replace(",", ".")
    goto_ai_rules(page)

    row = _task_row(page, "writing.continuation")
    model_select = row.get_by_label(MODEL_LABEL)
    profile_select = row.get_by_label(PROFILE_LABEL)

    # The catalogued limit is below balanced (4.096): the save is refused and
    # the face names the number and the choices that fit — not the generic
    # sentence the issue was filed against.
    model_select.select_option(label="Kurze Ausgabe")
    expect(
        row.get_by_text(
            re.compile(
                r"Das Ausgabeziel passt nicht zum bekannten Limit des Modells"
                rf" \({re.escape(formatted)} Tokens\)"
            )
        )
    ).to_be_visible()
    expect(row.get_by_text(REFUSED)).to_have_count(0)
    expect(model_select).to_have_value(model_id)  # a refusal keeps the answer
    assert read_assignments() == []  # and stores nothing
    # The axe floor holds with the refusal face open — the state this leg
    # exists to prove, not only the resting page.
    assert_accessible(page)

    # The shorter profile the face names lands: the refusal was a limit, not
    # a dead end.
    profile_select.select_option(label="Schnell (1.024 Tokens)")
    await_tasks("writing.continuation", profile_id=model_id, output_profile="quick")
    expect(row.get_by_text(EFFECTIVE_4096)).to_have_count(0)
    expect(row.get_by_text("Effektiv: 1.024 Tok.")).to_be_visible()
    assert_accessible(page)


def test_the_pointer_door_walks_to_the_book_settings_dialog(page: Page, installed: Stack) -> None:
    """Ruling 1's record: the door routes to the book whose Buch-Einstellungen
    hold the Projekt-Regeln, with the dialog's own deep link — the dialog
    stands open when the workspace lands. No copy, no second editor here."""
    novel_id = create_novel("Das Signal im Permafrost")
    goto_ai_rules(page)

    door = page.get_by_test_id("pointer-door")
    expect(door).to_contain_text(t("settings.ai.pointer.title"))
    door.click()
    page.wait_for_url(f"**/novels/{novel_id}#buch-einstellungen")
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name=t("writing.settings.title"))).to_be_visible()
    # The dialog opens on its busy loading face while the series read stands
    # (the fresh boot's ["series"] ask is never cached) — that face holds Esc
    # by the family's own contract (aria-busy, no modal keys bound). Esc
    # answers only once the form stands, so the ready face is waited here
    # exactly like every other read-gated assertion in this suite.
    expect(dialog.get_by_role("button", name=t("writing.workspace.crud.save"))).to_be_visible()

    # The walk home is the dialog's own door: Esc closes it, the workspace
    # stays — the AI page carried no editor of its own.
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_role("heading", name="Das Signal im Permafrost")).to_be_visible()


def test_the_dark_ai_rules_clear_the_axe_floor(page: Page, installed: Stack) -> None:
    """The surface on the tokens' dark halves — the same WCAG A/AA floor the
    light face clears, with the dark boot adopted from the row."""
    set_theme("dark")
    goto_ai_rules(page)
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    assert_accessible(page)

    provider_id = create_fake_provider()
    create_model(provider_id, name="Lokal-Schreiber", model_id="llama3:8b")
    create_model(provider_id, name="Zweit-Modell", model_id="llama3:8b-instruct")
    page.reload()
    expect_ai_rules(page)
    assert_accessible(page)

    # The confirmation surface on the dark tokens too: the sibling contrast
    # defect was a token issue and would hide in a light-only run.
    card = page.locator('[data-testid="model-card"]', has_text="Zweit-Modell")
    card.get_by_role("button", name=t("settings.ai.models.remove")).click()
    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_be_visible()
    assert_accessible(page)
    page.keyboard.press("Escape")
    expect(page.get_by_role("alertdialog")).to_have_count(0)
    assert_accessible(page)

    # Task 9 (D3 rendered proof): the make-default door on the non-default
    # card measures at least 24px in both dimensions.
    box = card.get_by_role("button", name=t("settings.ai.models.makeDefault")).bounding_box()
    assert box is not None and box["width"] >= 24 and box["height"] >= 24, box


def test_the_master_switch_asks_before_it_turns_ai_off(page: Page, installed: Stack) -> None:
    """The D12-promoted AiOffDialog face on the settings path (Task 9): the
    diagnose card's master switch, turned toward off, opens the shared
    confirmation — axe-clean on the settings tokens — and the safe answer
    writes nothing: the switch still stands on afterwards."""
    goto_ai_rules(page)
    expect_ai_rules(page)
    switch = page.get_by_test_id("ai-master-switch")
    expect(switch).to_be_visible()
    expect(switch).to_have_attribute("aria-checked", "true")
    switch.scroll_into_view_if_needed()
    switch.click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_text(t("app.aiOff.title"))).to_be_visible()
    assert_accessible(page)
    dialog.get_by_role("button", name=t("app.aiOff.back")).click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(switch).to_have_attribute("aria-checked", "true")
