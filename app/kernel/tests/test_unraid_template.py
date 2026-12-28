"""The Unraid template is a shipped artefact, so it is pinned like one.

Unraid's Community Applications templates are XML forms, and nothing checks them
at runtime: a renamed variable or an unmasked secret is discovered by a user
whose container cannot reach its database, or by whoever opens the template and
reads the password field. The names below are written out on purpose — they are
the published contract (`docs/user/install.md`), not an import of the code that
happens to agree with itself.
"""

import re
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import yaml  # pyright: ignore[reportMissingTypeStubs]

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "deploy/unraid/narrare.xml"
COMPOSE = ROOT / "docker-compose.release.yml"
ENV_EXAMPLE = ROOT / ".env.example"

VARIABLES = frozenset(
    {
        "NARRE_DB_HOST",
        "NARRE_DB_NAME",
        "NARRE_DB_USER",
        "NARRE_DB_PASSWORD",
        "NARRE_DB_PORT",
        "NARRE_DB_SSLMODE",
        "NARRE_REQUIRE_UNPRIVILEGED_RUNTIME",
        "NARRE_SECRET_KEY",
        "NARRE_INTERCHANGE_ROOT",
        "NARRE_ALLOWED_ORIGINS",
        "NARRE_EMBEDDING_PROVIDER",
        "NARRE_EMBEDDING_BASE_URL",
        "NARRE_EMBEDDING_MODEL",
        "NARRE_EMBEDDING_API_KEY",
        "NARRE_EMBEDDING_DIMENSIONS",
        "NARRE_EMBEDDING_BATCH_SIZE",
        "NARRE_LLM_PROVIDER",
        "NARRE_LLM_BASE_URL",
        "NARRE_LLM_MODEL",
        "NARRE_LLM_API_KEY",
    }
)


def _root() -> ElementTree.Element:
    # The template is a file in this repository, not untrusted input.
    return ElementTree.parse(TEMPLATE).getroot()  # noqa: S314


def _configs() -> dict[str, ElementTree.Element]:
    return {element.get("Target", ""): element for element in _root().iter("Config")}


def _compose_env() -> dict[str, str]:
    compose: Any = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    return compose["services"]["app"]["environment"]


def _compose_services_env() -> dict[str, dict[str, str]]:
    compose: Any = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    return {name: service.get("environment") or {} for name, service in compose["services"].items()}


def test_the_template_asks_for_every_variable_the_image_reads() -> None:
    missing = sorted(VARIABLES - set(_configs()))
    assert missing == [], f"the template does not ask for {missing}"


def test_the_allowed_origins_field_is_visible_and_required_for_unraid() -> None:
    """Unraid's WebUI is a LAN origin; a blank allowlist would refuse every write.

    The field has no derived default: the operator enters the exact WebUI origin
    they browse, on a new install and again on upgrade.
    """
    origins = _configs()["NARRE_ALLOWED_ORIGINS"]
    description = origins.get("Description") or ""
    assert origins.get("Display") == "always"
    assert origins.get("Required") == "true"
    assert origins.get("Default") == ""
    assert origins.get("Mask") == "false"
    assert "comma-separated" in description
    assert "scheme://host[:port]" in description
    assert "exact" in description
    assert "WebUI" in description
    assert "upgrade" in description


def test_the_database_port_defaults_to_the_image_default() -> None:
    assert _configs()["NARRE_DB_PORT"].get("Default") == "5432"


def test_secrets_are_masked() -> None:
    """The keys and the database password are the values that must not show."""
    configs = _configs()
    for name in (
        "NARRE_SECRET_KEY",
        "NARRE_DB_PASSWORD",
        "NARRE_EMBEDDING_API_KEY",
        "NARRE_LLM_API_KEY",
    ):
        assert configs[name].get("Mask") == "true", f"{name} is visible in the template"
    assert "NARRE_MIGRATION_DATABASE_URL" not in configs


