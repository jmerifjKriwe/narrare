"""Run and report the embedding eval bench.

One run embeds a fixed gold set through the app's own provider, ranks it with
the app's own chunking and cut, and writes a record that later runs can be
compared against.
"""

import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, cast
from urllib.parse import urlsplit

from app.capabilities.knowledge.chunking import chunk_text
from app.kernel.embeddings import get_embedding_provider
from app.kernel.embeddings.contract import EmbeddingProvider  # noqa: TC001
from scripts.embedding_eval.corpus import KINDS, Corpus, fingerprint, load_corpus
from scripts.embedding_eval.metrics import mrr_at, rank_scenes, recall_at

if TYPE_CHECKING:
    from collections.abc import Sequence

SCHEMA = 1
DEFAULT_CHUNK_SIZE = 800
DEFAULT_RETRIEVAL_LIMIT = 5
DEFAULT_CORPUS = Path("scripts/embedding_eval/corpus/cases.json")
DEFAULT_RUNS_DIR = Path("docs/superpowers/reports/embedding-eval/runs")


class CorpusRef(TypedDict):
    file: str
    sha256: str
    scenes: int
    queries: int
    chunk_size: int
    limit: int


class EmbeddingRef(TypedDict):
    provider: str
    model: str
    dimensions: int
    base_url_host: str


class RetrievalRef(TypedDict):
    strategy: str
    limit: int


class KindMetrics(TypedDict):
    recall_at_1: float
    recall_at_5: float
    mrr_at_5: float
    queries: int


class Metrics(TypedDict):
    recall_at_1: float
    recall_at_5: float
    mrr_at_5: float
    by_kind: dict[str, KindMetrics]


class Timings(TypedDict):
    embed_ms: int
    query_p50_ms: float


class QueryResult(TypedDict):
    id: str
    kind: str
    rank: int | None
    hit_ids: list[str]


class RunRecord(TypedDict):
    schema: int
    created: str
    variant: str
    note: str
    corpus: CorpusRef
    embedding: EmbeddingRef
    retrieval: RetrievalRef
    metrics: Metrics
    timings: Timings
    per_query: list[QueryResult]


def slug(model: str) -> str:
    """Turn a model id into a filename that cannot leave its directory."""
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", model.lower()).strip("-")
    return cleaned or "model"


def build_chunks(corpus: Corpus, chunk_size: int) -> list[tuple[str, str]]:
    """Split every scene the way the app does, keeping the scene id per chunk."""
    pairs: list[tuple[str, str]] = []
    for scene in corpus.scenes:
        for text in chunk_text(scene.text, chunk_size):
            pairs.append((scene.id, text))
    return pairs


def _require_shape(vectors: list[list[float]], expected: int, what: str) -> None:
    if len(vectors) != expected:
        raise RuntimeError(f"provider returned {len(vectors)} vectors for {expected} {what}")
    widths = {len(vector) for vector in vectors}
    if len(widths) > 1:
        raise RuntimeError(f"provider returned mixed widths for {what}: {sorted(widths)}")


def _metrics(per_query: list[QueryResult]) -> Metrics:
    ranks = [entry["rank"] for entry in per_query]
    by_kind: dict[str, KindMetrics] = {}
    for kind in KINDS:
        kind_ranks = [entry["rank"] for entry in per_query if entry["kind"] == kind]
        if not kind_ranks:
            continue
        by_kind[kind] = {
            "recall_at_1": recall_at(kind_ranks, 1),
            "recall_at_5": recall_at(kind_ranks, DEFAULT_RETRIEVAL_LIMIT),
            "mrr_at_5": mrr_at(kind_ranks, DEFAULT_RETRIEVAL_LIMIT),
            "queries": len(kind_ranks),
        }
    return {
        "recall_at_1": recall_at(ranks, 1),
        "recall_at_5": recall_at(ranks, DEFAULT_RETRIEVAL_LIMIT),
        "mrr_at_5": mrr_at(ranks, DEFAULT_RETRIEVAL_LIMIT),
        "by_kind": by_kind,
    }


