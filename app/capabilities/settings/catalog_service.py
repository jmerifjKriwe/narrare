"""Settings' catalog service: what the shipped entries read as on this disk.

The router only translates; the unit of work lives here. The catalog is read
on every call — :func:`load_catalog` honours ``NARRE_EMBEDDING_CATALOG`` — so
a per-environment catalog is honoured on the very next request, and the
settings capability imports no other capability: the enqueue rides the
kernel's :func:`~app.kernel.jobs.enqueue_once` and the download itself is the
job lane's work (D14). This request only refuses by name, enqueues, commits.
"""

import json
from collections.abc import Sequence  # noqa: TC003
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal, cast
from uuid import UUID  # noqa: TC003

from app.capabilities.settings.jobs import KIND
from app.kernel.embeddings.catalog import (
    CatalogEntry,
    catalog_entry,
    entry_is_unpinned,
    entry_state,
    load_catalog,
    model_dir,
)
from app.kernel.embeddings.download import DownloadRefusedError
from app.kernel.jobs import Job, enqueue_once

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class CatalogEntryState:
    """One entry as the listing answers it: the catalog's row plus this disk.

    ``license_accepted_at`` is the manifest's own record (§5.7): the card
    renders the licence state from the same read the activation copies
    onto a profile. ``None`` is the honest unset — no manifest, or one
    without the key.
    """

    entry: CatalogEntry
    state: Literal["absent", "partial", "ready", "unavailable"]
    downloaded_bytes: int | None
    license_accepted_at: datetime | None


def manifest_license_accepted_at(entry: CatalogEntry, directory: Path) -> datetime | None:
    """The entry manifest's ``license_accepted_at``, or ``None``.

    The acceptance must survive the job (spec §5.7, 2026-12-06 amendment):
    the download wrote it as a top-level key beside ``downloaded_at``, and
    this is the read both consumers share — the listing's licence mark and
    the activation's copy onto the profile. Everything a manifest can be
    wrong about (missing, unreadable, not an object, a missing or
    non-ISO value) is ``None``, never a guess: ``manifest_pins`` reads the
    file records only, so the top-level key belongs to this reader alone.
    """
    path = directory / entry.id / "manifest.json"
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    if not isinstance(manifest, dict):
        return None
    value = cast("dict[Any, Any]", manifest).get("license_accepted_at")
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _downloaded_bytes(entry: CatalogEntry, directory: Path) -> int | None:
    """The bytes on disk over the entry's files: landed or partial, summed.

    Each file counts once — the moved file's size once it landed, the
    partial's while the download still runs. ``None`` when nothing of this
    entry is there at all; the listing never hashes, so a hand-placed set
    counts by size alone until a run verifies it.
    """
    total = 0
    present = False
    for file in entry.files:
        landed = directory / entry.id / file.path
        if landed.is_file():
            total += landed.stat().st_size
            present = True
            continue
        partial = directory / entry.id / ".partial" / file.path
        if partial.is_file():
            total += partial.stat().st_size
            present = True
    return total if present else None


class CatalogService:
    """The shipped embedding catalog as this instance's settings screen sees it."""

    def __init__(self, session: AsyncSession, user_id: UUID) -> None:
        """Bind catalog operations to this user's session."""
        self.session = session
        self.user_id = user_id

    async def list_entries(self) -> Sequence[CatalogEntryState]:
        """The shipped entries in catalog order, each with its state on this disk.

        An entry with a blank pin or ``bytes == 0`` on any one of its files
        is ``unavailable``: it exists in the listing, but nothing can be
        verified against it yet and no download may be asked for — the same
        predicate :meth:`enqueue_download` refuses on, one rule, two callers.
        Every other entry answers :func:`entry_state` over the model
        directory, which reads pins and manifest only and never hashes. A
        damaged catalog raises, the loud failure every catalog reader owes.
        """
        directory = model_dir()
        return [
            CatalogEntryState(
                entry=entry,
                state=(
                    "unavailable" if entry_is_unpinned(entry) else entry_state(entry, directory)
                ),
                downloaded_bytes=_downloaded_bytes(entry, directory),
                license_accepted_at=manifest_license_accepted_at(entry, directory),
            )
            for entry in load_catalog().entries
        ]

    async def enqueue_download(self, entry_id: str, accept_license: bool) -> Job:
        """Refuse by name, then enqueue the download job — nothing more.

        The refusal order is the one a caller can act on: an unknown entry is
        the 404; a licence that needs acceptance is refused before the pin is
        read, because accepting it is the caller's own fix; an unpinned entry
        is the operator's catalog to repair; and only then does the lane look
        run — under the kernel's lane lock, so a second ask for the same
        entry answers 409 naming the active job instead of stacking a second
        download. An accepted licence rides the payload as
        ``license_accepted_at`` (ISO 8601, only when the request accepted
        it), so the manifest records it and the activation can copy it onto
        a profile. The request only enqueues (D14): the download runs in the
        job, and :func:`enqueue_once` commits either way.
        """
        entry = catalog_entry(entry_id)
        if entry is None:
            raise DownloadRefusedError(
                f"the catalog carries no entry named {entry_id}", reason="unknown"
            )
        if entry.license_requires_acceptance and not accept_license:
            raise DownloadRefusedError(
                f"entry {entry.id} is licensed under {entry.license_id};"
                " the download needs the licence accepted",
                reason="licence",
            )
        if entry_is_unpinned(entry):
            raise DownloadRefusedError(
                f"entry {entry.id} is not pinned; NARRE_EMBEDDING_CATALOG names an unpinned row",
                reason="unpinned",
            )
        payload: dict[str, object] = {"entry_id": entry.id}
        if accept_license:
            # The acceptance must survive the job (spec §5.7, 2026-12-06
            # amendment): the payload carries it as ISO 8601, the job writes
            # it into the manifest, and the activation copies it onto the
            # profile — today's gap where ``accept_license`` only gated the
            # enqueue and was then lost.
            payload["license_accepted_at"] = datetime.now(UTC).isoformat()
        return await enqueue_once(
            self.session,
            self.user_id,
            KIND,
            payload,
            lane=f"{KIND}:{self.user_id}:{entry.id}",
            subjects={"entry_id": entry.id},
        )
