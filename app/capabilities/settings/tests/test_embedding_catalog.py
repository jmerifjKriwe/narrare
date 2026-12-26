"""The embedding catalog surface: the shipped entries and the download job.

The catalog is read per call, so a per-test ``NARRE_EMBEDDING_CATALOG`` is
honoured on the very next request. The download is the lane's work: the
endpoint only enqueues and answers 202 with the job id, and the test runs the
row through the real worker against the files vendor — a real socket speaking
the Hub's file shape — so ``ready`` on the listing is a verified install,
never a claimed one. The lane's refusals are pinned at the surface: an
unknown entry is the 404, an unaccepted licence and an unpinned entry are
422s naming their condition, and a second download of the same entry is the
coded 409. The terminal/transient boundary is pinned where it lives: a
vanished entry ends the job on the first attempt, a damaged catalog earns
the lane's one re-run first, and an unset source never fails at all — the
documented default (Hugging Face) serves.
"""

import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session
from app.kernel.embeddings import download as embedding_download
from app.kernel.embeddings.catalog import load_catalog
from app.kernel.embeddings.jobs import KIND, handlers
from app.kernel.jobs import Job, enqueue
from app.kernel.jobs.models import FAILED, QUEUED
from app.kernel.jobs.worker import Worker
from app.kernel.testing.vendor import FilesVendor, files_vendor

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Generator

TEST_CATALOG = (
    Path(__file__).resolve().parents[3] / "kernel" / "testing" / "assets" / "test-catalog.json"
)
TINY_ASSETS = (
    Path(__file__).resolve().parents[3] / "kernel" / "testing" / "assets" / "tiny-embedder"
)
MULTIFILE_ASSETS = (
    Path(__file__).resolve().parents[3]
    / "kernel"
    / "testing"
    / "assets"
    / "tiny-multifile-embedder"
)
HUB_ROOT = "hub"
REPO = "test/tiny-embedder"
ENTRY_ID = "tiny-embedder-test"
MULTIFILE_REPO = "test/tiny-multifile-embedder"
MULTIFILE_ENTRY_ID = "tiny-multifile-test"

# The committed pinned entry and the three-file row: files, model file, per-file pins.
_PINNED: dict[str, Any] = json.loads(TEST_CATALOG.read_text(encoding="utf-8"))["entries"][0]
_MULTIFILE_PINNED: dict[str, Any] = json.loads(TEST_CATALOG.read_text(encoding="utf-8"))["entries"][
    2
]
_TOTAL_BYTES: int = sum(file["bytes"] for file in _PINNED["files"])


def _file_pin(row: dict[str, Any], path: str) -> dict[str, Any]:
    """One file's pin record out of a catalog row's ``files`` list."""
    return next(file for file in row["files"] if file["path"] == path)


def _blank_pins(row: dict[str, Any]) -> dict[str, Any]:
    """The row with every file's pin blanked: unpinned under the one-file rule."""
    return {**row, "files": [{**file, "sha256": "", "bytes": 0} for file in row["files"]]}


pytestmark = pytest.mark.timeout(30)


def _catalog_file(
    tmp_path: Path, entries: list[dict[str, Any]], name: str = "catalog.json"
) -> Path:
    """A version-2 catalog file carrying these entries, for the per-test override."""
    path = tmp_path / name
    path.write_text(json.dumps({"catalog_version": 2, "entries": entries}), encoding="utf-8")
    return path


async def _row(job_id: UUID) -> Job:
    """The job row fresh from the table: the retry counter lives there, not
    on the polled read (the jobs endpoint carries no retry_count)."""
    async with Session() as session:
        job = await session.get(Job, job_id)
    assert job is not None
    return job


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """An HTTP client that drives the real application through ASGI."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        yield client


@pytest.fixture
def tmp_model_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The model directory this test's reads and downloads fill."""
    directory = tmp_path / "models"
    monkeypatch.setenv("NARRE_MODEL_DIR", str(directory))
    return directory


@pytest.fixture
def pinned_catalog(tmp_model_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog carrying the pinned tiny entry, named per test.

    Depends on ``tmp_model_dir`` so the state reads never look into the real
    user cache: a leftover install there would answer ``ready`` for an entry
    this test never downloaded.
    """
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(_catalog_file(tmp_path, [_PINNED])))


@pytest.fixture
def licence_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog whose one entry is pinned and needs the licence accepted."""
    gated = {
        **_PINNED,
        "id": "gated-test",
        "license_id": "gated",
        "license_requires_acceptance": True,
    }
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(_catalog_file(tmp_path, [gated])))


