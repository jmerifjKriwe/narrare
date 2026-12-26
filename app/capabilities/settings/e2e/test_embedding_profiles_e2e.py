# The German face's own quotes and dashes are the section text these tests
# assert literally — intentional characters, not confusable typos.
"""The Einbettung section on the real stack (PR 2b Task 4): the settings
capability's third section, proven over browser, API and Postgres.

The licensed leg walks the section's whole promise in one test: the licence
gate holds (the licensed card's download frees itself only with the
acceptance), the download lands through the real job lane against the
``files_vendor`` this suite serves, the card turns ``ready`` — „Verifiziert"
— and the one-click activation loads the tiny model in the API process,
flips the active row and leaves the section reading the stale face at 0:
no warning card, and no page-level save anywhere (decision 4).

The endpoint leg walks the form round-trip on a real HTTP stand-in: the
probe tests by value and stores nothing, the create lands a row the read
answers, the row's test stamps „geprüft vor …" (A6), the activation flips,
and the deletes meet both guards — the count refusal for the row a document
still embeds with, and the active refusal in its fixed wording (owner
decision 3), each behind the same confirm question.

The phone leg is owner decision 1's proof: no new 360 px screens were drawn,
so the port must fold — the section at 360 x 800 fits both width faces,
clears the axe floor, and its headings and labels stay reachable.
"""

import re
from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import expect

from app.capabilities.settings.e2e.helpers import api_client, goto_ai_rules
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.texts import t
from app.kernel.testing.vendor import embeddings_vendor
from app.kernel.testing.viewport import assert_page_fits

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Page

    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

# The shell's first paint waits for the settings row and its catalog, so a
# cold stack can legitimately take longer than expect()'s five seconds.
BOOT_TIMEOUT = 15_000

# The catalog leg's baseline: the stack every one of these tests starts on is
# provider-less, and a test's own restart mutates this very environment dict.
BASELINE = {"NARRE_EMBEDDING_PROVIDER": "", "NARRE_EMBEDDING_MODEL": ""}

# The licence-gated entry and the card testids the leg drives.
LICENSED_ID = "tiny-licensed-test"

# The words the faces render (de-DE context), pinned where a leg leans on them.
VERIFIED = re.compile(r"Verifiziert · [\d.]+ [BM]B")
GEPRUEFT_VOR = re.compile(r"geprüft vor .+")
COUNT_REFUSAL = "1 eingebettetes Dokument"
ACTIVE_REFUSAL = "das Profil ist aktiv"
PAGE_SAVE = t("settings.save")
PAGE_DISCARD = t("settings.discard")

SECTION = "embedding-section"


@pytest.fixture(autouse=True)
def provider_less(catalog_stack: Stack) -> Iterator[Stack]:
    """Every test of this module starts provider-less, whatever order
    pytest-randomly picks — the catalog leg's own fixture, shared shape."""
    named = any(catalog_stack.environment.get(key) != value for key, value in BASELINE.items())
    if named or catalog_stack.api is None:
        if catalog_stack.api is not None:
            catalog_stack.stop_api()
        catalog_stack.environment.update(BASELINE)
        catalog_stack.start_api()
    yield catalog_stack


@pytest.fixture(autouse=True)
def empty_corpus(provider_less: Stack) -> Iterator[None]:
    """Every test owns the corpus it asserts on: the shared seeded user's
    documents leave before each test, so an activation's stale count and an
    upload's embedding land on a corpus of the test's own making."""
    with api_client() as client:
        documents = client.get("/api/knowledge/documents").json()
        for document in documents:
            response = client.delete(f"/api/knowledge/documents/{document['id']}")
            assert response.status_code == 204, response.text
    yield


