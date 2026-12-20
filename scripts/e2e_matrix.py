"""Shard policy and selection for the generic E2E CI split.

One module owns everything the split computes twice: the shard policy
(``SHARD_COUNTS``), flat spec-file discovery, the deterministic AST test
count as a file's weight, the greedy partition and the CI matrix expansion.
Both invocation styles are supported and tested — imported as
``scripts.e2e_matrix`` (pytest, `python -m`) and run by path as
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

SHARD_COUNTS: dict[str, int] = {"writing": 4}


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
    weights = {path: count_test_functions(path) for path in files}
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
