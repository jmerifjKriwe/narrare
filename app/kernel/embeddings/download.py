"""The catalog download: resumable, checked, atomic, and refused by name.

The settings screen offers what the catalog lists and downloads what the user
picks straight from the Hub's file shape, ``{source}/{repo}/resolve/main/{path}``
— no vendor SDK, no token: a repository that needs one is not in the catalog.
The run is per file, and the order of its three moves is the order its
properties depend on. *Adoption first*: every landed file under
``<entry_dir>/<path>`` whose size and digest match its pin is a reuse
candidate — it needs neither source nor headroom, and a run that adopts every
file makes zero requests and still writes the manifest, so a user who cannot
reach the Hub places the files by hand and runs the download once. *Checked*:
the disk check covers only the still-missing bytes plus headroom; only the
missing files are fetched, with resumable ``Range`` requests into the entry's
``.partial/`` tree; and every file, reused and fetched, verifies against its
pin before the first ``os.replace`` — the pins are the only trust anchor a
download has, and a failed check discards the partials and names the file.
*Atomic*: ``os.replace`` moves each verified file into
``<directory>/<entry.id>/<path>`` (into the subfolder a nested path names,
created on demand) in catalog order, and the manifest — one record per file —
is written last, so :func:`~app.kernel.embeddings.catalog.entry_state`
reports ``absent``, ``partial`` or a fully verified ``ready``, never a
half-installed model.

What goes wrong divides in two. A refusal — unpinned, out of space, a
checksum that disagrees, an unknown entry, a licence — is deterministic and
terminal: it raises :class:`DownloadRefusedError` with a ``reason`` the job
maps to a terminal failure, so no retry spends another gigabyte on a
condition no retry can fix. A dropped connection is transient: it propagates
as the ``httpx`` error it is, and the lane's one retry earns its keep.

The caller owns the ``httpx.AsyncClient`` and closes it (``async with``);
the job does.
"""

import asyncio
import hashlib
import json
import os
import shutil
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from logging import getLogger
from os import environ
from typing import TYPE_CHECKING, Any, Literal

from app.kernel.embeddings.catalog import (
    CatalogEntry,
    CatalogFile,
    entry_is_unpinned,
    manifest_pins,
)
from app.kernel.errors import DomainError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from pathlib import Path

    import httpx

    from app.kernel.jobs.worker import ProgressReport

HEADROOM_BYTES = 256 * 1024 * 1024
"""Free space a download demands beyond the bytes it still has to fetch."""

DEFAULT_SOURCE = "https://huggingface.co"
"""The documented default (``.env.example``): where bytes come from when neither
the argument nor ``NARRE_EMBEDDING_MODEL_SOURCE`` names a source."""

READ_CHUNK = 1024 * 1024
"""The partial's read granularity, for hashing and for resuming."""

type DownloadReason = Literal["unknown", "licence", "unpinned", "checksum", "space", "source"]
"""The closed set the router and the job map; a refusal always carries one."""


@dataclass(frozen=True)
class DownloadedFile:
    """One verified file of a completed download: path, bytes, digest."""

    path: str
    bytes: int
    sha256: str


@dataclass(frozen=True)
class DownloadResult:
    """What a completed download landed, for the manifest and the job's result.

    ``files`` carries every file the entry pins, in catalog order, each with
    the exact bytes and digest it verified against. ``source`` rides along
    because the manifest must record where the bytes came from — ``None``
    when the run adopted every file from disk and fetched nothing, which is
    the offline adoption's own record. ``license_accepted_at`` is the
    licence acceptance's time the requesting user sent with the enqueue —
    the value the activation later copies onto the profile (spec §5.7,
    2026-12-06 amendment); ``None`` when no acceptance rode the request,
    which writes no manifest key.
    """

    entry_id: str
    files: tuple[DownloadedFile, ...]
    source: str | None
    license_accepted_at: str | None = None


class DownloadRefusedError(DomainError):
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

    @property
    def status(self) -> int:  # pyright: ignore[reportIncompatibleVariableOverride]
        return 404 if self.reason == "unknown" else 422

    def response_detail(self) -> str:
        return self.message


