"""Full stack for the setup E2E: its own database and no local user.

``seed_user=False`` is the point of this suite: the instance must start empty
and be installed through the browser. A first run happens once per database,
so ``fresh_instance`` empties it again before every test — pytest-randomly
shuffles the module, and every test here opens on an uninstalled instance.

``DATABASE`` is defined here once; the tests import it from this module.

The connection leg (``test_connection_e2e.py``) runs on its own stack: a
distinct ``acquire_stack`` key (``acquire_stack`` caches per key and ignores
``env`` on reuse, so the key is what keeps the provider-less, test-catalog
environment from leaking into — or inheriting from — the plain ``stack``),
the test catalog served by a ``files_vendor`` this process runs, and a
session-stable model directory the download fills. The stand-in vendors for
the by-value probes (``chat_vendor``, ``embed_vendor``) are function-scoped:
any stack can reach them, because a probe is a by-value call the API process
makes — no environment has to name them.
"""

import shutil
from collections.abc import Iterator  # noqa: TC003
from typing import TYPE_CHECKING

import pytest

from app.kernel.db import testsupport
from app.kernel.testing.catalog import TEST_CATALOG, stage_catalog_repos
from app.kernel.testing.db_rows import reset
from app.kernel.testing.stack import ATTACH, acquire_stack
from app.kernel.testing.vendor import (
    chat_vendor as chat_vendor_server,
)
from app.kernel.testing.vendor import (
    embeddings_vendor as embeddings_vendor_server,
)
from app.kernel.testing.vendor import (
    files_vendor as files_vendor_server,
)

if TYPE_CHECKING:
    from pathlib import Path

    from app.kernel.testing.stack import Stack
    from app.kernel.testing.vendor import ChatVendor, EmbeddingsVendor, FilesVendor

DATABASE = testsupport.test_database("narrare_v2_setup_e2e")


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    running = acquire_stack("setup", database=DATABASE, seed_user=False)
    yield running


@pytest.fixture(autouse=True)
def fresh_instance(stack: Stack) -> None:
    """Every test starts on a database nobody has set up yet."""
    reset(DATABASE)


@pytest.fixture(scope="session")
def model_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The model directory the connection stack's download fills.

    One stable path per run, not a per-test one: the API process reads
    ``NARRE_MODEL_DIR`` from the environment it was spawned with, so a path
    that moved per test could not reach a stack the cache keeps alive. The
    module fixture empties and recreates it, so the download's start state is
    the licensed entry's own: ``absent``.
    """
    return tmp_path_factory.mktemp("connection-models")


@pytest.fixture(scope="session")
def files_vendor(tmp_path_factory: pytest.TempPathFactory) -> Iterator[FilesVendor]:
    """The Hub-shaped file server serving the pinned test entries' files.

    The settings suite's ``catalog_vendor`` shape, lifted here: the committed
    asset tree of every test-catalog entry is copied under its repo path into
    a mirror directory, and the vendor's bare origin is what
    ``NARRE_EMBEDDING_MODEL_SOURCE`` names — the exact shape the downloader
    builds its URLs from. Session scope: the process tears the server down
    with itself, the download job's whole lifetime included.
    """
    root = tmp_path_factory.mktemp("connection-hub")
    stage_catalog_repos(root)
    with files_vendor_server(root) as vendor:
        yield vendor


@pytest.fixture(scope="module")
def connection_stack(files_vendor: FilesVendor, model_dir: Path) -> Iterator[Stack]:
    """The setup stack for the connection leg: a distinct capability key, an
    empty embedding configuration, the test catalog, the files vendor as the
    download source and the stable model directory.

    ``seed_user=False`` stays: the wizard is the thing under test, so the
    instance starts uninstalled here too. The provider-less start
    (``NARRE_EMBEDDING_PROVIDER=""``, no model) is what makes the leg's
    profile proof mean something: the wizard's POST provisions the embedding
    profile in the database, and the reads afterwards serve without any
    environment naming a model — the API is never restarted. ``NARRE_KEYRING``
    stays off (the stack's own contract); ``NARRE_SECRET_KEY`` is still set by
    every stack, so a carried key has a store and the driver can produce it.
    """
    if ATTACH:
        pytest.skip(
            "the connection leg needs the spawned stack's own environment"
            " (catalog, download source, model dir); an attached instance"
            " brings its own configuration"
        )
    shutil.rmtree(model_dir, ignore_errors=True)
    model_dir.mkdir(parents=True, exist_ok=True)
    running = acquire_stack(
        "setup-connection",
        database=DATABASE,
        seed_user=False,
        env={
            "NARRE_EMBEDDING_PROVIDER": "",
            "NARRE_EMBEDDING_MODEL": "",
            "NARRE_EMBEDDING_CATALOG": str(TEST_CATALOG),
            "NARRE_EMBEDDING_MODEL_SOURCE": files_vendor.base_url,
            "NARRE_MODEL_DIR": str(model_dir),
            "NARRE_KEYRING": "off",
        },
    )
    yield running


@pytest.fixture
def chat_vendor() -> Iterator[ChatVendor]:
    """A fresh chat stand-in per test: real HTTP, request log of its own."""
    with chat_vendor_server() as vendor:
        yield vendor


@pytest.fixture
def embed_vendor() -> Iterator[EmbeddingsVendor]:
    """A fresh embeddings stand-in per test for the endpoint branch's probe."""
    with embeddings_vendor_server() as vendor:
        yield vendor
