"""Where the database connection comes from, and in which order.

Two sources, one precedence: ``NARRE_DATABASE_URL`` when it is set, otherwise the
parts (``NARRE_DB_HOST``, ``NARRE_DB_NAME``, ``NARRE_DB_USER`` and their
optional companions), otherwise the development database. A container template
asks for host, name, user and password — not for a URL, where a password with
``@``, ``:`` or ``#`` has to be escaped by hand and fails in a way nobody can
read. The parts are assembled through SQLAlchemy's :class:`URL`, which does that
escaping itself; nothing here builds a DSN by concatenation.

The resolution reads the environment once, at import of :mod:`app.kernel.db.session`,
so a test sets its variables before the app is imported, as it always has.
"""

from dataclasses import dataclass
from os import environ
from typing import TYPE_CHECKING

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

if TYPE_CHECKING:
    from collections.abc import Mapping

DRIVERNAME = "postgresql+asyncpg"
"""The one dialect: asyncpg, whichever source the URL came from."""

DEFAULT_URL = "postgresql+asyncpg://narrare:narrare@localhost:5432/narrare_v2_dev"
"""`just dev`'s database; the source line says so instead of pretending."""

DEFAULT_SOURCE = "default (localhost dev)"

DEFAULT_PORT = 5432

SSL_MODES = frozenset({"disable", "allow", "prefer", "require", "verify-ca", "verify-full"})
"""What asyncpg accepts as ``ssl``, checked here so a typo fails at startup."""

_REQUIRED = ("host", "name", "user")
"""The parts a database cannot be reached without; the rest have defaults."""

_OPTIONAL = ("port", "password", "sslmode")


class DatabaseConfigurationError(RuntimeError):
    """The parts cannot be completed; the message names every missing variable."""


class MigrationConfigurationError(RuntimeError):
    """The privileged migration connection or runtime role configuration is unusable."""


MIGRATION_URL_ENV = "NARRE_MIGRATION_DATABASE_URL"
"""The privileged connection variable: read only by the migration command."""


@dataclass(frozen=True)
class DatabaseConfig:
    """One resolved connection and a line saying where it came from."""

    url: URL
    source: str


def _variable(name: str) -> str:
    return f"NARRE_DB_{name.upper()}"


def _value(env: Mapping[str, str], name: str) -> str:
    """A part's value, with the whitespace a template leaves behind removed.

    Empty means unset, so a template that renders an unused field as ``""``
    cannot become a host or a database name.
    """
    return (env.get(_variable(name)) or "").strip()


def _port(raw: str, variable: str) -> int:
    try:
        port = int(raw)
    except ValueError:
        raise DatabaseConfigurationError(f"{variable} is not a port number: {raw!r}") from None
    if not 1 <= port <= 65535:
        raise DatabaseConfigurationError(f"{variable} must be between 1 and 65535, not {port}")
    return port


def _dev_port(source: Mapping[str, str]) -> int | None:
    # Dev-only port override for parallel checkouts; validated below.
    raw = (source.get("NARRE_DEV_DB_PORT") or "").strip()
    if not raw:
        return None
    return _port(raw, "NARRE_DEV_DB_PORT")


def _read_parts(source: Mapping[str, str]) -> dict[str, str]:
    parts = {name: _value(source, name) for name in (*_REQUIRED, *_OPTIONAL)}
    password = source.get("NARRE_DB_PASSWORD") or ""
    # Whitespace-only reads as unset, like every other part: a template that
    # renders an unused field as spaces must not become a password. Anything
    # else is taken verbatim — a password may contain spaces, and trimming one
    # would hide the difference between a typo and the real secret.
    parts["password"] = password if password.strip() else ""
    return parts


def _build_url(parts: Mapping[str, str], port: int) -> URL:
    query: dict[str, str] = {}
    if parts["sslmode"]:
        if parts["sslmode"] not in SSL_MODES:
            raise DatabaseConfigurationError(
                f"NARRE_DB_SSLMODE is not one of {', '.join(sorted(SSL_MODES))}:"
                f" {parts['sslmode']!r}"
            )
        query["ssl"] = parts["sslmode"]

    return URL.create(
        DRIVERNAME,
        username=parts["user"],
        password=parts["password"] or None,
        host=parts["host"],
        port=port,
        database=parts["name"],
        query=query,
    )


