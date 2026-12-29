"""Discover, weigh and partition the Python test suite into measured shards.

Test files come from `pyproject.toml`'s `[tool.pytest.ini_options]`:
`testpaths` roots are walked, directories matching `norecursedirs` patterns
are pruned, and files matching `python_files` are collected. Measured
per-file seconds live in `scripts/test_durations.json`; an unmeasured file is
estimated as its AST test-function count times the measured seconds per test
across the discovered measured files (factor 1 when none), never below one
second. `scripts.e2e_matrix`'s generic greedy-LPT partition balances the
resulting weights. Every failure is a `ValueError`; the CLI prints one
repo-relative file path per line, and a broken spec exits 2 with a stderr line.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.e2e_matrix import (  # noqa: E402  # run by path
    count_test_functions,
    parse_shard_spec,
    partition_spec_files,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

DURATIONS_PATH = ROOT / "scripts" / "test_durations.json"


def _read_pytest_ini(root: Path) -> Mapping[str, object]:
    config_path = root / "pyproject.toml"
    try:
        raw: dict[str, object] = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"cannot read {config_path.as_posix()}: {exc}") from exc
    tool = raw.get("tool")
    if not isinstance(tool, dict):
        raise ValueError(f"{config_path.as_posix()} has no [tool] table")
    pytest_section = cast("Mapping[str, object]", tool).get("pytest")
    if not isinstance(pytest_section, dict):
        raise ValueError(f"{config_path.as_posix()} has no [tool.pytest] table")
    ini_options = cast("Mapping[str, object]", pytest_section).get("ini_options")
    if not isinstance(ini_options, dict):
        raise ValueError(f"{config_path.as_posix()} has no [tool.pytest.ini_options] table")
    return cast("Mapping[str, object]", ini_options)


def _string_list(config: Mapping[str, object], key: str, default: Sequence[str]) -> list[str]:
    value = config.get(key)
    if value is None:
        return list(default)
    if not isinstance(value, list):
        raise ValueError(f"[tool.pytest.ini_options] {key} must be a list of strings")
    values: list[str] = []
    for item in cast("list[object]", value):
        if not isinstance(item, str):
            raise ValueError(f"[tool.pytest.ini_options] {key} must be a list of strings")
        values.append(item)
    return values


def discover_test_files(root: Path = ROOT) -> list[str]:
    """The sorted repo-relative test files pytest would collect under `root`."""
    config = _read_pytest_ini(root)
    testpaths = _string_list(config, "testpaths", ["."])
    norecursedirs = _string_list(config, "norecursedirs", [])
    python_files = _string_list(config, "python_files", ["test_*.py"])
    found: set[str] = set()
    for testpath in testpaths:
        base = root / testpath
        if not base.is_dir():
            continue
        for directory, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(
                name
                for name in dirnames
                if not any(fnmatch.fnmatch(name, pattern) for pattern in norecursedirs)
            )
            for filename in filenames:
                if not any(fnmatch.fnmatch(filename, pattern) for pattern in python_files):
                    continue
                path = Path(directory) / filename
                try:
                    relative = path.relative_to(root).as_posix()
                except ValueError:
                    continue
                found.add(relative)
    return sorted(found)


def load_durations(path: Path = DURATIONS_PATH) -> dict[str, int]:
    """Load measured per-file seconds; a missing file or empty files is {}."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ValueError(f"cannot read measured durations {path.as_posix()}: {exc}") from exc
    try:
        raw_payload: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"measured durations {path.as_posix()} is not valid JSON: {exc}") from exc
    if not isinstance(raw_payload, dict):
        raise ValueError(f"measured durations {path.as_posix()} must be an object")
    raw_files: object = cast("Mapping[str, object]", raw_payload).get("files")
    if not isinstance(raw_files, dict):
        raise ValueError(f"measured durations {path.as_posix()} must carry a files object")
    weights_by_file: dict[str, int] = {}
    for key, value in cast("Mapping[object, object]", raw_files).items():
        if not isinstance(key, str) or not key:
            raise ValueError(f"measured durations {path.as_posix()} has a non-string file key")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(
                f"measured durations {path.as_posix()} expected positive integer seconds "
                f"for {key}, got {value!r}"
            )
        weights_by_file[key] = value
    return weights_by_file


def weights(
    files: Sequence[str],
    durations: Mapping[str, int],
    *,
    root: Path = ROOT,
) -> dict[str, int]:
    """Measured seconds per file, or a test-count estimate for an unmeasured one.

    The estimate factor is the measured seconds divided by the test-function
    count over the discovered files that have a duration; when that sum is
    zero (or no discovered file is measured) the bare count is used. Every
    estimated weight is at least one second.
    """
    measured_seconds = 0
    measured_tests = 0
    for relative in files:
        if relative in durations:
            measured_seconds += durations[relative]
            measured_tests += count_test_functions(root / relative)
    factor = (
        measured_seconds / measured_tests if measured_seconds > 0 and measured_tests > 0 else 1.0
    )
    file_weights: dict[str, int] = {}
    for relative in files:
        if relative in durations:
            file_weights[relative] = durations[relative]
        else:
            count = count_test_functions(root / relative)
            file_weights[relative] = max(1, round(count * factor))
    return file_weights


def select_files(
    shard_spec: str,
    files: Sequence[str] | None = None,
    durations: Mapping[str, int] | None = None,
    *,
    root: Path = ROOT,
) -> list[str]:
    """The sorted repo-relative files of shard `shard_spec` (K/N)."""
    shard, total = parse_shard_spec(shard_spec)
    selected_files = list(files) if files is not None else discover_test_files(root)
    if total > len(selected_files):
        raise ValueError(f"cannot split {len(selected_files)} test file(s) into {total} shards")
    loaded_durations = dict(durations) if durations is not None else load_durations()
    file_weights = weights(selected_files, loaded_durations, root=root)
    paths = [Path(relative) for relative in selected_files]
    weight_by_path = {Path(relative): weight for relative, weight in file_weights.items()}
    selected = partition_spec_files(paths, weight_by_path, shard, total)
    return [path.as_posix() for path in selected]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scripts.suite_shards",
        description="Print the repo-relative Python test files of one measured shard.",
    )
    parser.add_argument("shard", help="shard spec K/N, for example 1/2")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        selected = select_files(args.shard)
    except (ValueError, OSError) as error:
        print(f"suite_shards: {error}", file=sys.stderr)
        return 2
    for path in selected:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