def test_the_shipped_artifacts_never_set_the_switch() -> None:
    for service, environment in _compose_services_env().items():
        assert "NARRE_ALLOW_FAKE" not in environment, f"compose service {service} sets the switch"
    assert "NARRE_ALLOW_FAKE" not in TEMPLATE.read_text(encoding="utf-8")
    active_example = ENV_EXAMPLE.read_text(encoding="utf-8").split("# Development")[0]
    assert "NARRE_ALLOW_FAKE" not in active_example
    active_provider_lines = [
        line.strip()
        for line in active_example.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    for line in active_provider_lines:
        assert not re.match(r"NARRE_(?:LLM|EMBEDDING)_PROVIDER=fake\b", line), line


def test_the_shipped_artifacts_forward_both_providers_without_a_default() -> None:
    compose = _compose_env()
    assert compose["NARRE_EMBEDDING_PROVIDER"] == "${NARRE_EMBEDDING_PROVIDER:-}"
    assert compose["NARRE_LLM_PROVIDER"] == "${NARRE_LLM_PROVIDER:-}"
    assert "NARRE_EMBEDDING_BATCH_SIZE" in compose  # the batching PR's passthrough stays
    configs = _configs()
    llm, embedding = configs["NARRE_LLM_PROVIDER"], configs["NARRE_EMBEDDING_PROVIDER"]
    assert llm.get("Required") == "false" and llm.get("Default") == ""
    assert embedding.get("Required") == "false" and embedding.get("Default") == ""


def test_the_secret_key_is_required_and_explains_itself() -> None:
    """Without it the app refuses to store provider keys, so the field says how to make one."""
    secret = _configs()["NARRE_SECRET_KEY"]
    assert secret.get("Required") == "true"
    assert "Fernet.generate_key" in (secret.text or "") + (secret.get("Description") or "")


def test_backups_are_a_writable_mounted_path() -> None:
    backups = _configs()["/backups"]
    assert backups.get("Mode") == "rw"
    assert backups.get("Default", "").startswith("/mnt/user/")


def test_the_model_directory_is_a_named_volume_and_a_path_field() -> None:
    """The models volume rides beside the backups one: same shape, not required.

    The image ships empty — the download in the settings screen fills the
    directory — so a missing host folder must not refuse the container start.
    """
    compose: Any = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert "models:/var/lib/narrare/models" in compose["services"]["app"]["volumes"]
    assert "models" in compose["volumes"]
    models = _configs()["/var/lib/narrare/models"]
    assert (models.get("Type"), models.get("Required")) == ("Path", "false")


def test_the_archives_volume_and_root_are_shipped_and_pinned() -> None:
    """The named archives volume carries server-side path interchange, and the
    template's Archives path plus NARRE_INTERCHANGE_ROOT point at it."""
    compose: Any = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert "archives:/archives" in compose["services"]["app"]["volumes"]
    assert "archives" in compose["volumes"]
    assert compose["services"]["app"]["environment"]["NARRE_INTERCHANGE_ROOT"] == (
        "${NARRE_INTERCHANGE_ROOT-/archives}"
    )
    configs = _configs()
    archives = configs["/archives"]
    assert archives.get("Mode") == "rw"
    assert archives.get("Type") == "Path"
    assert archives.get("Default", "").startswith("/mnt/user/")
    root = configs["NARRE_INTERCHANGE_ROOT"]
    assert root.get("Default") == "/archives"
    assert root.get("Required") == "false"


def test_the_release_compose_declares_the_move_and_the_postgres_19_layout() -> None:
    compose: Any = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    migrate = compose["services"]["migrate"]
    app = compose["services"]["app"]
    assert "pgdata:/legacy-pgdata:ro" in migrate["volumes"]
    assert migrate["environment"]["NARRE_LEGACY_PGDATA"] == "/legacy-pgdata"
    assert migrate["environment"]["NARRE_NEW_INSTALLATION"] == "${NARRE_NEW_INSTALLATION:-}"
    assert "NARRE_MIGRATION_VERIFY" not in migrate["environment"]
    assert "NARRE_MIGRATION_VERIFY" not in app["environment"]
    assert "NARRE_MIGRATION_DATABASE_URL" not in app["environment"]
    assert "archives:/archives" in app["volumes"]
    assert compose["services"]["postgres"]["volumes"] == ["pgdata19:/var/lib/postgresql"]
    assert compose["services"]["postgres"]["user"] == "999:999"


def test_the_container_reaches_a_host_endpoint_by_name() -> None:
    """The host-gateway mapping is the deploy half of the settings hint.

    An embedding or chat model served on the host is reachable from inside
    the container as ``host.docker.internal`` — on Linux the name resolves
    only when the runtime maps it to the host's gateway address, where
    ``127.0.0.1`` would be the container itself. Both shipped install paths
    carry the mapping, so the endpoint form's hint
    (``http://host.docker.internal:<port>/v1``) holds on every install.
    """
    compose: Any = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert compose["services"]["app"]["extra_hosts"] == ["host.docker.internal:host-gateway"]
    extra_params = _root().findtext("ExtraParams") or ""
    assert "--add-host=host.docker.internal:host-gateway" in extra_params


def test_the_container_is_the_published_image_and_not_privileged() -> None:
    root = _root()
    image = root.findtext("Repository")
    assert image == "ghcr.io/jmerifjkriwe/narrare:latest"
    assert image == image.lower()
    assert root.findtext("Privileged") == "false"


def test_the_secret_key_description_names_the_published_image() -> None:
    """The copy-paste command is an image reference too, and must resolve on GHCR."""
    description = _configs()["NARRE_SECRET_KEY"].get("Description") or ""
    image = "ghcr.io/jmerifjkriwe/narrare:latest"
    assert image in description


def test_release_compose_publishes_only_the_app_on_loopback_by_default() -> None:
    """An unset or empty bind address must never expose owner access to the LAN."""
    compose: Any = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    services = compose["services"]
    assert services["app"]["ports"] == ["${NARRE_BIND_IP:-127.0.0.1}:${NARRE_PORT:-8000}:8000"]
    assert not services["postgres"].get("ports")


def test_the_compose_default_image_is_the_published_one() -> None:
    compose: Any = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    image = compose["services"]["app"]["image"]
    assert image == "${NARRE_IMAGE:-ghcr.io/jmerifjkriwe/narrare:latest}"


def test_the_compose_forwards_every_openai_compatible_embedding_setting() -> None:
    """A dropped or mistyped forward silently strands a configured model.

    The model and the key default to empty on purpose: a real value in the
    compose file would be a secret in git, and an empty model is what the
    boundary's own validation refuses when ``openai-compatible`` is chosen.
    """
    compose: Any = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    environment = compose["services"]["app"]["environment"]
    assert environment["NARRE_EMBEDDING_BASE_URL"] == (
        "${NARRE_EMBEDDING_BASE_URL:-https://api.openai.com/v1}"
    )
    assert environment["NARRE_EMBEDDING_MODEL"] == "${NARRE_EMBEDDING_MODEL:-}"
    assert environment["NARRE_EMBEDDING_API_KEY"] == "${NARRE_EMBEDDING_API_KEY:-}"
    assert environment["NARRE_EMBEDDING_DIMENSIONS"] == "${NARRE_EMBEDDING_DIMENSIONS:-}"
    assert environment["NARRE_EMBEDDING_BATCH_SIZE"] == "${NARRE_EMBEDDING_BATCH_SIZE:-16}"


def test_the_compose_forwards_every_environment_chat_model_setting() -> None:
    """The environment tier is the path to an http-only LAN model.

    A dropped forward leaves ``NARRE_LLM_PROVIDER`` empty no matter what the
    install wrote, so the endpoint would never serve. The provider, model and
    key default to empty: an install that names none starts unconfigured.
    """
    compose: Any = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    environment = compose["services"]["app"]["environment"]
    assert environment["NARRE_LLM_PROVIDER"] == "${NARRE_LLM_PROVIDER:-}"
    assert environment["NARRE_LLM_BASE_URL"] == "${NARRE_LLM_BASE_URL:-https://api.openai.com/v1}"
    assert environment["NARRE_LLM_MODEL"] == "${NARRE_LLM_MODEL:-}"
    assert environment["NARRE_LLM_API_KEY"] == "${NARRE_LLM_API_KEY:-}"


def test_the_overview_names_the_prerequisite() -> None:
    """The one sentence read before installing: the database is not included."""
    overview = _root().findtext("Overview") or ""
    assert "CREATE EXTENSION vector" in overview
    assert "no database" in overview


def _compose() -> Any:
    import yaml  # pyright: ignore[reportMissingTypeStubs]

    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def test_release_compose_requires_postgres_credentials_without_shared_defaults() -> None:
    """No default password may ship in the release compose file."""
    raw = COMPOSE.read_text(encoding="utf-8")
    services = _compose()["services"]
    postgres = services["postgres"]["environment"]
    assert postgres["POSTGRES_USER"] == "${POSTGRES_USER:?set POSTGRES_USER in .env}"
    assert postgres["POSTGRES_PASSWORD"] == "${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}"
    assert postgres["POSTGRES_DB"] == "${NARRE_DB_NAME:-narrare}"
    healthcheck = " ".join(services["postgres"]["healthcheck"]["test"])
    assert "POSTGRES_USER" in healthcheck
    assert "NARRE_DB_USER:-narrare}" not in raw
    for required in (
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "NARRE_DB_PASSWORD",
        "NARRE_MIGRATION_DATABASE_URL",
        "NARRE_SECRET_KEY",
    ):
        assert f"{required}:-" not in raw


def test_release_compose_has_a_one_shot_migrate_service_and_start_order() -> None:
    services = _compose()["services"]
    app = services["app"]
    migrate = services["migrate"]
    postgres = services["postgres"]
    assert migrate["image"] == app["image"]
    assert migrate["restart"] == "no"
    assert "app.kernel.db.migrate" in " ".join(str(part) for part in migrate["command"])
    assert migrate["depends_on"] == {"postgres": {"condition": "service_healthy"}}
    assert postgres["healthcheck"]["test"]
    assert app["depends_on"] == {
        "postgres": {"condition": "service_healthy"},
        "migrate": {"condition": "service_completed_successfully"},
    }
    env = migrate["environment"]
    assert env["NARRE_MIGRATION_DATABASE_URL"].startswith("${NARRE_MIGRATION_DATABASE_URL:?")
    assert env["NARRE_DB_USER"] == "${NARRE_DB_USER:-narrare_app}"
    assert env["NARRE_DB_PASSWORD"].startswith("${NARRE_DB_PASSWORD:?")
    assert env["NARRE_DB_HOST"] == "postgres"
    assert env["NARRE_DB_PORT"] == "5432"
    assert env["NARRE_DB_NAME"] == "${NARRE_DB_NAME:-narrare}"
    assert "NARRE_FORMER_DB_USER" in env
    assert "NARRE_DB_USER" in migrate["environment"]


def test_release_compose_app_has_only_runtime_credentials() -> None:
    app = _compose()["services"]["app"]
    env = app["environment"]
    assert "NARRE_MIGRATION_DATABASE_URL" not in env
    assert env["NARRE_DB_USER"] == "${NARRE_DB_USER:-narrare_app}"
    assert env["NARRE_DB_PASSWORD"].startswith("${NARRE_DB_PASSWORD:?")
    assert env["NARRE_REQUIRE_UNPRIVILEGED_RUNTIME"] == "1"
    assert env["NARRE_SECRET_KEY"].startswith("${NARRE_SECRET_KEY:?")
    assert "NARRE_DB_SSLMODE" in env
    # Healthcheck stays the image's own interpreter; the image carries no curl.
    assert app["healthcheck"]["test"][0] == "CMD"


def test_unraid_template_carries_runtime_credentials_only() -> None:
    configs = _configs()
    assert configs["NARRE_DB_USER"].get("Default") == "narrare_app"
    assert configs["NARRE_DB_PASSWORD"].get("Required") == "true"
    assert configs["NARRE_DB_PASSWORD"].get("Default") == ""
    raw = TEMPLATE.read_text(encoding="utf-8")
    for migration_only in ("NARRE_MIGRATION_DATABASE_URL", "NARRE_FORMER_DB_USER"):
        assert migration_only not in configs, f"{migration_only} reaches the long-lived app"
        assert migration_only not in raw, f"{migration_only} is named in the app template"


def test_unraid_docs_keep_the_privileged_url_in_a_migration_only_env_file() -> None:
    install = (ROOT / "docs/user/install.md").read_text(encoding="utf-8")
    unraid = install.partition("## Unraid")[2].partition("## Upgrading")[0]
    assert "/mnt/user/appdata/narrare/migrate.env" in unraid
    assert "migration-only" in unraid.lower()
    assert "docker run --rm --env-file /mnt/user/appdata/narrare/migrate.env" in unraid
    assert "never the privileged migration URL" in unraid
    assert "mode 600" in unraid


def test_container_smoke_runs_migrate_before_app_and_probes_runtime_denials() -> None:
    action = (ROOT / ".github/actions/container-smoke/action.yml").read_text(encoding="utf-8")
    assert "app.kernel.db.migrate" in action
    assert action.index("app.kernel.db.migrate") < action.index("docker run -d --name smoke-app")
    assert "docker exec smoke-pg pg_isready" in action
    for statement in (
        "CREATE TABLE",
        "CREATE EXTENSION",
        "CREATE ROLE",
        "CREATE DATABASE",
        "has_schema_privilege",
    ):
        assert statement in action
    assert "narrare_app" in action
    assert "-e NARRE_DB_PASSWORD=" not in action
    assert "-e NARRE_SECRET_KEY=" not in action
    assert "--env-file" in action