async def download_entry(
    entry: CatalogEntry,
    directory: Path,
    report: ProgressReport,
    client: httpx.AsyncClient,
    *,
    catalog_version: int,
    source: str | None = None,
    license_accepted_at: str | None = None,
) -> DownloadResult:
    """Download every file the entry pins into ``directory``, verified.

    Adoption runs before anything else: every landed file whose size and
    digest match its pin is reused as it lies, and only the still-missing
    files make the run consult a source at all — so an offline user with a
    complete hand-placed set adopts it, and the source — the argument, the
    environment, or the documented default (:data:`DEFAULT_SOURCE`, Hugging
    Face) in that order — is only named when a byte would actually be
    fetched. A landed file that misses its pin refuses by name, unless its
    own manifest record matches the actual bytes: that is a previously
    verified artifact under earlier pins, and the run replaces it. The disk
    check covers the still-missing bytes plus headroom; the missing files
    stream into the entry's ``.partial/`` tree with resumable ranges; every
    file verifies against its pin before the first ``os.replace``; the files
    move in catalog order and the manifest is written last. ``report`` reads
    the entry's total bytes as percent, adoption included, one report per
    percentage point plus the final position. ``license_accepted_at`` — the
    enqueue request's licence acceptance, ISO 8601 — rides into the result
    and the manifest, so the acceptance survives the job (spec §5.7).
    """
    if entry_is_unpinned(entry):
        raise DownloadRefusedError(
            f"entry {entry.id} is not pinned; NARRE_EMBEDDING_CATALOG names an unpinned row",
            reason="unpinned",
        )
    # model_dir() need not exist on the first run
    await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
    entry_dir = directory / entry.id
    partial_dir = entry_dir / ".partial"

    # Adoption: hash every landed file against its pin before anything else
    # (in a worker thread — the event loop never blocks on the file). A match
    # is a reuse candidate — no source, no headroom, no request. A landed
    # file that misses its pin refuses by name before the source is even
    # resolved, unless its OWN manifest record matches the actual bytes: then
    # it is a previously job-verified artifact under earlier pins, and the
    # run replaces it. Without such a record the pins are the anchor — the
    # user's hand-placed bytes are never overwritten silently; removing or
    # fixing the named file is, and the fix can happen offline.
    verified: dict[str, tuple[int, str]] = {}
    done = 0
    progress_state: list[int] = [-1]
    adoption_progress = _progress_for(report, 0, entry.bytes, progress_state)
    for file in entry.files:
        landed = entry_dir / file.path
        if not landed.is_file():
            continue
        size, digest = await asyncio.to_thread(_hash_file, landed)
        if size != file.bytes or digest != file.sha256:
            records = await asyncio.to_thread(_manifest_records, entry_dir)
            if records is None or records.get(file.path) != (digest, size):
                _discard_partials(entry_dir)
                raise DownloadRefusedError(
                    f"entry {entry.id}: the file at {file.path} does not match the"
                    f" catalog's pins: {size} bytes, sha256 {digest}, the catalog"
                    f" pins {file.bytes} bytes, sha256 {file.sha256}",
                    reason="checksum",
                )
            await asyncio.to_thread(landed.unlink)
            continue  # previously verified under earlier pins: fetch it fresh
        verified[file.path] = (size, digest)
        done += size
        await adoption_progress(done)
    missing = [file for file in entry.files if file.path not in verified]

    fetched: dict[str, tuple[int, str]] = {}
    if missing:
        # The source is consulted only when a byte would actually be fetched:
        # adoption needs none. The argument wins, the environment next, and
        # the documented default (Hugging Face) carries an operator who set
        # neither — so no download dies for want of a source name.
        if source is None:
            source = environ.get("NARRE_EMBEDDING_MODEL_SOURCE", "").strip() or None
        effective_source = source or DEFAULT_SOURCE
        source = effective_source  # the manifest records where the bytes came from
        still_missing = sum(_outstanding(entry_dir, file) for file in missing)
        required = still_missing + HEADROOM_BYTES
        free = shutil.disk_usage(directory).free
        if free < required:
            raise DownloadRefusedError(
                f"{directory} has {free} bytes free;"
                f" the download needs {required} ({still_missing} still to fetch"
                f" + {HEADROOM_BYTES} headroom)",
                reason="space",
            )
        base = f"{effective_source.rstrip('/')}/{entry.repo}/resolve/main"
        partial_dir.mkdir(parents=True, exist_ok=True)
        for file in missing:
            size, digest = await _fetch_asset(
                client,
                f"{base}/{file.path}",
                partial_dir / file.path,
                file.sha256,
                file.bytes,
                _progress_for(report, done, entry.bytes, progress_state),
            )
            fetched[file.path] = (size, digest)
            done += size

    # Every file, reused and fetched, is verified before the first move: the
    # reused ones carry the adoption pass's own hashes, the fetched ones the
    # digest over exactly the bytes their partial holds.
    measured = {**verified, **fetched}
    failures: list[str] = []
    for file in entry.files:
        size, digest = measured[file.path]
        if size != file.bytes:
            failures.append(f"{file.path}: {size} bytes, the catalog pins {file.bytes}")
        if digest != file.sha256:
            failures.append(f"{file.path}: sha256 {digest}, the catalog pins {file.sha256}")
    if failures:
        _discard_partials(entry_dir)
        raise DownloadRefusedError(
            f"entry {entry.id}: the download does not match the catalog's pins:"
            f" {'; '.join(failures)}",
            reason="checksum",
        )

    result = DownloadResult(
        entry_id=entry.id,
        files=tuple(
            DownloadedFile(
                path=file.path, bytes=measured[file.path][0], sha256=measured[file.path][1]
            )
            for file in entry.files
        ),
        source=source,
        license_accepted_at=license_accepted_at,
    )
    entry_dir.mkdir(parents=True, exist_ok=True)
    for file in entry.files:  # catalog order; reused files are already in place
        if file.path in verified:
            continue
        destination = entry_dir / file.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(partial_dir / file.path, destination)
    write_manifest(directory, entry, result, catalog_version)  # last: it is the ready marker
    # The moves emptied ``.partial`` of files; a nested file leaves its empty
    # subfolder behind, so the directory goes as a tree, best effort — a stuck
    # removal is logged, the way the refusal path's cleanup is. A run that
    # adopted everything never created it.
    if partial_dir.exists():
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
    """The manifest that makes the entry ``ready``: written last, after every file.

    ``entry_state`` verifies this file's ``files`` records against the entry's
    pins exactly — every path, each with its pinned sha256 and bytes — so it
    is the install's final write: a crash before it leaves ``partial``, never
    a ``ready`` the bytes never earned. The result's ``license_accepted_at``
    rides beside ``downloaded_at`` when one was sent — a top-level key the
    activation copies onto the profile; ``manifest_pins`` reads the file
    records only, so the key is never mistaken for a pin.
    """
    manifest: dict[str, object] = {
        "entry_id": result.entry_id,
        "catalog_version": catalog_version,
        "source": result.source,
        "downloaded_at": datetime.now(UTC).isoformat(),
        "files": [
            {"path": file.path, "sha256": file.sha256, "bytes": file.bytes} for file in result.files
        ],
    }
    if result.license_accepted_at is not None:
        manifest["license_accepted_at"] = result.license_accepted_at
    path = directory / entry.id / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def _manifest_records(entry_dir: Path) -> dict[str, tuple[str, int]] | None:
    """The entry manifest's per-file records, read off the loop; ``None`` without one."""
    path = entry_dir / "manifest.json"
    return manifest_pins(path) if path.is_file() else None


