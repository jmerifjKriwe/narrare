"""Full stack for the knowledge E2E: its own database, installed through the API.

The knowledge surfaces only exist on an installed instance, so every test
opens on a freshly installed one (the writing suite's pattern): ``installed``
empties the database — pytest-randomly shuffles, and no test may inherit
another's rows — and completes setup through the real API, the blank path
with known answers. The setup's own novel is deleted again straight after:
the user row is what makes the instance installed, and every test seeds
exactly the population it asserts on through the writing and knowledge APIs.

The helpers drive the same HTTP surface the browser uses — real API, real
Postgres, never a database insert. The one permitted fake is the provider
boundary (rule 2): both the LLM tier and the embedding tier default to their
``fake`` catalog entries, so the stack needs no provider configuration — the
extraction's suggestions and the check's findings derive from the seeded
prose alone (``app/kernel/llm/fake.py``: the distinct capitalized names, one
relation to the next name, a name carrying two numbers is a contradiction),
and the semantic search orders by the fake embedding's signed feature hash
(``app/kernel/embeddings/fake.py``). ``seed_canon`` steers the whole canon
through the real extraction → accept path, so the graph and dossiers legs
browse rows only the product's own doors ever wrote.

The non-fixture helpers and ``DATABASE`` live in ``helpers.py``; fixtures here
import them from there.
"""

from collections.abc import Iterator  # noqa: TC003
from shutil import rmtree
from typing import TYPE_CHECKING

import pytest

from app.capabilities.knowledge.e2e.helpers import DATABASE, complete_setup, delete_novel
from app.kernel.testing.catalog import TEST_CATALOG, stage_catalog_repos
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import ATTACH, Stack, acquire_stack
from app.kernel.testing.vendor import FilesVendor, files_vendor

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    running = acquire_stack("knowledge", database=DATABASE, seed_user=False)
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
        "knowledge",
        database=DATABASE,
        seed_user=False,
        env={
            "NARRE_ALLOW_FAKE": "",
            "NARRE_EMBEDDING_PROVIDER": "",
            "NARRE_LLM_PROVIDER": "",
        },
    )
    yield running


@pytest.fixture
def installed(stack: Stack) -> Stack:
    """Every knowledge test starts on a freshly installed, empty instance.

    One reset, one setup POST, one delete of the setup's own novel: the
    instance is installed (the user row exists) and the population is the
    test's own to seed.
    """
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return stack


@pytest.fixture(scope="session")
def catalog_model_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The model directory this run's catalog stack downloads into.

    One stable path per run, not a per-test one: the API process reads
    ``NARRE_MODEL_DIR`` from the environment it was spawned with, so a path
    that moved per test could not reach a stack the cache keeps alive.
    """
    return tmp_path_factory.mktemp("catalog-models")


@pytest.fixture(scope="session")
def catalog_vendor(tmp_path_factory: pytest.TempPathFactory) -> Iterator[FilesVendor]:
    """The Hub-shaped file server serving the pinned entries' committed files.

    The kernel helper stages every catalog entry's asset tree under its repo
    path, and the vendor's bare origin is what ``NARRE_EMBEDDING_MODEL_SOURCE``
    names. Session scope: the process tears the server down with itself, the
    download job's whole lifetime included.
    """
    root = tmp_path_factory.mktemp("catalog-hub")
    stage_catalog_repos(root)
    with files_vendor(root) as vendor:
        yield vendor


@pytest.fixture(scope="module")
def catalog_stack(catalog_vendor: FilesVendor, catalog_model_dir: Path) -> Iterator[Stack]:
    """The knowledge stack for the generation leg: the fake environment tier
    beside the test catalogue's download doors.

    Its own ``env`` is part of its cache key, so this stack never inherits
    the configured stack's environment. It serves the fake as the
    environment generation (``NARRE_ALLOW_FAKE=1``) — the uploads before a
    profile exists embed with it — and carries the test catalogue, the files
    vendor and the stable model directory, so a download and an activation
    run against the pinned entries without touching the shipped catalog. The
    model directory is emptied and recreated here, so ``absent`` is the
    guaranteed start state and no ``ready`` leaks between runs.
    """
    if ATTACH:
        pytest.skip("the generation leg needs the test catalogue's environment")
    rmtree(catalog_model_dir, ignore_errors=True)
    catalog_model_dir.mkdir(parents=True, exist_ok=True)
    running = acquire_stack(
        "knowledge",
        database=DATABASE,
        seed_user=False,
        env={
            "NARRE_ALLOW_FAKE": "1",
            "NARRE_EMBEDDING_PROVIDER": "fake",
            "NARRE_EMBEDDING_CATALOG": str(TEST_CATALOG),
            "NARRE_EMBEDDING_MODEL_SOURCE": catalog_vendor.base_url,
            "NARRE_MODEL_DIR": str(catalog_model_dir),
        },
    )
    yield running


@pytest.fixture
def installed_catalog(catalog_stack: Stack) -> Stack:
    """Every generation-leg test starts on a freshly installed, empty
    instance of the catalog stack — the ``installed`` walk on its own stack."""
    reset(DATABASE)
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return catalog_stack
