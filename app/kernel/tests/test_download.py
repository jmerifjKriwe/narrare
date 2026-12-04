"""The catalog download: resumable, checked, atomic, and refused by name.

The download tests run against the files vendor — a real socket speaking the
Hub's ``{source}/{repo}/resolve/main/{file}`` shape from the committed tiny
assets — so the HTTP framing, the truncation and the resume are the real wire,
not a mocked client. The pinned flow: a full download lands ``ready`` with its
manifest; a mid-stream cut leaves ``partial`` and the next run hashes what is
there and asks for the rest with ``Range``; a wrong checksum deletes both
partials and leaves no entry directory behind; the deterministic refusals
(unpinned, out of space) fire before the first byte is requested.
"""

import dataclasses
import json
import shutil
from collections.abc import Generator  # noqa: TC003
from pathlib import Path
from typing import NamedTuple

import httpx
import pytest

from app.kernel.embeddings.catalog import CatalogEntry, entry_state, load_catalog
from app.kernel.embeddings.download import (
    HEADROOM_BYTES,
    DownloadRefusedError,
    download_entry,
)
from app.kernel.testing.vendor import FilesVendor, files_vendor

TEST_CATALOG = Path(__file__).resolve().parents[1] / "testing" / "assets" / "test-catalog.json"
TINY_ASSETS = Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-embedder"
HUB_ROOT = "hub"


class _Usage(NamedTuple):
    """The shape ``shutil.disk_usage`` answers with; the patch names only ``free``."""

    total: int = 0
    used: int = 0
    free: int = 0


async def _noop_report(value: int) -> None:
    """Most tests need the download's progress to go nowhere."""


@pytest.fixture
def tiny_entry() -> CatalogEntry:
    """The test catalog's one entry, pinned with the committed tiny model's hashes."""
    return load_catalog(TEST_CATALOG).entries[0]


@pytest.fixture
def vendor(tiny_entry: CatalogEntry, tmp_path: Path) -> Generator[FilesVendor]:
    """A files vendor serving the committed tiny assets under the entry's repo."""
    target = tmp_path / HUB_ROOT / tiny_entry.repo
    target.mkdir(parents=True)
    shutil.copy(TINY_ASSETS / tiny_entry.file, target / tiny_entry.file)
    shutil.copy(TINY_ASSETS / tiny_entry.tokenizer_file, target / tiny_entry.tokenizer_file)
    with files_vendor(tmp_path / HUB_ROOT) as vendor:
        yield vendor


async def test_a_full_download_verifies_and_lands_readymade(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=1,
            source=vendor.base_url,
        )
    assert entry_state(tiny_entry, tmp_path) == "ready"
    manifest = json.loads((tmp_path / tiny_entry.id / "manifest.json").read_text())
    assert manifest["catalog_version"] == 1
    assert manifest["tokenizer_sha256"] == tiny_entry.tokenizer_sha256
    assert result.sha256 == tiny_entry.sha256


async def test_an_interrupted_download_resumes_and_verifies(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    cut = tiny_entry.bytes // 2
    vendor.truncate, vendor.truncate_path = cut, "model.onnx"  # the tokenizer completes
    with pytest.raises(httpx.RemoteProtocolError):
        async with httpx.AsyncClient() as client:
            await download_entry(
                tiny_entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=1,
                source=vendor.base_url,
            )
    assert entry_state(tiny_entry, tmp_path) == "partial"
    vendor.truncate, vendor.truncate_path = None, None
    sent = len(vendor.requests)
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=1,
            source=vendor.base_url,
        )
    model_request = next(
        request for request in vendor.requests[sent:] if request.path.endswith("model.onnx")
    )
    assert model_request.headers["Range"] == f"bytes={cut}-"
    assert result.sha256 == tiny_entry.sha256 and entry_state(tiny_entry, tmp_path) == "ready"


