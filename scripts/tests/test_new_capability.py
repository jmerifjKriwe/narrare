"""The scaffolder derives its languages from the registry, not from filenames.

``new_capability`` writes one catalog per language the generator's ``locales()``
returns. A central catalog the registry does not list is the tree
``registry_locales`` refuses, so the scaffolder stops naming it instead of
scaffolding a language the registry never declared.
"""

import json
import re
import sys
from typing import TYPE_CHECKING

import pytest

from scripts import new_capability

if TYPE_CHECKING:
    from pathlib import Path


def _root(tmp_path: Path) -> Path:
    """A repo root whose registry lists en, de and fr, plus an unregistered it."""
    i18n = tmp_path / "i18n"
    i18n.mkdir()
    for code in ("en", "de", "fr"):
        (i18n / f"{code}.json").write_text("{}", encoding="utf-8")
    (i18n / "it.json").write_text("{}", encoding="utf-8")
    registry = i18n / "registry" / "locales.json"
    registry.parent.mkdir()
    registry.write_text(json.dumps({"locales": ["de", "en", "fr"]}) + "\n", encoding="utf-8")
    return tmp_path


def _consistent_root(tmp_path: Path, declared: tuple[str, ...] = ("en", "de", "fr")) -> Path:
    """A repo root whose registry and central catalogs agree.

    ``declared`` is the registry's order; the source language is not
    necessarily first, so a test can tell `locales()` order from registry order.
    """
    i18n = tmp_path / "i18n"
    i18n.mkdir()
    for code in declared:
        (i18n / f"{code}.json").write_text("{}", encoding="utf-8")
    registry = i18n / "registry" / "locales.json"
    registry.parent.mkdir()
    registry.write_text(json.dumps({"locales": list(declared)}) + "\n", encoding="utf-8")
    return tmp_path


def test_scaffolder_writes_one_catalog_per_registry_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _consistent_root(tmp_path)
    registry = json.loads((root / "i18n" / "registry" / "locales.json").read_text(encoding="utf-8"))
    declared: list[str] = registry["locales"]
    monkeypatch.chdir(root)
    monkeypatch.setattr(sys, "argv", ["new_capability", "notes"])

    new_capability.main()

    catalog_dir = root / "app" / "capabilities" / "notes" / "web" / "i18n"
    assert {path.stem for path in catalog_dir.glob("*.json")} == set(declared)
    # `main()` prints the languages it wrote in `locales()` order — the source
    # language first, then the registry's declared order. This fixture declares
    # the source first, so the two orders coincide and the assertion can read
    # the expected value from the registry file.
    out = capsys.readouterr().out
    printed = next(line for line in out.splitlines() if line.startswith("next: translate"))
    assert printed == f"next: translate web/i18n/{{{', '.join(declared)}}}.json, then"


def test_scaffolder_prints_the_source_language_first_not_the_registry_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`locales()` puts the source language first, whatever the registry order.

    The registry names German first; the printed list must still lead with the
    source's English, so the assertion fails if `main()` prints the registry's
    own order.
    """
    root = _consistent_root(tmp_path, declared=("de", "en", "fr"))
    monkeypatch.chdir(root)
    monkeypatch.setattr(sys, "argv", ["new_capability", "notes"])

    new_capability.main()

    out = capsys.readouterr().out
    printed = next(line for line in out.splitlines() if line.startswith("next: translate"))
    assert printed == "next: translate web/i18n/{en, de, fr}.json, then"


def test_scaffolder_generates_guarded_reset_and_minted_database_fixtures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _consistent_root(tmp_path)
    monkeypatch.chdir(root)
    monkeypatch.setattr(sys, "argv", ["new_capability", "notes"])

    new_capability.main()

    integration = (root / "app" / "capabilities" / "notes" / "tests" / "conftest.py").read_text(
        encoding="utf-8"
    )
    e2e = (root / "app" / "capabilities" / "notes" / "e2e" / "conftest.py").read_text(
        encoding="utf-8"
    )
    assert "reset_tables()" in integration
    assert "TRUNCATE" not in integration
    # The scaffolded schema depends on the repo-root conftest's schema_owner
    # and resets through rebuild_schema: without the owner the reset fails
    # closed with SchemaOwnerNotLoaded (T2), like every other suite.
    assert "schema_owner: None" in integration
    assert "rebuild_schema(DATABASE)" in integration
    assert "reset_schema" not in integration
    assert "test_database(" in e2e
    assert "database=DATABASE" in e2e
    assert 'database="narrare_v2_notes_e2e"' not in e2e
    compile(integration, "tests/conftest.py", "exec")
    compile(e2e, "e2e/conftest.py", "exec")


def test_scaffolder_keeps_generated_database_prefix_within_the_name_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _consistent_root(tmp_path)
    monkeypatch.chdir(root)
    long_names = ("a" * 18 + "x" * 14, "a" * 18 + "y" * 14)
    prefixes: list[str] = []
    for name in long_names:
        monkeypatch.setattr(sys, "argv", ["new_capability", name])
        new_capability.main()
        e2e = (root / "app" / "capabilities" / name / "e2e" / "conftest.py").read_text(
            encoding="utf-8"
        )
        match = re.search(r'DATABASE = test_database\("([^"]+)"\)', e2e)
        assert match is not None
        prefix = match.group(1)
        assert len((prefix + "_" + "0" * 16).encode("utf-8")) <= 63
        prefixes.append(prefix)
    assert len(set(prefixes)) == 2

    monkeypatch.setattr(sys, "argv", ["new_capability", "notes"])
    new_capability.main()
    notes_e2e = (root / "app" / "capabilities" / "notes" / "e2e" / "conftest.py").read_text(
        encoding="utf-8"
    )
    assert 'test_database("narrare_v2_notes_e2e")' in notes_e2e


def test_scaffolder_uses_the_registry_not_the_filenames(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _root(tmp_path)
    monkeypatch.chdir(root)
    monkeypatch.setattr(sys, "argv", ["new_capability", "notes"])

    # At base the scaffolder globbed i18n/*.json and wrote an it catalog. The
    # registry names three languages, so the tree the generator refuses stops
    # it here, naming the registry and the catalog it does not list; no
    # catalog is written for the unregistered language.
    message = "central catalogs the registry does not list: ['i18n/it.json']"
    with pytest.raises(SystemExit, match=re.escape(message)):
        new_capability.main()

    # The refusal comes before the first mkdir, so a retry on the fixed tree
    # starts clean: the half-created capability folder must not stand.
    assert not (root / "app" / "capabilities" / "notes").exists()
