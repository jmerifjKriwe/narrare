"""Shard policy and selection for the generic E2E CI split.

One module owns everything the split computes twice: the shard policy
(``SHARD_COUNTS``), flat spec-file discovery, the per-file weight, the
greedy partition and the CI matrix expansion. Measured per-file runtimes
live in ``scripts/e2e_durations.json`` and load into ``SPEC_WEIGHTS``; an
unmeasured path in a sharded capability is estimated from that capability's
measured seconds per test, while an unsharded capability (or a synthetic
fixture path) keeps the deterministic AST test count. Both invocation styles
are supported and tested — imported as ``scripts.e2e_matrix`` (pytest,
`python -m`) and run by path as
``python3 scripts/e2e_matrix.py '<capabilities-json>'``: the CI `changes`
job calls it by path with the runner's python3 before any `uv sync`, where
`sys.path[0]` is `scripts/`, so the root bootstrap below keeps
``scripts.affected`` importable. Every failure is a `ValueError`; the CLI
prints it to stderr and exits 2, so a broken expansion reddens the step
instead of silently shrinking the matrix.
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.affected import suite_dir  # noqa: E402  # run by path: sys.path[0] is scripts/

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

SHARD_COUNTS: dict[str, int] = {"knowledge": 2, "writing": 4}

DURATIONS_PATH = ROOT / "scripts" / "e2e_durations.json"


def load_measured_weights(path: Path = DURATIONS_PATH) -> dict[str, int]:
    """Load the measured per-file seconds mapping from the durations JSON."""
    try:
        raw_payload: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read measured durations {path.as_posix()}: {exc}") from exc
    if not isinstance(raw_payload, dict):
        raise ValueError(f"measured durations {path.as_posix()} must be an object")
    raw_files: object = cast("Mapping[str, object]", raw_payload).get("files")
    if not isinstance(raw_files, dict):
        raise ValueError(f"measured durations {path.as_posix()} must carry a files object")
    files = cast("Mapping[object, object]", raw_files)
    weights: dict[str, int] = {}
    for key, value in files.items():
        if not isinstance(key, str) or not key:
            raise ValueError(f"measured durations {path.as_posix()} has a non-string file key")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(
                f"measured durations {path.as_posix()} expected positive integer seconds "
                f"for {key}, got {value!r}"
            )
        weights[key] = value
    return weights


# Measured per-file runtime in seconds, loaded from the committed JSON. The
# partition balances wall clock rather than AST test count: test costs range
# from 2 s to 211 s in the sharded suites, and count-only splitting left
# writing shard 3 at ~5:23 against shard 2 at ~3:29.
SPEC_WEIGHTS: dict[str, int] = load_measured_weights()


def parse_shard_spec(value: str) -> tuple[int, int]:
    parts = value.split("/")
    if len(parts) != 2 or not all(part.isascii() and part.isdigit() for part in parts):
        raise ValueError(f"invalid shard spec: {value!r} (expected K/N)")
    shard, total = (int(part) for part in parts)
    if total < 1 or shard < 1 or shard > total:
        raise ValueError(f"invalid shard spec: {value!r} (expected 1 <= K <= N)")
    return shard, total


def discover_spec_files(roots: Sequence[Path]) -> list[Path]:
    files: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.glob("test_*.py"):
            if path.is_file():
                files.add(path)
    return sorted(files, key=lambda path: path.as_posix())


def count_test_functions(path: Path) -> int:
    """Count `test_*` functions as the file's shard weight, deterministic per content."""
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"cannot read spec file {path.as_posix()}: {exc}") from exc
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        raise ValueError(f"cannot parse spec file {path.as_posix()}: {exc}") from exc
    return sum(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
        for node in ast.walk(tree)
    )


def _relative_posix(path: Path) -> str | None:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return None


def _capability_name(path: Path) -> str | None:
    relative = _relative_posix(path)
    if relative is None:
        return None
    parts = Path(relative).parts
    if len(parts) >= 5 and parts[:2] == ("app", "capabilities") and parts[3] == "e2e":
        return parts[2]
    return None


