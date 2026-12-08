"""The installation job: the one ownerless job, and the CHECK that fences it.

The wizard downloads a model before any user exists (spec §5.6, build fact
and owner decision 2026-12-07, recommendation A): ``jobs.user_id`` is
nullable for exactly the download kind, the database's own CHECK pins the
exception — a row without an owner is a download row — and
:func:`~app.kernel.jobs.models.enqueue_installation_once` enqueues under the
same lane lock with a NULL owner, one commit either way. The owned path is
unchanged: the settings surface's enqueues keep their user, and
:func:`~app.kernel.jobs.models.active_job` still scopes by user — an
ownerless row is nobody's active job, and the generic job read's
``user_id == caller`` filter cannot match NULL.
"""

import json
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.jobs.models import DOWNLOAD_KIND, Job, active_job, enqueue
from app.kernel.jobs.worker import Worker
from app.kernel.testing.catalog import TEST_CATALOG, stage_catalog_repos
from app.kernel.testing.vendor import FilesVendor, files_vendor

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Generator
    from pathlib import Path

    from sqlalchemy.ext.asyncio import AsyncSession

    from app.kernel.embeddings.catalog import CatalogEntry

pytestmark = pytest.mark.timeout(60)

ENTRY_ID = "tiny-embedder-test"
INSTALLATION_LANE = f"{DOWNLOAD_KIND}:installation:{ENTRY_ID}"


@pytest.fixture(autouse=True)
def catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The committed pinned catalog, a throwaway model directory beside it."""
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_CATALOG))
    directory = tmp_path / "models"
    monkeypatch.setenv("NARRE_MODEL_DIR", str(directory))
    return directory


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[FilesVendor]:
    """The Hub-shaped stand-in serving every pinned entry's committed bytes."""
    mirror = tmp_path / "hub"
    stage_catalog_repos(mirror)
    with files_vendor(mirror) as vendor:
        monkeypatch.setenv("NARRE_EMBEDDING_MODEL_SOURCE", vendor.base_url)
        yield vendor


@pytest.fixture
async def session(empty_tables: None, schema: None) -> AsyncIterator[AsyncSession]:
    """One session over empty tables — no user row anywhere in this module."""
    async with Session() as s:
        yield s


def _entry() -> CatalogEntry:
    """The catalog entry this module downloads, read per call."""
    from app.kernel.embeddings.catalog import catalog_entry, load_catalog

    entry = catalog_entry(ENTRY_ID, load_catalog().entries)
    assert entry is not None  # the committed catalog carries it
    return entry


async def _rows(session: AsyncSession) -> list[Job]:
    """Every job row, fresh from the table.

    A new session, on purpose: the caller's session holds the enqueued row
    in its identity map (``expire_on_commit=False``), and a plain select
    returns that cached object with its stale status — the state the lane
    wrote must be read outside it.
    """
    del session
    async with Session() as fresh:
        return list((await fresh.execute(select(Job))).scalars().all())


async def _enqueue_installation(session: AsyncSession, entry_id: str) -> Job:
    """The door's enqueue, exactly as the setup download route runs it."""
    from app.kernel.jobs import enqueue_installation_once

    return await enqueue_installation_once(
        session,
        DOWNLOAD_KIND,
        {"entry_id": entry_id},
        lane=f"{DOWNLOAD_KIND}:installation:{entry_id}",
        subjects={"entry_id": entry_id},
    )


async def test_an_ownerless_job_runs_the_download_to_done(
    session: AsyncSession, source: FilesVendor
) -> None:
    """Enqueue, claim, run: the installation job downloads the entry for real
    — a NULL owner throughout, done with the verified file set as the result.

    The kernel handlers serve the kind: the module the api app registers
    first is the one this Worker drives.
    """
    from app.kernel.embeddings.catalog import entry_state, model_dir
    from app.kernel.embeddings.jobs import KIND, handlers

    assert KIND == DOWNLOAD_KIND  # the one constant, both sides of the fence
    job = await _enqueue_installation(session, ENTRY_ID)
    assert job.user_id is None
    assert job.kind == DOWNLOAD_KIND

    assert await Worker(Session, handlers).run_once() is True

    fresh_rows = await _rows(session)
    fresh = fresh_rows[0]
    assert fresh.status == "done"
    assert fresh.user_id is None
    result = dict(fresh.result or {})
    assert result["entry_id"] == ENTRY_ID
    paths = {str(file["path"]) for file in json.loads(json.dumps(result["files"]))}
    assert paths == {"model.onnx", "tokenizer.json"}

    # The install is a real one: the state the activation's check reads is ready.
    assert entry_state(_entry(), model_dir()) == "ready"  # type: ignore[arg-type]


async def test_an_ownerless_job_is_exactly_the_download_kind(session: AsyncSession) -> None:
    """The CHECK is the fence: an ownerless row of another kind refuses at
    the database — the one exception does not widen by accident."""
    from app.kernel.jobs import enqueue_installation_once

    with pytest.raises(IntegrityError):
        await enqueue_installation_once(
            session,
            "extract-entities",
            {"novel_id": str(uuid4())},
            lane=f"extract-entities:installation:{uuid4()}",
            subjects={"novel_id": str(uuid4())},
        )
    await session.rollback()
    assert await _rows(session) == []


async def test_an_owned_job_is_unfenced_and_active_job_still_scopes_by_user(
    session: AsyncSession, source: FilesVendor
) -> None:
    """The owned path is unchanged: the settings download enqueues with its
    user under the CHECK, and the active-job look stays user-scoped — an
    ownerless row is nobody's active job."""
    from app.kernel.embeddings.jobs import KIND, handlers

    owner, other = uuid4(), uuid4()
    await seed_user(owner)  # the FK stands: an owned job names a real user
    owned = await enqueue(session, owner, KIND, {"entry_id": ENTRY_ID})
    await session.commit()
    assert owned.user_id == owner  # the CHECK does not fence owned download rows

    # The user-scoped look answers only its own rows.
    stranger: UUID = other
    assert (await active_job(session, stranger, KIND, {"entry_id": ENTRY_ID})) is None
    found = await active_job(session, owner, KIND, {"entry_id": ENTRY_ID})
    assert found is not None and found.id == owned.id

    # An ownerless row is invisible to every user-scoped look: NULL never
    # equals a caller.
    await _enqueue_installation(session, ENTRY_ID)
    assert (await active_job(session, owner, KIND, {"entry_id": ENTRY_ID})) is not None
    nobody: UUID = UUID(int=0)
    assert (await active_job(session, nobody, DOWNLOAD_KIND, {"entry_id": ENTRY_ID})) is None

    # The owner's download still runs to done — the owned lane is whole.
    assert await Worker(Session, handlers).run_once() is True
