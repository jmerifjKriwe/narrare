"""The database connection, wherever its parts come from.

The container's whole configuration is six variables, and most of them are
forgiven: a user who already runs a Postgres types host, name and user into a
template, not a URL with a percent-encoded password. Precedence is one-way
(`NARRE_DATABASE_URL` wins), the assembled URL is built by SQLAlchemy's own URL
type so no password has to be escaped by hand, and the source of the connection
is a line an operator can read in the log.
"""

from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from app.kernel.db.url import (
    DatabaseConfigurationError,
    MigrationConfigurationError,
    resolve,
    resolve_dev_migration_url,
    resolve_migration_url,
)

PARTS = {
    "NARRE_DB_HOST": "postgres",
    "NARRE_DB_NAME": "narrare",
    "NARRE_DB_USER": "narrare",
}


def test_a_given_url_wins_over_the_parts() -> None:
    config = resolve(
        {
            "NARRE_DATABASE_URL": "postgresql+asyncpg://u:p@elsewhere:5432/other",
            **PARTS,
        }
    )
    assert config.url.database == "other"
    assert config.url.host == "elsewhere"
    assert config.source == "NARRE_DATABASE_URL"


def test_the_parts_compose_a_url() -> None:
    config = resolve(PARTS)
    assert config.url.drivername == "postgresql+asyncpg"
    assert (config.url.host, config.url.port, config.url.database) == (
        "postgres",
        5432,
        "narrare",
    )
    assert config.source == "NARRE_DB_* → narrare@postgres:5432/narrare"


def test_a_password_survives_the_url_encoding() -> None:
    """`@`, `:` and `#` in a password are what a hand-written URL loses first."""
    config = resolve({**PARTS, "NARRE_DB_PASSWORD": "p@ss:w/rd#1"})
    rendered = config.url.render_as_string(hide_password=False)
    assert make_url(rendered).password == "p@ss:w/rd#1"


def test_the_source_never_carries_the_password() -> None:
    config = resolve({**PARTS, "NARRE_DB_PASSWORD": "p@ss:w/rd#1"})
    assert "rd#1" not in config.source


def test_an_ipv6_host_is_bracketed() -> None:
    config = resolve({**PARTS, "NARRE_DB_HOST": "fe80::1"})
    assert "[fe80::1]" in config.url.render_as_string(hide_password=False)


def test_no_password_is_a_connection_without_one() -> None:
    """Trust authentication is a legitimate server; the URL must not invent a blank."""
    config = resolve(PARTS)
    assert config.url.password is None


def test_an_incomplete_set_is_refused_by_name() -> None:
    with pytest.raises(DatabaseConfigurationError) as refused:
        resolve({"NARRE_DB_HOST": "postgres", "NARRE_DB_NAME": "narrare"})
    assert "NARRE_DB_USER" in str(refused.value)


def test_every_missing_variable_is_named() -> None:
    """A refusal that names the first one sends the operator round the loop twice."""
    with pytest.raises(DatabaseConfigurationError) as refused:
        resolve({"NARRE_DB_HOST": "postgres"})
    assert "NARRE_DB_NAME" in str(refused.value)
    assert "NARRE_DB_USER" in str(refused.value)


def test_a_port_outside_the_range_is_refused() -> None:
    with pytest.raises(DatabaseConfigurationError) as refused:
        resolve({**PARTS, "NARRE_DB_PORT": "70000"})
    assert "NARRE_DB_PORT" in str(refused.value)


def test_an_empty_value_counts_as_unset() -> None:
    """A template that renders an unset field as an empty string must not become a host."""
    with pytest.raises(DatabaseConfigurationError) as refused:
        resolve({**PARTS, "NARRE_DB_HOST": ""})
    assert "NARRE_DB_HOST" in str(refused.value)


def test_nothing_configured_falls_back_to_the_development_database() -> None:
    config = resolve({})
    assert config.url.database == "narrare_v2_dev"
    assert config.source == "default (localhost dev)"


