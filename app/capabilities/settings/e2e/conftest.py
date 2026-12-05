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

``DATABASE`` is defined here once; the tests import it and the API helpers
from this module.
"""

import shutil
import time
from collections.abc import Iterator  # noqa: TC003
from pathlib import Path
from typing import Any

import httpx
import pytest
from playwright.sync_api import Page, expect

from app.kernel.db import testsupport
from app.kernel.testing.db_rows import reset
from app.kernel.testing.release_vendor import ReleaseVendor
from app.kernel.testing.stack import API_URL, ATTACH, WEB_URL, Stack, acquire_stack
from app.kernel.testing.vendor import FilesVendor, files_vendor

DATABASE = testsupport.test_database("narrare_v2_settings_e2e")

# The catalog leg's material: the pinned tiny entry's catalog and the two
# committed files the download serves through a real HTTP server in the Hub
# shape (the unit suite's vendor fixture shape, on the E2E stack's scale).
TEST_CATALOG = (
    Path(__file__).resolve().parents[3] / "kernel" / "testing" / "assets" / "test-catalog.json"
)
TINY_ASSETS = (
    Path(__file__).resolve().parents[3] / "kernel" / "testing" / "assets" / "tiny-embedder"
)
CATALOG_REPO = "test/tiny-embedder"

# The multi-file leg's material: the three-file row's own assets tree (graph,
# external weight file, tokenizer), committed under the repo name the catalog
# pins — every file of the entry is served, the download's adoption pass does
# the rest.
MULTIFILE_ASSETS = (
    Path(__file__).resolve().parents[3]
    / "kernel"
    / "testing"
    / "assets"
    / "tiny-multifile-embedder"
)
MULTIFILE_REPO = "test/tiny-multifile-embedder"

# The blank path's known answers — the wizard's step-1 defaults and one of
# each settings vocabulary, so the installed instance is a real, complete one.
SETUP_ANSWERS: dict[str, Any] = {
    "novel_title": "Das Atelier-Buch",
    "genre": "Literarische Belletristik",
    "target_words": 65000,
    "author_typology": "plantser",
    "dramatic_form": "three-act",
    "ai_role": "lektor",
    "canon_strictness": 3,
}


def api_client() -> httpx.Client:
    """One client per call against this worker's stack — nothing to leak."""
    return httpx.Client(base_url=API_URL, timeout=30.0)


def complete_setup() -> dict[str, Any]:
    """The one POST that installs the instance; return the provisioning facts."""
    with api_client() as client:
        response = client.post("/api/setup", json=SETUP_ANSWERS)
    response.raise_for_status()
    result: dict[str, Any] = response.json()
    assert result["novel_title"] == SETUP_ANSWERS["novel_title"]
    return result


def delete_novel(novel_id: str) -> None:
    with api_client() as client:
        response = client.delete(f"/api/writing/novels/{novel_id}")
    response.raise_for_status()


def read_settings() -> dict[str, Any]:
    """The preference row as the server keeps it — the browser's read, asked
    directly."""
    with api_client() as client:
        response = client.get("/api/settings")
    response.raise_for_status()
    row: dict[str, Any] = response.json()
    return row


def patch_settings(payload: dict[str, Any]) -> httpx.Response:
    """The raw PATCH — the refusal legs read the status, the seed legs the row."""
    with api_client() as client:
        return client.patch("/api/settings", json=payload)


def seed_settings(**fields: Any) -> dict[str, Any]:
    """Seed the row through the PATCH, the locale always carried (the
    schema's own rule); a ``None`` value is the carried null."""
    payload: dict[str, Any] = {"locale": None}
    payload.update(fields)
    response = patch_settings(payload)
    response.raise_for_status()
    row: dict[str, Any] = response.json()
    return row


def set_theme(theme: str | None) -> None:
    """The settings row's theme — the shell adopts it at boot (dark face)."""
    with api_client() as client:
        response = client.patch("/api/settings/theme", json={"theme": theme})
    response.raise_for_status()


def dismiss_update(version: str) -> None:
    """Stop announcing ``version`` through the API, as the shell's dialog does.

    The update leg's cleanup uses this: the suite shares one settings database,
    and a later module must start on a row that announces nothing.
    """
    with api_client() as client:
        response = client.post("/api/updates/dismiss", json={"version": version})
    response.raise_for_status()


def read_driver() -> dict[str, Any]:
    """The instance's driver kind and whether fakes are allowed — the cards'
    truth."""
    with api_client() as client:
        response = client.get("/api/settings/driver")
    response.raise_for_status()
    driver: dict[str, Any] = response.json()
    return driver


