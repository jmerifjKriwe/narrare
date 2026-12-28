"""The catalog download: resumable, checked, atomic, and refused by name.

The download tests run against the files vendor — a real socket speaking the
Hub's ``{source}/{repo}/resolve/main/{file}`` shape from the committed tiny
assets — so the HTTP framing, the truncation and the resume are the real wire,
not a mocked client. The pinned flow: a full download lands ``ready`` with its
per-file manifest; a mid-stream cut leaves ``partial`` and the next run hashes
what is there and asks for the rest with ``Range``, per file; a wrong checksum
discards the partials, names the file and leaves nothing moved; a complete
hand-placed set is adopted offline without a single request; the
deterministic refusals (unpinned, out of
space) fire before the first byte is requested.
"""

import asyncio
import dataclasses
import hashlib
import json
import shutil
import threading
from collections.abc import Generator  # noqa: TC003
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import httpx
import pytest

from app.kernel.embeddings import download as download_module
from app.kernel.embeddings.catalog import (
    CatalogEntry,
    CatalogFile,
    entry_state,
    load_catalog,
    manifest_pins,
)
from app.kernel.embeddings.download import (
    HEADROOM_BYTES,
    DownloadRefusedError,
    download_entry,
)
from app.kernel.testing.vendor import FilesVendor, files_vendor

if TYPE_CHECKING:
    from typing import IO

TEST_CATALOG = Path(__file__).resolve().parents[1] / "testing" / "assets" / "test-catalog.json"
TINY_ASSETS = Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-embedder"
MULTIFILE_ASSETS = (
    Path(__file__).resolve().parents[1] / "testing" / "assets" / "tiny-multifile-embedder"
)
HUB_ROOT = "hub"


class _Usage(NamedTuple):
    """The shape ``shutil.disk_usage`` answers with; the patch names only ``free``."""

    total: int = 0
    used: int = 0
    free: int = 0


async def _noop_report(value: int) -> None:
    """Most tests need the download's progress to go nowhere."""


def _pinned(entry: CatalogEntry, path: str) -> CatalogFile:
    """The entry's pin record for one of its own file paths."""
    return next(file for file in entry.files if file.path == path)


def write_manifest_records(entry_dir: Path, entry: CatalogEntry) -> None:
    """The downloader's per-file manifest — the record a previous job wrote."""
    entry_dir.mkdir(parents=True, exist_ok=True)
    (entry_dir / "manifest.json").write_text(
        json.dumps(
            {
                "files": [
                    {"path": file.path, "sha256": file.sha256, "bytes": file.bytes}
                    for file in entry.files
                ]
            }
        ),
        encoding="utf-8",
    )


def _with_pin(entry: CatalogEntry, path: str, **pins: object) -> CatalogEntry:
    """The entry with one file's pin replaced — a broken or blanked single file."""
    return dataclasses.replace(
        entry,
        files=tuple(
            dataclasses.replace(file, **pins) if file.path == path else file for file in entry.files
        ),
    )


@pytest.fixture
def tiny_entry() -> CatalogEntry:
    """The test catalog's one-file-plus-tokenizer entry, pinned as committed."""
    return load_catalog(TEST_CATALOG).entries[0]


@pytest.fixture
def vendor(tiny_entry: CatalogEntry, tmp_path: Path) -> Generator[FilesVendor]:
    """A files vendor serving the committed tiny assets under the entry's repo."""
    target = tmp_path / HUB_ROOT / tiny_entry.repo
    target.mkdir(parents=True)
    for file in tiny_entry.files:
        shutil.copy(TINY_ASSETS / file.path, target / file.path)
    with files_vendor(tmp_path / HUB_ROOT) as vendor:
        yield vendor


@pytest.fixture
def nested_entry(tiny_entry: CatalogEntry) -> CatalogEntry:
    """The tiny entry re-filed under ``onnx/`` — the onnx-community layout.

    Both files nested keeps the parent-directory requirement in the test for
    each of them: a hub file may sit in a subfolder of its repository, and
    the partial and the landed copy then live under one too.
    """
    return dataclasses.replace(
        tiny_entry,
        model_file="onnx/model.onnx",
        tokenizer_file="onnx/tokenizer.json",
        files=tuple(
            CatalogFile(path=f"onnx/{file.path}", sha256=file.sha256, bytes=file.bytes)
            for file in tiny_entry.files
        ),
    )


