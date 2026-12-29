"""Run and report the embedding eval bench.

One run embeds a fixed gold set through the app's own provider, ranks it with
the app's own chunking and cut, and writes a record that later runs can be
compared against. The ``fake`` baseline is the development stand-in and needs
``NARRE_ALLOW_FAKE=1``; without the switch the app refuses it.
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

import numpy as np

from app.capabilities.knowledge.chunking import chunk_text
from app.kernel.embeddings import get_embedding_provider_from_environment
from app.kernel.embeddings.contract import EmbeddingProvider  # noqa: TC001
from app.kernel.embeddings.fake import FakeEmbeddingProvider
from app.kernel.embeddings.onnx import OnnxEmbeddingProvider
from app.kernel.embeddings.openai_compat import (
    OpenAICompatibleEmbeddingProvider,
    OpenAIEmbeddingSettings,
)
from scripts.embedding_eval.corpus import KINDS, Corpus, fingerprint, load_corpus
from scripts.embedding_eval.fastembed_provider import FastEmbedProvider
from scripts.embedding_eval.metrics import mrr_at, rank_chunks, recall_at

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Literal, NotRequired

SCHEMA = 1
DEFAULT_CHUNK_SIZE = 800
DEFAULT_RETRIEVAL_LIMIT = 5
DEFAULT_BATCH_SIZE = 16
DEFAULT_CORPUS = Path("scripts/embedding_eval/corpus/cases-v2.json")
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
    batch_size: int
    # Additive since the cross-check: schema stays 1 and older records read fine.
    cross_check: NotRequired[CrossCheckRef]
    provider_batch_size: NotRequired[int | None]
    catalog_id: NotRequired[str | None]


class CrossCheckRef(TypedDict):
    """How closely the reference pass agrees, per pair of embeddings of one text."""

    reference_provider: str
    reference_model: str
    mean_cosine_passages: float
    mean_cosine_queries: float
    min_cosine_passages: float
    min_cosine_queries: float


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


def provider_label(provider: EmbeddingProvider) -> str:
    """The catalog entry, never the free description, which can carry the endpoint."""
    return os.environ.get("NARRE_EMBEDDING_PROVIDER", "").strip() or type(provider).__name__


def base_url_host(provider: EmbeddingProvider) -> str:
    """Only the host of the endpoint the provider actually uses."""
    if isinstance(provider, OpenAICompatibleEmbeddingProvider):
        return urlsplit(provider.settings.base_url).hostname or ""
    return ""


def build_chunks(corpus: Corpus, chunk_size: int) -> list[tuple[str, str]]:
    """Split every scene the way the app does, keeping the scene id per chunk."""
    pairs: list[tuple[str, str]] = []
    for scene in corpus.scenes:
        for text in chunk_text(scene.text, chunk_size):
            pairs.append((scene.id, text))
    return pairs


async def embed_in_batches(
    provider: EmbeddingProvider,
    texts: list[str],
    role: Literal["passage", "query"],
    batch_size: int,
) -> list[list[float]]:
    """Embed in slices so one slow model cannot exceed a provider timeout."""
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        vectors.extend(await embed_texts(provider, texts[start : start + batch_size], role))
    return vectors


async def embed_texts(
    provider: EmbeddingProvider, texts: list[str], role: Literal["passage", "query"]
) -> list[list[float]]:
    """Every provider takes the role: FastEmbed templates it, the rest ignore it."""
    return await provider.embed(texts, role=role)


def _require_shape(vectors: list[list[float]], expected: int, what: str) -> None:
    if len(vectors) != expected:
        raise RuntimeError(f"provider returned {len(vectors)} vectors for {expected} {what}")
    widths = {len(vector) for vector in vectors}
    if len(widths) > 1:
        raise RuntimeError(f"provider returned mixed widths for {what}: {sorted(widths)}")
    if widths == {0}:
        raise RuntimeError(f"provider returned zero-width vectors for {what}")
    if not any(value for vector in vectors for value in vector):
        raise RuntimeError(f"provider returned only zero vectors for {what}")


def _require_one_width(chunks: list[list[float]], queries: list[list[float]]) -> int:
    """Reject a provider that embeds chunks and queries into different spaces."""
    chunk_width = len(chunks[0])
    if len(queries[0]) != chunk_width:
        raise RuntimeError(
            f"provider returned width {chunk_width} for chunks but {len(queries[0])} for queries"
        )
    return chunk_width


def _reference_provider(
    base_url: str | None, model: str | None, api_key_env: str | None
) -> tuple[OpenAICompatibleEmbeddingProvider, str] | None:
    """The reference the cross-check flags name, or None when no flag is given.

    The key is named by an environment variable, never carried on the command
    line. The base URL and the model come as a pair: half a cross-check is a
    misuse and refuses by name instead of measuring against nothing.
    """
    if base_url is None and model is None and api_key_env is None:
        return None
    if not base_url or not model:
        raise RuntimeError(
            "the cross-check needs --cross-check-base-url and --cross-check-model together"
        )
    api_key = os.environ.get(api_key_env, "").strip() if api_key_env else ""
    return (
        OpenAICompatibleEmbeddingProvider(
            # The base URL loses its trailing slash, like the app's own read.
            OpenAIEmbeddingSettings(base_url=base_url.rstrip("/"), model=model, api_key=api_key)
        ),
        model,
    )


def _pair_cosines(primary: list[list[float]], reference: list[list[float]]) -> list[float]:
    """One cosine per position: the same text embedded by both providers.

    A zero vector on either side pairs as 0.0, like the ranking's cosine. The
    widths must match — a cosine between different spaces is no number — so a
    reference that answers at another width is a named cross-check failure.
    """
    left = np.asarray(primary, dtype=np.float64)
    right = np.asarray(reference, dtype=np.float64)
    if left.shape != right.shape:
        raise RuntimeError(
            f"the cross-check cannot compare width {left.shape[1]} "
            f"with the reference's width {right.shape[1]}"
        )
    dots = (left * right).sum(axis=1)
    norms = np.linalg.norm(left, axis=1) * np.linalg.norm(right, axis=1)
    cosines = np.zeros(left.shape[0], dtype=np.float64)
    usable = norms > 0.0
    cosines[usable] = dots[usable] / norms[usable]
    return [float(value) for value in cosines]


async def _cross_check(
    reference: OpenAICompatibleEmbeddingProvider,
    reference_model: str,
    chunk_texts: list[str],
    query_texts: list[str],
    chunk_vectors: list[list[float]],
    query_vectors: list[list[float]],
    batch_size: int,
) -> CrossCheckRef:
    """Embed everything a second time through the reference and score the pairs.

    A reference that fails fails the run: the record's minima are what D4's
    rule gates on, and a silent absence would look like agreement.
    """
    try:
        reference_chunks = await embed_in_batches(reference, chunk_texts, "passage", batch_size)
        reference_queries = await embed_in_batches(reference, query_texts, "query", batch_size)
        _require_shape(reference_chunks, len(chunk_texts), "cross-check chunks")
        _require_shape(reference_queries, len(query_texts), "cross-check queries")
    except Exception as error:
        raise RuntimeError(f"the cross-check reference failed: {error}") from error
    passage_cosines = _pair_cosines(chunk_vectors, reference_chunks)
    query_cosines = _pair_cosines(query_vectors, reference_queries)
    return {
        "reference_provider": "openai-compatible",
        "reference_model": reference_model,
        "mean_cosine_passages": float(np.mean(passage_cosines)),
        "mean_cosine_queries": float(np.mean(query_cosines)),
        "min_cosine_passages": min(passage_cosines),
        "min_cosine_queries": min(query_cosines),
    }


def _metrics(per_query: list[QueryResult], limit: int) -> Metrics:
    # The record is named after k=5, so a narrower cut only measures what it can deliver.
    cut = min(DEFAULT_RETRIEVAL_LIMIT, limit)
    ranks = [entry["rank"] for entry in per_query]
    by_kind: dict[str, KindMetrics] = {}
    for kind in KINDS:
        kind_ranks = [entry["rank"] for entry in per_query if entry["kind"] == kind]
        if not kind_ranks:
            continue
        by_kind[kind] = {
            "recall_at_1": recall_at(kind_ranks, 1),
            "recall_at_5": recall_at(kind_ranks, cut),
            "mrr_at_5": mrr_at(kind_ranks, cut),
            "queries": len(kind_ranks),
        }
    return {
        "recall_at_1": recall_at(ranks, 1),
        "recall_at_5": recall_at(ranks, cut),
        "mrr_at_5": mrr_at(ranks, cut),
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
    batch_size: int = DEFAULT_BATCH_SIZE,
    cross_check_base_url: str | None = None,
    cross_check_model: str | None = None,
    cross_check_api_key_env: str | None = None,
) -> Path:
    """Measure one provider and write its record; nothing is written on failure.

    With the cross-check flags, every chunk and every query is embedded a
    second time through the named reference provider and the per-pair cosines
    land in the record; a reference that fails fails the run.
    """
    corpus = load_corpus(corpus_path)
    chunks = build_chunks(corpus, chunk_size)
    chunk_texts = [text for _scene_id, text in chunks]
    query_texts = [query.text for query in corpus.queries]
    reference = _reference_provider(
        cross_check_base_url, cross_check_model, cross_check_api_key_env
    )

    started = time.perf_counter()
    chunk_vectors = await embed_in_batches(provider, chunk_texts, "passage", batch_size)
    query_vectors = await embed_in_batches(provider, query_texts, "query", batch_size)
    embed_ms = int((time.perf_counter() - started) * 1000)

    _require_shape(chunk_vectors, len(chunks), "chunks")
    _require_shape(query_vectors, len(corpus.queries), "queries")
    dimensions = _require_one_width(chunk_vectors, query_vectors)

    cross_check: CrossCheckRef | None = None
    if reference is not None:
        # The reference must embed what the primary path embeds, not the raw
        # corpus text: a provider that templates its texts hands them over —
        # the onnx entry through its role rules, fastembed through its model
        # templates — and a provider without templates embeds the raw texts
        # itself and stays unchanged.
        texts_for = getattr(provider, "texts_for", None)
        cross_check = await _cross_check(
            *reference,
            chunk_texts=texts_for(chunk_texts, "passage") if texts_for else chunk_texts,
            query_texts=texts_for(query_texts, "query") if texts_for else query_texts,
            chunk_vectors=chunk_vectors,
            query_vectors=query_vectors,
            batch_size=batch_size,
        )

    ranked_chunks = list(zip([scene_id for scene_id, _text in chunks], chunk_vectors, strict=True))
    per_query: list[QueryResult] = []
    durations: list[float] = []
    for query, vector in zip(corpus.queries, query_vectors, strict=True):
        query_started = time.perf_counter()
        ranked = rank_chunks(vector, ranked_chunks)
        durations.append((time.perf_counter() - query_started) * 1000)
        rank = next(
            (place for place, scene_id in enumerate(ranked, start=1) if scene_id in query.expected),
            None,
        )
        per_query.append(
            {"id": query.id, "kind": query.kind, "rank": rank, "hit_ids": ranked[:limit]}
        )

    provider_name = provider_label(provider)
    configured = os.environ.get("NARRE_EMBEDDING_MODEL", "").strip()
    # The fake entry matches words, not a model; borrowing a real model id would mislabel it.
    is_fake = isinstance(provider, FakeEmbeddingProvider)
    model = configured if configured and not is_fake else provider_name
    catalog_id = (configured or None) if isinstance(provider, OnnxEmbeddingProvider) else None
    provider_batch_size: int | None = getattr(provider, "batch_size", None)
    created = datetime.now(UTC)
    embedding: EmbeddingRef = {
        "provider": provider_name,
        "model": model,
        "dimensions": dimensions,
        "base_url_host": base_url_host(provider),
        "batch_size": batch_size,
        "provider_batch_size": provider_batch_size,
        "catalog_id": catalog_id,
    }
    if cross_check is not None:
        embedding["cross_check"] = cross_check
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
        "embedding": embedding,
        "retrieval": {"strategy": "dense", "limit": limit},
        "metrics": _metrics(per_query, limit),
        "timings": {"embed_ms": embed_ms, "query_p50_ms": statistics.median(durations)},
        "per_query": per_query,
    }

    return await asyncio.to_thread(_write_record, runs_dir, record, created, model)


def _write_record(runs_dir: Path, record: RunRecord, created: datetime, model: str) -> Path:
    """Write the record under a free name; the writes block, so ``run_bench`` offloads it."""
    runs_dir.mkdir(parents=True, exist_ok=True)
    path = free_path(runs_dir, f"{created:%Y-%m-%d-%H%M}-{slug(model)}", created)
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def free_path(runs_dir: Path, stem: str, created: datetime) -> Path:
    """Never overwrite an earlier run; the minute in the name can be shared."""
    path = runs_dir / f"{stem}.json"
    attempt = 0
    while path.exists():
        attempt += 1
        suffix = f"-{created:%H%M%S}" if attempt == 1 else f"-{created:%H%M%S}-{attempt}"
        path = runs_dir / f"{stem}{suffix}.json"
    return path


REPORT_HEADER = (
    "<!-- Generated by scripts/embedding_eval - DO NOT EDIT. "
    "Run `just embed-eval report` to regenerate. -->"
)
REPORT_COLUMNS = [
    "Date",
    "Provider",
    "Variant",
    "Dim",
    "Corpus",
    "R@1",
    "R@5",
    "R@5 sem",
    "R@5 xling",
    "MRR@5",
    "Min cosine passages",
    "Min cosine queries",
    "p50 ms",
    "Note",
]


def _as_record(payload: object) -> RunRecord:
    """Accept only the shape the report reads; anything else is skipped, not guessed."""
    if not isinstance(payload, dict):
        raise ValueError("not a run record")
    record = cast("dict[str, object]", payload)
    if record.get("schema") != SCHEMA:
        raise ValueError(f"unsupported schema {record.get('schema')!r}")
    for key in ("created", "note", "variant"):
        if not isinstance(record.get(key), str):
            raise ValueError(f"run record has no usable {key}")
    for key in ("corpus", "embedding", "metrics", "timings"):
        if not isinstance(record.get(key), dict):
            raise ValueError(f"run record has no usable {key}")
    if not isinstance(record.get("per_query"), list):
        raise ValueError("run record has no per_query")
    corpus = cast("dict[str, object]", record["corpus"])
    embedding = cast("dict[str, object]", record["embedding"])
    metrics = cast("dict[str, object]", record["metrics"])
    timings = cast("dict[str, object]", record["timings"])
    if not isinstance(corpus.get("sha256"), str):
        raise ValueError("run record has no corpus fingerprint")
    dimensions = embedding.get("dimensions")
    if not isinstance(embedding.get("provider"), str) or not isinstance(dimensions, int):
        raise ValueError("run record has no usable embedding")
    # The cross-check fields are additive: absent is the old record's shape, and
    # only what the report reads is validated, so a broken block skips the row.
    cross_check = embedding.get("cross_check")
    if cross_check is not None:
        if not isinstance(cross_check, dict):
            raise ValueError("run record has a broken cross_check")
        checked = cast("dict[str, object]", cross_check)
        for key in ("min_cosine_passages", "min_cosine_queries"):
            if not isinstance(checked.get(key), (int, float)):
                raise ValueError(f"run record has a broken cross_check {key}")
    for key in ("recall_at_1", "recall_at_5", "mrr_at_5"):
        if not isinstance(metrics.get(key), (int, float)):
            raise ValueError(f"run record has no usable {key}")
    by_kind = metrics.get("by_kind")
    if not isinstance(by_kind, dict):
        raise ValueError("run record has no usable by_kind")
    for kind, entry in cast("dict[str, object]", by_kind).items():
        if not isinstance(entry, dict):
            raise ValueError(f"run record has a broken {kind!r} entry")
        if not isinstance(cast("dict[str, object]", entry).get("recall_at_5"), (int, float)):
            raise ValueError(f"run record has a broken {kind!r} entry")
    if not isinstance(timings.get("query_p50_ms"), (int, float)):
        raise ValueError("run record has no usable query_p50_ms")
    return cast("RunRecord", record)


def _cell(value: str) -> str:
    """Keep one cell on one line; a pipe in a note must not split the row."""
    return value.replace("|", r"\|").replace("\n", " ")


def _kind_cell(record: RunRecord, kind: str) -> str:
    entry = record["metrics"]["by_kind"].get(kind)
    return "-" if entry is None else f"{entry['recall_at_5']:.3f}"


def _min_cosine_cell(
    record: RunRecord, key: Literal["min_cosine_passages", "min_cosine_queries"]
) -> str:
    """The cross-check minimum, or ``-`` for a record from before it existed."""
    cross_check = record["embedding"].get("cross_check")
    value = cross_check.get(key) if cross_check is not None else None
    return "-" if value is None else f"{value:.3f}"


def _row(record: RunRecord) -> str:
    metrics = record["metrics"]
    cells = [
        record["created"].replace("T", " ").removesuffix("Z"),
        _cell(record["embedding"]["provider"]),
        _cell(record["variant"]),
        str(record["embedding"]["dimensions"]),
        record["corpus"]["sha256"][:8],
        f"{metrics['recall_at_1']:.3f}",
        f"{metrics['recall_at_5']:.3f}",
        _kind_cell(record, "semantic"),
        _kind_cell(record, "crosslingual"),
        f"{metrics['mrr_at_5']:.3f}",
        _min_cosine_cell(record, "min_cosine_passages"),
        _min_cosine_cell(record, "min_cosine_queries"),
        f"{record['timings']['query_p50_ms']:.0f}",
        _cell(record["note"]),
    ]
    return "| " + " | ".join(cells) + " |"


def _newest(group: list[RunRecord]) -> str:
    return max(record["created"] for record in group)


def render_report(records: Sequence[RunRecord], headline_sha: str | None = None) -> str:
    """One table per corpus fingerprint, newest run first, never mixed.

    The headline fingerprint leads when given and present; otherwise the largest
    group does. Every other fingerprint gets its own named section.
    """
    groups: dict[str, list[RunRecord]] = {}
    for record in records:
        groups.setdefault(record["corpus"]["sha256"], []).append(record)
    ordered = sorted(
        groups.items(),
        key=lambda item: (len(item[1]), _newest(item[1]), item[0]),
        reverse=True,
    )
    if headline_sha is not None:
        ordered.sort(key=lambda item: item[0] != headline_sha)

    lines = [REPORT_HEADER, "", "# Embedding retrieval bench", ""]
    lines.append(
        "Numbers are comparable only within one corpus fingerprint; runs under other "
        "fingerprints stay listed below, never ranked against these."
    )
    for position, (sha, group) in enumerate(ordered):
        if position >= 1:
            lines.extend(["", "---"])
        heading = (
            f"## Corpus {sha[:8]}"
            if position == 0
            else f"## Other corpora - {sha[:8]} (not comparable)"
        )
        lines.extend(["", heading, "", f"Fingerprint: `{sha}`", ""])
        lines.append("| " + " | ".join(REPORT_COLUMNS) + " |")
        lines.append("| " + " | ".join("---" for _column in REPORT_COLUMNS) + " |")
        for record in sorted(group, key=lambda item: item["created"], reverse=True):
            lines.append(_row(record))
    lines.append("")
    return "\n".join(lines)


def write_report(runs_dir: Path, headline_sha: str | None = None) -> Path:
    """Read every record and rewrite RESULTS.md beside the runs directory."""
    records: list[RunRecord] = []
    for path in sorted(runs_dir.glob("*.json")):
        try:
            records.append(_as_record(json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError) as error:
            print(f"skipping {path}: {error}", file=sys.stderr)
    if not records:
        raise RuntimeError(f"no run records in {runs_dir}; refusing to write an empty report")
    target = runs_dir.parent / "RESULTS.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_report(records, headline_sha), encoding="utf-8")
    return target


def default_fingerprint() -> str | None:
    """The fingerprint the dashboard leads with; None when the corpus is missing."""
    try:
        corpus = load_corpus(DEFAULT_CORPUS)
    except OSError, ValueError:
        return None
    return fingerprint(corpus, DEFAULT_CHUNK_SIZE, DEFAULT_RETRIEVAL_LIMIT)


def build_provider() -> EmbeddingProvider:
    """The app's HTTP entries, plus the bench's in-process fastembed edge."""
    if os.environ.get("NARRE_EMBEDDING_PROVIDER", "").strip() == "fastembed":
        model = os.environ.get("NARRE_EMBEDDING_MODEL", "").strip()
        if not model:
            raise RuntimeError("NARRE_EMBEDDING_MODEL is not set")
        return FastEmbedProvider(model, os.environ.get("FASTEMBED_CACHE_DIR") or None)
    provider = get_embedding_provider_from_environment()
    if provider is None:
        raise RuntimeError(
            "NARRE_EMBEDDING_PROVIDER names no provider; the bench needs one "
            "(name fake together with NARRE_ALLOW_FAKE=1 for the baseline)"
        )
    return provider


def _batch_size(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 128:
        raise argparse.ArgumentTypeError("batch size must be between 1 and 128")
    return number


def _limit(value: str) -> int:
    """Accept only the range the app's own search accepts (1 to 20)."""
    number = int(value)
    if not 1 <= number <= 20:
        raise argparse.ArgumentTypeError("limit must be between 1 and 20")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="embedding_eval")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="measure one provider and write its record")
    run.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    run.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    run.add_argument("--limit", type=_limit, default=DEFAULT_RETRIEVAL_LIMIT)
    run.add_argument("--batch-size", type=_batch_size, default=DEFAULT_BATCH_SIZE)
    run.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR)
    run.add_argument("--note", default="")
    run.add_argument("--cross-check-base-url", default=None)
    run.add_argument("--cross-check-model", default=None)
    run.add_argument("--cross-check-api-key-env", default=None)

    report = commands.add_parser("report", help="regenerate RESULTS.md from the records")
    report.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR)

    args = parser.parse_args(argv)

    if args.command == "run":
        try:
            provider = build_provider()
        except RuntimeError as error:
            print(error, file=sys.stderr)
            return 2
        problems = provider.configuration_problems()
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 2
        try:
            written = asyncio.run(
                run_bench(
                    corpus_path=args.corpus,
                    chunk_size=args.chunk_size,
                    limit=args.limit,
                    batch_size=args.batch_size,
                    note=args.note,
                    runs_dir=args.runs_dir,
                    provider=provider,
                    cross_check_base_url=args.cross_check_base_url,
                    cross_check_model=args.cross_check_model,
                    cross_check_api_key_env=args.cross_check_api_key_env,
                )
            )
        except RuntimeError as error:
            # A reference that fails fails the run, exit 2, nothing written.
            print(error, file=sys.stderr)
            return 2
        print(written)
        return 0

    if args.command == "report":
        try:
            print(write_report(args.runs_dir, default_fingerprint()))
        except RuntimeError as error:
            print(error, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
