"""Helpers for the shell E2E: the API steps the tests install the instance through.

``DATABASE`` is defined here once; the tests import it and the API helpers
from this module. The helpers drive the same HTTP surface the browser uses —
real API, real Postgres, never a database insert. The install step, its
answers and the shared client come from the kernel's testing fixtures, the
same seams every capability suite uses.
"""

from app.kernel.db import testsupport
from app.kernel.testing.fixtures import api_client as api_client
from app.kernel.testing.fixtures import complete_setup as complete_setup
from app.kernel.testing.fixtures import delete_novel as delete_novel
from app.kernel.testing.seed import SETUP_ANSWERS as SETUP_ANSWERS

DATABASE = testsupport.test_database("narrare_v2_shell_e2e")


def set_locale(locale: str) -> None:
    """The stored language choice, written through the settings PATCH the
    language switcher uses — the shell adopts it at boot."""
    with api_client() as client:
        response = client.patch("/api/settings", json={"locale": locale})
    response.raise_for_status()