@pytest.fixture
def nested_vendor(nested_entry: CatalogEntry, tmp_path: Path) -> Generator[FilesVendor]:
    """A files vendor mirroring the nested paths: ``<repo>/onnx/<file>``.

    The vendor maps ``GET /<repo>/resolve/main/<file>`` onto ``<repo>/<file>``
    on disk, so serving a nested file means nesting the fixture asset the
    same way — the shape the onnx-community repos actually serve.
    """
    target = tmp_path / HUB_ROOT / nested_entry.repo
    for file in nested_entry.files:
        destination = target / file.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(TINY_ASSETS / Path(file.path).name, destination)
    with files_vendor(tmp_path / HUB_ROOT) as vendor:
        yield vendor


@pytest.fixture
def tiny_multifile_entry() -> CatalogEntry:
    """The three-file entry: the graph loads only with its data file beside it."""
    entries = load_catalog(TEST_CATALOG).entries
    return next(candidate for candidate in entries if candidate.id == "tiny-multifile-test")


@pytest.fixture
def multifile_vendor(tiny_multifile_entry: CatalogEntry, tmp_path: Path) -> Generator[FilesVendor]:
    """A files vendor serving the multi-file assets under the entry's repo."""
    target = tmp_path / HUB_ROOT / tiny_multifile_entry.repo
    target.mkdir(parents=True)
    for file in tiny_multifile_entry.files:
        shutil.copy(MULTIFILE_ASSETS / file.path, target / file.path)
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
            catalog_version=2,
            source=vendor.base_url,
        )
    assert entry_state(tiny_entry, tmp_path) == "ready"
    manifest = json.loads((tmp_path / tiny_entry.id / "manifest.json").read_text())
    assert manifest["catalog_version"] == 2
    assert [file["path"] for file in manifest["files"]] == [file.path for file in tiny_entry.files]
    assert [file["sha256"] for file in manifest["files"]] == [
        file.sha256 for file in tiny_entry.files
    ]
    assert [(file.path, file.bytes, file.sha256) for file in result.files] == [
        (file.path, file.bytes, file.sha256) for file in tiny_entry.files
    ]


async def test_the_accepted_licence_lands_in_the_manifest(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    """The licence acceptance survives the job: a top-level manifest key.

    The download records the accepted licence's time beside ``downloaded_at``
    — the value the activation later copies onto the profile (spec §5.7,
    2026-12-06 amendment) — while ``manifest_pins`` keeps reading the file
    records only: the extra key is not a pin, and a run without an
    acceptance writes no key at all.
    """
    accepted = "2026-12-06T12:00:00+00:00"
    async with httpx.AsyncClient() as client:
        await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=vendor.base_url,
            license_accepted_at=accepted,
        )
    manifest = json.loads((tmp_path / tiny_entry.id / "manifest.json").read_text())
    assert manifest["license_accepted_at"] == accepted
    assert manifest_pins(tmp_path / tiny_entry.id / "manifest.json") == {
        file.path: (file.sha256, file.bytes) for file in tiny_entry.files
    }

    without = tmp_path / "without"
    async with httpx.AsyncClient() as client:
        await download_entry(
            tiny_entry,
            without,
            _noop_report,
            client,
            catalog_version=2,
            source=vendor.base_url,
        )
    plain = json.loads((without / tiny_entry.id / "manifest.json").read_text())
    assert "license_accepted_at" not in plain
    assert plain["downloaded_at"]


async def test_a_nested_file_path_downloads_and_lands_readymade(
    nested_entry: CatalogEntry, nested_vendor: FilesVendor, tmp_path: Path
) -> None:
    """A file under a subfolder — ``onnx/model.onnx`` — lands and reads ready.

    The nested partial and the nested landed copy each live under a directory
    that must exist before a byte is written or ``os.replace`` fires into it;
    the entry ends ``ready`` with both files at their nested paths and no
    ``.partial`` left behind.
    """
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            nested_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=nested_vendor.base_url,
        )
    assert [(file.path, file.bytes, file.sha256) for file in result.files] == [
        (file.path, file.bytes, file.sha256) for file in nested_entry.files
    ]
    assert entry_state(nested_entry, tmp_path) == "ready"
    for file in nested_entry.files:
        assert (tmp_path / nested_entry.id / file.path).is_file()
    assert not (tmp_path / nested_entry.id / ".partial").exists()


