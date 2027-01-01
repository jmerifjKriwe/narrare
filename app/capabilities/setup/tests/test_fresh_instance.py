"""The setup E2E reset must reject attached and unregistered targets before I/O."""

import inspect
import os

import pytest

from app.capabilities.setup.e2e import conftest
from app.kernel.db import testsupport
from app.kernel.testing.ownership import (
    INTERCEPT_PREAMBLE,
    run_child,
    sentinel_rows,
)
from app.kernel.testing.ownership import unregistered_scratch_db as unregistered_scratch_db
from app.kernel.testing.stack import Stack


@pytest.mark.parametrize(
    ("name", "attached"),
    [
        ("sentinel_attached_0123456789abcdef", True),
        ("unregistered_scratch_0123456789abcdef", False),
        ("unregistered_scratch_12345678", False),
    ],
    ids=["attach", "shaped-unregistered", "malformed"],
)
def test_fresh_instance_refuses_before_database_io(name: str, attached: bool) -> None:
    server = "postgresql+asyncpg://sentinel:sentinel@sentinel.invalid:9"
    env = {
        **os.environ,
        "NARRE_TEST_DATABASE_URL": server,
        "NARRE_DATABASE_URL": f"{server}/{name}",
    }
    env.pop("NARRE_TEST_DB_PORT", None)
    if attached:
        env["NARRE_E2E_ATTACH"] = "http://sentinel.invalid:9"
    else:
        env.pop("NARRE_E2E_ATTACH", None)
    run_child(
        INTERCEPT_PREAMBLE
        + """
import inspect, os
from app.capabilities.setup.e2e import conftest
from app.kernel.db import testsupport
from app.kernel.testing.stack import Stack

name = os.environ["NARRE_DATABASE_URL"].rsplit("/", 1)[1]
if testsupport.attached():
    testsupport._NAMES["sentinel_local"] = name
    testsupport._MINTED[name] = "sentinel_local"
    testsupport._RUN_DATABASES.append(name)

class ApiStub:
    def poll(self):
        return None

stack = Stack(environment={"NARRE_DATABASE_URL": testsupport.url_for(name)},
              api=ApiStub(), web=None, database=name, seed_user=False)
try:
    inspect.unwrap(conftest.fresh_instance)(stack)
except testsupport.DestructiveTestDatabaseRefused as error:
    if testsupport.attached():
        assert "fresh_instance" in str(error), error
else:
    raise AssertionError("fresh_instance did not refuse")
assert attempts == [], attempts
""",
        env,
    )


async def test_fresh_instance_preserves_unregistered_scratch(unregistered_scratch_db: str) -> None:
    name = unregistered_scratch_db

    class ApiStub:
        def poll(self) -> None:
            return None

    stack = Stack(
        environment={"NARRE_DATABASE_URL": testsupport.url_for(name)},
        api=ApiStub(),  # pyright: ignore[reportArgumentType]
        web=None,
        database=name,
        seed_user=False,
    )
    with pytest.raises(testsupport.DestructiveTestDatabaseRefused, match=r"not minted|refused"):
        inspect.unwrap(conftest.fresh_instance)(stack)
    assert await sentinel_rows(name) == [("keep",)]
