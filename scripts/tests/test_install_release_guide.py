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


def test_compose_install_downloads_the_release_asset_and_verifies_the_digest() -> None:
    section = _flat(_section("The compose installation"))
    assert "GitHub Release" in section
    assert f"release's `{COMPOSE}` asset" in section
    assert "from the repository root" not in section
    assert "pins" in section and "digest" in section
    assert "attached" in section
    assert "NARRE_IMAGE" in section and "override" in section
    assert "release notes since v0.6.2" in section
    assert LATEST not in section
    _ordered(
        section,
        f"docker compose -f {COMPOSE} pull",
        f"docker compose -f {COMPOSE} up -d",
        VERIFY_IMAGE,
        VERIFY_DIGEST,
    )
    assert "RepoDigests" in section


def test_compose_upgrade_takes_a_backup_then_replaces_the_release_asset() -> None:
    section = _flat(_section("Upgrading"))
    assert f"new release's `{COMPOSE}` asset" in section
    assert "previous release's" in section and "[Rolling back](#rolling-back)" in section
    assert "reverse-proxy.md" in section
    assert "[LAN settings](#trusted-lan-access)" in section or "LAN" in section
    assert "pre-upgrade dump" in section and "[backup](#backups)" in section
    assert "daily copy" in section
    assert LATEST not in section
    _ordered(
        section,
        "Take a [backup](#backups) first",
        f"docker compose -f {COMPOSE} pull",
        f"docker compose -f {COMPOSE} up -d",
        VERIFY_IMAGE,
        VERIFY_DIGEST,
    )
    assert "RepoDigests" in section


def test_rollback_requires_a_database_compatible_with_the_previous_release() -> None:
    section = _flat(_section("Rolling back"))
    assert "previous release's" in section and COMPOSE in section
    assert "digest" in section and "@sha256:" in section
    assert "docker-compose.previous.yml" in section
    without_migration, migrated = section.split("If the upgrade migrated the schema", 1)
    assert "did not migrate the schema" in without_migration
    assert "existing database" in without_migration
    assert "docker compose -f docker-compose.previous.yml pull" in without_migration
    assert "docker compose -f docker-compose.previous.yml up -d" in without_migration
    assert "[Restoring](#restoring)" in migrated
    assert "pre-upgrade" in migrated and "before starting the older image" in migrated
    assert "backups" in migrated and "[daily copy](#daily-copy)" in migrated
    _ordered(
        migrated,
        "[Restoring](#restoring)",
        "docker compose -f docker-compose.previous.yml up -d",
    )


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
