# The German face's own quotes and dashes are the catalog text these tests
# assert literally — intentional characters, not confusable typos.
"""The catalog download on the real stack, then the real embed through the UI.

The leg walks PR 2a's whole promise in one test: a real stack starts with NO
embedding provider, the tiny model is downloaded through the real API job
against a ``files_vendor`` this test process serves, and the listing turns
``ready`` — yet the download alone serves nothing (owner decision O1): the
upload is still the named 409. The test then restarts the API with the entry
named (the pinned stop / mutate / start pattern) and uploads and searches a
document through the real sources page: document and query are both embedded
by the 8-dimensional ``onnx`` entry, while the fake is 384 wide and
``PassageRepository.search`` raises ``EmbeddingMismatchError`` on a width
difference — the hit is the width proof, served by the real in-process model.
"""

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from app.capabilities.settings.e2e.conftest import api_client, create_novel
from app.kernel.testing.jobs import wait_for_job
from app.kernel.testing.stack import WEB_URL

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any

    from httpx import Client
    from playwright.sync_api import Page

    from app.kernel.testing.stack import Stack
    from app.kernel.testing.vendor import FilesVendor

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

# The shell's first paint waits for the settings row and its catalog, so a
# cold stack can legitimately take longer than expect()'s five seconds.
BOOT_TIMEOUT = 15_000

# The pinned catalog entry and the file whose served bytes prove the wire.
ENTRY_ID = "tiny-embedder-test"
MODEL_FILE = "model.onnx"


def _entry_state(client: Client) -> str:
    """The catalog read's state for the pinned entry — found by its id, never
    taken from a list position."""
    entries: list[dict[str, Any]] = client.get("/api/settings/embedding-catalog").json()
    state: str = next(item["state"] for item in entries if item["id"] == ENTRY_ID)
    return state


def test_a_downloaded_model_embeds_a_source_through_the_ui(
    catalog_stack: Stack, catalog_vendor: FilesVendor, page: Page, tmp_path: Path
) -> None:
    """Download, refuse, restart, then upload and search through the real UI.

    The assertions carry the leg's proof: the download job settles ``done`` at
    100, the listing answers ``ready``, and the vendor's request log backs the
    job's word; the provider-less upload is the coded 409 — and after the
    restart names the entry, the document lands and the query finds it, both
    embedded by the 8-dim model the download installed.
    """
    novel_id = create_novel("Die Mühle")
    with api_client() as client:
        assert _entry_state(client) == "absent"
        job_id = client.post(
            f"/api/settings/embedding-catalog/{ENTRY_ID}/download",
            json={"accept_license": True},
        ).json()["job_id"]
        job = wait_for_job(client, job_id)
        assert job["status"] == "done" and job["progress"] == 100
        assert _entry_state(client) == "ready"
        # The job's word is backed by the wire: the vendor served the entry,
        # its model file among the requests.
        served = [request.path for request in catalog_vendor.requests]
        assert served, "the download never reached the files vendor"
        assert any(path.endswith(f"/{MODEL_FILE}") for path in served)
        # A download alone serves nothing: PR 1's 409 stands until the env names the model.
        refusal = client.post(
            "/api/knowledge/documents",
            files={"file": ("Notiz.md", b"Die Muehle am Fluss.", "text/plain")},
        )
        assert refusal.status_code == 409
        assert refusal.json()["detail"]["code"] == "embedding-not-configured"
    catalog_stack.stop_api()
    catalog_stack.environment["NARRE_EMBEDDING_PROVIDER"] = "onnx"
    catalog_stack.environment["NARRE_EMBEDDING_MODEL"] = "tiny-embedder-test"
    catalog_stack.start_api()
    note = tmp_path / "Notiz.md"
    note.write_text("Die Mühle am Fluss gehört der Familie Brandt.", encoding="utf-8")
    page.goto(f"{WEB_URL}/novels/{novel_id}/knowledge/sources")
    expect(page.get_by_test_id("sources-page")).to_be_visible(timeout=BOOT_TIMEOUT)
    page.get_by_test_id("sources-file-input").set_input_files(str(note))
    expect(page.get_by_test_id("sources-document")).to_contain_text("Notiz.md")
    page.get_by_test_id("sources-search").fill("Mühle")
    page.get_by_test_id("sources-search-button").click()
    expect(page.get_by_test_id("sources-hit")).to_contain_text("Mühle")
