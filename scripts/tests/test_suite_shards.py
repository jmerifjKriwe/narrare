from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from scripts import suite_shards

if TYPE_CHECKING:
    from pathlib import Path


def _write_test_file(root: Path, relative: str, functions: int) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "\n\n".join(f"def test_{index}():\n    pass" for index in range(functions))
    path.write_text(body + ("\n" if body else ""), encoding="utf-8")
    return path


def test_discover_test_files_reads_pyproject_testpaths_norecursedirs_and_python_files(
    tmp_path: Path,
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        """
[tool.pytest.ini_options]
testpaths = ["app", "scripts/tests"]
norecursedirs = ["e2e", "__pycache__", "*.egg-info"]
python_files = ["test_*.py", "*_test.py"]
""",
        encoding="utf-8",
    )
    for relative in (
        "app/test_root.py",
        "app/cap/widgets/test_unit.py",
        "app/cap/foo_test.py",
        "app/cap/e2e/test_pruned.py",
        "app/cap/__pycache__/test_cached.py",
        "app/cap/pkg.egg-info/test_egg.py",
        "app/cap/helper.py",
        "scripts/tests/test_script.py",
        "scripts/tests/conftest.py",
        "scripts/other_test.py",
        "outside/test_outside.py",
    ):
        _write_test_file(tmp_path, relative, 1)

    assert suite_shards.discover_test_files(root=tmp_path) == [
        "app/cap/foo_test.py",
        "app/cap/widgets/test_unit.py",
        "app/test_root.py",
        "scripts/tests/test_script.py",
    ]


def test_load_durations_treats_missing_or_empty_files_as_empty(tmp_path: Path) -> None:
    assert suite_shards.load_durations(tmp_path / "missing.json") == {}

    empty = tmp_path / "empty.json"
    empty.write_text(
        json.dumps({"source": "seed", "files": {}}),
        encoding="utf-8",
    )
    assert suite_shards.load_durations(empty) == {}

    valid = tmp_path / "valid.json"
    valid.write_text(
        json.dumps({"source": "measured", "files": {"b.py": 4, "a.py": 2}}),
        encoding="utf-8",
    )
    assert suite_shards.load_durations(valid) == {"b.py": 4, "a.py": 2}


def test_load_durations_rejects_malformed_payloads(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        suite_shards.load_durations(bad)

    payloads: tuple[object, ...] = (
        [],
        {"source": "test"},
        {"source": "test", "files": []},
        {"source": "test", "files": {"a.py": "12"}},
        {"source": "test", "files": {"a.py": True}},
        {"source": "test", "files": {"a.py": 0}},
        {"source": "test", "files": {"": 1}},
    )
    for payload in payloads:
        bad.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError):
            suite_shards.load_durations(bad)


def test_weights_use_measured_seconds_and_estimate_new_files_from_measured_seconds_per_test(
    tmp_path: Path,
) -> None:
    files = ["scripts/tests/test_measured.py", "scripts/tests/test_new.py"]
    _write_test_file(tmp_path, files[0], 2)
    _write_test_file(tmp_path, files[1], 4)

    # factor = 20 measured seconds / 2 measured tests = 10 s per test
    result = suite_shards.weights(files, {files[0]: 20}, root=tmp_path)

    assert result == {files[0]: 20, files[1]: 40}
    # A measured value always wins over the estimate.
    assert suite_shards.weights(files, {files[0]: 20, files[1]: 3}, root=tmp_path) == {
        files[0]: 20,
        files[1]: 3,
    }


def test_weight_estimates_never_drop_below_one_second(tmp_path: Path) -> None:
    files = ["scripts/tests/test_measured.py", "scripts/tests/test_new.py"]
    _write_test_file(tmp_path, files[0], 100)
    _write_test_file(tmp_path, files[1], 1)

    # factor = 1 / 100 = 0.01 s per test; round(0.01) is 0, clamped to 1.
    assert suite_shards.weights(files, {files[0]: 1}, root=tmp_path) == {
        files[0]: 1,
        files[1]: 1,
    }


def test_weights_fall_back_to_test_count_without_usable_measurements(tmp_path: Path) -> None:
    measured = "scripts/tests/test_measured.py"
    target = "scripts/tests/test_target.py"
    _write_test_file(tmp_path, measured, 0)
    _write_test_file(tmp_path, target, 3)

    # Empty durations and a measured file with no test functions both use factor 1;
    # a measured file not in the discovered list must not influence the factor.
    assert suite_shards.weights([target], {}, root=tmp_path) == {target: 3}
    assert suite_shards.weights([measured, target], {measured: 10}, root=tmp_path) == {
        measured: 10,
        target: 3,
    }
    assert suite_shards.weights(
        [target], {"scripts/tests/test_elsewhere.py": 100}, root=tmp_path
    ) == {target: 3}


def test_select_files_partitions_complete_disjoint_deterministically_and_balanced(
    tmp_path: Path,
) -> None:
    files = [f"app/test_{name}.py" for name in ("a", "b", "c", "d")]
    for relative in files:
        _write_test_file(tmp_path, relative, 1)
    durations = {files[0]: 10, files[1]: 8, files[2]: 6, files[3]: 4}

    first = suite_shards.select_files("1/2", files=files, durations=durations, root=tmp_path)
    second = suite_shards.select_files("2/2", files=files, durations=durations, root=tmp_path)

    assert first == [files[0], files[3]]
    assert second == [files[1], files[2]]
    assert sorted(first + second) == sorted(files)
    assert set(first).isdisjoint(second)
    assert (
        suite_shards.select_files(
            "1/2", files=list(reversed(files)), durations=durations, root=tmp_path
        )
        == first
    )
    assert (
        suite_shards.select_files(
            "2/2", files=list(reversed(files)), durations=durations, root=tmp_path
        )
        == second
    )


def test_select_files_rejects_invalid_shards_and_too_few_files(tmp_path: Path) -> None:
    files = ["app/test_a.py"]
    _write_test_file(tmp_path, files[0], 1)

    with pytest.raises(ValueError, match="invalid shard spec"):
        suite_shards.select_files("0/2", files=files, durations={}, root=tmp_path)
    with pytest.raises(ValueError, match="invalid shard spec"):
        suite_shards.select_files("3/2", files=files, durations={}, root=tmp_path)
    with pytest.raises(ValueError, match="cannot split 1 test file"):
        suite_shards.select_files("1/2", files=files, durations={}, root=tmp_path)


def test_every_discovered_file_has_a_positive_weight_and_both_shards_cover_the_repo() -> None:
    files = suite_shards.discover_test_files()
    assert files

    durations = suite_shards.load_durations()
    file_weights = suite_shards.weights(files, durations)

    assert set(file_weights) == set(files)
    assert all(weight >= 1 for weight in file_weights.values())

    first = suite_shards.select_files("1/2")
    second = suite_shards.select_files("2/2")
    assert first and second
    assert set(first).isdisjoint(second)
    assert sorted(first + second) == files


def test_the_committed_durations_file_has_the_measured_shape() -> None:
    payload = json.loads(suite_shards.DURATIONS_PATH.read_text(encoding="utf-8"))

    assert list(payload) == ["source", "files"]
    assert isinstance(payload["source"], str) and payload["source"]
    assert isinstance(payload["files"], dict)
    assert suite_shards.load_durations() == payload["files"]


def test_cli_reports_invalid_shard_to_stderr_and_returns_2(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert suite_shards.main(["3/2"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "suite_shards: invalid shard spec" in captured.err
