"""One chat app stack, attached to the image or spawned for local PR runs.

The non-fixture ``DATABASE`` lives in ``helpers.py``; fixtures here import
it from there.
"""

from collections.abc import Iterator  # noqa: TC003

import pytest

from app.capabilities.chat.e2e.helpers import DATABASE, install_instance
from app.kernel.testing.stack import ATTACH, Stack, acquire_stack


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    """Attach seeds only the local user; spawn starts an uninstalled clean stack."""
    running = acquire_stack("chat", database=DATABASE, seed_user=ATTACH)
    yield running


@pytest.fixture(scope="module")
def installed(stack: Stack) -> Stack:
    """Give both modes an installed instance without resetting an attached image."""
    if ATTACH:
        return stack
    install_instance(stack)
    return stack