def create_provider(name: str = "Cloud", api_key: str = "sk-e2e-hide-key") -> str:
    """One provider endpoint through the create door; return its id."""
    with api_client() as client:
        response = client.post(
            "/api/settings/providers",
            json={
                "name": name,
                "kind": "openai-chat",
                "base_url": "https://llm.example.com/v1",
                "api_key": api_key,
            },
        )
    assert response.status_code == 201, response.text
    provider: dict[str, Any] = response.json()
    return str(provider["id"])


def create_default_model(provider_id: str, name: str = "Cloud-Schreiber") -> str:
    """One model under the provider; the first is the default, so the whole
    cascade answers through it — no assignment needed."""
    with api_client() as client:
        response = client.post(
            "/api/settings/models",
            json={"name": name, "provider_id": provider_id, "model": "test-model"},
        )
    assert response.status_code == 201, response.text
    model: dict[str, Any] = response.json()
    return str(model["id"])


def create_fake_provider(name: str = "Lokal-E2E") -> str:
    """One fake-kind provider: no endpoint, no key — the gate passes it, and
    its models answer locally (the honest 100%-lokal tile's own fact)."""
    with api_client() as client:
        response = client.post("/api/settings/providers", json={"name": name, "kind": "fake"})
    assert response.status_code == 201, response.text
    provider: dict[str, Any] = response.json()
    assert provider["api_key_mask"] is None
    return str(provider["id"])


def create_model(
    provider_id: str,
    name: str = "Cloud-Schreiber",
    model_id: str = "test-model",
    **tunables: Any,
) -> str:
    """One model with stored tunables (``max_output_tokens`` and friends) —
    the stored ceiling is the only one resolution caps a profile at."""
    with api_client() as client:
        response = client.post(
            "/api/settings/models",
            json={"name": name, "provider_id": provider_id, "model": model_id, **tunables},
        )
    assert response.status_code == 201, response.text
    model: dict[str, Any] = response.json()
    return str(model["id"])


def read_providers() -> list[dict[str, Any]]:
    """The provider rows as every read shows them — the mask, never a key."""
    with api_client() as client:
        response = client.get("/api/settings/providers")
    response.raise_for_status()
    providers: list[dict[str, Any]] = response.json()
    return providers


def read_tasks() -> list[dict[str, Any]]:
    """The effective view: one row per known task key, the cascade's answer."""
    with api_client() as client:
        response = client.get("/api/settings/tasks")
    response.raise_for_status()
    tasks: list[dict[str, Any]] = response.json()
    return tasks


def read_models() -> list[dict[str, Any]]:
    """The model rows as every read shows them — the catalog's output limit
    rides along, so a test asserts the number the UI actually received."""
    with api_client() as client:
        response = client.get("/api/settings/models")
    response.raise_for_status()
    models: list[dict[str, Any]] = response.json()
    return models


def read_assignments() -> list[dict[str, Any]]:
    """The stored assignment rows: the model and the profile choice."""
    with api_client() as client:
        response = client.get("/api/settings/assignments")
    response.raise_for_status()
    assignments: list[dict[str, Any]] = response.json()
    return assignments


def await_assignments(task_key: str) -> list[dict[str, Any]]:
    """Poll the assignments read until the stored rows carry ``task_key`` — the
    browser's assignment PUT commits after the tasks read can already answer the
    cascade. The last read rides the failure so a missing row names itself."""
    deadline = time.monotonic() + 10.0
    assignments = read_assignments()
    while time.monotonic() < deadline:
        if any(row["task_key"] == task_key for row in assignments):
            return assignments
        time.sleep(0.1)
        assignments = read_assignments()
    raise AssertionError(
        f"no assignment row for {task_key} ever landed; last read: {assignments!r}"
    )


def _task_row(task_key: str) -> dict[str, Any]:
    for row in read_tasks():
        if row["task_key"] == task_key:
            return row
    raise AssertionError(f"no tasks row for {task_key}")


def await_tasks(task_key: str, **fields: Any) -> dict[str, Any]:
    """Poll the tasks read until one task's row answers ``fields`` — a
    browser write's landing on the cascade, not a sleep-and-hope. The last
    read rides the failure so a wrong expectation names itself."""
    deadline = time.monotonic() + 10.0
    row = _task_row(task_key)
    while time.monotonic() < deadline:
        if all(row[key] == value for key, value in fields.items()):
            return row
        time.sleep(0.1)
        row = _task_row(task_key)
    raise AssertionError(f"the tasks row {task_key} never answered {fields!r}; last: {row!r}")


def create_novel(title: str = "Das Atelier-Buch") -> str:
    """One book through the writing API — the pointer door's target."""
    with api_client() as client:
        response = client.post("/api/writing/novels", json={"title": title})
    assert response.status_code == 201, response.text
    novel: dict[str, Any] = response.json()
    return str(novel["id"])


