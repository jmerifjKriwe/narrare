"""The catalog download: resumable, checked, atomic, and refused by name.

The settings screen offers what the catalog lists and downloads what the user
picks straight from the Hub's file shape, ``{source}/{repo}/resolve/main/{file}``
— no vendor SDK, no token: a repository that needs one is not in the catalog.
Three properties the gigabytes depend on. *Resumable*: a download interrupted
mid-stream leaves its bytes under the entry's ``.partial/`` directory, and the
next run hashes what is there and asks for the rest with ``Range`` — a server
without Range support answers the whole file at 200, and the run rewrites the
partial from zero instead of appending behind bytes that were never fetched.
*Checked*: both files' byte counts and sha256 digests are compared against the
catalog's pins before either file moves — the pins are the only trust anchor a
download has. *Atomic*: ``os.replace`` moves both files into
``<directory>/<entry.id>/`` (into the subfolder a nested file names, created
on demand) and the manifest is written last, so
:func:`~app.kernel.embeddings.catalog.entry_state` reports ``absent``,
``partial`` or a fully verified ``ready``, never a half-installed model.

What goes wrong divides in two. A refusal — unpinned, out of space, a
checksum that disagrees, an unknown entry, a licence — is deterministic and
terminal: it raises :class:`DownloadRefusedError` with a ``reason`` the job
maps to a terminal failure, so no retry spends another gigabyte on a
condition no retry can fix. A dropped connection is transient: it propagates
as the ``httpx`` error it is, and the lane's one retry earns its keep.

The caller owns the ``httpx.AsyncClient`` and closes it (``async with``);
the job does.
"""

import hashlib
import json
import os
import shutil
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from logging import getLogger
from os import environ
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from pathlib import Path

    import httpx

    from app.kernel.embeddings.catalog import CatalogEntry
    from app.kernel.jobs.worker import ProgressReport

HEADROOM_BYTES = 256 * 1024 * 1024
"""Free space a download demands beyond the entry's own bytes, before byte one."""

READ_CHUNK = 1024 * 1024
"""The partial's read granularity, for hashing and for resuming."""

type DownloadReason = Literal["unknown", "licence", "unpinned", "checksum", "space"]
"""The closed set the router and the job map; a refusal always carries one."""


@dataclass(frozen=True)
class DownloadResult:
    """What a completed download landed, for the manifest and the job's result.

    ``source`` rides along because the manifest must record where the bytes
    came from, and only the download knows the source it actually used — the
    environment's default is resolved here, not echoed.
    """

    entry_id: str
    bytes: int
    sha256: str
    source: str


class DownloadRefusedError(Exception):
    """A download the entry refuses before or after the wire: terminal, named.

    ``reason`` is the closed set the router and the job map; ``message``
    names the condition a reader can act on. A refusal is never retried as a
    network error — the job turns it into a terminal failure, because no
    attempt can change a checksum the source serves or a disk that is full.
    """

    def __init__(self, message: str, *, reason: DownloadReason) -> None:
        super().__init__(message)
        self.message = message
        self.reason = reason