async def test_an_interrupted_download_resumes_and_verifies(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    model = _pinned(tiny_entry, tiny_entry.model_file)
    cut = model.bytes // 2
    vendor.truncate, vendor.truncate_path = cut, "model.onnx"  # the tokenizer completes
    with pytest.raises(httpx.RemoteProtocolError):
        async with httpx.AsyncClient() as client:
            await download_entry(
                tiny_entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=2,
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
            catalog_version=2,
            source=vendor.base_url,
        )
    model_request = next(
        request for request in vendor.requests[sent:] if request.path.endswith("model.onnx")
    )
    assert model_request.headers["Range"] == f"bytes={cut}-"
    assert [(file.path, file.bytes, file.sha256) for file in result.files] == [
        (file.path, file.bytes, file.sha256) for file in tiny_entry.files
    ]
    assert entry_state(tiny_entry, tmp_path) == "ready"


async def test_a_nested_partial_survives_the_cut_and_resumes(
    nested_entry: CatalogEntry, nested_vendor: FilesVendor, tmp_path: Path
) -> None:
    """A mid-stream cut under a nested path leaves ``partial`` — and resumes.

    The nested partial sits at its own relative path under ``.partial/``; the
    resume run hashes exactly that file, appends the rest, and moves it into
    the nested landing spot without any missing-directory failure along the way.
    """
    cut = _pinned(nested_entry, nested_entry.model_file).bytes // 2
    nested_vendor.truncate, nested_vendor.truncate_path = cut, "model.onnx"
    with pytest.raises(httpx.RemoteProtocolError):
        async with httpx.AsyncClient() as client:
            await download_entry(
                nested_entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=2,
                source=nested_vendor.base_url,
            )
    assert entry_state(nested_entry, tmp_path) == "partial"
    nested_partial = tmp_path / nested_entry.id / ".partial" / nested_entry.model_file
    assert nested_partial.is_file()
    nested_vendor.truncate, nested_vendor.truncate_path = None, None
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            nested_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=nested_vendor.base_url,
        )
    assert [(file.path, file.bytes, file.sha256) for file in result.files] == [
        (file.path, file.bytes, file.sha256) for file in nested_entry.files
    ]
    assert entry_state(nested_entry, tmp_path) == "ready"


