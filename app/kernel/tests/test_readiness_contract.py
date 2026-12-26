"""Static contracts for the readiness probe: Compose, Dockerfile and CI gate."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast

import yaml  # pyright: ignore[reportMissingTypeStubs]

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = ROOT / "docker-compose.release.yml"
DOCKERFILE = ROOT / "Dockerfile"
GATES = ROOT / ".github" / "workflows" / "_container-gates.yml"


def _yaml(path: Path) -> dict[str, Any]:
    data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{path.name} is not a mapping"
    return cast("dict[str, Any]", data)


def _seconds(value: str) -> float:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)s", value.strip())
    assert match is not None, f"not a duration: {value!r}"
    return float(match.group(1))


def test_compose_app_healthcheck_probes_ready_within_the_probe_timeout() -> None:
    compose = _yaml(COMPOSE)
    app = compose["services"]["app"]
    healthcheck = app["healthcheck"]
    command = " ".join(str(part) for part in healthcheck["test"])

    assert re.findall(r"https?://[^'\"]+", command) == ["http://127.0.0.1:8000/api/ready"]
    timeouts = re.findall(r"urlopen\([^)]*timeout=(\d+(?:\.\d+)?)", command)
    assert len(timeouts) == 1, command
    assert 0 < float(timeouts[0]) < _seconds(str(healthcheck["timeout"]))

    assert healthcheck["interval"] == "10s"
    assert healthcheck["timeout"] == "5s"
    assert healthcheck["retries"] == 6
    assert healthcheck["start_period"] == "60s"
    assert app["restart"] == "unless-stopped"


def test_dockerfile_keeps_the_probe_in_compose_and_drops_the_stale_comment() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    instructions = [
        line.strip().upper()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert not any(line.startswith("HEALTHCHECK") for line in instructions)

    lowered = text.lower()
    assert "no route proves the database" not in lowered
    assert "/api/ready" in text
    assert "/api/health" in text
    assert "compose" in lowered


def test_compose_starts_postgres_then_migrate_then_app_with_runtime_only_credentials() -> None:
    compose = _yaml(COMPOSE)
    services = compose["services"]
    app = services["app"]
    migrate = services["migrate"]
    assert "NARRE_MIGRATION_DATABASE_URL" not in app["environment"]
    assert app["environment"]["NARRE_DB_USER"] == "${NARRE_DB_USER:-narrare_app}"
    assert app["environment"]["NARRE_REQUIRE_UNPRIVILEGED_RUNTIME"] == "1"
    assert app["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert app["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert migrate["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert migrate["command"] == [".venv/bin/python", "-m", "app.kernel.db.migrate"]
    assert "NARRE_MIGRATION_DATABASE_URL" in migrate["environment"]
    assert migrate["environment"]["NARRE_DB_USER"] == "${NARRE_DB_USER:-narrare_app}"


def test_container_gate_proves_a_database_outage_without_restarting_the_app() -> None:
    jobs = _yaml(GATES)["jobs"]
    assert "container-readiness" in jobs
    steps = jobs["container-readiness"]["steps"]
    runs = {str(step.get("name", "")): str(step.get("run", "")) for step in steps}
    combined = "\n".join(runs.values())

    assert "docker pause readiness-pg" in combined
    assert "docker unpause readiness-pg" in combined
    assert re.findall(r"docker pause\s+(\S+)", combined) == ["readiness-pg"]
    assert "docker stop readiness-app" not in combined
    assert "{{.State.StartedAt}}" in combined
    assert "{{.RestartCount}}" in combined
    assert "/api/health" in combined
    assert "/api/ready" in combined
    assert '{"status":"not ready"}' in combined
    assert "503" in combined
    assert "docker rm -f readiness-app readiness-pg" in combined
    assert "docker network rm readiness" in combined
    assert "NARRE_ALLOW_FAKE" not in combined
    assert "NARRE_LLM_PROVIDER" not in combined
    assert "NARRE_EMBEDDING_PROVIDER" not in combined
    assert "NARRE_MIGRATION_DATABASE_URL" in combined
    assert "NARRE_DB_USER=narrare_app" in combined
    assert "NARRE_REQUIRE_UNPRIVILEGED_RUNTIME=1" in combined
    assert "-m app.kernel.db.migrate" in combined
    assert combined.index("app.kernel.db.migrate") < combined.index(
        "docker run -d --name readiness-app"
    )
    assert combined.index("pg_isready") < combined.index("app.kernel.db.migrate")
    assert "umask 077" in combined
    assert "-e NARRE_DB_PASSWORD=" not in combined
    assert "-e NARRE_MIGRATION_DATABASE_URL=" not in combined
    assert "-e NARRE_SECRET_KEY=" not in combined
    assert "--env-file" in combined

    start = next(
        text for text in runs.values() if "docker run -d --name readiness-app" in text
    ).replace("\\\n", " ")
    app_run = next(
        line for line in start.splitlines() if "docker run -d --name readiness-app" in line
    )
    assert "--restart unless-stopped" in app_run
    assert '--env-file "$work/app.env"' in app_run
    assert "NARRE_UPDATE_CHECK_URL=off" in combined
    assert "NARRE_MIGRATION_DATABASE_URL" not in app_run
    app_env = re.search(
        r'cat > "\$work/app\.env" <<EOF\n(.*?)\n\s*EOF\n',
        next(text for text in runs.values() if 'cat > "$work/app.env"' in text),
        re.DOTALL,
    )
    assert app_env is not None
    assert "NARRE_MIGRATION_DATABASE_URL" not in app_env.group(1)
    assert "NARRE_DB_USER=narrare_app" in app_env.group(1)

    cleanup = next(step for step in steps if step.get("name") == "Clean up")
    assert cleanup.get("if") == "always()"
    cleanup_run = str(cleanup.get("run", ""))
    assert "readiness-migrate" in cleanup_run
    assert 'rm -rf "$work"' in cleanup_run