async def download_entry(
    entry: CatalogEntry,
    directory: Path,
    report: ProgressReport,
    client: httpx.AsyncClient,
    *,
    catalog_version: int,
    source: str | None = None,
) -> DownloadResult:
    """Download the entry's tokenizer and model into ``directory``, verified.

    The tokenizer lands first (a resume test can cut the model mid-stream
    while the small file completes), the model second; both stream into the
    entry's ``.partial/`` directory and only move after both have verified.
    ``source`` defaults to ``NARRE_EMBEDDING_MODEL_SOURCE``; ``report`` is
    the job lane's progress callback, reading the model's bytes as percent.
    """
    if not entry.sha256 or entry.bytes <= 0:
        raise DownloadRefusedError(
            f"entry {entry.id} is not pinned; NARRE_EMBEDDING_CATALOG names an unpinned row",
            reason="unpinned",
        )
    if source is None:
        source = environ.get("NARRE_EMBEDDING_MODEL_SOURCE", "").strip()
    if not source:
        raise RuntimeError(
            "NARRE_EMBEDDING_MODEL_SOURCE is not set: no download source is configured"
        )
    directory.mkdir(parents=True, exist_ok=True)  # model_dir() need not exist on the first run
    required = entry.bytes + HEADROOM_BYTES
    free = shutil.disk_usage(directory).free
    if free < required:
        raise DownloadRefusedError(
            f"{directory} has {free} bytes free;"
            f" the download needs {required} (model {entry.bytes} + {HEADROOM_BYTES} headroom)",
            reason="space",
        )
    base = f"{source.rstrip('/')}/{entry.repo}/resolve/main"
    entry_dir = directory / entry.id
    partial_dir = entry_dir / ".partial"
    partial_dir.mkdir(parents=True, exist_ok=True)

    async def tokenizer_progress(_position: int) -> None:
        await report(1)  # the model's own progress is still zero; the floor shows a start

    async def model_progress(position: int) -> None:
        await report(max(1, int(100 * position / entry.bytes)))

    tokenizer_size, tokenizer_sha256 = await _fetch_asset(
        client,
        f"{base}/{entry.tokenizer_file}",
        partial_dir / f"{entry.id}.{entry.tokenizer_file}",
        entry.tokenizer_sha256,
        entry.tokenizer_bytes,
        tokenizer_progress,
    )
    model_size, model_sha256 = await _fetch_asset(
        client,
        f"{base}/{entry.file}",
        partial_dir / f"{entry.id}.{entry.file}",
        entry.sha256,
        entry.bytes,
        model_progress,
    )

    failures = _verification_failures(
        entry, model_size, model_sha256, tokenizer_size, tokenizer_sha256
    )
    if failures:
        _discard_partials(entry_dir)
        raise DownloadRefusedError(
            f"entry {entry.id}: the download does not match the catalog's pins:"
            f" {'; '.join(failures)}",
            reason="checksum",
        )

    result = DownloadResult(entry_id=entry.id, bytes=model_size, sha256=model_sha256, source=source)
    entry_dir.mkdir(parents=True, exist_ok=True)
    model_destination = entry_dir / entry.file
    model_destination.parent.mkdir(parents=True, exist_ok=True)
    os.replace(partial_dir / f"{entry.id}.{entry.file}", model_destination)
    tokenizer_destination = entry_dir / entry.tokenizer_file
    tokenizer_destination.parent.mkdir(parents=True, exist_ok=True)
    os.replace(partial_dir / f"{entry.id}.{entry.tokenizer_file}", tokenizer_destination)
    write_manifest(directory, entry, result, catalog_version)  # last: it is the ready marker
    # The moves emptied ``.partial`` of files; a nested file leaves its empty
    # subfolder behind, so the directory goes as a tree, best effort — a stuck
    # removal is logged, the way the refusal path's cleanup is.
    try:
        shutil.rmtree(partial_dir)
    except OSError as removal_failure:
        getLogger("narrare").warning(
            "could not remove the partials at %s: %s", partial_dir, removal_failure
        )
    return result


def write_manifest(
    directory: Path, entry: CatalogEntry, result: DownloadResult, catalog_version: int
) -> Path:
    """The manifest that makes the entry ``ready``: written last, after both files.

    ``entry_state`` trusts this file's ``sha256`` against the entry's pin, so
    it is the install's final write — a crash before it leaves ``partial``,
    never a ``ready`` the bytes never earned.
    """
    manifest = {
        "entry_id": result.entry_id,
        "sha256": result.sha256,
        "bytes": result.bytes,
        "tokenizer_sha256": entry.tokenizer_sha256,
        "tokenizer_bytes": entry.tokenizer_bytes,
        "source": result.source,
        "downloaded_at": datetime.now(UTC).isoformat(),
        "catalog_version": catalog_version,
    }
    path = directory / entry.id / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