async def test_a_wrong_checksum_leaves_nothing_behind(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    entry = _with_pin(tiny_entry, tiny_entry.model_file, sha256="0" * 64)
    with pytest.raises(DownloadRefusedError) as raised:
        async with httpx.AsyncClient() as client:
            await download_entry(
                entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=2,
                source=vendor.base_url,
            )
    assert raised.value.reason == "checksum" and tiny_entry.model_file in str(raised.value)
    assert entry_state(entry, tmp_path) == "absent"
    # The shipped partial location is the entry's own ``.partial/`` directory
    # (catalog.py's ``entry_state`` reads exactly there), so the cleanup is
    # checked there — not at the brief's prose location, where the glob would
    # be vacuous forever.
    assert not (tmp_path / entry.id).exists()
    assert not list((tmp_path / entry.id / ".partial").glob("*"))


async def test_a_nested_wrong_checksum_leaves_nothing_behind(
    nested_entry: CatalogEntry, nested_vendor: FilesVendor, tmp_path: Path
) -> None:
    """A checksum refusal with a nested partial tree cleans the whole depth.

    ``.partial/onnx/`` holds the nested partials; the refusal removes the
    partial directory with its subfolders and the entry directory with it, so
    ``entry_state`` reads ``absent`` and the retry starts from nothing.
    """
    entry = _with_pin(nested_entry, nested_entry.model_file, sha256="0" * 64)
    with pytest.raises(DownloadRefusedError) as raised:
        async with httpx.AsyncClient() as client:
            await download_entry(
                entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=2,
                source=nested_vendor.base_url,
            )
    assert raised.value.reason == "checksum" and "sha256" in str(raised.value)
    assert entry_state(entry, tmp_path) == "absent"
    assert not (tmp_path / entry.id).exists()


async def test_an_unpinned_entry_is_refused_before_the_network(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    entry = _with_pin(tiny_entry, tiny_entry.model_file, sha256="", bytes=0)
    vendor.requests.clear()
    with pytest.raises(DownloadRefusedError) as raised:
        async with httpx.AsyncClient() as client:
            await download_entry(
                entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=2,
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
                catalog_version=2,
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
            catalog_version=2,
            source=vendor.base_url,
        )
    assert seen == sorted(seen) and seen[-1] == 100 and seen[0] > 0


async def test_the_environ_source_downloads_when_the_argument_is_left_to_the_default(
    tiny_entry: CatalogEntry,
    vendor: FilesVendor,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``source=None`` resolves ``NARRE_EMBEDDING_MODEL_SOURCE`` — the job's shape.

    The environment wins over the documented default: the constant is pinned
    to a dead address here, so a download that succeeded must have read the
    variable, not fallen back.
    """
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", vendor.base_url)
    monkeypatch.setattr(download_module, "DEFAULT_SOURCE", "http://127.0.0.1:1")
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
        )
    assert [(file.path, file.sha256) for file in result.files] == [
        (file.path, file.sha256) for file in tiny_entry.files
    ]
    assert entry_state(tiny_entry, tmp_path) == "ready"
    assert any(request.path.endswith("model.onnx") for request in vendor.requests)


async def test_an_unset_source_falls_back_to_the_documented_default(
    tiny_entry: CatalogEntry,
    vendor: FilesVendor,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No argument, no environment: the documented default serves.

    ``.env.example`` documents ``NARRE_EMBEDDING_MODEL_SOURCE`` with Hugging
    Face as the default, so an operator who never set the variable still
    downloads. The test pins the default constant to the files vendor — this
    suite never leaves the machine — and proves the bytes came from it and
    the manifest records it.
    """
    monkeypatch.delenv("NARRE_EMBEDDING_MODEL_SOURCE", raising=False)
    monkeypatch.setattr(download_module, "DEFAULT_SOURCE", vendor.base_url)
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
        )
    assert [(file.path, file.sha256) for file in result.files] == [
        (file.path, file.sha256) for file in tiny_entry.files
    ]
    assert entry_state(tiny_entry, tmp_path) == "ready"
    assert any(request.path.endswith("model.onnx") for request in vendor.requests)
    manifest = json.loads((tmp_path / tiny_entry.id / "manifest.json").read_text())
    assert manifest["source"] == vendor.base_url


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
            catalog_version=2,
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
    (tmp_path / HUB_ROOT / tiny_entry.repo / tiny_entry.model_file).unlink()
    with pytest.raises(httpx.HTTPStatusError):
        async with httpx.AsyncClient() as client:
            await download_entry(
                tiny_entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=2,
                source=vendor.base_url,
            )
    assert entry_state(tiny_entry, tmp_path) == "partial"
    assert (tmp_path / tiny_entry.id / ".partial" / tiny_entry.tokenizer_file).is_file()


async def test_a_resume_without_range_support_restarts_from_zero(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    """A plain static mirror answers the ``Range`` with the whole file at 200.

    Appending that answer behind the partial would build a corrupt file twice
    the pin's size: the run rewrites the partial from zero instead.
    """
    cut = _pinned(tiny_entry, tiny_entry.model_file).bytes // 2
    vendor.truncate, vendor.truncate_path, vendor.ignore_ranges = cut, "model.onnx", True
    with pytest.raises(httpx.RemoteProtocolError):
        async with httpx.AsyncClient() as client:
            await download_entry(
                tiny_entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=2,
                source=vendor.base_url,
            )
    vendor.truncate, vendor.truncate_path = None, None  # keep ignoring ranges
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=vendor.base_url,
        )
    assert [(file.path, file.sha256) for file in result.files] == [
        (file.path, file.sha256) for file in tiny_entry.files
    ]
    assert entry_state(tiny_entry, tmp_path) == "ready"
    landed = (tmp_path / tiny_entry.id / tiny_entry.model_file).read_bytes()
    assert len(landed) == _pinned(tiny_entry, tiny_entry.model_file).bytes


@pytest.mark.parametrize("extra", [0, 1024], ids=["as-big-as-the-pin", "bigger-than-the-pin"])
async def test_a_partial_that_is_not_the_pin_is_dropped_and_fetched_clean(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path, extra: int
) -> None:
    """A partial the size of the pin or bigger whose bytes are not the pin's is
    content the source changed: never resumable. It is dropped and the download
    starts clean — no ``Range``, nothing appended behind foreign bytes.
    """
    model = _pinned(tiny_entry, tiny_entry.model_file)
    stale = tmp_path / tiny_entry.id / ".partial" / tiny_entry.model_file
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"\xff" * (model.bytes + extra))
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=vendor.base_url,
        )
    model_request = next(
        request for request in vendor.requests if request.path.endswith("model.onnx")
    )
    assert "Range" not in model_request.headers
    assert [(file.path, file.bytes, file.sha256) for file in result.files] == [
        (file.path, file.bytes, file.sha256) for file in tiny_entry.files
    ]
    assert entry_state(tiny_entry, tmp_path) == "ready"
    landed = (tmp_path / tiny_entry.id / tiny_entry.model_file).read_bytes()
    assert len(landed) == model.bytes


