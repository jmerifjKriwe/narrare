from __future__ import annotations

import json
import os
import subprocess  # nosec B404 - fixed argv invocations of the repo's own script
import sys
from pathlib import Path

import pytest

from scripts import e2e_matrix


def test_parse_shard_spec_accepts_and_rejects() -> None:
    assert e2e_matrix.parse_shard_spec("1/1") == (1, 1)
    assert e2e_matrix.parse_shard_spec("2/4") == (2, 4)
    for value in ("", "0/2", "3/2", "1/0", "x/2"):
        with pytest.raises(ValueError):
            e2e_matrix.parse_shard_spec(value)


def test_parse_shard_spec_rejects_exotic_digits_with_its_own_message() -> None:
    """``isdigit()`` alone admits superscripts that `int()` later rejects cryptically."""
    with pytest.raises(ValueError, match="invalid shard spec"):
        e2e_matrix.parse_shard_spec("²/2")


def test_discover_spec_files_is_flat_sorted_and_excludes_helpers(
    tmp_path: Path,
) -> None:
    (tmp_path / "test_b_e2e.py").write_text("", encoding="utf-8")
    (tmp_path / "test_a_e2e.py").write_text("", encoding="utf-8")
    (tmp_path / "conftest.py").write_text("", encoding="utf-8")
    (tmp_path / "helpers.py").write_text("", encoding="utf-8")
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "test_nested_e2e.py").write_text("", encoding="utf-8")

    assert e2e_matrix.discover_spec_files([tmp_path]) == [
        tmp_path / "test_a_e2e.py",
        tmp_path / "test_b_e2e.py",
    ]
    assert e2e_matrix.discover_spec_files([tmp_path / "missing"]) == []


def test_count_test_functions_counts_sync_async_and_class_methods(
    tmp_path: Path,
) -> None:
    source = """
def test_one():
    pass

async def test_two():
    pass

class TestX:
    def test_three(self):
        pass

def helper():
    pass
"""
    path = tmp_path / "test_sample_e2e.py"
    path.write_text(source, encoding="utf-8")

    assert e2e_matrix.count_test_functions(path) == 3


def test_count_test_functions_wraps_parse_and_read_errors(tmp_path: Path) -> None:
    """A malformed spec file is a shard failure (exit 2), not a traceback (exit 1)."""
    broken = tmp_path / "test_broken_e2e.py"
    broken.write_text("def test_(\n", encoding="utf-8")
    binary = tmp_path / "test_binary_e2e.py"
    binary.write_bytes(b"\xff\xfe\x00def test_one(): pass\n")

    with pytest.raises(ValueError, match="cannot parse"):
        e2e_matrix.count_test_functions(broken)
    with pytest.raises(ValueError, match="cannot read"):
        e2e_matrix.count_test_functions(binary)


def test_measured_weights_match_the_committed_durations_json() -> None:
    payload = json.loads(e2e_matrix.DURATIONS_PATH.read_text(encoding="utf-8"))

    assert list(payload) == ["source", "files"]
    assert isinstance(payload["source"], str) and payload["source"]
    assert payload["files"] == e2e_matrix.SPEC_WEIGHTS


