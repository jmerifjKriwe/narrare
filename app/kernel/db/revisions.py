"""Migration revisions and extensions, split out of migrate.py: the
read side (which revision is head, which extensions a server must offer)
and model registration. migrate.py re-exports these names; bootstrap.py
and catalog.py import them from here.
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import create_async_engine

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

logger = logging.getLogger(__name__)


ALEMBIC_INI = Path(__file__).resolve().parents[3] / "alembic.ini"

# Postgres SQLSTATE for undefined_table — the version table of a database
# that has never been migrated.
UNDEFINED_TABLE = "42P01"

REQUIRED_EXTENSIONS: tuple[str, ...] = ("vector", "pg_trgm", "unaccent")
"""Every table's DDL assumes these: vector for the embedding columns, pg_trgm for
the trigram index over ``search_text``, unaccent for the query side's folding."""

PG19_UPGRADE_MARKER_PREFIX = "narrare-pg19-upgrade "

REQUIRED_SERVER_MAJOR = 19
MAX_SERVER_MAJOR = 19

# Postgres SQLSTATE for insufficient_privilege — the extension pre-step's
# one tolerable failure, because there the platform owns the step (D7).
INSUFFICIENT_PRIVILEGE = "42501"

# Postgres SQLSTATE for duplicate_catalog — a leftover scratch database the
# pre-drop could not remove is in the CREATE's way.
DUPLICATE_CATALOG = "42P04"


class MigrationRefused(RuntimeError):  # noqa: N818  the name is the task interface
    """The migration history cannot be read or applied as asked."""


@dataclass
class MigrationOutcome:
    """What one ``prepare_database`` run did, for the caller's log line."""

    from_revision: str | None
    to_revision: str
    bootstrapped: bool
    backup: Path | None


def default_config() -> Config:
    """The repo's alembic.ini; the URL arrives via NARRE_DATABASE_URL in env.py."""
    return Config(str(ALEMBIC_INI))


def supports_server(version_num: int) -> bool:
    """Whether a PostgreSQL `server_version_num` is this release's one server."""
    return REQUIRED_SERVER_MAJOR * 10000 <= version_num < (MAX_SERVER_MAJOR + 1) * 10000


def server_refusal(version_num: int) -> str:
    """The refusal naming the supported server and the guide for an older one."""
    major = version_num // 10000
    return (
        f"the server runs PostgreSQL {major} (server_version_num {version_num}); this release "
        f"runs on PostgreSQL {REQUIRED_SERVER_MAJOR} only, as server_version_num "
        f"{REQUIRED_SERVER_MAJOR * 10000} up to but excluding "
        f"{(MAX_SERVER_MAJOR + 1) * 10000}. Moving an older server is described under "
        '"Moving your own server to PostgreSQL 19" in docs/user/install.md.'
    )


async def ensure_extensions(database_url: str) -> None:
    """Create the extensions every table's DDL assumes; idempotent.

    A separate pre-step, not DDL inside a revision: on a hosted database the
    app user may not be allowed to create extensions, and there the platform
    owns that step (design D7). It lives in this module, not in ``init.py``:
    ``prepare_database`` runs it before anything else, and ``init.py``
    imports this module — the other direction would be the cycle.

    The catalog is consulted first: a server that cannot offer an extension is
    refused with its name, because the driver's own error for that case is a
    bare ``CREATE EXTENSION`` failure an operator has to decode. A server that
    offers them but forbids creating them stays the privilege refusal below.
    """
    engine = create_async_engine(database_url)
    async with engine.begin() as connection:
        offered = {
            name
            for (name,) in await connection.execute(
                text("SELECT name FROM pg_available_extensions WHERE name IN :names").bindparams(
                    bindparam("names", expanding=True)
                ),
                {"names": list(REQUIRED_EXTENSIONS)},
            )
        }
        if missing := missing_extensions(offered):
            raise MigrationRefused(extension_refusal(missing))
        for extension in REQUIRED_EXTENSIONS:
            # nosemgrep
            await connection.execute(text(f"CREATE EXTENSION IF NOT EXISTS {extension}"))
    await engine.dispose()


def missing_extensions(available: Collection[str]) -> list[str]:
    """The required extensions this server does not offer, in schema order."""
    return [extension for extension in REQUIRED_EXTENSIONS if extension not in available]


def extension_refusal(missing: Sequence[str]) -> str:
    """The one sentence an operator reads when the server cannot serve the schema."""
    names = ", ".join(f"'{name}'" for name in missing)
    noun = "extension" if len(missing) == 1 else "extensions"
    return (
        f"the database cannot provide the {noun} Narrare's schema needs: {names}"
        " — use a server that ships"
        f" {'it' if noun == 'extension' else 'them'} (the pgvector/pgvector image,"
        f" or the distribution's contrib package), or have the platform create"
        f" {'it' if noun == 'extension' else 'them'}"
    )


def head_revision(config: Config | None = None) -> str:
    """The one head of the migration history.

    Two heads mean someone committed a branch instead of extending the
    history; zero mean no revisions exist. Both refuse: an upgrade that
    guesses which line to follow is how a database ends up half-migrated.
    """
    heads = ScriptDirectory.from_config(config or default_config()).get_heads()
    if len(heads) != 1:
        raise MigrationRefused(
            f"expected exactly one head revision, found {len(heads)}: {', '.join(heads)}"
        )
    return heads[0]


def baseline_revision(config: Config | None = None) -> str:
    """The history's root: the one revision with no down_revision.

    The bootstrap's comparison target (design D4): a database that never had
    a history matches the schema the *baseline* replayed — not head's
    models, which later revisions may already have moved past.
    """
    roots = [
        revision.revision
        for revision in ScriptDirectory.from_config(config or default_config()).walk_revisions()
        if revision.down_revision is None
    ]
    if len(roots) != 1:
        raise MigrationRefused(f"expected exactly one baseline revision, found {len(roots)}")
    return roots[0]


def register_models() -> None:
    """Import every module that registers tables on the shared ``Base``.

    The kernel model modules first, then each capability's models
    module via the generated registry (the kernel may not name a
    capability). Capability models modules are imported for their
    registration side effect and must stay import-free at top level — a
    module that imports capability code on import drags it into every
    schema comparison and reset (issue #497). The imports exist for their
    registration side effect: the
    metadata ``diff_against_models`` compares against is the full table set
    only once every registering module has been imported, and which modules
    a process imported for other reasons is not a fact a schema comparison
    may lean on. A capability without tables has no models module, and only
    that absence is swallowed — a ModuleNotFoundError raised *inside* an
    existing models module is a real defect and surfaces.
    """
    from importlib import import_module

    from app.generated.capabilities import CAPABILITIES
    from app.kernel.contracts import models as contracts_models
    from app.kernel.embeddings import models as embeddings_models
    from app.kernel.jobs import models as jobs_models
    from app.kernel.llm import models as llm_models
    from app.kernel.prompts import models as prompts_models

    del contracts_models, embeddings_models, jobs_models, llm_models, prompts_models

    for capability in CAPABILITIES:
        models_module = f"app.capabilities.{capability.id}.models"
        try:
            # nosemgrep
            import_module(models_module)
        except ModuleNotFoundError as exc:
            if exc.name != models_module:
                raise