@pytest.fixture
def unpinned_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog whose one entry declares no checksum and no size on any file."""
    unpinned = _blank_pins({**_PINNED, "id": "unpinned-test"})
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(_catalog_file(tmp_path, [unpinned])))


@pytest.fixture
def gated_unpinned_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog whose one entry both needs the licence accepted and carries
    no pins: the refusal order's both halves in one entry."""
    gated_unpinned = {
        **_blank_pins({**_PINNED, "id": "gated-unpinned-test"}),
        "license_requires_acceptance": True,
    }
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(_catalog_file(tmp_path, [gated_unpinned])))


@pytest.fixture
def half_pinned_catalog(
    tmp_model_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The multi-file row with one file's pin blanked — the data file's.

    The listing and the enqueue answer from the same predicate: one unpinned
    file makes the whole row ``unavailable``, the pinned files notwithstanding.
    """
    files: list[dict[str, Any]] = [dict(file) for file in _MULTIFILE_PINNED["files"]]
    files[1] = {**files[1], "sha256": "", "bytes": 0}
    row = {**_MULTIFILE_PINNED, "files": files}
    monkeypatch.setenv(
        "NARRE_EMBEDDING_CATALOG",
        str(_catalog_file(tmp_path, [row], name="half-pinned-catalog.json")),
    )


@pytest.fixture
def multifile_catalog(tmp_model_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog carrying the pinned three-file row, named per test."""
    monkeypatch.setenv(
        "NARRE_EMBEDDING_CATALOG",
        str(_catalog_file(tmp_path, [_MULTIFILE_PINNED], name="multifile-catalog.json")),
    )


@pytest.fixture
def multifile_vendor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[FilesVendor]:
    """The files vendor serving the three multi-file assets under their repo."""
    target = tmp_path / HUB_ROOT / MULTIFILE_REPO
    target.mkdir(parents=True)
    for file in _MULTIFILE_PINNED["files"]:
        shutil.copy(MULTIFILE_ASSETS / file["path"], target / file["path"])
    with files_vendor(tmp_path / HUB_ROOT) as vendor:
        monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", vendor.base_url)
        yield vendor


@pytest.fixture
def vendor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[FilesVendor]:
    """The files vendor serving the tiny assets under the entry's repo, named
    as this test's download source."""
    target = tmp_path / HUB_ROOT / REPO
    target.mkdir(parents=True)
    shutil.copy(TINY_ASSETS / "model.onnx", target / "model.onnx")
    shutil.copy(TINY_ASSETS / "tokenizer.json", target / "tokenizer.json")
    with files_vendor(tmp_path / HUB_ROOT) as vendor:
        monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", vendor.base_url)
        yield vendor


@pytest.fixture
def nested_catalog(tmp_model_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A catalog whose entry keeps the tokenizer at the repo root but the
    model under ``onnx/`` — the layout the onnx-community repos serve."""
    model = _file_pin(_PINNED, "model.onnx")
    tokenizer = _file_pin(_PINNED, "tokenizer.json")
    nested = {
        **_PINNED,
        "model_file": "onnx/model.onnx",
        "files": [
            {"path": "tokenizer.json", "sha256": tokenizer["sha256"], "bytes": tokenizer["bytes"]},
            {"path": "onnx/model.onnx", "sha256": model["sha256"], "bytes": model["bytes"]},
        ],
    }
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(_catalog_file(tmp_path, [nested])))


@pytest.fixture
def nested_vendor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[FilesVendor]:
    """The files vendor mirroring the nested model path: ``<repo>/onnx/model.onnx``."""
    nested = tmp_path / HUB_ROOT / REPO / "onnx"
    nested.mkdir(parents=True)
    shutil.copy(TINY_ASSETS / "model.onnx", nested / "model.onnx")
    shutil.copy(TINY_ASSETS / "tokenizer.json", nested.parent / "tokenizer.json")
    with files_vendor(tmp_path / HUB_ROOT) as vendor:
        monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", vendor.base_url)
        yield vendor


@pytest.fixture
async def queued_download() -> None:
    """One embedding-download row for the test entry, queued through
    ``enqueue``: the lane is busy before the request runs."""
    async with Session() as session:
        await enqueue(session, LOCAL_USER_ID, KIND, {"entry_id": ENTRY_ID})
        await session.commit()


async def test_the_catalog_lists_the_shipped_entries(client: AsyncClient) -> None:
    """The listing answers the shipped catalog's entries, in file order."""
    shipped = [entry.id for entry in load_catalog().entries]
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    assert [e["id"] for e in entries] == shipped


async def test_a_pinned_entry_reads_absent_before_its_download(
    client: AsyncClient, pinned_catalog: None
) -> None:
    """A pinned entry with nothing under the model directory reads ``absent``,
    with no bytes on disk."""
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    assert entries[0]["state"] == "absent"
    assert entries[0]["downloaded_bytes"] is None


async def test_an_unknown_entry_answers_404(client: AsyncClient) -> None:
    """A download ask for an entry no catalog carries is the scoped absence:
    the body names the entry, so a vanished route or lookup fails here."""
    response = await client.post("/api/settings/embedding-catalog/nope/download", json={})
    assert response.status_code == 404 and "nope" in response.text


async def test_a_licence_that_needs_acceptance_is_refused_without_it(
    client: AsyncClient, licence_catalog: None
) -> None:
    """The gated entry refuses until the ask carries the acceptance."""
    response = await client.post(
        "/api/settings/embedding-catalog/gated-test/download", json={"accept_license": False}
    )
    assert response.status_code == 422 and "licence" in response.text


async def test_an_unpinned_entry_is_listed_unavailable_and_refused(
    client: AsyncClient, unpinned_catalog: None
) -> None:
    """A blank pin is ``unavailable`` on the listing and refuses the download
    by naming the catalog the operator has to repair."""
    assert (await client.get("/api/settings/embedding-catalog")).json()[0]["state"] == "unavailable"
    response = await client.post(
        "/api/settings/embedding-catalog/unpinned-test/download", json={"accept_license": True}
    )
    assert response.status_code == 422 and "NARRE_EMBEDDING_CATALOG" in response.text


async def test_the_licence_refusal_comes_before_the_pin(
    client: AsyncClient, gated_unpinned_catalog: None
) -> None:
    """An entry that is both gated and unpinned answers the licence: the
    condition a caller can fix is named before the operator's catalog fault."""
    response = await client.post(
        "/api/settings/embedding-catalog/gated-unpinned-test/download",
        json={"accept_license": False},
    )
    assert response.status_code == 422 and "licence" in response.text
    assert "NARRE_EMBEDDING_CATALOG" not in response.text


async def test_a_download_runs_to_done_with_progress(
    pinned_catalog: None, vendor: FilesVendor, tmp_model_dir: Path, client: AsyncClient
) -> None:
    """The enqueued download, run by the real worker against the files vendor,
    ends done at 100 and turns the listing's entry ``ready`` — with the
    landed model's byte count on the read."""
    response = await client.post(
        f"/api/settings/embedding-catalog/{ENTRY_ID}/download", json={"accept_license": True}
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    await Worker(Session, handlers).run_once()
    job = (await client.get(f"/api/jobs/{job_id}")).json()
    assert (job["status"], job["progress"], job["error"]) == ("done", 100, None)
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    assert entries[0]["state"] == "ready"
    assert entries[0]["downloaded_bytes"] == _TOTAL_BYTES
    assert entries[0]["bytes"] == _TOTAL_BYTES


async def test_a_partial_download_reads_its_bytes_on_the_listing(
    pinned_catalog: None, vendor: FilesVendor, tmp_model_dir: Path, client: AsyncClient
) -> None:
    """A run cut mid-stream leaves the entry ``partial`` and the listing
    carries the sum of what is on disk — the finished tokenizer plus the
    model's partial, not the pin."""
    cut = _file_pin(_PINNED, "model.onnx")["bytes"] // 2
    vendor.truncate, vendor.truncate_path = cut, "model.onnx"  # the tokenizer completes
    response = await client.post(
        f"/api/settings/embedding-catalog/{ENTRY_ID}/download", json={"accept_license": True}
    )
    assert response.status_code == 202
    await Worker(Session, handlers).run_once()  # the run dies mid-stream; the lane requeues
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    assert entries[0]["state"] == "partial"
    assert entries[0]["downloaded_bytes"] == _file_pin(_PINNED, "tokenizer.json")["bytes"] + cut


async def test_a_nested_model_path_reads_ready_with_its_bytes(
    nested_catalog: None, nested_vendor: FilesVendor, tmp_model_dir: Path, client: AsyncClient
) -> None:
    """The landed branch under a nested path: ``onnx/model.onnx`` lands in the
    entry's ``onnx/`` folder and the listing answers ``ready`` with the pin."""
    response = await client.post(
        f"/api/settings/embedding-catalog/{ENTRY_ID}/download", json={"accept_license": True}
    )
    assert response.status_code == 202
    await Worker(Session, handlers).run_once()
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    assert entries[0]["state"] == "ready"
    assert entries[0]["downloaded_bytes"] == _TOTAL_BYTES


async def test_a_nested_partial_download_reads_its_bytes(
    nested_catalog: None, nested_vendor: FilesVendor, tmp_model_dir: Path, client: AsyncClient
) -> None:
    """The partial branch under a nested path: the listing carries the nested
    partial's own bytes — the file at ``.partial/onnx/model.onnx``."""
    cut = _file_pin(_PINNED, "model.onnx")["bytes"] // 2
    nested_vendor.truncate, nested_vendor.truncate_path = cut, "model.onnx"
    response = await client.post(
        f"/api/settings/embedding-catalog/{ENTRY_ID}/download", json={"accept_license": True}
    )
    assert response.status_code == 202
    await Worker(Session, handlers).run_once()  # the run dies mid-stream; the lane requeues
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    assert entries[0]["state"] == "partial"
    assert entries[0]["downloaded_bytes"] == _file_pin(_PINNED, "tokenizer.json")["bytes"] + cut


async def test_a_partial_data_file_grows_the_downloaded_bytes(
    multifile_catalog: None,
    multifile_vendor: FilesVendor,
    tmp_model_dir: Path,
    client: AsyncClient,
) -> None:
    """The three-file row's listing sums what is on disk, file by file.

    The graph lands whole, the data file is cut mid-stream: the listing's
    ``downloaded_bytes`` is the graph's pin plus the data file's partial —
    the growth a user watches during an external-data download.
    """
    cut = _file_pin(_MULTIFILE_PINNED, "model.onnx_data")["bytes"] // 2
    multifile_vendor.truncate, multifile_vendor.truncate_path = cut, "model.onnx_data"
    response = await client.post(
        f"/api/settings/embedding-catalog/{MULTIFILE_ENTRY_ID}/download",
        json={"accept_license": True},
    )
    assert response.status_code == 202
    await Worker(Session, handlers).run_once()  # the run dies mid-stream; the lane requeues
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    multifile = next(entry for entry in entries if entry["id"] == MULTIFILE_ENTRY_ID)
    assert multifile["state"] == "partial"
    assert (
        multifile["downloaded_bytes"] == _file_pin(_MULTIFILE_PINNED, "model.onnx")["bytes"] + cut
    )
    assert multifile["bytes"] == sum(
        file["bytes"]
        for file in _MULTIFILE_PINNED["files"]  # type: ignore[arg-type]
    )


async def test_one_unpinned_file_lists_unavailable_and_refuses_the_download(
    client: AsyncClient, half_pinned_catalog: None
) -> None:
    """One blank pin unpins the whole row — for the listing and the enqueue alike.

    The multi-file row's other files carry real pins; the blank data file
    makes the row ``unavailable`` (nothing can be verified against it) and
    the download ask refuses with the same predicate, so the listing and the
    refusal can never disagree.
    """
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    assert entries[0]["state"] == "unavailable"
    response = await client.post(
        f"/api/settings/embedding-catalog/{MULTIFILE_ENTRY_ID}/download",
        json={"accept_license": True},
    )
    assert response.status_code == 422 and "NARRE_EMBEDDING_CATALOG" in response.text


async def test_an_unset_source_falls_back_to_the_documented_default_through_the_job(
    pinned_catalog: None,
    vendor: FilesVendor,
    tmp_model_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    client: AsyncClient,
) -> None:
    """The documented default serves when no source is configured anywhere.

    ``.env.example`` names Hugging Face as the source; with neither the
    environment carrying one, the job downloads from that constant — pinned
    to the files vendor here, so the proof is the job landing done at 100
    and the entry ``ready`` without any real network.
    """
    monkeypatch.delenv("NARRE_EMBEDDING_MODEL_SOURCE", raising=False)
    monkeypatch.setattr(embedding_download, "DEFAULT_SOURCE", vendor.base_url)
    response = await client.post(
        f"/api/settings/embedding-catalog/{ENTRY_ID}/download", json={"accept_license": True}
    )
    assert response.status_code == 202
    job_id = UUID(str(response.json()["job_id"]))
    worker = Worker(Session, handlers)
    assert await worker.run_once() is True
    job = (await client.get(f"/api/jobs/{job_id}")).json()
    assert (job["status"], job["progress"]) == ("done", 100)
    entries = (await client.get("/api/settings/embedding-catalog")).json()
    assert entries[0]["state"] == "ready"


async def test_an_entry_removed_from_the_catalog_ends_failed_named(
    pinned_catalog: None,
    tmp_model_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    client: AsyncClient,
) -> None:
    """A catalog that lost the entry between enqueue and run ends the job
    terminally, naming the entry — no download of a row that is gone."""
    response = await client.post(
        f"/api/settings/embedding-catalog/{ENTRY_ID}/download", json={"accept_license": True}
    )
    assert response.status_code == 202
    job_id = UUID(str(response.json()["job_id"]))
    monkeypatch.setenv(
        "NARRE_EMBEDDING_CATALOG",
        str(_catalog_file(tmp_path, [{**_PINNED, "id": "another-model"}])),
    )
    worker = Worker(Session, handlers)
    assert await worker.run_once() is True
    row = await _row(job_id)
    assert row.status == FAILED
    assert row.retry_count == 1
    assert row.error is not None and ENTRY_ID in row.error
    assert await worker.run_once() is False  # terminal: no re-run to find


async def test_a_damaged_catalog_is_retried_before_it_ends_failed(
    pinned_catalog: None,
    vendor: FilesVendor,
    tmp_model_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    client: AsyncClient,
) -> None:
    """A damaged catalog is the transient shape: the first run is requeued
    with the counter moved, and only the second, equally damaged run ends
    the job — the refusal is the load's, named on the row."""
    response = await client.post(
        f"/api/settings/embedding-catalog/{ENTRY_ID}/download", json={"accept_license": True}
    )
    assert response.status_code == 202
    job_id = UUID(str(response.json()["job_id"]))
    damaged = tmp_path / "damaged-catalog.json"
    damaged.write_text("[]", encoding="utf-8")  # not a catalog object
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(damaged))
    worker = Worker(Session, handlers)
    assert await worker.run_once() is True  # ran, failed, back in line
    first = await _row(job_id)
    assert (first.status, first.retry_count) == (QUEUED, 1)
    assert await worker.run_once() is True  # the re-run, still damaged
    second = await _row(job_id)
    assert second.status == FAILED
    assert second.retry_count == 2
    # The loader's foreign text is not stored on the row: the lane keeps only
    # the failure's category, never the raw loader phrase or damaged body.
    assert second.error == "RuntimeError"
    assert "JSON object" not in second.error
    assert "[]" not in second.error


async def test_a_second_download_of_the_same_entry_is_busy(
    client: AsyncClient, pinned_catalog: None, queued_download: None
) -> None:
    """One download per entry and user: the second ask is the coded 409."""
    response = await client.post(
        f"/api/settings/embedding-catalog/{ENTRY_ID}/download", json={"accept_license": True}
    )
    assert response.status_code == 409 and "job-lane-busy" in response.text


async def test_the_listing_carries_the_card_fields_and_no_acceptance(
    client: AsyncClient, tmp_model_dir: Path
) -> None:
    """The shipped catalog's rows name their card keys and the measured
    minimums (A1); nothing downloaded answers no acceptance."""
    body = await client.get("/api/settings/embedding-catalog")
    assert body.status_code == 200
    entry = body.json()[0]
    assert entry["label_key"]
    assert entry["languages_key"]
    assert entry["variant"]
    assert entry["license_key"]
    assert entry["license_url"]
    assert entry["min_ram_mb"] and entry["min_disk_mb"]
    assert entry["license_accepted_at"] is None


async def test_the_listing_answers_the_manifest_acceptance(
    client: AsyncClient,
    licence_catalog: None,
    vendor: FilesVendor,
    tmp_model_dir: Path,
) -> None:
    """The manifest's acceptance rides the listing (§5.7): the card renders
    the licence state from the same read the activation copies onto a
    profile."""
    response = await client.post(
        "/api/settings/embedding-catalog/gated-test/download",
        json={"accept_license": True},
    )
    assert response.status_code == 202
    await Worker(Session, handlers).run_once()
    body = await client.get("/api/settings/embedding-catalog")
    assert body.status_code == 200
    assert body.json()[0]["license_accepted_at"] is not None