def test_a_dev_db_port_moves_the_default_connection() -> None:
    config = resolve({"NARRE_DEV_DB_PORT": "5442"})
    assert config.url.port == 5442
    assert config.url.database == "narrare_v2_dev"


def test_the_dev_db_port_falls_back_when_db_port_is_unset() -> None:
    config = resolve({**PARTS, "NARRE_DEV_DB_PORT": "5442"})
    assert config.url.port == 5442


def test_narre_db_port_wins_over_the_dev_db_port() -> None:
    config = resolve({**PARTS, "NARRE_DB_PORT": "5499", "NARRE_DEV_DB_PORT": "5442"})
    assert config.url.port == 5499


def test_a_port_that_is_not_a_number_is_refused_by_name() -> None:
    with pytest.raises(DatabaseConfigurationError) as refused:
        resolve({**PARTS, "NARRE_DB_PORT": "5432x"})
    assert "NARRE_DB_PORT" in str(refused.value)


def test_an_unknown_sslmode_is_refused_by_name() -> None:
    with pytest.raises(DatabaseConfigurationError) as refused:
        resolve({**PARTS, "NARRE_DB_SSLMODE": "sometimes"})
    assert "NARRE_DB_SSLMODE" in str(refused.value)


def test_the_sslmode_reaches_asyncpg_as_its_own_parameter() -> None:
    config = resolve({**PARTS, "NARRE_DB_SSLMODE": "require"})
    assert config.url.query["ssl"] == "require"


def test_a_dev_db_port_that_is_not_a_number_is_refused_by_name() -> None:
    with pytest.raises(DatabaseConfigurationError) as refused:
        resolve({"NARRE_DEV_DB_PORT": "5442x"})
    assert "NARRE_DEV_DB_PORT" in str(refused.value)


def test_a_dev_db_port_outside_the_range_is_refused() -> None:
    with pytest.raises(DatabaseConfigurationError) as refused:
        resolve({"NARRE_DEV_DB_PORT": "70000"})
    assert "NARRE_DEV_DB_PORT" in str(refused.value)


def test_the_url_wins_over_the_dev_db_port() -> None:
    config = resolve(
        {
            "NARRE_DATABASE_URL": "postgresql+asyncpg://u:p@elsewhere:5432/other",
            "NARRE_DEV_DB_PORT": "5442",
        }
    )
    assert config.url.port == 5432


def test_the_url_wins_even_when_the_dev_db_port_is_invalid() -> None:
    """A given URL returns before the dev port is parsed, so it cannot refuse."""
    config = resolve(
        {
            # A port that is neither the default 5432 nor the invalid dev port
            # below: only the URL can be where 6543 comes from.
            "NARRE_DATABASE_URL": "postgresql+asyncpg://u:p@elsewhere:6543/other",
            "NARRE_DEV_DB_PORT": "not-a-port",
        }
    )
    assert config.url.port == 6543
    assert config.source == "NARRE_DATABASE_URL"


def test_a_migration_url_is_required_and_never_falls_back_to_the_runtime_url() -> None:
    """NARRE_MIGRATION_DATABASE_URL has no fallback: the runtime URL is never privileged."""
    with pytest.raises(MigrationConfigurationError) as refused:
        resolve_migration_url({"NARRE_DATABASE_URL": "postgresql+asyncpg://u:p@h:5432/db"})
    assert "NARRE_MIGRATION_DATABASE_URL" in str(refused.value)
    assert "fallback" in str(refused.value).lower()
    assert "p@" not in str(refused.value)


def test_a_blank_migration_url_counts_as_missing() -> None:
    with pytest.raises(MigrationConfigurationError) as refused:
        resolve_migration_url({"NARRE_MIGRATION_DATABASE_URL": "   "})
    assert "NARRE_MIGRATION_DATABASE_URL" in str(refused.value)


