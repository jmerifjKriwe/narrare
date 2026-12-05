"""Settings' background job: download a catalog embedding model (spec §9 D10).

One job kind, one function. The handler re-reads the catalog — it is read per
call, so a catalog changed between enqueue and run is honoured — and ends
terminally what no retry can fix: an entry that has left the catalog, a
checksum the source does not serve, a full disk, an unset download source
(the download refuses it only when a byte would actually be fetched — an
offline adoption needs no source). A transient ``httpx`` error propagates as
itself and earns the lane's one retry, whose partials the downloader resumes.
"""

from os import environ
from typing import TYPE_CHECKING

import httpx

from app.kernel.embeddings.catalog import catalog_entry, load_catalog, model_dir
from app.kernel.embeddings.download import DownloadRefusedError, download_entry
from app.kernel.jobs import JobFailed

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.kernel.jobs.models import Job
    from app.kernel.jobs.worker import JobHandler, ProgressReport

KIND = "embedding-download"


async def download_model(
    session: AsyncSession, job: Job, report: ProgressReport
) -> dict[str, object]:
    """Download the job's entry into the model directory, verified.

    ``job.payload['entry_id']`` names the entry. The enqueue side already
    refused unknown, unlicensed and unpinned entries, but the catalog is read
    again here: a job enqueued before a catalog refresh re-refuses by name
    instead of downloading a row that no longer exists. The source is passed
    through as the environment carries it — ``None`` rides too, and the
    download itself refuses only when a fetch is actually needed, so an
    offline adoption run works without any source configured. The client
    follows redirects — the real Hub answers ``/resolve/main/`` links with a
    302.

    A :class:`DownloadRefusedError` becomes :class:`JobFailed`: a checksum
    the source does not serve, a full disk or an unset source is
    deterministic, and no retry can heal it — the job ends FAILED without
    spending the lane's re-run, so no attempt pays another gigabyte for the
    same refusal. Everything else, a dropped connection included, propagates
    as the error it is and earns the lane's one retry.
    """
    entry_id = str(job.payload["entry_id"])
    catalog = load_catalog()
    entry = catalog_entry(entry_id, catalog.entries)
    if entry is None:
        raise JobFailed(f"entry {entry_id} is no longer in the catalog")
    source = (environ.get("NARRE_EMBEDDING_MODEL_SOURCE") or "").strip() or None
    try:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            result = await download_entry(
                entry,
                model_dir(),
                report,
                client,
                catalog_version=catalog.version,
                source=source,
            )
    except DownloadRefusedError as refusal:
        raise JobFailed(str(refusal)) from refusal
    return {
        "entry_id": result.entry_id,
        "files": [
            {"path": file.path, "bytes": file.bytes, "sha256": file.sha256} for file in result.files
        ],
    }


# The annotation is the convention the api app reads (``jobs.py`` exporting
# ``handlers``); the explicit type keeps dict invariance honest.
handlers: dict[str, JobHandler] = {KIND: download_model}
