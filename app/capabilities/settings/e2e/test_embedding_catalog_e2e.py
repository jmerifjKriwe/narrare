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

The second test is the multi-file leg: the same walk for the three-file entry
(graph, external weight file, tokenizer). The download installs all three, an
upload with the data file deleted is the 409 that names it, the re-download
fetches exactly the one missing file, and the first upload after that loads
the session lazily and embeds through the sources page.

The third test is the KV-shaped leg: the same walk for ``tiny-kv-test``,
whose graph declares ``position_ids`` and empty-cache inputs. The download
installs it, the restart names it, and the upload and search embed through
the adapter's generic feeds, so the hit proves the KV-shaped graph runs over
the real stack.
"""

import json
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from app.capabilities.settings.e2e.helpers import api_client, create_novel
from app.kernel.testing.jobs import wait_for_job
from app.kernel.testing.stack import WEB_URL

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from typing import Any

    from httpx import Client
    from playwright.sync_api import Page

    from app.kernel.testing.stack import Stack
    from app.kernel.testing.vendor import FilesVendor

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

# The shell's first paint waits for the settings row and its catalog, so a
# cold stack can legitimately take longer than expect()'s five seconds.
# The same budget covers the first upload after a restart: the ingest POST
# embeds synchronously, and the first embed lazily builds the ONNX session
# and tokenizer in the fresh process — the document row cannot exist until
# that build, the embedding and the commit have all landed.
BOOT_TIMEOUT = 15_000

# The catalog leg's baseline: the stack every one of these tests starts on is
# provider-less, and a test's own restart mutates this very environment dict.
BASELINE = {"NARRE_EMBEDDING_PROVIDER": "", "NARRE_EMBEDDING_MODEL": ""}

# The pinned catalog entry and the file whose served bytes prove the wire.
ENTRY_ID = "tiny-embedder-test"
MODEL_FILE = "model.onnx"

# The multi-file entry and its three files: the graph loads only with its
# external weight file beside it — the leg the second test walks end to end.
MULTI_ID = "tiny-multifile-test"
MULTI_FILES = ("model.onnx", "model.onnx_data", "tokenizer.json")

# The KV-shaped entry: its graph declares position_ids and past cache inputs,
# the leg the third test walks end to end.
KV_ID = "tiny-kv-test"


@pytest.fixture(autouse=True)
def provider_less(catalog_stack: Stack) -> Iterator[Stack]:
    """Every catalog test starts provider-less, whatever order pytest-randomly
    picks.

    A test's own restart names its entry on the module-scoped stack's very
    environment dict, and the dict outlives the test: without this fixture
    the test that runs second would inherit the first one's named model and
    lose its own provider-less start. Running before each of the tests,
    it stops the API when one is running, resets the two variables to the
    baseline — the same normalization the module fixture applies once — and
    starts the API again only when a previous test left the stack named (or
    stopped). A fresh module start already carries the baseline, so the
    module's first test pays no restart.
    """
    named = any(catalog_stack.environment.get(key) != value for key, value in BASELINE.items())
    if named or catalog_stack.api is None:
        if catalog_stack.api is not None:
            catalog_stack.stop_api()
        catalog_stack.environment.update(BASELINE)
        catalog_stack.start_api()
    yield catalog_stack


@pytest.fixture(autouse=True)
def empty_corpus(provider_less: Stack) -> Iterator[None]:
    """Every catalog test searches a corpus of their own making.

    Depends on ``provider_less`` explicitly: its deletions need the API the
    other fixture guarantees is running and provider-less. The knowledge
    search is user-scoped, and the catalog stack seeds one user
    for the whole module: the ``Notiz.md`` one catalog test uploads would sit
    in that corpus when the other test searches for ``Mühle``, and the
    sources page would answer two hits where each test's strict assertion
    reads exactly one. Deleting every document through the real API before
    each test is the suite's reset-per-test rule at the corpus's own door —
    pytest-randomly's order cannot hand either test the other's document.
    """
    with api_client() as client:
        documents = client.get("/api/knowledge/documents").json()
        for document in documents:
            response = client.delete(f"/api/knowledge/documents/{document['id']}")
            assert response.status_code == 204, response.text
    yield


def _entry_state(client: Client, entry_id: str = ENTRY_ID) -> str:
    """The catalog read's state for the named entry — found by its id, never
    taken from a list position. The default is the pinned single-file entry."""
    entries: list[dict[str, Any]] = client.get("/api/settings/embedding-catalog").json()
    state: str = next(item["state"] for item in entries if item["id"] == entry_id)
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
    expect(page.get_by_test_id("sources-document")).to_contain_text(
        "Notiz.md", timeout=BOOT_TIMEOUT
    )
    page.get_by_test_id("sources-search").fill("Mühle")
    page.get_by_test_id("sources-search-button").click()
    expect(page.get_by_test_id("sources-hit")).to_contain_text("Mühle", timeout=BOOT_TIMEOUT)


def test_a_multifile_entry_installs_whole_and_embeds(
    catalog_stack: Stack,
    catalog_vendor: FilesVendor,
    catalog_model_dir: Path,
    page: Page,
    tmp_path: Path,
) -> None:
    """The three-file entry installs whole, refuses by name, resumes per file.

    The download job installs graph, external weight file and tokenizer — the
    vendor's request log and the manifest's own file list back the job's word.
    With the data file deleted after the restart that names the entry, the
    upload is the 409 whose detail names ``model.onnx_data``; the re-download
    hashes the two present files and fetches exactly one asset, the data
    file; and the first successful upload then loads the session lazily — no
    second restart — and embeds through the sources page.
    """
    novel_id = create_novel("Die Mühle")
    with api_client() as client:
        assert _entry_state(client, MULTI_ID) == "absent"
        job_id = client.post(
            f"/api/settings/embedding-catalog/{MULTI_ID}/download",
            json={"accept_license": True},
        ).json()["job_id"]
        assert wait_for_job(client, job_id)["status"] == "done"
        assert _entry_state(client, MULTI_ID) == "ready"
        served = {request.path.rsplit("/", 1)[-1] for request in catalog_vendor.requests}
        assert set(MULTI_FILES) <= served
        manifest = json.loads((catalog_model_dir / MULTI_ID / "manifest.json").read_text())
        assert {file["path"] for file in manifest["files"]} == {
            "model.onnx",
            "model.onnx_data",
            "tokenizer.json",
        }
    catalog_stack.stop_api()
    catalog_stack.environment["NARRE_EMBEDDING_PROVIDER"] = "onnx"
    catalog_stack.environment["NARRE_EMBEDDING_MODEL"] = MULTI_ID
    catalog_stack.start_api()
    (catalog_model_dir / MULTI_ID / "model.onnx_data").unlink()
    with api_client() as client:
        refusal = client.post(
            "/api/knowledge/documents",
            files={"file": ("Notiz.md", b"Die Muehle am Fluss.", "text/plain")},
        )
        assert refusal.status_code == 409
        assert "model.onnx_data" in refusal.json()["detail"]["detail"]
        # The re-download requests only the file that is missing.
        sent = len(catalog_vendor.requests)
        job_id = client.post(
            f"/api/settings/embedding-catalog/{MULTI_ID}/download",
            json={"accept_license": True},
        ).json()["job_id"]
        assert wait_for_job(client, job_id)["status"] == "done"
        assert [request.path for request in catalog_vendor.requests[sent:]] == [
            "/test/tiny-multifile-embedder/resolve/main/model.onnx_data"
        ]
        assert _entry_state(client, MULTI_ID) == "ready"
    note = tmp_path / "Notiz.md"
    note.write_text("Die Mühle am Fluss gehört der Familie Brandt.", encoding="utf-8")
    page.goto(f"{WEB_URL}/novels/{novel_id}/knowledge/sources")
    expect(page.get_by_test_id("sources-page")).to_be_visible(timeout=BOOT_TIMEOUT)
    page.get_by_test_id("sources-file-input").set_input_files(str(note))
    expect(page.get_by_test_id("sources-document")).to_contain_text(
        "Notiz.md", timeout=BOOT_TIMEOUT
    )
    page.get_by_test_id("sources-search").fill("Mühle")
    page.get_by_test_id("sources-search-button").click()
    expect(page.get_by_test_id("sources-hit")).to_contain_text("Mühle", timeout=BOOT_TIMEOUT)


def test_a_kv_shaped_entry_installs_and_embeds(
    catalog_stack: Stack,
    catalog_vendor: FilesVendor,
    page: Page,
    tmp_path: Path,
) -> None:
    """The KV-shaped entry downloads, restarts named, and embeds end to end.

    The graph declares ``position_ids`` and empty-cache inputs, so the first
    upload after the restart runs the adapter's generic feeds over the real
    in-process provider: the document lands and the query finds it, both
    embedded by the 8-dimensional KV-shaped model the download installed.
    """
    novel_id = create_novel("Die Mühle")
    with api_client() as client:
        assert _entry_state(client, KV_ID) == "absent"
        sent = len(catalog_vendor.requests)
        job_id = client.post(
            f"/api/settings/embedding-catalog/{KV_ID}/download",
            json={"accept_license": True},
        ).json()["job_id"]
        job = wait_for_job(client, job_id)
        assert job["status"] == "done" and job["progress"] == 100
        assert _entry_state(client, KV_ID) == "ready"
        served = [request.path for request in catalog_vendor.requests[sent:]]
        assert "/test/tiny-kv-embedder/resolve/main/model.onnx" in served
    catalog_stack.stop_api()
    catalog_stack.environment["NARRE_EMBEDDING_PROVIDER"] = "onnx"
    catalog_stack.environment["NARRE_EMBEDDING_MODEL"] = KV_ID
    catalog_stack.start_api()
    note = tmp_path / "Notiz.md"
    note.write_text("Die Mühle am Fluss gehört der Familie Brandt.", encoding="utf-8")
    page.goto(f"{WEB_URL}/novels/{novel_id}/knowledge/sources")
    expect(page.get_by_test_id("sources-page")).to_be_visible(timeout=BOOT_TIMEOUT)
    page.get_by_test_id("sources-file-input").set_input_files(str(note))
    expect(page.get_by_test_id("sources-document")).to_contain_text(
        "Notiz.md", timeout=BOOT_TIMEOUT
    )
    page.get_by_test_id("sources-search").fill("Mühle")
    page.get_by_test_id("sources-search-button").click()
    expect(page.get_by_test_id("sources-hit")).to_contain_text("Mühle", timeout=BOOT_TIMEOUT)
