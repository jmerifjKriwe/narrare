"""Shard policy and selection for the generic E2E CI split.

One module owns everything the split computes twice: the shard policy
(``SHARD_COUNTS``), flat spec-file discovery, the per-file weight, the
greedy partition and the CI matrix expansion. Sharded capabilities carry
measured per-file runtimes in ``SPEC_WEIGHTS``; an unmeasured path falls back
to the deterministic AST test count only when the capability is not sharded
(or the path is a synthetic test fixture). Both invocation styles are
supported and tested — imported as ``scripts.e2e_matrix`` (pytest,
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

# Measured per-file runtime in seconds, from the 2026-12-28 scheduled
# Nightly's E2E job logs (sum of per-test durations). The partition balances
# wall clock rather than AST test count: test costs range from 2 s to 211 s
# in the sharded suites, and count-only splitting left writing shard 3 at
# ~5:23 against shard 2 at ~3:29. Every spec file of a sharded capability
# must have an entry; a missing one fails closed instead of skewing a shard.
SPEC_WEIGHTS: dict[str, int] = {
    "app/capabilities/knowledge/e2e/test_book_ai_data_deletion_e2e.py": 10,
    "app/capabilities/knowledge/e2e/test_dossiers_e2e.py": 13,
    "app/capabilities/knowledge/e2e/test_embedding_generation_api_e2e.py": 8,
    "app/capabilities/knowledge/e2e/test_embedding_generation_e2e.py": 5,
    "app/capabilities/knowledge/e2e/test_entity_create_e2e.py": 8,
    "app/capabilities/knowledge/e2e/test_entity_interview_e2e.py": 26,
    "app/capabilities/knowledge/e2e/test_evidence_e2e.py": 22,
    "app/capabilities/knowledge/e2e/test_graph_e2e.py": 8,
    "app/capabilities/knowledge/e2e/test_knowledge_flow_e2e.py": 24,
    "app/capabilities/knowledge/e2e/test_operation_availability_e2e.py": 41,
    "app/capabilities/knowledge/e2e/test_runs_history_e2e.py": 10,
    "app/capabilities/knowledge/e2e/test_series_canon_e2e.py": 8,
    "app/capabilities/knowledge/e2e/test_sources_e2e.py": 15,
    "app/capabilities/knowledge/e2e/test_unconfigured_e2e.py": 2,
    "app/capabilities/writing/e2e/test_chat_dock_e2e.py": 211,
    "app/capabilities/writing/e2e/test_comments_e2e.py": 46,
    "app/capabilities/writing/e2e/test_continuation_e2e.py": 125,
    "app/capabilities/writing/e2e/test_crud_e2e.py": 49,
    "app/capabilities/writing/e2e/test_displaced_scenes_e2e.py": 16,
    "app/capabilities/writing/e2e/test_editor_e2e.py": 198,
    "app/capabilities/writing/e2e/test_mobile_e2e.py": 48,
    "app/capabilities/writing/e2e/test_proposal_e2e.py": 10,
    "app/capabilities/writing/e2e/test_recovery_delivery_e2e.py": 13,
    "app/capabilities/writing/e2e/test_series_e2e.py": 9,
    "app/capabilities/writing/e2e/test_shelf_e2e.py": 70,
    "app/capabilities/writing/e2e/test_statistics_e2e.py": 29,
    "app/capabilities/writing/e2e/test_unconfigured_e2e.py": 3,
    "app/capabilities/writing/e2e/test_versions_e2e.py": 52,
    "app/capabilities/writing/e2e/test_workspace_e2e.py": 74,
    "app/capabilities/writing/e2e/test_zen_e2e.py": 34,
}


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


def spec_weight(path: Path) -> int:
    """The file's partition weight: measured seconds, else its AST test count.

    A sharded capability must list every spec file in ``SPEC_WEIGHTS``: a
    missing entry fails closed so a new file cannot silently reintroduce a
    count-only skew. Unsharded capabilities and synthetic fixture paths keep
    the deterministic AST count.
    """
    relative = _relative_posix(path)
    if relative is not None and relative in SPEC_WEIGHTS:
        return SPEC_WEIGHTS[relative]
    capability = _capability_name(path)
    if capability is not None and SHARD_COUNTS.get(capability, 1) > 1:
        raise ValueError(
            f"missing measured weight for {capability} spec {path.name}; add it to SPEC_WEIGHTS"
        )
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
            # Fail early in the changes/nightly gate when a sharded suite has
            # a spec file the measured-weight policy does not cover.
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