def resolve_dev_migration_url(env: Mapping[str, str] | None = None) -> str:
    """The privileged URL `just db-init` uses for the bundled dev server.

    An explicit `NARRE_MIGRATION_DATABASE_URL` is returned unchanged. Otherwise
    the URL is derived from the development compose file's owner credentials
    (`narrare:narrare@localhost:5432/narrare_v2_dev`, honouring only
    `NARRE_DEV_DB_PORT`) — never from the runtime `NARRE_DATABASE_URL` or
    `NARRE_DB_*` settings, which may name a remote server or the unprivileged
    runtime role.
    """
    source = environ if env is None else env
    given = (source.get(MIGRATION_URL_ENV) or "").strip()
    if given:
        return given
    port = _dev_port(source) or DEFAULT_PORT
    base = make_url(DEFAULT_URL)
    return base.set(port=port).render_as_string(hide_password=False)


def resolve_migration_url(env: Mapping[str, str] | None = None) -> URL:
    """The privileged migration connection; there is no fallback to the runtime URL.

    Only ``python -m app.kernel.db.migrate`` (and tests/development recipes
    that set it explicitly) call this. A missing or blank value refuses by
    variable name instead of quietly promoting ``NARRE_DATABASE_URL`` or the
    ``NARRE_DB_*`` parts to a privileged connection. The value is never echoed
    in an error, because it may carry a password.
    """
    source = environ if env is None else env
    given = (source.get(MIGRATION_URL_ENV) or "").strip()
    if not given:
        raise MigrationConfigurationError(
            f"{MIGRATION_URL_ENV} is required for the migration command; it has no "
            "fallback to the runtime database URL"
        )
    try:
        url = make_url(given)
    except ArgumentError:
        raise MigrationConfigurationError(
            f"{MIGRATION_URL_ENV} is not a valid SQLAlchemy database URL"
        ) from None
    if url.drivername != DRIVERNAME:
        raise MigrationConfigurationError(f"{MIGRATION_URL_ENV} must use the {DRIVERNAME} driver")
    if not url.database:
        raise MigrationConfigurationError(f"{MIGRATION_URL_ENV} names no database")
    if not url.username:
        raise MigrationConfigurationError(f"{MIGRATION_URL_ENV} names no privileged role")
    return url


def resolve(env: Mapping[str, str] | None = None) -> DatabaseConfig:
    """The effective connection: URL, else the parts, else the development default.

    ``NARRE_DEV_DB_PORT`` is a dev-only convenience for parallel checkouts: a
    full ``NARRE_DATABASE_URL`` wins and keeps its own port; with no URL set,
    the port moves the application connection together with the compose
    mapping.
    """
    source = environ if env is None else env

    given = (source.get("NARRE_DATABASE_URL") or "").strip()
    if given:
        return DatabaseConfig(url=make_url(given), source="NARRE_DATABASE_URL")

    dev_port = _dev_port(source)

    parts = _read_parts(source)

    # Fall back to the dev port when NARRE_DB_PORT is unset, so the single knob
    # keeps the application in step with the compose mapping. Only when another
    # part is present, so a lone NARRE_DEV_DB_PORT still lands on the default
    # branch below instead of being treated as an incomplete parts set.
    required_present = any(parts[name] for name in _REQUIRED)
    if not parts["port"] and dev_port is not None and required_present:
        parts["port"] = str(dev_port)

    if not any(parts.values()):
        # Nothing configured: development default, honouring NARRE_DEV_DB_PORT.
        base = make_url(DEFAULT_URL)
        if dev_port is not None:
            base = base.set(port=dev_port)
        return DatabaseConfig(url=base, source=DEFAULT_SOURCE)

    missing = [_variable(name) for name in _REQUIRED if not parts[name]]
    if missing:
        raise DatabaseConfigurationError(
            f"the database configuration is incomplete: set {', '.join(missing)}"
            " — or set NARRE_DATABASE_URL instead of the parts"
        )

    port = DEFAULT_PORT
    if parts["port"]:
        port = _port(parts["port"], "NARRE_DB_PORT")

    url = _build_url(parts, port)
    return DatabaseConfig(
        url=url,
        # Names the connection, never the secret in it.
        source=f"NARRE_DB_* → {parts['user']}@{parts['host']}:{port}/{parts['name']}",
    )