async def _fetch_asset(
    client: httpx.AsyncClient,
    url: str,
    partial: Path,
    expected_sha256: str,
    expected_bytes: int,
    on_progress: Callable[[int], Awaitable[None]],
) -> tuple[int, str]:
    """Stream one asset into ``partial``, resuming a smaller one with ``Range``.

    A partial that already matches the pin is the finished asset: no request
    at all. One smaller than the pin resumes from its size. One as big as or
    bigger than the pin without matching it is content the source changed —
    never resumable, so it is dropped and the download starts clean. The
    digest runs over the whole file (the partial's bytes seed it), so the
    returned hash always names every byte under ``partial``, resumed or not.
    The partial's parent is created first: a nested file keeps its subfolder
    under ``.partial/``, and no byte is written into a missing directory.
    """
    digest = hashlib.sha256()
    position = 0
    partial.parent.mkdir(parents=True, exist_ok=True)
    if partial.is_file():
        size = partial.stat().st_size
        with partial.open("rb") as existing:
            while chunk := existing.read(READ_CHUNK):
                digest.update(chunk)
        if size == expected_bytes and digest.hexdigest() == expected_sha256:
            await on_progress(size)
            return size, digest.hexdigest()
        if size < expected_bytes:
            position = size
        else:
            partial.unlink()
            digest = hashlib.sha256()
    headers = {"Range": f"bytes={position}-"} if position else None
    async with client.stream("GET", url, headers=headers) as response:
        response.raise_for_status()
        if position and response.status_code != 206:
            # A server without Range support (a plain static mirror) answers
            # the whole file: rewrite from zero, never append behind bytes
            # that were not fetched.
            position = 0
            digest = hashlib.sha256()
        if position:
            await on_progress(position)
        with partial.open("wb" if position == 0 else "ab") as sink:
            async for chunk in response.aiter_bytes():
                sink.write(chunk)
                digest.update(chunk)
                position += len(chunk)
                await on_progress(position)
    return position, digest.hexdigest()


def _verification_failures(
    entry: CatalogEntry,
    model_size: int,
    model_sha256: str,
    tokenizer_size: int,
    tokenizer_sha256: str,
) -> list[str]:
    """Every way the downloaded assets disagree with the catalog's pins."""
    failures: list[str] = []
    if model_size != entry.bytes:
        failures.append(f"{entry.file}: {model_size} bytes, the catalog pins {entry.bytes}")
    if model_sha256 != entry.sha256:
        failures.append(f"{entry.file}: sha256 {model_sha256}, the catalog pins {entry.sha256}")
    if tokenizer_size != entry.tokenizer_bytes:
        failures.append(
            f"{entry.tokenizer_file}: {tokenizer_size} bytes, the catalog pins"
            f" {entry.tokenizer_bytes}"
        )
    if tokenizer_sha256 != entry.tokenizer_sha256:
        failures.append(
            f"{entry.tokenizer_file}: sha256 {tokenizer_sha256}, the catalog pins"
            f" {entry.tokenizer_sha256}"
        )
    return failures


def _discard_partials(entry_dir: Path) -> None:
    """Remove the partials and prune the directories they left empty.

    A checksum refusal is terminal: no retry reads these bytes again, and the
    refusal itself must stay deterministic — so the removal is best effort. A
    partial directory that cannot be removed is logged: a stuck ``partial``
    state stays explainable instead of silently permanent. The entry
    directory's prune stays silent — it fails whenever a previously installed
    model shares the directory, which is no failure at all.
    """
    partial_dir = entry_dir / ".partial"
    try:
        shutil.rmtree(partial_dir)
    except OSError as removal_failure:
        getLogger("narrare").warning(
            "could not remove the partials at %s: %s", partial_dir, removal_failure
        )
    with suppress(OSError):
        entry_dir.rmdir()