def await_settings(**fields: Any) -> dict[str, Any]:
    """Poll the settings read until the row answers ``fields`` — a browser
    write's landing on the wire, not a sleep-and-hope. The last read rides
    the failure so a wrong expectation names itself."""
    deadline = time.monotonic() + 10.0
    row = read_settings()
    while time.monotonic() < deadline:
        if all(row[key] == value for key, value in fields.items()):
            return row
        time.sleep(0.1)
        row = read_settings()
    raise AssertionError(f"the settings row never answered {fields!r}; last read: {row!r}")


def goto_settings(page: Page) -> Page:
    """Open the Allgemein surface and wait for its ready-state surface."""
    page.goto(f"{WEB_URL}/settings")
    expect_settings(page)
    return page


# The AI page's hero heading (de-DE context) — the ready face leans on it.
AI_HEADING_DE = "KI-Regeln & Modell-Architektur"


def goto_ai_rules(page: Page) -> Page:
    """Open the AI-Regeln surface and wait for its ready-state surface: the
    page's testid, then the hero heading, then the provider section's — the
    sections only render once the five strict reads answered."""
    page.goto(f"{WEB_URL}/settings/ai-regeln")
    expect_ai_rules(page)
    return page


def expect_ai_rules(page: Page) -> None:
    """The AI page's own ready face: the testid stood, the reads answered
    (the provider section's heading is behind the read gate)."""
    expect(page.get_by_test_id("ai-rules-page")).to_be_visible()
    expect(page.get_by_role("heading", name=AI_HEADING_DE)).to_be_visible()
    expect(page.get_by_role("heading", name="1. Provider & Schnittstellen")).to_be_visible()


def expect_settings(page: Page) -> None:
    """The page's own testid, then the form: the row stood, the fields open.
    The author field's own id is the language-independent ready face — the
    form only renders once the strict read answered (the isolation leg boots
    in English, every other leg in German), and the page now carries two
    forms, so a bare submit-button locator would match both."""
    expect(page.get_by_test_id("settings-page")).to_be_visible()
    expect(page.locator("#settings-author-name")).to_be_visible()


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
    LLM provider, no embedding provider. A distinct capability key makes
    ``acquire_stack`` hand the one API port over instead of reusing the
    configured stack, so only one stack is alive at a time.

    An attached instance cannot serve this face: the container brought its
    own environment and was already spawned with it, so a bare instance
    cannot be produced here.
    """
    if ATTACH:
        pytest.skip("a bare instance needs a spawned stack")
    running = acquire_stack(
        "settings-bare",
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
    """The Hub-shaped file server serving both pinned entries' committed files.

    The unit suite's vendor fixture shape, lifted to the E2E's scale: the
    single-file entry's two assets and every file of the multi-file entry
    (graph, external weight file, tokenizer) are copied under their repos'
    paths, and the vendor's bare origin is what ``NARRE_EMBEDDING_MODEL_SOURCE``
    names — the exact shape the downloader builds its URLs from. Session
    scope: the process tears the server down with itself, the download job's
    whole lifetime included.
    """
    root = tmp_path_factory.mktemp("catalog-hub")
    repo = root / CATALOG_REPO
    repo.mkdir(parents=True)
    shutil.copy(TINY_ASSETS / "model.onnx", repo / "model.onnx")
    shutil.copy(TINY_ASSETS / "tokenizer.json", repo / "tokenizer.json")
    multi_repo = root / MULTIFILE_REPO
    multi_repo.mkdir(parents=True)
    for asset in sorted(MULTIFILE_ASSETS.iterdir()):
        shutil.copy(asset, multi_repo / asset.name)
    with files_vendor(root) as vendor:
        yield vendor


@pytest.fixture(scope="module")
def catalog_stack(catalog_vendor: FilesVendor, catalog_model_dir: Path) -> Iterator[Stack]:
    """The settings stack for the catalog leg: a distinct capability key, no
    embedding provider.

    ``acquire_stack`` caches per key and ignores ``env`` on reuse, so the
    distinct ``"settings-catalog"`` key is what keeps this stack from
    inheriting the settings stack's environment. It starts provider-less —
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
        "settings-catalog",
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
    # ``acquire_stack`` ignores ``env`` on a cached stack, and the leg's own
    # restart mutates this very environment dict: a second module on this key
    # would inherit the named entry and lose the provider-less start. A
    # deviation from the baseline is normalized before the module's first test;
    # a fresh acquisition already carries it, so this stays a no-op there.
    baseline = {"NARRE_EMBEDDING_PROVIDER": "", "NARRE_EMBEDDING_MODEL": ""}
    if any(running.environment.get(key) != value for key, value in baseline.items()):
        if running.api is not None:
            running.stop_api()
        running.environment.update(baseline)
        running.start_api()
    yield running