@pytest.fixture(autouse=True)
def clean_profiles(empty_corpus: None) -> Iterator[None]:
    """Every test owns the profile rows too: a prior test's activation must
    not stand in this test's read. The corpus is already clean (the fixture
    chain), so even an active profile deactivates and deletes."""
    with api_client() as client:
        for row in client.get("/api/settings/embedding-profiles").json():
            patched = client.patch(
                f"/api/settings/embedding-profiles/{row['id']}", json={"is_active": False}
            )
            assert patched.status_code == 200, patched.text
            response = client.delete(f"/api/settings/embedding-profiles/{row['id']}")
            assert response.status_code == 204, response.text
        assert client.get("/api/settings/embedding-profiles").json() == []
    yield


def _section(page: Page):
    """The section's own box — every lookup below scopes to it, so the
    page's other sections' words (a second „Modell-ID" among them) cannot
    answer a lookup meant for this one."""
    return page.get_by_test_id(SECTION)


def test_the_licence_gate_holds_and_a_downloaded_model_activates(page: Page) -> None:
    """The gated card frees only with the acceptance; the download turns the
    card ``ready``; the activation flips the row; the stale face reads 0 and
    no page-level save exists (decision 4)."""
    goto_ai_rules(page)
    section = _section(page)
    expect(section).to_be_visible(timeout=BOOT_TIMEOUT)

    # The licence gate: the checkbox stands, the download waits for it.
    card = section.get_by_test_id(f"embedding-catalog-{LICENSED_ID}")
    checkbox = section.get_by_test_id(f"embedding-license-{LICENSED_ID}")
    download = section.get_by_test_id(f"embedding-download-{LICENSED_ID}")
    expect(checkbox).not_to_be_checked()
    expect(download).to_be_disabled()
    checkbox.check()
    expect(download).to_be_enabled()

    # The download runs the real job lane; the card's poll turns it verified.
    download.click()
    expect(card).to_contain_text(re.compile(r"Verifiziert"), timeout=30_000)

    # The one-click activation: the model loads in the API process, the row
    # flips, the active card and the profile row appear.
    section.get_by_test_id(f"embedding-activate-{LICENSED_ID}").click()
    expect(section.get_by_test_id("embedding-active-card")).to_be_visible(timeout=30_000)
    expect(section.locator('div[data-testid^="embedding-profile-"]')).to_have_count(1)

    # The corpus is empty: the stale face reads 0 — no warning card stands,
    # and the environment row wears its „Nicht in Benutzung".
    expect(section.get_by_test_id("embedding-stale")).to_have_count(0)
    expect(section.get_by_test_id("embedding-environment-row")).to_contain_text(
        t("settings.ai.embedding.profiles.environmentUnused")
    )

    # Decision 4: no Verwerfen, no Änderungen speichern — every ask lands
    # at once, there is nothing to save or discard.
    expect(page.get_by_role("button", name=PAGE_SAVE)).to_have_count(0)
    expect(page.get_by_text(PAGE_DISCARD)).to_have_count(0)
    assert_accessible(page)