def _progress_for(
    report: ProgressReport, done: int, total: int, last_reported: list[int] | None = None
) -> Callable[[int], Awaitable[None]]:
    """The progress callback: one report per percentage point, plus the final.

    Bound per file before the fetch starts, so the cumulative percent stays
    monotonic across the catalog order. ``last_reported`` is the run's shared
    cell — a fresh one when none is passed — and a report goes out only when
    the computed percentage changes, or at the total (the final position):
    the job lane then pays one DB transaction per point, not per chunk.
    """
    last = [-1] if last_reported is None else last_reported

    async def progress(position: int) -> None:
        percentage = max(1, int(100 * (done + position) / total))
        if percentage == last[0] and done + position != total:
            return
        last[0] = percentage
        await report(percentage)

    return progress


def _hash_file(path: Path) -> tuple[int, str]:
    """A file's size and sha256, streamed in chunks — the adoption pass's evidence.

    The listing never hashes; a download run does, because adopting a
    hand-placed set means proving it against the pins, byte for byte.
    """
    digest = hashlib.sha256()
    with path.open("rb") as existing:
        while chunk := existing.read(READ_CHUNK):
            digest.update(chunk)
    return path.stat().st_size, digest.hexdigest()


def _outstanding(entry_dir: Path, file: CatalogFile) -> int:
    """The bytes a still-missing file still needs: what its partial lacks.

    A partial smaller than the pin resumes, so only the difference is
    outstanding; one as big as or bigger without matching its digest is
    content the source changed — :func:`_fetch_asset` drops it, so the whole
    pin counts again.
    """
    partial = entry_dir / ".partial" / file.path
    if partial.is_file():
        size = partial.stat().st_size
        if size < file.bytes:
            return file.bytes - size
    return file.bytes


