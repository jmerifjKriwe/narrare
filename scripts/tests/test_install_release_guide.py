"""The install guide pins releases by digest and tells the user how to roll back.

```docs/user/install.md``` is the contract for a user's upgrade and recovery path:
the Compose install downloads the release's ```docker-compose.release.yml``` asset
whose default pins that release's digest (with ```NARRE_IMAGE``` still the override),
upgrade verifies the new digest after pulling, rollback restores the pre-upgrade
backup when the schema migrated, and the single-container examples use the
release digest instead of the moving ```:latest``` tag. These checks read the
guide's own sections so a drift in wording or structure turns red here.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "docs/user/install.md"
COMPOSE = "docker-compose.release.yml"
LATEST = "ghcr.io/jmerifjkriwe/narrare:latest"
DIGEST_IMAGE = "ghcr.io/jmerifjkriwe/narrare@sha256:"
VERIFY_IMAGE = "docker compose -f docker-compose.release.yml images -q app"
VERIFY_DIGEST = "docker image inspect --format"


def _text() -> str:
    assert INSTALL.is_file(), f"{INSTALL} is missing"
    return INSTALL.read_text(encoding="utf-8")


def _section(heading: str) -> str:
    text = _text()
    match = re.search(rf"^## {re.escape(heading)}\n", text, re.MULTILINE)
    assert match is not None, f"missing section: ## {heading}"
    rest = text[match.end() :]
    following = re.search(r"^## ", rest, re.MULTILINE)
    return rest[: following.start()] if following else rest


def _flat(text: str) -> str:
    return " ".join(text.split())


def _ordered(text: str, *steps: str) -> None:
    for step in steps:
        before, found, text = text.partition(step)
        assert found, f"missing or out-of-order step: {step}"
        del before


def _bash_blocks(text: str) -> list[str]:
    return re.findall(r"^```bash\n(.*?)^```", text, re.MULTILINE | re.DOTALL)


def test_compose_install_downloads_the_release_asset_and_verifies_the_digest() -> None:
    section = _flat(_section("The compose installation"))
    assert "GitHub Release" in section
    assert f"release's `{COMPOSE}` asset" in section
    assert "from the repository root" not in section
    assert "pins" in section and "digest" in section
    assert "attached" in section
    assert LATEST not in section


def test_new_install_pins_and_checks_the_digest_after_one_shot_declaration() -> None:
    text = _section("New installation")
    section = _flat(text)
    assert "NARRE_IMAGE" in section and "override" in section
    assert "release notes since v0.6.2" in section
    assert LATEST not in section
    before_removal, removal, after_removal = text.partition("Then remove")
    assert removal
    start = f"docker compose -f {COMPOSE} up -d"
    first_commands = "\n".join(_bash_blocks(before_removal)).splitlines()
    later_commands = "\n".join(_bash_blocks(after_removal)).splitlines()
    assert first_commands.count(start) == later_commands.count(start) == 1
    _ordered(
        before_removal,
        f"NARRE_IMAGE={DIGEST_IMAGE}",
        "Initialise once",
    )
    _ordered(
        "\n".join(first_commands),
        f"docker compose -f {COMPOSE} pull",
        start,
        f"docker compose -f {COMPOSE} ps -a migrate app",
    )
    assert "migrate must have exited successfully" in _flat(before_removal).replace("`", "")
    assert "app must be running" in _flat(before_removal).replace("`", "")
    assert "`NARRE_NEW_INSTALLATION=true`" in _flat(after_removal).split("```bash", 1)[0]
    _ordered(
        "\n".join(later_commands),
        start,
        VERIFY_IMAGE,
        VERIFY_DIGEST,
        "RepoDigests",
    )
    _ordered(section, "NARRE_NEW_INSTALLATION=true", "Initialise once")


def test_readme_quick_start_uses_the_canonical_installation() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    quickstart = readme.split("## Quick start", 1)[1].split("\n## ", 1)[0]
    assert "https://github.com/jmerifjKriwe/narrare/releases" in quickstart
    assert COMPOSE in quickstart
    assert "(docs/user/install.md#the-compose-installation)" in quickstart
    assert "(docs/user/install.md#new-installation)" in quickstart
    assert "up -d" not in quickstart and LATEST not in quickstart
    assert "(docs/user/install.md#moving-an-existing-installation-from-postgresql-17)" in quickstart


def test_compose_upgrade_takes_a_backup_preserves_previous_digest_and_checks_target() -> None:
    section = _flat(_section("Upgrading"))
    assert f"new release's `{COMPOSE}` asset" in section
    assert "previous release's" in section and "[Rolling back](#rolling-back)" in section
    assert "reverse-proxy.md" in section and "LAN" in section
    assert "pre-upgrade dump" in section and "[backup](#backups)" in section
    assert "daily copy" in section
    assert LATEST not in section
    _ordered(
        section,
        "must not overwrite its compose file here",
        "(#moving-an-existing-installation-from-postgresql-17)",
        "Take a [backup](#backups) first",
        "docker inspect --format",
        "RepoDigests",
        "previous-image",
        f"new release's `{COMPOSE}` asset",
        "remove `NARRE_IMAGE`",
        "config --format json",
        ".services.app.image",
        ".services.migrate.image",
        ".volumes[.source].name",
        r'"${compose[@]}" pull',
        r'"${compose[@]}" up -d',
        r'"${compose[@]}" images -q app',
        VERIFY_DIGEST,
    )


def test_rollback_requires_a_database_compatible_with_the_previous_release() -> None:
    section = _flat(_section("Rolling back"))
    assert section.startswith("Rollback is only for compatible PostgreSQL 19 releases")
    assert "previous release's" in section and COMPOSE in section
    assert "digest" in section and "@sha256:" in section
    assert "docker-compose.previous.yml" in section
    assert "never start the PostgreSQL 17 compose file" in section
    _ordered(
        section,
        "did not migrate the schema",
        "existing database",
        "If the upgrade migrated the schema",
        "[Restoring](#restoring)",
        "stop after the confirmed database rename",
        "skip the normal restore startup",
        "previous-image",
        "export NARRE_IMAGE=",
        "config --format json",
        ".services.app.image",
        ".services.migrate.image",
        ".volumes[.source].name",
        r'"${compose[@]}" pull',
        r'"${compose[@]}" run --rm --no-deps migrate',
        r'"${compose[@]}" up -d',
    )
    assert "pre-upgrade" in section and "may migrate and start the restored database" in section
    assert "backups" in section and "[daily copy](#daily-copy)" in section


def test_restore_hands_schema_rollback_off_before_migration_or_app_start() -> None:
    restore = _section("Restoring")
    stopped, handoff, ordinary = restore.partition("### Start after an ordinary restore")
    assert handoff
    _ordered(
        _flat(stopped),
        "ALTER DATABASE narrare RENAME",
        "stop here for rollback",
        "leave the app stopped",
        "[Rolling back](#rolling-back)",
    )
    promotion_commands = "\n".join(_bash_blocks(stopped))
    assert not re.search(r"\brun\b[^;\n]*\bmigrate\b", promotion_commands)
    assert re.findall(r"^.*\bup -d\b.*$", promotion_commands, re.MULTILINE) == [
        "dc up -d --wait --no-recreate postgres"
    ]
    _ordered("\n".join(_bash_blocks(ordinary)), "run --rm --no-deps migrate", "up -d --no-deps app")


def test_single_container_examples_use_the_release_digest() -> None:
    own_database = _flat(_section("Your own database"))
    assert DIGEST_IMAGE in own_database
    assert LATEST not in own_database
    assert "release" in own_database and "digest" in own_database

    upgrading = _flat(_section("Upgrading"))
    assert "recreated, not restarted" in upgrading
    assert upgrading.count(DIGEST_IMAGE) >= 2, "pull and run must both name the digest"
    assert f"docker pull {DIGEST_IMAGE}" in upgrading
    assert LATEST not in upgrading


def test_no_install_path_promotes_the_moving_latest_tag() -> None:
    text = _text()
    assert LATEST not in text
    assert DIGEST_IMAGE in text
    for obsolete in (
        "upgrade_postgres_17_to_19.sh",
        "awaits its decision",
        "changed after its dump",
    ):
        assert obsolete not in text
