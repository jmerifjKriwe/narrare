"""The wizard's download doors: the installation job, before any user exists.

The setup capability's two doors enqueue and read the kernel's installation
job — a NULL owner, fenced to the download kind by the jobs table's own
CHECK — and both refuse once a user row exists: after setup the settings
surface's download is the door. The generic jobs read answers owned rows
only; its ``user_id == caller`` filter cannot match NULL, and a test pins
that an ownerless row never leaks through it. Every test here runs with no
user row unless the test itself plants one.
"""

import json
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.api.main import app
from app.kernel.auth import LOCAL_USER_ID
from app.kernel.db.session import Session
from app.kernel.db.testsupport import seed_user
from app.kernel.embeddings.catalog import entry_state, model_dir
from app.kernel.embeddings.jobs import KIND, handlers
from app.kernel.jobs.models import DOWNLOAD_KIND, Job, enqueue
from app.kernel.jobs.worker import Worker
from app.kernel.testing.catalog import TEST_CATALOG, stage_catalog_repos
from app.kernel.testing.vendor import FilesVendor, files_vendor

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from app.kernel.embeddings.catalog import CatalogEntry

pytestmark = pytest.mark.timeout(60)

ENTRY_ID = "tiny-embedder-test"
GATED_ENTRY_ID = "tiny-licensed-test"
UNPINNED_ENTRY_ID = "unpinned-test"


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost")


@pytest.fixture(autouse=True)
def catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The committed pinned catalog and a throwaway model directory."""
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


@pytest.fixture(autouse=True)
def no_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    """The download stores no key, but the tier is pinned like every suite's."""
    monkeypatch.setenv("NARRE_KEYRING", "off")


def _catalog_file(tmp_path: Path, entries: list[dict[str, Any]]) -> Path:
    """A version-2 catalog file carrying these entries, for the override."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps({"catalog_version": 2, "entries": entries}), encoding="utf-8")
    return path


def _pinned_row() -> dict[str, Any]:
    """The committed catalog's single-file entry, exactly as it pins."""
    import json

    return json.loads(TEST_CATALOG.read_text(encoding="utf-8"))["entries"][0]


async def _run_download_to_done() -> None:
    """The lane's one claim: the real handler downloads for real."""
    assert await Worker(Session, handlers).run_once() is True


async def _job_rows() -> list[Job]:
    """Every job row, fresh from the table."""
    async with Session() as session:
        return list((await session.execute(select(Job))).scalars().all())


async def test_the_wizard_download_runs_to_done_and_polls_ready(
    source: FilesVendor,
) -> None:
    """Enqueue, poll, claim, done: the door runs before any user exists and
    the entry's install reads ``ready`` afterwards — the probe's own state."""
    async with _client() as client:
        asked = await client.post(
            f"/api/setup/embeddings/{ENTRY_ID}/download", json={"accept_license": True}
        )
        assert asked.status_code == 202, asked.text
        job_id = asked.json()["job_id"]

        polling = await client.get(f"/api/setup/embeddings/downloads/{job_id}")
        assert polling.status_code == 200
        assert polling.json()["kind"] == KIND
        assert polling.json()["status"] == "queued"
        assert polling.json()["progress"] is None

    await _run_download_to_done()

    async with _client() as client:
        done = await client.get(f"/api/setup/embeddings/downloads/{job_id}")
        assert done.status_code == 200, done.text
        body = done.json()
        assert body["status"] == "done"
        assert body["result"]["entry_id"] == ENTRY_ID
    assert entry_state(_entry(), model_dir()) == "ready"


def _entry() -> CatalogEntry:
    """The catalog entry this module downloads, read per call."""
    from app.kernel.embeddings.catalog import catalog_entry, load_catalog

    entry = catalog_entry(ENTRY_ID, load_catalog().entries)
    assert entry is not None  # the committed catalog carries it
    return entry


async def test_the_generic_jobs_read_never_answers_an_ownerless_row(source: FilesVendor) -> None:
    """The ownerless installation row is invisible to the generic read.

    ``GET /api/jobs/{id}`` filters ``user_id == caller``; a NULL cannot
    match a caller, and the test pins the property instead of assuming it —
    the wizard's progress lives on the setup door alone.
    """
    async with _client() as client:
        asked = await client.post(
            f"/api/setup/embeddings/{ENTRY_ID}/download", json={"accept_license": True}
        )
        assert asked.status_code == 202
        job_id = asked.json()["job_id"]

        owned_read = await client.get(f"/api/jobs/{job_id}")
        assert owned_read.status_code == 404, owned_read.text

        # The setup door still answers it: the row exists, ownerless.
        assert (await client.get(f"/api/setup/embeddings/downloads/{job_id}")).status_code == 200


async def test_an_unknown_entry_is_the_404() -> None:
    """An entry no catalog carries is the scoped absence, before the lane."""
    async with _client() as client:
        refused = await client.post(
            "/api/setup/embeddings/nope/download", json={"accept_license": False}
        )
    assert refused.status_code == 404
    assert "nope" in refused.text