async def test_a_wrong_checksum_leaves_nothing_behind(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    entry = dataclasses.replace(tiny_entry, sha256="0" * 64)
    with pytest.raises(DownloadRefusedError) as raised:
        async with httpx.AsyncClient() as client:
            await download_entry(
                entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=1,
                source=vendor.base_url,
            )
    assert raised.value.reason == "checksum" and "sha256" in str(raised.value)
    assert entry_state(entry, tmp_path) == "absent"
    # The shipped partial location is the entry's own ``.partial/`` directory
    # (catalog.py's ``entry_state`` reads exactly there), so the cleanup is
    # checked there — not at the brief's prose location, where the glob would
    # be vacuous forever.
    assert not (tmp_path / entry.id).exists()
    assert not list((tmp_path / entry.id / ".partial").glob("*"))


async def test_an_unpinned_entry_is_refused_before_the_network(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    entry = dataclasses.replace(tiny_entry, sha256="", bytes=0)
    vendor.requests.clear()
    with pytest.raises(DownloadRefusedError) as raised:
        async with httpx.AsyncClient() as client:
            await download_entry(
                entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=1,
                source=vendor.base_url,
            )
    assert raised.value.reason == "unpinned" and "pinned" in str(raised.value)
    assert vendor.requests == []


async def test_a_full_disk_refuses_before_the_first_byte(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    free = tiny_entry.bytes + HEADROOM_BYTES - 1

    def full_disk(_path: object) -> _Usage:
        return _Usage(free=free)

    monkeypatch.setattr(shutil, "disk_usage", full_disk)
    vendor.requests.clear()
    with pytest.raises(DownloadRefusedError) as raised:
        async with httpx.AsyncClient() as client:
            await download_entry(
                tiny_entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=1,
                source=vendor.base_url,
            )
    assert raised.value.reason == "space"
    assert str(free) in str(raised.value)
    assert str(tiny_entry.bytes + HEADROOM_BYTES) in str(raised.value)
    assert vendor.requests == []


async def test_progress_runs_to_hundred_by_bytes(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    seen: list[int] = []

    async def report(value: int) -> None:
        seen.append(value)

    async with httpx.AsyncClient() as client:
        await download_entry(
            tiny_entry,
            tmp_path,
            report,
            client,
            catalog_version=1,
            source=vendor.base_url,
        )
    assert seen == sorted(seen) and seen[-1] == 100 and seen[0] > 0


async def test_the_environ_source_downloads_when_the_argument_is_left_to_the_default(
    tiny_entry: CatalogEntry,
    vendor: FilesVendor,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``source=None`` resolves ``NARRE_EMBEDDING_MODEL_SOURCE`` — the job's shape."""
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", vendor.base_url)
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=1,
        )
    assert result.sha256 == tiny_entry.sha256
    assert entry_state(tiny_entry, tmp_path) == "ready"
    assert any(request.path.endswith("model.onnx") for request in vendor.requests)


async def test_a_download_without_any_source_refuses_by_the_variable_s_name(
    tiny_entry: CatalogEntry,
    vendor: FilesVendor,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No source argument and no environment: a named configuration refusal."""
    monkeypatch.delenv("NARRE_EMBEDDING_MODEL_SOURCE", raising=False)
    vendor.requests.clear()
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_MODEL_SOURCE"):
        async with httpx.AsyncClient() as client:
            await download_entry(
                tiny_entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=1,
            )
    assert vendor.requests == []


async def test_the_manifest_records_the_source_the_download_used(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    """The manifest's ``source`` is the URL the bytes actually came from."""
    async with httpx.AsyncClient() as client:
        await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=1,
            source=vendor.base_url,
        )
    manifest = json.loads((tmp_path / tiny_entry.id / "manifest.json").read_text())
    assert manifest["source"] == vendor.base_url


async def test_a_missing_model_file_propagates_and_keeps_the_tokenizer_partial(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    """A server error is the transient lane's business, not a terminal refusal.

    The tokenizer's partial survives the raise: the retry resumes instead of
    paying the bytes again.
    """
    (tmp_path / HUB_ROOT / tiny_entry.repo / tiny_entry.file).unlink()
    with pytest.raises(httpx.HTTPStatusError):
        async with httpx.AsyncClient() as client:
            await download_entry(
                tiny_entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=1,
                source=vendor.base_url,
            )
    assert entry_state(tiny_entry, tmp_path) == "partial"
    assert (
        tmp_path / tiny_entry.id / ".partial" / f"{tiny_entry.id}.{tiny_entry.tokenizer_file}"
    ).is_file()


async def test_a_resume_without_range_support_restarts_from_zero(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    """A plain static mirror answers the ``Range`` with the whole file at 200.

    Appending that answer behind the partial would build a corrupt file twice
    the pin's size: the run rewrites the partial from zero instead.
    """
    cut = tiny_entry.bytes // 2
    vendor.truncate, vendor.truncate_path, vendor.ignore_ranges = cut, "model.onnx", True
    with pytest.raises(httpx.RemoteProtocolError):
        async with httpx.AsyncClient() as client:
            await download_entry(
                tiny_entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=1,
                source=vendor.base_url,
            )
    vendor.truncate, vendor.truncate_path = None, None  # keep ignoring ranges
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=1,
            source=vendor.base_url,
        )
    assert result.sha256 == tiny_entry.sha256
    assert entry_state(tiny_entry, tmp_path) == "ready"
    landed = (tmp_path / tiny_entry.id / tiny_entry.file).read_bytes()
    assert len(landed) == tiny_entry.bytes