async def test_a_full_multifile_download_lands_all_three(
    tiny_multifile_entry: CatalogEntry, multifile_vendor: FilesVendor, tmp_path: Path
) -> None:
    """The external-data row lands every file it pins, in catalog order.

    ``result.files`` and the manifest's ``files`` records carry each file's
    own pin; the entry reads ``ready`` only with the whole set verified.
    """
    entry = tiny_multifile_entry
    async with httpx.AsyncClient() as client:
        result = await download_entry(
            entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=multifile_vendor.base_url,
        )
    assert [file.path for file in result.files] == [
        "model.onnx",
        "model.onnx_data",
        "tokenizer.json",
    ]
    manifest = json.loads((tmp_path / entry.id / "manifest.json").read_text())
    assert {file["path"] for file in manifest["files"]} == {file.path for file in entry.files}
    for record in manifest["files"]:
        pin = _pinned(entry, record["path"])
        assert record["sha256"] == pin.sha256 and record["bytes"] == pin.bytes
    assert entry_state(entry, tmp_path) == "ready"


async def test_a_wrong_checksum_on_the_data_file_leaves_nothing(
    tiny_multifile_entry: CatalogEntry, multifile_vendor: FilesVendor, tmp_path: Path
) -> None:
    """One wrong pin refuses the run and names the file — nothing moves.

    Every file verifies before the first ``os.replace``: the graph's bytes
    sit in ``.partial/`` when the data file's digest disagrees, and the
    refusal discards them, so no half-installed graph stays behind.
    """
    entry = _with_pin(tiny_multifile_entry, "model.onnx_data", sha256="0" * 64)
    with pytest.raises(DownloadRefusedError) as raised:
        async with httpx.AsyncClient() as client:
            await download_entry(
                entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=2,
                source=multifile_vendor.base_url,
            )
    assert raised.value.reason == "checksum" and "model.onnx_data" in str(raised.value)
    assert not (tmp_path / entry.id / "model.onnx").exists()
    assert entry_state(entry, tmp_path) != "ready"


async def test_an_interrupted_data_file_resumes_alone(
    tiny_multifile_entry: CatalogEntry, multifile_vendor: FilesVendor, tmp_path: Path
) -> None:
    """Resuming is per file: only the cut data file carries ``Range``.

    The graph's partial already matches its pin, so the resume run asks for
    nothing there; the truncated data file continues from its own size; the
    tokenizer has no partial and fetches whole.
    """
    entry = tiny_multifile_entry
    cut = _pinned(entry, "model.onnx_data").bytes // 2
    multifile_vendor.truncate, multifile_vendor.truncate_path = cut, "model.onnx_data"
    with pytest.raises(httpx.RemoteProtocolError):
        async with httpx.AsyncClient() as client:
            await download_entry(
                entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=2,
                source=multifile_vendor.base_url,
            )
    multifile_vendor.truncate, multifile_vendor.truncate_path = None, None
    sent = len(multifile_vendor.requests)
    async with httpx.AsyncClient() as client:
        await download_entry(
            entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=multifile_vendor.base_url,
        )
    resumed = multifile_vendor.requests[sent:]
    ranged = [request for request in resumed if "range" in request.headers]
    assert len(ranged) == 1 and ranged[0].headers["range"] == f"bytes={cut}-"
    assert ranged[0].path.endswith("model.onnx_data")
    assert not any(request.path.endswith("/model.onnx") for request in resumed)
    assert entry_state(entry, tmp_path) == "ready"


