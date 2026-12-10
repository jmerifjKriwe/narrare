"""Full stack for the settings E2E: its own database, installed through the API.

The Allgemein surface is a post-setup surface behind the same setup gate as the
shelf, so every test opens on a freshly installed instance (the planning
suite's pattern): ``installed`` empties the database — pytest-randomly
shuffles, and no test may inherit another's rows — and completes setup through
the real API, the blank path with known answers. The setup's own novel is
deleted again straight after: settings edits the user row, and every test
seeds exactly the population it asserts on through the settings API.

The helpers drive the same HTTP surface the browser uses — real API, real
Postgres, never a database insert. Settings is pure CRUD (no LLM tier), so no
provider fake is needed at all; even the offline card's hide path runs without
a configured endpoint, because the driver read is pure resolution — a provider
and a default model created through the API are enough for the cascade to
answer ``configured``, and no network call ever leaves.

The one exception is the update check: the stack's ``NARRE_UPDATE_CHECK_URL``
points at the session's ``ReleaseVendor`` (a real local server), so the banner
leg exercises the browser, the API and the release source without GitHub. The
vendor's default tag is the running version — every other test sees no banner.

The non-fixture helpers and ``DATABASE`` live in ``helpers.py``; fixtures here
import them from there.
"""

import shutil
from collections.abc import Iterator  # noqa: TC003
from typing import TYPE_CHECKING

import pytest

from app.capabilities.settings.e2e.helpers import DATABASE, complete_setup, delete_novel
from app.kernel.testing.catalog import TEST_CATALOG, stage_catalog_repos
from app.kernel.testing.db_rows import reset
from app.kernel.testing.release_vendor import ReleaseVendor
from app.kernel.testing.stack import ATTACH, Stack, acquire_stack
from app.kernel.testing.vendor import FilesVendor, files_vendor

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="session")
def release_vendor() -> Iterator[ReleaseVendor]:
    """The update check's release source for this worker: a real local server.

    The settings stack is the one suite that points ``NARRE_UPDATE_CHECK_URL``
    at a stand-in, so the browser's banner can be exercised without GitHub. The
    default tag is the running version, so every other settings test sees no
    banner; the update leg changes the mutable ``state`` for its own walk.
    """
    with ReleaseVendor() as vendor:
        yield vendor


@pytest.fixture(scope="module")
def stack(release_vendor: ReleaseVendor) -> Iterator[Stack]:
    running = acquire_stack(
        "settings",
        database=DATABASE,
        seed_user=False,
        env={
            "NARRE_UPDATE_CHECK_URL": release_vendor.base_url,
            "NARRE_UPDATE_CHECK_CACHE_SECONDS": "0",
        },
    )
    yield running


@pytest.fixture(scope="module")
def bare_stack() -> Iterator[Stack]:
    """The same stack with no AI configuration at all: no fake switch, no
    LLM provider, no embedding provider. A distinct environment makes
    ``acquire_stack`` hand the one API port over instead of reusing the
    configured stack, so only one stack is alive at a time.

    An attached instance cannot serve this face: the container brought its
    own environment and was already spawned with it, so a bare instance
    cannot be produced here.
    """
    if ATTACH:
        pytest.skip("a bare instance needs a spawned stack")
    running = acquire_stack(
        "settings",
        database=DATABASE,
        seed_user=False,
        env={
            "NARRE_ALLOW_FAKE": "",
            "NARRE_EMBEDDING_PROVIDER": "",
            "NARRE_LLM_PROVIDER": "",
            "NARRE_UPDATE_CHECK_URL": "off",
        },
    )
    yield running


@pytest.fixture
def installed(stack: Stack) -> Stack:
    """Every settings test starts on a freshly installed, empty instance.

    One reset, one setup POST, one delete of the setup's own novel: the
    instance is installed (the user row exists) and the population is the
    test's own to seed.
    """
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return stack


# The catalog leg's material — the pinned entries' catalog and the committed
# files the download serves through a real HTTP server in the Hub shape (the
# unit suite's vendor fixture shape, on the E2E stack's scale) — lives in the
# kernel's testing helper, whose staging this suite's vendor fixture runs.


@pytest.fixture(scope="session")
def catalog_model_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The model directory this run's catalog stack downloads into.

    One stable path per run, not a per-test one: the API process reads
    ``NARRE_MODEL_DIR`` from the environment it was spawned with, so a path
    that moved per test could not reach a stack the cache keeps alive. The
    module fixture empties and recreates it, so the download's start state is
    the catalog's own word: ``absent``.
    """
    return tmp_path_factory.mktemp("catalog-models")


@pytest.fixture(scope="session")
def catalog_vendor(tmp_path_factory: pytest.TempPathFactory) -> Iterator[FilesVendor]:
    """The Hub-shaped file server serving the pinned entries' committed files.

    The unit suite's vendor fixture shape, lifted to the E2E's scale: the
    single-file entry's two assets and every file of the multi-file entry
    (graph, external weight file, tokenizer) are copied under their repos'
    paths — the licence-gated entry pins the single-file entry's bytes and
    stages under its own repo beside them — and the vendor's bare origin is
    what ``NARRE_EMBEDDING_MODEL_SOURCE`` names — the exact shape the
    downloader builds its URLs from. Session scope: the process tears the
    server down with itself, the download job's whole lifetime included.
    """
    root = tmp_path_factory.mktemp("catalog-hub")
    stage_catalog_repos(root)
    with files_vendor(root) as vendor:
        yield vendor


@pytest.fixture(scope="module")
def catalog_stack(catalog_vendor: FilesVendor, catalog_model_dir: Path) -> Iterator[Stack]:
    """The settings stack for the catalog leg: no embedding provider.

    Its own ``env`` is part of its cache key, so this stack never inherits
    the settings stack's environment. It starts provider-less —
    ``NARRE_EMBEDDING_PROVIDER=""``, no model — plus the test catalog, the
    files vendor as the download source and the stable model directory: PR 1
    refuses a named ``onnx`` whose file is absent, so the instance must start
    provider-less and the test names the entry only after the download, on its
    own restart. The model directory is emptied and recreated here, so
    ``absent`` is the guaranteed start state and no ``ready`` leaks between
    runs. The seeded user row is the installed state the sources page's gate
    and the novel create both stand on.
    """
    if ATTACH:
        pytest.skip("the catalog leg restarts the API; it needs a spawned stack")
    shutil.rmtree(catalog_model_dir, ignore_errors=True)
    catalog_model_dir.mkdir(parents=True, exist_ok=True)
    running = acquire_stack(
        "settings",
        database=DATABASE,
        seed_user=True,
        env={
            "NARRE_EMBEDDING_PROVIDER": "",
            "NARRE_EMBEDDING_MODEL": "",
            "NARRE_EMBEDDING_CATALOG": str(TEST_CATALOG),
            "NARRE_EMBEDDING_MODEL_SOURCE": catalog_vendor.base_url,
            "NARRE_MODEL_DIR": str(catalog_model_dir),
        },
    )
    yield running