def test_an_endpoint_profile_is_created_probed_and_deleted(page: Page) -> None:
    """The form round-trip on a real stand-in: probe by value (nothing
    stored), create, test (the A6 stamp), activate, then the two delete
    guards — the count refusal and the active refusal's fixed wording."""
    with embeddings_vendor() as vendor:
        goto_ai_rules(page)
        section = _section(page)
        expect(section).to_be_visible(timeout=BOOT_TIMEOUT)

        # The form: a real local endpoint, no key, no dimensions — the gate
        # passes a private http target without a key.
        form = section.get_by_test_id("embedding-endpoint-form")
        form.get_by_label(t("settings.ai.embedding.endpoint.name")).fill("Test-Endpunkt")
        form.get_by_label(t("settings.ai.embedding.endpoint.baseUrl")).fill(f"{vendor.base_url}/v1")
        form.get_by_label(t("settings.ai.embedding.endpoint.model")).fill("nomic-embed-text")

        # The probe tests by value: the stand-in sees the request, the face
        # says reached — and no row exists yet.
        form.get_by_test_id("endpoint-probe").click()
        expect(section.get_by_test_id("endpoint-probe-result")).to_contain_text(
            t("settings.ai.embedding.profiles.reached"), timeout=15_000
        )
        assert len(vendor.received_texts()) >= 1
        assert client_list_profiles() == []

        # The create posts once; the row appears, never checked so far. The
        # rows are found by their names, not their positions — the list puts
        # the active row first, and every flip reorders under a stale index.
        rows = section.locator('div[data-testid^="embedding-profile-"]')
        form.get_by_test_id("endpoint-submit").click()
        expect(rows).to_have_count(1, timeout=15_000)
        first = rows.filter(has_text="Test-Endpunkt")
        expect(first).to_contain_text(t("settings.ai.embedding.profiles.neverChecked"))

        # Activate the row; the active card appears, the environment row
        # turns „Nicht in Benutzung".
        first.get_by_role("button", name=t("settings.ai.embedding.profiles.activate")).click()
        expect(section.get_by_test_id("embedding-active-card")).to_be_visible(timeout=15_000)
        expect(section.get_by_test_id("embedding-environment-row")).to_contain_text(
            t("settings.ai.embedding.profiles.environmentUnused")
        )

        # The row's test stamps the check: the stand-in sees it, the stamp
        # answers „geprüft vor …“ (A6).
        first.get_by_test_id(re.compile(r"embedding-test-")).click()
        expect(first).to_contain_text(GEPRUEFT_VOR, timeout=15_000)
        # The probe and the stamp's own test both reached the endpoint.
        assert len(vendor.received_texts()) >= 2, "the endpoint never saw the probe and the test"

        # One document embeds with this profile through the real wire.
        with api_client() as client:
            response = client.post(
                "/api/knowledge/documents",
                files={"file": ("Notiz.md", b"Die Muehle am Fluss.", "text/plain")},
            )
            assert response.status_code == 201, response.text

        # A second profile through the same form (the population this leg's
        # refusals need): the first row keeps the document, the second one
        # takes the active flip. The form's own create invalidates the read,
        # so the rows answer the rows that stand.
        form.get_by_label(t("settings.ai.embedding.endpoint.name")).fill("Zweiter Endpunkt")
        form.get_by_label(t("settings.ai.embedding.endpoint.baseUrl")).fill(f"{vendor.base_url}/v1")
        form.get_by_label(t("settings.ai.embedding.endpoint.model")).fill("nomic-embed-text")
        form.get_by_test_id("endpoint-submit").click()
        expect(rows).to_have_count(2, timeout=15_000)
        second_row = rows.filter(has_text="Zweiter Endpunkt")
        second_row.get_by_role("button", name=t("settings.ai.embedding.profiles.activate")).click()
        expect(second_row).to_contain_text(
            t("settings.ai.embedding.profiles.active"), timeout=15_000
        )

        # The deletes and the activation ask no endpoint: the stand-in's
        # request count is frozen from here.
        before_deletes = len(vendor.received_texts())

        # Delete the first row: the question names it, the confirm rides,
        # and the count guard refuses — the notice form on the row itself.
        first.get_by_test_id(re.compile(r"embedding-profile-delete-")).click()
        dialog = page.get_by_role("alertdialog")
        expect(dialog).to_contain_text(t("settings.ai.embedding.profiles.deleteTitle"))
        expect(dialog).to_contain_text("„Test-Endpunkt“ wird gelöscht.")
        dialog.get_by_role("button", name=t("settings.ai.deleteConfirm")).click()
        expect(first).to_contain_text(COUNT_REFUSAL, timeout=15_000)
        expect(rows).to_have_count(2)

        # Delete the active row: the active guard answers in its fixed
        # wording (owner decision 3) — same notice form, no board card.
        second_row.get_by_test_id(re.compile(r"embedding-profile-delete-")).click()
        dialog = page.get_by_role("alertdialog")
        expect(dialog).to_contain_text("„Zweiter Endpunkt“ wird gelöscht.")
        dialog.get_by_role("button", name=t("settings.ai.deleteConfirm")).click()
        expect(second_row).to_contain_text(ACTIVE_REFUSAL, timeout=15_000)
        assert client_list_profiles() != []

        # The stand-in saw the probe, the row's test and the upload's
        # embeddings — nothing more: deletes and activation ask no endpoint.
        assert len(vendor.received_texts()) == before_deletes
    assert_accessible(page)


