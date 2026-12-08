"""The kernel's background job: download a catalog embedding model (spec §9 D10).

One job kind, one function — the module the api app registers first, beside
the models the download fills. The handler re-reads the catalog — it is read
per call, so a catalog changed between enqueue and run is honoured — and ends
terminally what no retry can fix: an entry that has left the catalog, a
checksum the source does not serve, a full disk. An unset source never fails
the job: the download falls back to the documented default, Hugging Face
(``NARRE_EMBEDDING_MODEL_SOURCE`` overrides it), and an offline adoption
consults no source at all. A transient ``httpx`` error propagates as itself
and earns the lane's one retry, whose partials the downloader resumes.

The kind is the lane's one ownerless-eligible job: the wizard downloads
before any user exists (spec §5.6, build fact 2026-12-07), so an
installation row carries no user and the jobs table's CHECK admits exactly
this kind — the constant is the jobs table's own, re-exported here under
the lane's historic name so the doors and the handler read one string.
"""

from os import environ
from typing import TYPE_CHECKING

import httpx

from app.kernel.embeddings.catalog import catalog_entry, load_catalog, model_dir
from app.kernel.embeddings.download import DownloadRefusedError, download_entry
from app.kernel.jobs import JobFailed
from app.kernel.jobs.models import DOWNLOAD_KIND

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.kernel.jobs.models import Job
    from app.kernel.jobs.worker import JobHandler, ProgressReport

KIND = DOWNLOAD_KIND


async def download_model(
    session: AsyncSession, job: Job, report: ProgressReport
) -> dict[str, object]:
    """Download the job's entry into the model directory, verified.

    ``job.payload['entry_id']`` names the entry. The enqueue side already
    refused unknown, unlicensed and unpinned entries, but the catalog is read
    again here: a job enqueued before a catalog refresh re-refuses by name
    instead of downloading a row that no longer exists. The source is passed
    through as the environment carries it — ``None`` rides too, and the
    download falls back to the documented default (Hugging Face) when neither
    the argument nor the environment names one, so no download dies for want
    of a source; an offline adoption run consults no source at all. The
    client follows redirects — the real Hub answers ``/resolve/main/`` links
    with a 302. A ``license_accepted_at`` in the payload — the enqueue
    request's acceptance, ISO 8601 — rides into the download so the manifest
    records it and the activation can copy it onto a profile (spec §5.7).

    A :class:`DownloadRefusedError` becomes :class:`JobFailed`: a checksum
    the source does not serve or a full disk is deterministic, and no retry
    can heal it — the job ends FAILED without spending the lane's re-run, so
    no attempt pays another gigabyte for the same refusal. Everything else,
    a dropped connection included, propagates as the error it is and earns
    the lane's one retry.
    """
    entry_id = str(job.payload["entry_id"])
    catalog = load_catalog()
    entry = catalog_entry(entry_id, catalog.entries)
    if entry is None:
        raise JobFailed(f"entry {entry_id} is no longer in the catalog")
    source = (environ.get("NARRE_EMBEDDING_MODEL_SOURCE") or "").strip() or None
    accepted = job.payload.get("license_accepted_at")
    try:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            result = await download_entry(
                entry,
                model_dir(),
                report,
                client,
                catalog_version=catalog.version,
                source=source,
                license_accepted_at=str(accepted) if accepted else None,
            )
    except DownloadRefusedError as refusal:
        raise JobFailed(str(refusal)) from refusal
    return {
        "entry_id": result.entry_id,
        "files": [
            {"path": file.path, "bytes": file.bytes, "sha256": file.sha256} for file in result.files
        ],
    }


# The annotation is the convention the api app reads (a ``jobs`` module
# exporting ``handlers``); the explicit type keeps dict invariance honest.
handlers: dict[str, JobHandler] = {KIND: download_model}