def _seed_digest(partial: Path) -> tuple[int, Any]:
    """A partial's byte count and its seeded sha256 state, read off the loop.

    The blocking read is the resume digest's seed: the returned hash object
    already carries every existing byte, so the fetch continues it with the
    incoming chunks — never re-reading the partial, and the event loop never
    blocks on the file. The hash object is typed ``Any``: typeshed's
    ``hashlib._Hash`` is private and the repo refuses private names.
    """
    digest = hashlib.sha256()
    with partial.open("rb") as existing:
        while chunk := existing.read(READ_CHUNK):
            digest.update(chunk)
    return partial.stat().st_size, digest


def _resume_from(partial: Path, expected_bytes: int, expected_sha256: str) -> tuple[int, Any, bool]:
    """Where ``_fetch_asset`` picks ``partial`` up: position, digest, finished or not.

    The partial's parent is created first: a nested file keeps its subfolder
    under ``.partial/``, and no byte is written into a missing directory.
    Without a partial the state is a clean start (position 0, a fresh digest).
    A partial matching the pin is the finished asset. A smaller one is resumed
    from its size, its bytes seeding the digest. One as big as or bigger than
    the pin without matching it is content the source changed — never
    resumable — so it is dropped and the download starts clean. Blocking
    (mkdir, read, unlink), so ``_fetch_asset`` hands it to
    ``asyncio.to_thread``; the hash object is typed ``Any`` for the reason
    ``_seed_digest`` gives.
    """
    partial.parent.mkdir(parents=True, exist_ok=True)
    if not partial.is_file():
        return 0, hashlib.sha256(), False
    size, digest = _seed_digest(partial)
    if size == expected_bytes and digest.hexdigest() == expected_sha256:
        return size, digest, True
    if size < expected_bytes:
        return size, digest, False
    partial.unlink()
    return 0, hashlib.sha256(), False


async def _fetch_asset(
    client: httpx.AsyncClient,
    url: str,
    partial: Path,
    expected_sha256: str,
    expected_bytes: int,
    on_progress: Callable[[int], Awaitable[None]],
) -> tuple[int, str]:
    """Stream one asset into ``partial``, resuming a smaller one with ``Range``.

    The resume state comes from ``_resume_from``, read in a worker thread: a
    partial that already matches the pin is the finished asset (no request at
    all), one smaller than the pin resumes from its size, and one as big as or
    bigger than the pin without matching it is content the source changed —
    never resumable, so it is dropped and the download starts clean. The
    digest runs over the whole file (the partial's bytes seed it), so the
    returned hash always names every byte under ``partial``, resumed or not.
    Every blocking call on the partial — the open, each chunk's write, the
    close that flushes it — runs in a worker thread: the loop handles bytes
    only, one chunk in flight, in the order the stream delivered them.
    """
    position, digest, finished = await asyncio.to_thread(
        _resume_from, partial, expected_bytes, expected_sha256
    )
    if finished:
        await on_progress(position)
        return position, digest.hexdigest()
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
        sink = await asyncio.to_thread(partial.open, "wb" if position == 0 else "ab")
        try:
            async for chunk in response.aiter_bytes():
                # The write is blocking — the disk takes its time over a chunk
                # — so a worker thread takes it, as it took the open: the loop
                # awaits each chunk landed before pulling the next, which keeps
                # the order and one chunk in flight, and only the file object
                # and the bytes cross the thread boundary.
                await asyncio.to_thread(sink.write, chunk)
                digest.update(chunk)
                position += len(chunk)
                await on_progress(position)
        finally:
            # close() is the flush of the last chunk: blocking too, so off the
            # loop — on the success path and on a cut alike, where the partial
            # keeps its bytes for the resume.
            await asyncio.to_thread(sink.close)
    return position, digest.hexdigest()


def _discard_partials(entry_dir: Path) -> None:
    """Remove the partials and prune the directories they left empty.

    A checksum refusal is terminal: no retry reads these bytes again, and the
    refusal itself must stay deterministic — so the removal is best effort. A
    partial directory that cannot be removed is logged: a stuck ``partial``
    state stays explainable instead of silently permanent. The entry
    directory's prune stays silent — it fails whenever a previously installed
    model shares the directory, which is no failure at all. Files a hand-placed
    set landed are never touched: the refusal names them, and the user fixes
    them.
    """
    partial_dir = entry_dir / ".partial"
    if not partial_dir.exists():
        return
    try:
        shutil.rmtree(partial_dir)
    except OSError as removal_failure:
        getLogger("narrare").warning(
            "could not remove the partials at %s: %s", partial_dir, removal_failure
        )
    with suppress(OSError):
        entry_dir.rmdir()
