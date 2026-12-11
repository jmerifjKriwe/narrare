# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The generation leg's browser face (PR 2b Task 7): the sources page over
the whole stack.

The walk rides the same catalog stack the API-level leg uses —
documents uploaded through the API under the fake environment generation,
the pinned test entries downloaded and activated through the settings API,
the corpus moved by the real job lane. The browser proves the faces: the
switched profile's alert counts the stale documents and carries the one
collective „Neu einbetten (n)“ (round decision 5), the rows wear the „Auf
altem Stand“ chip, the search answers the empty face while the corpus sits
outside the active generation, and the chips clear and the search finds
once the job has moved it. The second profile of the same width marks the
corpus stale again — the guard compares ids before widths.

The phone leg is owner decision 1's proof: no new 360 px screens were drawn,
so the port folds — the alert and the running job face at 360 x 800 fit both
width faces and clear the axe floor.
"""

from typing import TYPE_CHECKING, Any

import pytest
from playwright.sync_api import Page, expect

from app.capabilities.knowledge.e2e.helpers import (
    BOOT_TIMEOUT,
    api_client,
    create_novel,
    upload_document,
)
from app.kernel.testing.a11y import assert_accessible
from app.kernel.testing.jobs import wait_for_job
from app.kernel.testing.stack import WEB_URL
from app.kernel.testing.texts import t
from app.kernel.testing.viewport import assert_page_fits

if TYPE_CHECKING:
    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

BASE = WEB_URL

ENTRY = "tiny-embedder-test"
SENTENCE_ENTRY = "tiny-sentence-test"

# The de-DE titles and prose are the seeds the search leg queries, asserted
# verbatim — the fake embedding matches the shared word.
DOC_ONE = "Die Mühle am Fluss gehört der Familie Brandt."
DOC_TWO = "Der Leuchtturm schwieg, und Nebel zog über das Dorf."
QUERY = "Mühle"


def _goto_sources(page: Page, novel_id: str) -> None:
    page.goto(f"{BASE}/novels/{novel_id}/knowledge/sources")
    expect(page.get_by_test_id("sources-page")).to_be_visible(timeout=BOOT_TIMEOUT)


def _download_and_activate(entry_id: str) -> None:
    """Download the pinned entry through the settings API, wait for the job,
    then activate it — the same doors the catalogue page drives."""
    with api_client() as client:
        job_id = client.post(
            f"/api/settings/embedding-catalog/{entry_id}/download",
            json={"accept_license": True},
        ).json()["job_id"]
        assert wait_for_job(client, job_id)["status"] == "done"
        activated = client.post(f"/api/settings/embedding-catalog/{entry_id}/activate", json={})
        assert activated.status_code == 200, activated.text


def _state() -> dict[str, Any]:
    """The corpus's position as the state read answers it — the leg's own
    check that the faces the browser showed stood on the real counts."""
    with api_client() as client:
        response = client.get("/api/knowledge/embedding")
        response.raise_for_status()
        state: dict[str, Any] = response.json()
        return state


def _reembed_and_wait() -> None:
    """The 202 enqueue and the lane's settle, driven through the API."""
    with api_client() as client:
        accepted = client.post("/api/knowledge/reembed")
        assert accepted.status_code == 202, accepted.text
        assert wait_for_job(client, accepted.json()["job_id"])["status"] == "done"


