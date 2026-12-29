"""Coverage is whole: tooling is measured, test modules are not."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _sonar_exclusions() -> list[str]:
    text = (ROOT / "sonar-project.properties").read_text(encoding="utf-8")
    block = text.split("sonar.exclusions=\\", 1)[1].split("\n\n", 1)[0]
    entries = (
        line.strip().removesuffix("\\").removesuffix(",").strip() for line in block.splitlines()
    )
    return [entry for entry in entries if entry]


def test_tooling_is_in_sonar_scope() -> None:
    exclusions = _sonar_exclusions()
    assert "scripts/**" not in exclusions
    assert {"scripts/tests/**", "scripts/local/**"} <= set(exclusions)


def test_test_modules_are_not_coverage_source() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    omit = config["tool"]["coverage"]["report"]["omit"]
    assert "**/tests/**" in omit
    assert "**/test_*.py" in omit


def test_production_scripts_are_not_named_like_test_modules() -> None:
    """`**/test_*.py` is omitted from coverage; production tooling must not match it."""
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "scripts").rglob("test_*.py")
        if "tests" not in path.relative_to(ROOT).parts
    ]
    assert offenders == []


def test_pyright_typechecks_the_tooling_scripts() -> None:
    """`just typecheck` is the standing gate, so its pyright include must
    reach the tooling scripts — an explicit per-task `pyright <file>` is not
    a gate."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    include = config["tool"]["pyright"]["include"]
    assert "app" in include
    assert "scripts" in include


def test_beside_source_test_files_are_not_sonar_main_code() -> None:
    exclusions = _sonar_exclusions()
    assert "app/**/test_*.py" in exclusions
    assert "**/conftest.py" in exclusions


def test_test_scaffolding_is_not_coverage_source() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    omit = config["tool"]["coverage"]["report"]["omit"]
    assert "**/conftest.py" in omit


def test_no_codecov_upload_and_sonar_artifact_stays() -> None:
    workflow = (ROOT / ".github/workflows/_test.yml").read_text(encoding="utf-8")
    assert "codecov/codecov-action" not in workflow
    assert "CODECOV_TOKEN" not in workflow
    assert "name: Upload coverage.xml artifact" in workflow
    assert not (ROOT / "codecov.yml").exists()