async def run_bench(
    *,
    corpus_path: Path,
    chunk_size: int,
    limit: int,
    note: str,
    runs_dir: Path,
    provider: EmbeddingProvider,
) -> Path:
    """Measure one provider and write its record; nothing is written on failure."""
    corpus = load_corpus(corpus_path)
    chunks = build_chunks(corpus, chunk_size)

    started = time.perf_counter()
    chunk_vectors = await provider.embed([text for _scene_id, text in chunks])
    query_vectors = await provider.embed([query.text for query in corpus.queries])
    embed_ms = int((time.perf_counter() - started) * 1000)

    _require_shape(chunk_vectors, len(chunks), "chunks")
    _require_shape(query_vectors, len(corpus.queries), "queries")
    dimensions = len(chunk_vectors[0])

    ranked_chunks = list(zip([scene_id for scene_id, _text in chunks], chunk_vectors, strict=True))
    per_query: list[QueryResult] = []
    durations: list[float] = []
    for query, vector in zip(corpus.queries, query_vectors, strict=True):
        query_started = time.perf_counter()
        ranked = rank_scenes(vector, ranked_chunks)
        durations.append((time.perf_counter() - query_started) * 1000)
        rank = next(
            (place for place, scene_id in enumerate(ranked, start=1) if scene_id in query.expected),
            None,
        )
        per_query.append(
            {"id": query.id, "kind": query.kind, "rank": rank, "hit_ids": ranked[:limit]}
        )

    model = os.environ.get("NARRE_EMBEDDING_MODEL", "").strip() or provider.describe()
    created = datetime.now(UTC)
    record: RunRecord = {
        "schema": SCHEMA,
        "created": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "variant": f"{model} dense@{chunk_size}/{limit}",
        "note": note,
        "corpus": {
            "file": str(corpus_path),
            "sha256": fingerprint(corpus, chunk_size, limit),
            "scenes": len(corpus.scenes),
            "queries": len(corpus.queries),
            "chunk_size": chunk_size,
            "limit": limit,
        },
        "embedding": {
            "provider": provider.describe(),
            "model": model,
            "dimensions": dimensions,
            "base_url_host": urlsplit(os.environ.get("NARRE_EMBEDDING_BASE_URL", "")).hostname
            or "",
        },
        "retrieval": {"strategy": "dense", "limit": limit},
        "metrics": _metrics(per_query),
        "timings": {"embed_ms": embed_ms, "query_p50_ms": statistics.median(durations)},
        "per_query": per_query,
    }

    runs_dir.mkdir(parents=True, exist_ok=True)
    path = runs_dir / f"{created:%Y-%m-%d-%H%M}-{slug(model)}.json"
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


REPORT_HEADER = (
    "<!-- Generated by scripts/embedding_eval - DO NOT EDIT. "
    "Run `just embed-eval report` to regenerate. -->"
)
REPORT_COLUMNS = [
    "Date",
    "Variant",
    "Dim",
    "Corpus",
    "R@1",
    "R@5",
    "R@5 sem",
    "R@5 xling",
    "MRR@5",
    "p50 ms",
    "Note",
]


def _kind_cell(record: RunRecord, kind: str) -> str:
    entry = record["metrics"]["by_kind"].get(kind)
    return "-" if entry is None else f"{entry['recall_at_5']:.3f}"


def _row(record: RunRecord) -> str:
    metrics = record["metrics"]
    cells = [
        record["created"].replace("T", " ").removesuffix("Z"),
        record["variant"],
        str(record["embedding"]["dimensions"]),
        record["corpus"]["sha256"][:8],
        f"{metrics['recall_at_1']:.3f}",
        f"{metrics['recall_at_5']:.3f}",
        _kind_cell(record, "semantic"),
        _kind_cell(record, "crosslingual"),
        f"{metrics['mrr_at_5']:.3f}",
        f"{record['timings']['query_p50_ms']:.0f}",
        record["note"],
    ]
    return "| " + " | ".join(cells) + " |"


def render_report(records: Sequence[RunRecord]) -> str:
    """One table per corpus fingerprint, newest run first, never mixed."""
    groups: dict[str, list[RunRecord]] = {}
    for record in records:
        groups.setdefault(record["corpus"]["sha256"], []).append(record)
    ordered = sorted(
        groups.items(),
        key=lambda item: max(record["created"] for record in item[1]),
        reverse=True,
    )

    lines = [REPORT_HEADER, "", "# Embedding retrieval bench", ""]
    lines.append(
        "Numbers are comparable only within one corpus fingerprint; runs under other "
        "fingerprints stay listed below, never ranked against these."
    )
    for position, (sha, group) in enumerate(ordered):
        heading = f"## Corpus {sha[:8]}" if position == 0 else "## Other corpora (not comparable)"
        lines.extend(["", heading, "", f"Fingerprint: `{sha}`", ""])
        lines.append("| " + " | ".join(REPORT_COLUMNS) + " |")
        lines.append("| " + " | ".join("---" for _column in REPORT_COLUMNS) + " |")
        for record in sorted(group, key=lambda item: item["created"], reverse=True):
            lines.append(_row(record))
    lines.append("")
    return "\n".join(lines)


def write_report(runs_dir: Path) -> Path:
    """Read every record and rewrite RESULTS.md beside the runs directory."""
    records: list[RunRecord] = []
    for path in sorted(runs_dir.glob("*.json")):
        try:
            records.append(cast("RunRecord", json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, json.JSONDecodeError) as error:
            print(f"skipping {path}: {error}", file=sys.stderr)
    target = runs_dir.parent / "RESULTS.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_report(records), encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="embedding_eval")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="measure one provider and write its record")
    run.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    run.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    run.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR)
    run.add_argument("--note", default="")

    report = commands.add_parser("report", help="regenerate RESULTS.md from the records")
    report.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR)

    args = parser.parse_args(argv)

    if args.command == "run":
        provider = get_embedding_provider()
        problems = provider.configuration_problems()
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 2
        written = asyncio.run(
            run_bench(
                corpus_path=args.corpus,
                chunk_size=args.chunk_size,
                limit=DEFAULT_RETRIEVAL_LIMIT,
                note=args.note,
                runs_dir=args.runs_dir,
                provider=provider,
            )
        )
        print(written)
        return 0

    if args.command == "report":
        print(write_report(args.runs_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