def test_a_switch_marks_counts_and_reembeds(page: Page, installed_catalog: Stack) -> None:
    """Two documents under the environment generation, then the profile
    switch: the alert names 2, the rows wear the chip, the search refuses —
    the one button moves the corpus, the chips clear, the search finds."""
    novel_id = str(create_novel("Das Signal")["id"])
    upload_document("Erstes.md", DOC_ONE)
    upload_document("Zweites.md", DOC_TWO)
    _download_and_activate(ENTRY)
    assert _state()["stale_documents"] == 2

    _goto_sources(page, novel_id)
    alert = page.get_by_test_id("sources-reembed-alert")
    expect(alert).to_contain_text(t("knowledge.sources.embedding.mismatchTitle"))
    expect(alert).to_contain_text(
        "2 Dokumente stehen auf dem alten Stand und werden von Suche und Chat ausgeschlossen."
    )
    expect(page.get_by_test_id("sources-stale-chip")).to_have_count(2)

    # The stale corpus sits outside the active generation: the search's
    # generation scope answers no hits — the honest empty face, while the
    # alert above names why.
    page.get_by_test_id("sources-search").fill(QUERY)
    page.get_by_test_id("sources-search-button").click()
    expect(page.get_by_test_id("sources-no-hits")).to_contain_text("Keine Treffer für „Mühle“.")

    # The one collective ask (decision 5): the button, then the done corpus.
    alert.get_by_role("button", name="Neu einbetten (2)").click()
    expect(page.get_by_test_id("sources-stale-chip")).to_have_count(0, timeout=30_000)
    expect(page.get_by_test_id("sources-reembed-alert")).to_have_count(0)
    assert _state()["stale_documents"] == 0

    # The moved corpus answers the same words with hits again.
    page.get_by_test_id("sources-search").fill(QUERY)
    page.get_by_test_id("sources-search-button").click()
    expect(page.get_by_test_id("sources-hit").first).to_be_visible(timeout=15_000)
    assert_accessible(page)


def test_a_second_profile_of_the_same_width_does_not_mix(
    page: Page, installed_catalog: Stack
) -> None:
    """The sentence-output entry is another 8-dimensional profile: embedded
    under the first, the documents go stale again at the second switch —
    the guard compares ids before widths — and the button moves them once
    more, onto the new generation."""
    novel_id = str(create_novel("Das Signal")["id"])
    upload_document("Erstes.md", DOC_ONE)
    upload_document("Zweites.md", DOC_TWO)
    _download_and_activate(ENTRY)
    _reembed_and_wait()
    assert _state()["stale_documents"] == 0

    # The same width, another id: stale again.
    _download_and_activate(SENTENCE_ENTRY)
    assert _state()["stale_documents"] == 2

    _goto_sources(page, novel_id)
    alert = page.get_by_test_id("sources-reembed-alert")
    expect(alert).to_contain_text(
        "2 Dokumente stehen auf dem alten Stand und werden von Suche und Chat ausgeschlossen."
    )
    expect(page.get_by_test_id("sources-stale-chip")).to_have_count(2)
    # The stale corpus sits outside the active generation: the search
    # answers the empty face — no hits, no mixing with the other width.
    page.get_by_test_id("sources-search").fill(QUERY)
    page.get_by_test_id("sources-search-button").click()
    expect(page.get_by_test_id("sources-no-hits")).to_contain_text("Keine Treffer für „Mühle“.")

    alert.get_by_role("button", name="Neu einbetten (2)").click()
    expect(page.get_by_test_id("sources-stale-chip")).to_have_count(0, timeout=30_000)
    assert _state()["stale_documents"] == 0

    page.get_by_test_id("sources-search").fill(QUERY)
    page.get_by_test_id("sources-search-button").click()
    expect(page.get_by_test_id("sources-hit").first).to_be_visible(timeout=15_000)
    assert_accessible(page)


def test_the_phone_face_fits(page: Page, installed_catalog: Stack) -> None:
    """The port folds at 360 x 800: the alert, the chips and the running job
    face on the phone — both width faces measure clean and the axe floor
    holds — owner decision 1's proof, no new phone screens drawn."""
    novel_id = str(create_novel("Das Signal")["id"])
    upload_document("Erstes.md", DOC_ONE)
    upload_document("Zweites.md", DOC_TWO)
    _download_and_activate(ENTRY)
    assert _state()["stale_documents"] == 2

    page.set_viewport_size({"width": 360, "height": 800})
    _goto_sources(page, novel_id)
    alert = page.get_by_test_id("sources-reembed-alert")
    expect(alert).to_be_visible()
    expect(page.get_by_test_id("sources-stale-chip").first).to_be_visible()

    # The click turns the corpus's ask into the running face (the state
    # read's poll carries it); the fit measures over both faces standing.
    alert.get_by_role("button", name="Neu einbetten (2)").click()
    expect(page.get_by_test_id("sources-job-running")).to_be_visible(timeout=5_000)
    assert_page_fits(page)
    assert_accessible(page)

    # The lane settles: the chips clear on the phone too.
    expect(page.get_by_test_id("sources-stale-chip")).to_have_count(0, timeout=30_000)
    assert _state()["stale_documents"] == 0