async def test_a_file_already_in_place_is_reused(
    tiny_multifile_entry: CatalogEntry, multifile_vendor: FilesVendor, tmp_path: Path
) -> None:
    """A landed file that matches its pin is reused without a request.

    After a complete download, the manifest goes and the partials with it;
    the rerun hashes every landed file against its pins, finds them all,
    makes zero requests, and writes the manifest again — the install is
    rebuilt from what the disk already proved.
    """
    entry = tiny_multifile_entry
    async with httpx.AsyncClient() as client:
        await download_entry(
            entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=multifile_vendor.base_url,
        )
    (tmp_path / entry.id / "manifest.json").unlink()
    shutil.rmtree(tmp_path / entry.id / ".partial", ignore_errors=True)
    multifile_vendor.requests.clear()
    async with httpx.AsyncClient() as client:
        await download_entry(
            entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=multifile_vendor.base_url,
        )
    assert multifile_vendor.requests == []
    assert entry_state(entry, tmp_path) == "ready"
    assert (tmp_path / entry.id / "manifest.json").is_file()


def test_progress_reports_once_per_percentage_not_per_chunk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One report per percentage point, not one per network chunk.

    The composer is what the job lane's report rides: driven at 4-byte steps
    (``READ_CHUNK``, the wire chunk the finding names) across the tiny
    entry's whole total, it reports when the percentage changes plus the
    final position — hundreds of chunks, a few dozen DB transactions.
    Monotonicity and the endpoints stay pinned.
    """
    monkeypatch.setattr(download_module, "READ_CHUNK", 4)
    total = sum(file.bytes for file in load_catalog(TEST_CATALOG).entries[0].files)
    seen: list[int] = []

    async def report(value: int) -> None:
        seen.append(value)

    async def walk() -> None:
        progress = download_module._progress_for(report, 0, total)  # pyright: ignore[reportPrivateUsage]  the composer is the unit under test
        position = 0
        while position < total:
            position = min(position + download_module.READ_CHUNK, total)
            await progress(position)

    asyncio.run(walk())
    assert seen == sorted(seen) and seen[0] > 0 and seen[-1] == 100
    assert len(seen) <= len(set(seen)) + 1


async def test_the_adoption_hash_runs_off_the_event_loop(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Adoption hashes a landed file in a worker thread, like the resume seed.

    The event loop runs on the main thread; hashing a landed multi-gigabyte
    file on it would stall every other request in the process. The witness
    fails while the hash call is synchronous and passes once it runs in
    ``asyncio.to_thread``.
    """
    entry_dir = tmp_path / tiny_entry.id
    entry_dir.mkdir(parents=True)
    for file in tiny_entry.files:
        shutil.copy(TINY_ASSETS / file.path, entry_dir / file.path)
    real = download_module._hash_file  # pyright: ignore[reportPrivateUsage]  the hash call is the unit under test

    def witness(path: Path) -> tuple[int, str]:
        assert threading.current_thread() is not threading.main_thread()
        return real(path)

    monkeypatch.setattr(download_module, "_hash_file", witness)
    async with httpx.AsyncClient() as client:
        await download_entry(
            tiny_entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=vendor.base_url,
        )
    assert entry_state(tiny_entry, tmp_path) == "ready"