async def test_a_gated_entry_refuses_the_licence_until_it_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The licence gate reads ``accept_license``: without it the 422 names
    the licence, with it the download asks — the order the catalog's card
    teaches."""
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_CATALOG))
    async with _client() as client:
        refused = await client.post(
            f"/api/setup/embeddings/{GATED_ENTRY_ID}/download", json={"accept_license": False}
        )
        assert refused.status_code == 422
        assert "licence" in refused.text and "test-terms" in refused.text

        accepted = await client.post(
            f"/api/setup/embeddings/{GATED_ENTRY_ID}/download", json={"accept_license": True}
        )
        assert accepted.status_code == 202, accepted.text


async def test_an_unpinned_entry_refuses_naming_the_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A blank pin is the operator's catalog to repair, by name."""
    row = _pinned_row()
    unpinned = {
        **row,
        "id": UNPINNED_ENTRY_ID,
        "files": [{**file, "sha256": "", "bytes": 0} for file in row["files"]],
    }
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(_catalog_file(tmp_path / "u", [unpinned])))
    async with _client() as client:
        refused = await client.post(
            f"/api/setup/embeddings/{UNPINNED_ENTRY_ID}/download", json={"accept_license": True}
        )
    assert refused.status_code == 422
    assert "NARRE_EMBEDDING_CATALOG" in refused.text


async def test_both_doors_refuse_once_a_user_exists(source: FilesVendor) -> None:
    """The closed door answers before every other refusal: once the local
    user row exists, both routes answer the setup call's own 409 — even for
    an id that would otherwise be a 404."""
    await seed_user(LOCAL_USER_ID)
    missing = uuid4()
    async with _client() as client:
        download = await client.post(
            f"/api/setup/embeddings/{ENTRY_ID}/download", json={"accept_license": True}
        )
        assert download.status_code == 409
        assert download.json()["detail"] == "setup already complete"

        read = await client.get(f"/api/setup/embeddings/downloads/{missing}")
        assert read.status_code == 409
        assert read.json()["detail"] == "setup already complete"


async def test_a_foreign_owned_job_is_a_404_on_the_setup_door(
    source: FilesVendor,
) -> None:
    """A user's own download is the generic read's business: the setup door
    answers only ownerless rows, so an owned id is the scoped absence — on
    both scoped reads, in fact: neither answers a stranger's row."""
    owner = uuid4()
    await seed_user(owner)
    async with Session() as session:
        owned = await enqueue(session, owner, KIND, {"entry_id": ENTRY_ID})
        await session.commit()
        job_id = owned.id

    async with _client() as client:
        assert (await client.get(f"/api/setup/embeddings/downloads/{job_id}")).status_code == 404
        # The caller is not the owner either: both scoped reads refuse.
        generic = await client.get(f"/api/jobs/{job_id}")
        assert generic.status_code == 404


async def test_an_owned_job_answers_the_generic_read_but_not_the_setup_door(
    source: FilesVendor,
) -> None:
    """The caller's own download answers on the generic read and is refused
    on the setup door — the closed door's 409 stands before the look, so a
    row the caller owns never becomes a setup answer."""
    await seed_user(LOCAL_USER_ID)
    async with Session() as session:
        owned = await enqueue(session, LOCAL_USER_ID, KIND, {"entry_id": ENTRY_ID})
        await session.commit()
        job_id = owned.id

    async with _client() as client:
        generic = await client.get(f"/api/jobs/{job_id}")
        assert generic.status_code == 200
        assert generic.json()["kind"] == DOWNLOAD_KIND

        refused = await client.get(f"/api/setup/embeddings/downloads/{job_id}")
        assert refused.status_code == 409
        assert refused.json()["detail"] == "setup already complete"


# The busy installation lane: the second ask answers the coded 409.


async def test_a_second_ask_while_the_first_is_queued_answers_the_coded_409(
    source: FilesVendor,
) -> None:
    """The lane's ownerless look is what the second ask exists for: while the
    first installation download is queued, a second ask for the same entry
    answers the coded 409 naming the holder's job id."""
    async with _client() as client:
        first = await client.post(
            f"/api/setup/embeddings/{ENTRY_ID}/download", json={"accept_license": True}
        )
        assert first.status_code == 202, first.text
        holder_id = first.json()["job_id"]

        second = await client.post(
            f"/api/setup/embeddings/{ENTRY_ID}/download", json={"accept_license": True}
        )
        assert second.status_code == 409, second.text
        detail = second.json()["detail"]
        assert detail["code"] == "job-lane-busy"
        assert detail["job_id"] == holder_id

        # The holder is untouched: one queued row, still the first ask's.
        rows = await _job_rows()
        assert [str(job.id) for job in rows] == [holder_id]
        assert rows[0].status == "queued"
