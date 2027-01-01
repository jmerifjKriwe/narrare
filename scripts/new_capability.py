#!/usr/bin/env python3
"""Create a capability folder with the two fixtures that are easy to get wrong.

The folder itself is a mkdir. What a new capability reliably gets wrong is its
test databases: the integration suite names its own database for the run
(worktree token plus a per-run token), the E2E suite gets a database of its own
and a module-scoped stack so two suites never hold the same ports. Those two
conftest files are what this writes; the code is yours.
"""

import json
import sys
from hashlib import blake2s
from pathlib import Path

from scripts.generate_capabilities import locales

CAPABILITIES = Path("app/capabilities")

INTEGRATION_FIXTURE = '''"""Fixtures for the {name} suite.

Per-run test database, schema from the models.
"""

import os
from asyncio import run

import pytest

from app.kernel.db.testsupport import test_database, url_for
from app.kernel.testing.db_fixtures import reset_tables

DATABASE = test_database()
os.environ["NARRE_DATABASE_URL"] = url_for(DATABASE)


@pytest.fixture(scope="session", autouse=True)
def schema() -> None:
    from app.kernel.db.init import reset_schema

    run(reset_schema(url_for(DATABASE)))


@pytest.fixture(autouse=True)
async def empty_tables() -> None:
    await reset_tables()
'''

E2E_FIXTURE = '''"""Full stack for the {name} E2E: own database, real API, real web app.

Module scope: the stack must be gone before the next capability's stack binds the
same ports.
"""

from collections.abc import Iterator  # noqa: TC003

import pytest
from app.kernel.db.testsupport import test_database
from app.kernel.testing.stack import run_stack

DATABASE = test_database("{database_prefix}")


@pytest.fixture(scope="module")
def stack() -> Iterator[None]:
    with run_stack(database=DATABASE, seed_user=True):
        yield
'''

FACTS_FILE = """# Facts only (spec §4): every field is read by at least two generated views —
# app/generated/capabilities.py, web/lib/generated/capabilities.ts and
# docs/user/INDEX.md. Behaviour, schemas and prompts never go here.
id: {name}
title: {name}.heading # i18n key; add it to web/i18n/<locale>.json for every catalog
path: /{name}
needs: []
nav: false
"""


_MAX_PREFIX_BYTES = 46
"""test_database adds an underscore and 16 hex characters (63-byte limit)."""


def _e2e_database_prefix(name: str) -> str:
    """The E2E database prefix, unchanged while it fits, bounded by a hash after."""
    full = f"narrare_v2_{name}_e2e"
    if len(full.encode("utf-8")) <= _MAX_PREFIX_BYTES:
        return full
    digest = blake2s(name.encode("utf-8"), digest_size=6).hexdigest()
    stem = name
    while stem and len(f"narrare_v2_{stem}_{digest}_e2e".encode()) > _MAX_PREFIX_BYTES:
        stem = stem[:-1]
    return f"narrare_v2_{stem}_{digest}_e2e"


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: just new-capability <name>")
    name = sys.argv[1].strip().lower()
    if not name.isidentifier():
        raise SystemExit(f"{name!r} is not a valid capability name")

    root = CAPABILITIES / name
    if root.exists():
        raise SystemExit(f"{root} already exists")

    # Read through the generator's own `locales()` before the first mkdir: the
    # set and its order are the ones `just generate` will demand, and a tree
    # the generator refuses must stop the scaffolder before it writes anything —
    # otherwise a retry on the fixed tree meets "already exists".
    catalog_locales = locales(Path("."))

    (root / "tests").mkdir(parents=True)
    (root / "e2e").mkdir()
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "capability.yaml").write_text(FACTS_FILE.format(name=name), encoding="utf-8")
    (root / "tests" / "conftest.py").write_text(
        INTEGRATION_FIXTURE.format(name=name), encoding="utf-8"
    )
    (root / "e2e" / "conftest.py").write_text(
        E2E_FIXTURE.format(name=name, database_prefix=_e2e_database_prefix(name)),
        encoding="utf-8",
    )
    # Every catalog the generator discovers must carry the capability's title:
    # the scaffold writes one file per language the registry declares — with the
    # English label as the placeholder, so the first `just generate` is green
    # and translation is the next edit.
    catalog = {f"{name}.heading": name.replace("_", " ").title()}
    for locale in catalog_locales:
        source = root / "web" / "i18n" / f"{locale}.json"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(
            json.dumps(dict(sorted(catalog.items())), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(f"created {root}")
    print(f"next: translate web/i18n/{{{', '.join(catalog_locales)}}}.json, then")
    print("      `just generate` (the registry must name the new capability before")
    print("      the app boots), router.py (auto-mounted), service.py, schemas.py,")
    print("      a test, an E2E spec")


if __name__ == "__main__":
    main()
