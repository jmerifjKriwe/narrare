"""The setup download's logic: the installation job, refused by name.

The wizard's download runs before any user exists (spec §5.6, build fact
and owner decision 2026-12-07, recommendation A), so this service enqueues
the kernel's installation job — a NULL owner, the lane
``embedding-download:installation:{entry_id}`` — and reads its rows back.
Both doors refuse once a user row exists: after setup, the settings
surface's download is the door, and a wizard route that still answered
would be a second writer for the same disk. The refusal order is the
catalog download's own — unknown entry, unaccepted licence, unpinned row —
so the catalog speaks with one voice; the setup-complete guard stands
before every other refusal, because a closed door answers the same
whatever the entry is. The capability imports the kernel only (rule 1):
the refusal sentences mirror the settings download's, never import them.
"""

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.capabilities.setup.service import AlreadySetUpError
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.contracts.models import User
from app.kernel.embeddings.catalog import (
    catalog_entry,
    entry_is_unpinned,
    load_catalog,
)
from app.kernel.embeddings.download import DownloadRefusedError
from app.kernel.embeddings.jobs import KIND
from app.kernel.jobs import Job, enqueue_installation_once

if TYPE_CHECKING:
    from uuid import UUID


class InstallationDownloadService:
    """The two wizard doors over the installation job; the commit is here."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _refuse_when_set_up(self) -> None:
        """The closed door: a user row means setup already ran.

        The local instance's user is the setup completion's own mark (the
        service creates it in ``complete()``'s one commit), so its presence
        is the whole check — the same truth ``is_complete()`` answers.
        """
        if await self.session.get(User, LOCAL_USER_ID) is not None:
            raise AlreadySetUpError

    async def enqueue(self, entry_id: str, accept_license: bool) -> Job:
        """Refuse by name, then enqueue the installation job — nothing more.

        The refusals run in the catalog download's order — an unknown entry
        is the 404, an unaccepted licence the 422, an unpinned entry the
        422 naming ``NARRE_EMBEDDING_CATALOG`` — and a lane already held by
        an active installation of the same entry is the busy error the
        router codes as a 409. An accepted licence rides the payload as
        ``license_accepted_at`` (ISO 8601), exactly as the settings
        download records it, so the manifest carries it and the activation
        can copy it onto a profile. The enqueue commits either way, the
        way every lane enqueue does.
        """
        await self._refuse_when_set_up()
        entry = catalog_entry(entry_id, load_catalog().entries)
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
            payload["license_accepted_at"] = datetime.now(UTC).isoformat()
        return await enqueue_installation_once(
            self.session,
            KIND,
            payload,
            lane=f"{KIND}:installation:{entry.id}",
            subjects={"entry_id": entry.id},
        )

    async def read(self, job_id: UUID) -> Job | None:
        """The installation job's state, or ``None`` for the scoped absence.

        Only an ownerless row of the download kind answers: a user's own
        job is the generic read's business and a foreign id is a 404 here,
        the way every scoped read answers. The closed door stands before
        the look, as on the enqueue side.
        """
        await self._refuse_when_set_up()
        return await self.session.scalar(
            select(Job).where(
                Job.id == job_id,
                Job.user_id.is_(None),
                Job.kind == KIND,
            )
        )