def test_load_measured_weights_rejects_malformed_files_mappings(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps({"source": "test", "files": {"a.py": "12"}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="positive integer seconds"):
        e2e_matrix.load_measured_weights(bad)

    bad.write_text(
        json.dumps({"source": "test", "files": {"a.py": True}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="positive integer seconds"):
        e2e_matrix.load_measured_weights(bad)

    bad.write_text(
        json.dumps({"source": "test", "files": {"a.py": 0}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="positive integer seconds"):
        e2e_matrix.load_measured_weights(bad)


def test_partition_spec_files_is_complete_disjoint_deterministic_and_balanced() -> None:
    files = [Path(f"suite/test_{index:02d}_e2e.py") for index in range(14)]
    weights = dict(zip(files, [22, 20, 18, 16, 14, 11, 9, 8, 7, 4, 3, 2, 1, 1], strict=True))

    shards = [e2e_matrix.partition_spec_files(files, weights, shard, 4) for shard in range(1, 5)]

    flattened = [path for shard in shards for path in shard]
    assert sorted(flattened) == sorted(files)
    assert len(flattened) == len(set(flattened)) == len(files)

    loads = [sum(weights[path] for path in shard) for shard in shards]
    assert all(33 <= load <= 36 for load in loads), loads

    for shard in range(1, 5):
        assert (
            e2e_matrix.partition_spec_files(list(reversed(files)), weights, shard, 4)
            == shards[shard - 1]
        )


def test_partition_spreads_zero_weight_files_so_no_shard_stays_empty() -> None:
    """A zero-weight file must not pile into one bin and leave later shards empty.

    `shard_paths` only guards file count >= shard total; with the plain
    load-only tie-break four files (10, 10, 0, 0) over four shards left shard
    4 empty and pytest would have fallen back to `testpaths`.
    """
    files = [
        Path("suite/test_a_e2e.py"),
        Path("suite/test_b_e2e.py"),
        Path("suite/test_c_e2e.py"),
        Path("suite/test_d_e2e.py"),
    ]
    weights = {files[0]: 10, files[1]: 10, files[2]: 0, files[3]: 0}

    shards = [e2e_matrix.partition_spec_files(files, weights, shard, 4) for shard in range(1, 5)]

    assert all(shards), shards
    flattened = [path for shard in shards for path in shard]
    assert sorted(flattened) == sorted(files)
    assert [
        e2e_matrix.partition_spec_files(list(reversed(files)), weights, shard, 4)
        for shard in range(1, 5)
    ] == shards


def test_partition_ties_prefer_lower_shard_and_keep_zero_weight_files() -> None:
    files = [Path("suite/test_b_e2e.py"), Path("suite/test_a_e2e.py")]
    assert e2e_matrix.partition_spec_files(files, dict.fromkeys(files, 1), 1, 2) == [
        Path("suite/test_a_e2e.py")
    ]
    assert e2e_matrix.partition_spec_files(files, dict.fromkeys(files, 1), 2, 2) == [
        Path("suite/test_b_e2e.py")
    ]

    weighted = [Path("suite/test_big_e2e.py"), Path("suite/test_zero_e2e.py")]
    weights = {weighted[0]: 5, weighted[1]: 0}
    combined = [
        path
        for shard in (1, 2)
        for path in e2e_matrix.partition_spec_files(weighted, weights, shard, 2)
    ]
    assert sorted(combined) == sorted(weighted)


def test_shard_paths_single_shard_returns_original_paths_without_discovery() -> None:
    paths = ["does/not/exist", "also/missing"]

    assert e2e_matrix.shard_paths(paths, "1/1") == paths


def test_shard_paths_rejects_more_shards_than_files(tmp_path: Path) -> None:
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_one_e2e.py").write_text("def test_one(): pass\n", encoding="utf-8")

    with pytest.raises(ValueError):
        e2e_matrix.shard_paths([str(suite)], "1/2")


def test_matrix_entries_expands_policy_and_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entries = e2e_matrix.matrix_entries(["writing", "chat"])

    assert len(entries) == 5
    assert list(entries[0]) == ["capability", "shard", "shard_total"]
    assert [(entry["shard"], entry["shard_total"]) for entry in entries[:4]] == [
        (1, 4),
        (2, 4),
        (3, 4),
        (4, 4),
    ]
    assert all(entry["capability"] == "writing" for entry in entries[:4])
    assert entries[4] == {
        "capability": "chat",
        "shard": 1,
        "shard_total": 1,
    }

    monkeypatch.setattr(e2e_matrix, "SHARD_COUNTS", {"writing": 99})
    with pytest.raises(ValueError):
        e2e_matrix.matrix_entries(["writing"])


def test_knowledge_policy_expands_to_two_shards() -> None:
    entries = e2e_matrix.matrix_entries(["knowledge"])

    assert entries == [
        {"capability": "knowledge", "shard": 1, "shard_total": 2},
        {"capability": "knowledge", "shard": 2, "shard_total": 2},
    ]


def test_every_sharded_spec_file_gets_a_positive_weight_without_measurements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(e2e_matrix, "SPEC_WEIGHTS", {})
    for capability, total in e2e_matrix.SHARD_COUNTS.items():
        if total <= 1:
            continue
        files = e2e_matrix.discover_spec_files([e2e_matrix.ROOT / e2e_matrix.suite_dir(capability)])
        weights = e2e_matrix.file_weights(files)
        assert set(weights) == set(files)
        assert all(weight > 0 for weight in weights.values()), (capability, weights)


def test_measured_weights_balance_every_sharded_capability() -> None:
    for capability, total in e2e_matrix.SHARD_COUNTS.items():
        if total <= 1:
            continue
        files = e2e_matrix.discover_spec_files([e2e_matrix.ROOT / e2e_matrix.suite_dir(capability)])
        weights = e2e_matrix.file_weights(files)
        shards = [
            e2e_matrix.partition_spec_files(files, weights, shard, total)
            for shard in range(1, total + 1)
        ]
        loads = [sum(weights[path] for path in shard) for shard in shards]
        target = sum(weights.values()) / total

        flattened = [path for shard in shards for path in shard]
        assert sorted(flattened) == sorted(files)
        assert len(flattened) == len(set(flattened)) == len(files)
        assert max(loads) <= target * 1.05, (capability, loads)


def test_missing_measured_weight_for_a_sharded_spec_is_estimated_from_its_capability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    suite = tmp_path / "app" / "capabilities" / "writing" / "e2e"
    suite.mkdir(parents=True)
    (suite / "test_a_e2e.py").write_text(
        "def test_one():\n    pass\n\ndef test_two():\n    pass\n", encoding="utf-8"
    )
    (suite / "test_b_e2e.py").write_text(
        "\n".join(f"def test_{index}():\n    pass" for index in range(4)) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(e2e_matrix, "ROOT", tmp_path)
    monkeypatch.setattr(
        e2e_matrix,
        "SPEC_WEIGHTS",
        {"app/capabilities/writing/e2e/test_a_e2e.py": 20},
    )

    # factor = 20 measured seconds / 2 measured tests = 10 s per test
    assert e2e_matrix.spec_weight(suite / "test_b_e2e.py") == 4 * 10


@pytest.mark.parametrize(
    "weights",
    [{}, {"app/capabilities/writing/e2e/test_a_e2e.py": 0}],
)
def test_sharded_estimate_falls_back_to_test_count_without_positive_measurements(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, weights: dict[str, int]
) -> None:
    suite = tmp_path / "app" / "capabilities" / "writing" / "e2e"
    suite.mkdir(parents=True)
    (suite / "test_a_e2e.py").write_text("def test_one():\n    pass\n", encoding="utf-8")
    target = suite / "test_b_e2e.py"
    target.write_text(
        "\ndef test_one():\n    pass\n\ndef test_two():\n    pass\n", encoding="utf-8"
    )
    monkeypatch.setattr(e2e_matrix, "ROOT", tmp_path)
    monkeypatch.setattr(e2e_matrix, "SPEC_WEIGHTS", weights)

    assert e2e_matrix.spec_weight(target) == 2


def test_unsharded_capability_without_measurement_keeps_test_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    suite = tmp_path / "app" / "capabilities" / "chat" / "e2e"
    suite.mkdir(parents=True)
    target = suite / "test_chat_e2e.py"
    target.write_text("def test_one():\n    pass\n\ndef test_two():\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(e2e_matrix, "ROOT", tmp_path)
    monkeypatch.setattr(e2e_matrix, "SPEC_WEIGHTS", {})

    assert e2e_matrix.spec_weight(target) == 2


def test_matrix_entries_estimates_missing_sharded_weights_without_failing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(e2e_matrix, "SPEC_WEIGHTS", {})

    entries = e2e_matrix.matrix_entries(["knowledge"])

    assert entries == [
        {"capability": "knowledge", "shard": 1, "shard_total": 2},
        {"capability": "knowledge", "shard": 2, "shard_total": 2},
    ]


def test_shard_paths_uses_the_measured_partition_for_knowledge() -> None:
    root = str(e2e_matrix.ROOT / e2e_matrix.suite_dir("knowledge"))
    files = e2e_matrix.discover_spec_files([e2e_matrix.ROOT / e2e_matrix.suite_dir("knowledge")])
    weights = e2e_matrix.file_weights(files)
    expected = {
        shard: [
            path.as_posix() for path in e2e_matrix.partition_spec_files(files, weights, shard, 2)
        ]
        for shard in (1, 2)
    }

    assert e2e_matrix.shard_paths([root], "1/2") == expected[1]
    assert e2e_matrix.shard_paths([root], "2/2") == expected[2]
    assert len(expected[1]) + len(expected[2]) == len(files)


def test_main_cli_contract(capsys: pytest.CaptureFixture[str]) -> None:
    assert e2e_matrix.main(['["chat"]']) == 0
    captured = capsys.readouterr()
    assert captured.out == '[{"capability":"chat","shard":1,"shard_total":1}]\n'
    # The CI notice carries this stderr line; a silent success would emit a
    # contentless ::notice:: in the changes job.
    assert captured.err == "e2e_matrix: 1 matrix entry\n"

    assert e2e_matrix.main(['["writing"]']) == 0
    captured = capsys.readouterr()
    assert captured.out.count("shard_total") == 4 and captured.out.endswith("\n")
    assert captured.err == "e2e_matrix: 4 matrix entries\n"

    assert e2e_matrix.main([]) == 2
    assert e2e_matrix.main(["not json"]) == 2
    assert e2e_matrix.main(["{}"]) == 2
    assert e2e_matrix.main(['["chat"]', "extra"]) == 2


def test_the_cli_runs_standalone_by_path() -> None:
    """CI invokes the expander by path before any uv sync.

    Run by path, `sys.path[0]` is `scripts/`, not the repo root — the
    `scripts.affected` import must still resolve (B1 from the branch review).
    """
    # Without PYTHONPATH in the child's environment a developer machine
    # cannot mask the bootstrap: the import must resolve on sys.path[0]
    # alone, exactly as the CI changes job runs it.
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    proc = subprocess.run(  # nosec  # fixed argv, own repo script
        [sys.executable, "scripts/e2e_matrix.py", '["chat"]'],
        cwd=e2e_matrix.ROOT,
        capture_output=True,
        text=True,
        env=env,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout == '[{"capability":"chat","shard":1,"shard_total":1}]\n'