def _estimation_factor(capability: str) -> float:
    """Measured seconds per AST test in a capability, or 1 when none measured."""
    measured_seconds = 0
    measured_tests = 0
    for path in discover_spec_files([ROOT / suite_dir(capability)]):
        relative = _relative_posix(path)
        if relative is None or relative not in SPEC_WEIGHTS:
            continue
        measured_seconds += SPEC_WEIGHTS[relative]
        measured_tests += count_test_functions(path)
    if measured_seconds <= 0 or measured_tests <= 0:
        return 1.0
    return measured_seconds / measured_tests


def spec_weight(path: Path) -> int:
    """The file's partition weight: measured seconds or a test-count estimate.

    A measured entry in ``SPEC_WEIGHTS`` wins. A spec without one in a
    sharded capability is estimated as its AST test count times the
    capability's measured seconds per test, rounded to whole seconds and
    falling back to the bare count when no positive measurement exists, so a
    new spec weighs in without failing the matrix closed. Unsharded
    capabilities and synthetic fixture paths keep the deterministic AST count.
    """
    relative = _relative_posix(path)
    if relative is not None and relative in SPEC_WEIGHTS:
        return SPEC_WEIGHTS[relative]
    capability = _capability_name(path)
    if capability is not None and SHARD_COUNTS.get(capability, 1) > 1:
        count = count_test_functions(path)
        return round(count * _estimation_factor(capability))
    return count_test_functions(path)


def file_weights(files: Sequence[Path]) -> dict[Path, int]:
    return {path: spec_weight(path) for path in files}


def partition_spec_files(
    files: Sequence[Path],
    weights: Mapping[Path, int],
    shard: int,
    total: int,
) -> list[Path]:
    if total < 1 or shard < 1 or shard > total:
        raise ValueError(f"invalid shard {shard}/{total}")
    ordered = sorted(files, key=lambda path: (-weights.get(path, 0), path.as_posix()))
    loads = [0] * total
    bins: list[list[Path]] = [[] for _ in range(total)]
    for path in ordered:
        target = min(range(total), key=lambda index: (loads[index], len(bins[index]), index))
        bins[target].append(path)
        loads[target] += weights.get(path, 0)
    return sorted(bins[shard - 1], key=lambda path: path.as_posix())


def shard_paths(paths: Sequence[str], shard_spec: str) -> list[str]:
    shard, total = parse_shard_spec(shard_spec)
    if total == 1:
        return list(paths)
    files = discover_spec_files([Path(path) for path in paths])
    if not files:
        raise ValueError("no spec files found for sharding")
    if total > len(files):
        raise ValueError(f"cannot split {len(files)} spec file(s) into {total} shards")
    weights = file_weights(files)
    return [path.as_posix() for path in partition_spec_files(files, weights, shard, total)]


def matrix_entries(capabilities: Sequence[str]) -> list[dict[str, int | str]]:
    entries: list[dict[str, int | str]] = []
    for capability in capabilities:
        total = SHARD_COUNTS.get(capability, 1)
        if total < 1:
            raise ValueError(f"invalid shard count for {capability}: {total}")
        if total > 1:
            files = discover_spec_files([ROOT / suite_dir(capability)])
            if total > len(files):
                raise ValueError(
                    f"cannot split {capability} ({len(files)} spec files) into {total} shards"
                )
            # Parse every spec early so a malformed sharded suite fails in
            # the changes/nightly gate instead of during the E2E shard run.
            file_weights(files)
        for shard in range(1, total + 1):
            entries.append({"capability": capability, "shard": shard, "shard_total": total})
    return entries


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python3 scripts/e2e_matrix.py '<capabilities-json>'", file=sys.stderr)
        return 2
    try:
        raw = json.loads(args[0])
    except json.JSONDecodeError as exc:
        print(f"e2e_matrix: invalid JSON: {exc}", file=sys.stderr)
        return 2
    if not isinstance(raw, list):
        print("e2e_matrix: expected a JSON array of capability names", file=sys.stderr)
        return 2
    items = cast("list[object]", raw)
    if not all(isinstance(item, str) for item in items):
        print("e2e_matrix: expected a JSON array of capability names", file=sys.stderr)
        return 2
    try:
        entries = matrix_entries([item for item in items if isinstance(item, str)])
    except ValueError as exc:
        print(f"e2e_matrix: {exc}", file=sys.stderr)
        return 2
    suffix = "entry" if len(entries) == 1 else "entries"
    print(f"e2e_matrix: {len(entries)} matrix {suffix}", file=sys.stderr)
    print(json.dumps(entries, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
