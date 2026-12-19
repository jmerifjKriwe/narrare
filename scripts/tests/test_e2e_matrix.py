from __future__ import annotations

from pathlib import Path

import pytest

from scripts import e2e_matrix


def test_parse_shard_spec_accepts_and_rejects() -> None:
    assert e2e_matrix.parse_shard_spec("1/1") == (1, 1)
    assert e2e_matrix.parse_shard_spec("2/4") == (2, 4)
    for value in ("", "0/2", "3/2", "1/0", "x/2"):
        with pytest.raises(ValueError):
            e2e_matrix.parse_shard_spec(value)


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


def test_main_cli_contract(capsys: pytest.CaptureFixture[str]) -> None:
    assert e2e_matrix.main(['["chat"]']) == 0
    captured = capsys.readouterr()
    assert captured.out == '[{"capability":"chat","shard":1,"shard_total":1}]\n'

    assert e2e_matrix.main([]) == 2
    assert e2e_matrix.main(["not json"]) == 2
    assert e2e_matrix.main(["{}"]) == 2
    assert e2e_matrix.main(['["chat"]', "extra"]) == 2