def test_a_migration_url_without_a_database_is_refused_without_echoing_it() -> None:
    with pytest.raises(MigrationConfigurationError) as refused:
        resolve_migration_url(
            {"NARRE_MIGRATION_DATABASE_URL": "postgresql+asyncpg://u:secret@h:5432"}
        )
    message = str(refused.value)
    assert "NARRE_MIGRATION_DATABASE_URL" in message
    assert "names no database" in message
    assert "secret" not in message


def test_a_migration_url_without_a_privileged_role_is_refused() -> None:
    with pytest.raises(MigrationConfigurationError) as refused:
        resolve_migration_url({"NARRE_MIGRATION_DATABASE_URL": "postgresql+asyncpg://h:5432/db"})
    message = str(refused.value)
    assert "NARRE_MIGRATION_DATABASE_URL" in message
    assert "names no privileged role" in message


def test_a_migration_url_is_parsed_as_an_asyncpg_url() -> None:
    url = resolve_migration_url(
        {"NARRE_MIGRATION_DATABASE_URL": "postgresql+asyncpg://u:p@h:5432/db"}
    )
    assert (url.drivername, url.username, url.database) == (
        "postgresql+asyncpg",
        "u",
        "db",
    )


def test_a_migration_url_with_an_unsupported_driver_is_refused_without_echoing_it() -> None:
    with pytest.raises(MigrationConfigurationError) as refused:
        resolve_migration_url({"NARRE_MIGRATION_DATABASE_URL": "sqlite:///secret-password.db"})
    message = str(refused.value)
    assert "NARRE_MIGRATION_DATABASE_URL" in message
    assert "secret-password" not in message


def test_an_unparseable_migration_url_is_refused_without_echoing_it() -> None:
    with pytest.raises(MigrationConfigurationError) as refused:
        resolve_migration_url({"NARRE_MIGRATION_DATABASE_URL": "not a url with secret"})
    message = str(refused.value)
    assert "NARRE_MIGRATION_DATABASE_URL" in message
    assert "secret" not in message


def test_dev_migration_url_respects_an_explicit_migration_url() -> None:
    explicit = "postgresql+asyncpg://owner:secret@remote:5432/books"
    assert (
        resolve_dev_migration_url(
            {
                "NARRE_MIGRATION_DATABASE_URL": explicit,
                "NARRE_DATABASE_URL": "postgresql+asyncpg://runtime:pw@elsewhere:5432/other",
                "NARRE_DB_USER": "narrare_app",
            }
        )
        == explicit
    )


def test_dev_migration_url_derives_dev_owner_independently_of_runtime_settings() -> None:
    rendered = resolve_dev_migration_url(
        {
            "NARRE_DATABASE_URL": "postgresql+asyncpg://runtime:pw@elsewhere:5432/other",
            "NARRE_DB_HOST": "remote",
            "NARRE_DB_NAME": "books",
            "NARRE_DB_USER": "narrare_app",
            "NARRE_DB_PASSWORD": "runtime-password",
        }
    )
    url = make_url(rendered)
    assert (url.username, url.password, url.host, url.port, url.database) == (
        "narrare",
        "narrare",
        "localhost",
        5432,
        "narrare_v2_dev",
    )


def test_dev_migration_url_honours_the_dev_port_knob() -> None:
    url = make_url(resolve_dev_migration_url({"NARRE_DEV_DB_PORT": "5442"}))
    assert url.port == 5442


def test_just_db_init_uses_the_developer_owner_independent_of_runtime_settings() -> None:
    justfile = (Path(__file__).resolve().parents[4] / "justfile").read_text(encoding="utf-8")
    recipe = justfile.partition("db-init:")[2].partition("\n\n")[0]
    assert "resolve_dev_migration_url" in recipe
    assert "session import DATABASE_URL" not in recipe
    assert "NARRE_MIGRATION_DATABASE_URL=" in recipe
    assert "app.kernel.db.migrate" in recipe