class _RecordingSink:
    """A partial's write side, doubled: the real file, every call with its thread."""

    def __init__(self, path: str, real: IO[bytes], pinned: bytes) -> None:
        self.path = path
        self._real = real
        self._pinned = pinned
        self.written = 0
        self.chunks: list[bytes] = []
        self.calls: list[tuple[str, int]] = []  # (call, thread) in call order
        self._in_flight = 0
        self.calls.append(("open", threading.get_ident()))

    @property
    def closed(self) -> bool:
        return self._real.closed

    def write(self, chunk: bytes) -> int:
        self.calls.append(("write", threading.get_ident()))
        self._in_flight += 1
        try:
            assert self._in_flight == 1  # one chunk at a time, never two writers
            assert chunk == self._pinned[self.written : self.written + len(chunk)]  # in order
            written = self._real.write(chunk)
            self.chunks.append(chunk)
            self.written += len(chunk)
            return written
        finally:
            self._in_flight -= 1

    def close(self) -> None:
        self.calls.append(("close", threading.get_ident()))
        self._real.close()


async def test_the_fetched_chunks_are_written_and_closed_off_the_event_loop(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every chunk is written, and the partial closed, in a worker thread.

    The job runs as a task on the API's event loop (``jobs/runtime.py``),
    and the close is the flush: a chunk written or a partial closed on the
    loop stalls every request in the process — over the catalog's 1.1 GB
    in thousands of chunks. The recording sink stands in for each partial
    and fails the test while a write or the close is synchronous. The
    chunks land in the order the stream delivered them — one at a time,
    each the next slice of the pinned bytes; the model is a counter, not a
    repeated pattern, so a chunk is byte-equal only to its own slice and a
    swapped order fails. It is served in several chunks: 200 KiB needs at
    least four reads of at most 64 KiB.
    """
    payload = b"".join(index.to_bytes(4, "little") for index in range(51_200))
    served = tmp_path / HUB_ROOT / tiny_entry.repo
    (served / tiny_entry.model_file).write_bytes(payload)
    entry = _with_pin(
        tiny_entry,
        tiny_entry.model_file,
        sha256=hashlib.sha256(payload).hexdigest(),
        bytes=len(payload),
    )
    partial_dir = tmp_path / entry.id / ".partial"
    loop_thread = threading.get_ident()
    real_open = Path.open
    sinks: list[_RecordingSink] = []

    def recording_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        # Scoped to the entry's partials, write side only: Path.open is
        # process-global, so unrelated pytest/importlib reads make an
        # unscoped recorder seed-dependent (#1193).
        handle = cast("IO[bytes]", real_open(self, *args, **kwargs))
        if not (self.is_relative_to(partial_dir) and args and args[0] in ("wb", "ab")):
            return handle
        relative = self.relative_to(partial_dir)
        sink = _RecordingSink(relative.as_posix(), handle, (served / relative).read_bytes())
        sinks.append(sink)
        return sink

    monkeypatch.setattr(Path, "open", recording_open)
    async with httpx.AsyncClient() as client:
        await download_entry(
            entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=vendor.base_url,
        )
    assert entry_state(entry, tmp_path) == "ready"
    assert [sink.path for sink in sinks] == [
        file.path for file in entry.files
    ]  # every fetch doubled
    model = next(sink for sink in sinks if sink.path == entry.model_file)
    assert len(model.chunks) >= 2  # the order is earned over several chunks
    for sink in sinks:
        on_loop = [call for call, thread in sink.calls if thread == loop_thread]
        assert on_loop == []  # open, every write, the close: all in a worker
        assert sink.calls[-1][0] == "close" and sink.closed
        assert b"".join(sink.chunks) == (served / sink.path).read_bytes()


async def test_a_file_installed_under_previous_pins_is_replaced(
    tiny_entry: CatalogEntry, vendor: FilesVendor, tmp_path: Path
) -> None:
    """A file the previous job verified is replaceable on a pin change.

    The landed model matches its OWN manifest record but not the row's new
    pin: it is a previously verified artifact, so the run replaces it —
    unlinks it, fetches fresh, and lands ``ready`` under the new pins. A
    disagreeing file without such a record stays the named refusal (the
    hand-placed anchor — the adoption test above).
    """
    new_bytes = b"a replaced graph, not the committed tiny one"
    new_sha = hashlib.sha256(new_bytes).hexdigest()
    entry_dir = tmp_path / tiny_entry.id
    entry_dir.mkdir(parents=True)
    for file in tiny_entry.files:
        shutil.copy(TINY_ASSETS / file.path, entry_dir / file.path)
    write_manifest_records(entry_dir, tiny_entry)  # the previous job's own record
    entry = _with_pin(tiny_entry, tiny_entry.model_file, sha256=new_sha, bytes=len(new_bytes))
    (tmp_path / HUB_ROOT / tiny_entry.repo / tiny_entry.model_file).write_bytes(new_bytes)
    sent = len(vendor.requests)
    async with httpx.AsyncClient() as client:
        await download_entry(
            entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=vendor.base_url,
        )
    assert entry_state(entry, tmp_path) == "ready"
    assert (entry_dir / tiny_entry.model_file).read_bytes() == new_bytes
    assert any(request.path.endswith("model.onnx") for request in vendor.requests[sent:])


async def test_a_hand_placed_set_is_adopted_without_a_request(
    tiny_multifile_entry: CatalogEntry, multifile_vendor: FilesVendor, tmp_path: Path
) -> None:
    """A complete hand-placed set is adopted offline: hashed, then manifested.

    The user who cannot reach the Hub places the files by hand and runs the
    download once — the pins in the catalog are the anchor, the source is
    never consulted because no byte is fetched, and the manifest the run
    writes is what turns the set ``ready``.
    """
    entry = tiny_multifile_entry
    entry_dir = tmp_path / entry.id
    entry_dir.mkdir(parents=True)
    for file in entry.files:
        shutil.copy(MULTIFILE_ASSETS / file.path, entry_dir / file.path)
    assert entry_state(entry, tmp_path) == "partial"  # the listing never hashes
    async with httpx.AsyncClient() as client:
        await download_entry(
            entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=None,
        )
    assert entry_state(entry, tmp_path) == "ready"
    assert multifile_vendor.requests == []
    manifest = json.loads((entry_dir / "manifest.json").read_text())
    assert manifest["source"] is None


async def test_a_hand_placed_file_that_disagrees_is_named(
    tiny_multifile_entry: CatalogEntry, multifile_vendor: FilesVendor, tmp_path: Path
) -> None:
    """A hand-placed file that fails its pin refuses the run by its path.

    The adoption pass hashes before anything else, so a wrong data file is
    named on its own, nothing is moved, no manifest is written, and the set
    stays ``partial`` for the user to fix — the pins are the anchor, not the
    files' presence.
    """
    entry = tiny_multifile_entry
    entry_dir = tmp_path / entry.id
    entry_dir.mkdir(parents=True)
    for file in entry.files:
        shutil.copy(MULTIFILE_ASSETS / file.path, entry_dir / file.path)
    (entry_dir / "model.onnx_data").write_bytes(b"corrupted external weights")
    with pytest.raises(DownloadRefusedError) as raised:
        async with httpx.AsyncClient() as client:
            await download_entry(
                entry,
                tmp_path,
                _noop_report,
                client,
                catalog_version=2,
                source=None,
            )
    assert raised.value.reason == "checksum" and "model.onnx_data" in str(raised.value)
    assert entry_state(entry, tmp_path) == "partial"
    assert not (entry_dir / "manifest.json").exists()


async def test_a_full_disk_does_not_block_adoption(
    tiny_multifile_entry: CatalogEntry,
    multifile_vendor: FilesVendor,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The disk check covers only the still-missing bytes: adoption needs none.

    Every file is already in place and correct, and the disk is forced empty —
    a check over the entry's whole sum would refuse a run that writes not one
    byte. The run adopts, writes the manifest, and stays silent on the wire.
    """

    def full_disk(_path: object) -> _Usage:
        return _Usage(free=0)

    monkeypatch.setattr(shutil, "disk_usage", full_disk)
    entry = tiny_multifile_entry
    entry_dir = tmp_path / entry.id
    entry_dir.mkdir(parents=True)
    for file in entry.files:
        shutil.copy(MULTIFILE_ASSETS / file.path, entry_dir / file.path)
    multifile_vendor.requests.clear()
    async with httpx.AsyncClient() as client:
        await download_entry(
            entry,
            tmp_path,
            _noop_report,
            client,
            catalog_version=2,
            source=multifile_vendor.base_url,
        )
    assert multifile_vendor.requests == []
    assert entry_state(entry, tmp_path) == "ready"
