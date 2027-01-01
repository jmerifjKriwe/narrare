"""Shared stack and installed-instance seams for capability E2E suites.

Capability E2E suites each carried their own copy of the API client factory,
the setup/cleanup adapters around ``seed.py``, the installed-fixture body, the
bare (provider-less) stack fixture, the theme/stand-in helpers and catalog fixtures. The
helpers here own the shared plumbing: the client factory, the adapters,
``install_empty``, which each suite's ``installed`` wrapper calls,
``acquire_bare_stack``, which each ``bare_stack`` fixture wraps, and the
session-scoped model-directory and staged-files-vendor helpers behind the
catalog fixtures. Each capability keeps its database name, its stack fixtures
and its own capability-specific helpers. This module imports no capability and
reads no stack URL except ``API_URL``.
"""

from collections.abc import Generator  # noqa: TC003
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from app.kernel.db.testsupport import require_unattached
from app.kernel.testing.catalog import stage_catalog_repos
from app.kernel.testing.seed import SETUP_ANSWERS
from app.kernel.testing.seed import complete_setup as _complete_setup
from app.kernel.testing.seed import delete_novel as _delete_novel
from app.kernel.testing.stack import API_URL, ATTACH, Stack, acquire_stack
from app.kernel.testing.vendor import files_vendor

if TYPE_CHECKING:
    from pathlib import Path

    from app.kernel.testing.vendor import FilesVendor


def api_client() -> httpx.Client:
    """One client per call against this worker's stack — nothing to leak."""
    return httpx.Client(base_url=API_URL, timeout=30.0)


def complete_setup() -> dict[str, Any]:
    """The one POST that installs the instance; return the provisioning facts."""
    with api_client() as client:
        return _complete_setup(client, SETUP_ANSWERS)


def delete_novel(novel_id: str) -> None:
    """Delete one book through the writing API — the setup cleanup door."""
    with api_client() as client:
        _delete_novel(client, novel_id)


def set_theme(theme: str | None) -> None:
    """The settings row's theme — the shell adopts it at boot (dark face)."""
    with api_client() as client:
        response = client.patch("/api/settings/theme", json={"theme": theme})
    response.raise_for_status()


def assign_continuation_to_standin(base_url: str) -> None:
    """Point ``writing.continuation`` at the test-owned HTTP stand-in.

    A stored kind-fake default model answers every other task (the E2E fake
    floor unchanged); the exact ``writing.continuation`` assignment selects
    the real OpenAI-shape adapter against the stand-in, whose in-memory
    record is the provider-boundary capture. No prompt is stored in the app.
    """
    with api_client() as client:
        fake_provider = client.post(
            "/api/settings/providers", json={"name": "E2E Fake", "kind": "fake"}
        )
        assert fake_provider.status_code == 201, fake_provider.text  # noqa: S101
        fake_model = client.post(
            "/api/settings/models",
            json={
                "name": "E2E Fake Default",
                "provider_id": fake_provider.json()["id"],
                "model": "fake",
            },
        )
        assert fake_model.status_code == 201, fake_model.text  # noqa: S101
        standin = client.post(
            "/api/settings/providers",
            json={
                "name": "E2E Stand-in",
                "kind": "openai-chat",
                "base_url": base_url,
                "api_key": "sk-e2e-standin",
            },
        )
        assert standin.status_code == 201, standin.text  # noqa: S101
        model = client.post(
            "/api/settings/models",
            json={
                "name": "E2E Stand-in Model",
                "provider_id": standin.json()["id"],
                "model": "vendor-max",
            },
        )
        assert model.status_code == 201, model.text  # noqa: S101
        assigned = client.put(
            "/api/settings/assignments/writing.continuation",
            json={"profile_id": model.json()["id"]},
        )
        assert assigned.status_code == 200, assigned.text  # noqa: S101


def install_empty(stack: Stack) -> Stack:
    """Install an empty instance on ``stack``: reset, setup, delete setup novel.

    The user row is what makes the instance installed; the setup novel is
    deleted straight after so the test seeds exactly the population it asserts
    on.
    """
    require_unattached("install_empty")
    stack.reset_database()
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return stack


BARE_STACK_ENV: dict[str, str] = {
    "NARRE_ALLOW_FAKE": "",
    "NARRE_EMBEDDING_PROVIDER": "",
    "NARRE_LLM_PROVIDER": "",
}
"""The provider-less environment a bare E2E stack runs with."""


def bare_stack_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """The bare environment plus suite-specific extras.

    Extras are merged after the bare keys, so a suite can add its own face
    (settings points the update check off) without losing the provider-less
    contract.
    """
    return {**BARE_STACK_ENV, **(env or {})}


def acquire_bare_stack(
    capability: str, *, database: str, env: dict[str, str] | None = None
) -> Stack:
    """Acquire ``capability``'s bare stack: no AI configuration at all.

    No fake switch, no LLM provider, no embedding provider. A distinct
    environment makes ``acquire_stack`` hand the one API port over instead of
    reusing the configured stack, so only one stack is alive at a time. An
    attached instance cannot serve this face: the container brought its own
    environment and was already spawned with it, so a bare instance cannot be
    produced there.
    """
    if ATTACH:
        pytest.skip("a bare instance needs a spawned stack")
    return acquire_stack(
        capability,
        database=database,
        seed_user=False,
        env=bare_stack_env(env),
    )


def session_model_dir(tmp_path_factory: pytest.TempPathFactory, *, prefix: str) -> Path:
    """One stable model directory per test run, under ``prefix``.

    The API process reads ``NARRE_MODEL_DIR`` from the environment it was
    spawned with, so a path that moved per test could not reach a stack the
    cache keeps alive. A calling fixture empties and recreates it around a
    stack acquisition when the download needs a guaranteed ``absent`` start.
    """
    return tmp_path_factory.mktemp(prefix)


@contextmanager
def staged_catalog_vendor(
    tmp_path_factory: pytest.TempPathFactory, *, prefix: str
) -> Generator[FilesVendor]:
    """Serve the pinned test-catalog files from one Hub-shaped files vendor.

    ``stage_catalog_repos`` copies every test-catalog entry's committed asset
    tree under its repo path into the session mirror, and the vendor's bare
    origin is what ``NARRE_EMBEDDING_MODEL_SOURCE`` names. The yielded
    ``FilesVendor`` keeps its request log and switches for per-test assertions;
    the caller owns the session scope that tears it down with the process.
    """
    root = tmp_path_factory.mktemp(prefix)
    stage_catalog_repos(root)
    with files_vendor(root) as vendor:
        yield vendor