def test_the_endpoint_profile_keeps_its_key_bound_to_its_origin(page: Page) -> None:
    with embeddings_vendor() as vendor:
        goto_ai_rules(page)
        form = _section(page).get_by_test_id("embedding-endpoint-form")
        expect(form).to_be_visible(timeout=BOOT_TIMEOUT)
        for label, value in (
            ("name", "Origin-Profil"),
            ("baseUrl", f"{vendor.base_url}/v1"),
            ("apiKey", "sk-embed-origin-1"),
            ("model", "nomic-embed-text"),
        ):
            form.get_by_label(t(f"settings.ai.embedding.endpoint.{label}")).fill(value)
        form.get_by_test_id("endpoint-submit").click()
        rows = _section(page).locator('div[data-testid^="embedding-profile-"]')
        expect(rows).to_have_count(1, timeout=15_000)
        profile = next(e for e in client_list_profiles() if e["name"] == "Origin-Profil")
        profile_id = profile["id"]
        assert profile["has_key"] is True
        js = (
            "async ({id, url}) => (await fetch('/api/settings/embedding-profiles/' + id,"
            " {method: 'PATCH', headers: {'Content-Type': 'application/json'},"
            " body: JSON.stringify({base_url: url})})).status"
        )
        assert page.evaluate(js, {"id": profile_id, "url": "https://other.example.com/v1"}) == 422
        assert page.evaluate(js, {"id": profile_id, "url": f"{vendor.base_url}/v2"}) == 200
        goto_ai_rules(page)
        section = _section(page)
        refreshed = next(e for e in client_list_profiles() if e["id"] == profile_id)
        assert refreshed["base_url"] == f"{vendor.base_url}/v2" and refreshed["has_key"] is True
        row = section.locator('div[data-testid^="embedding-profile-"]', has_text="Origin-Profil")
        row.get_by_test_id(re.compile(r"embedding-test-")).click()
        expect(row).to_contain_text(GEPRUEFT_VOR, timeout=15_000)
    assert_accessible(page)


def test_the_phone_face_fits(page: Page) -> None:
    """The port folds: the whole section at 360 x 800 fits both width faces,
    clears the axe floor, and its headings and labels stay reachable —
    owner decision 1's proof, no new phone screens drawn."""
    page.set_viewport_size({"width": 360, "height": 800})
    goto_ai_rules(page)
    section = _section(page)
    expect(section).to_be_visible(timeout=BOOT_TIMEOUT)

    heading = section.get_by_role("heading", name=t("settings.ai.section.embedding"))
    heading.scroll_into_view_if_needed()
    expect(heading).to_be_in_viewport()

    # The section's faces fold below one another: the catalog card, the
    # endpoint form's labels and the snapshot note are all reachable.
    licensed = section.get_by_test_id(f"embedding-catalog-{LICENSED_ID}")
    licensed.scroll_into_view_if_needed()
    expect(licensed).to_be_in_viewport()
    form_label = section.get_by_text(t("settings.ai.embedding.endpoint.baseUrl"))
    form_label.scroll_into_view_if_needed()
    expect(form_label).to_be_in_viewport()

    # Both width faces and the shell's height face measure clean.
    assert_page_fits(page)
    assert_accessible(page)


def client_list_profiles() -> list[dict[str, Any]]:
    """The profile rows as the wire answers them — the test's own check that
    a face's promise (stored, unstored) holds on the read behind it."""
    with api_client() as client:
        response = client.get("/api/settings/embedding-profiles")
        response.raise_for_status()
        rows: list[dict[str, Any]] = response.json()
        return rows
