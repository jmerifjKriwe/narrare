"""Shared installed-instance seam for capability E2E suites.

Capability E2E suites each carried their own copy of the API client factory,
the setup/cleanup adapters around ``seed.py`` and the installed-fixture body.
The helpers here own the shared plumbing: the client factory, the adapters and
``install_empty``, which each suite's ``installed`` wrapper calls. Each capability
keeps its database name, its stack fixture and its own capability-specific
helpers. This module imports no capability and reads no stack URL except
``API_URL``.
"""

from typing import Any

import httpx

from app.kernel.testing.seed import SETUP_ANSWERS
from app.kernel.testing.seed import complete_setup as _complete_setup
from app.kernel.testing.seed import delete_novel as _delete_novel
from app.kernel.testing.stack import API_URL, Stack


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


def install_empty(stack: Stack) -> Stack:
    """Install an empty instance on ``stack``: reset, setup, delete setup novel.

    The user row is what makes the instance installed; the setup novel is
    deleted straight after so the test seeds exactly the population it asserts
    on.
    """
    stack.reset_database()
    result = complete_setup()
    delete_novel(str(result["novel_id"]))
    return stack
