"""Tests for the embedding eval bench."""

import asyncio
import json
import re
import shutil
import types
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence
    from typing import Any

    from app.kernel.embeddings.catalog import CatalogEntry
    from app.kernel.testing.vendor import EmbeddingsVendor

from app.capabilities.knowledge.chunking import chunk_text
from app.kernel.embeddings.catalog import load_catalog
from app.kernel.embeddings.fake import FakeEmbeddingProvider
from app.kernel.embeddings.onnx import OnnxEmbeddingProvider
from app.kernel.embeddings.openai_compat import (
    DEFAULT_BASE_URL,
    OpenAICompatibleEmbeddingProvider,
    OpenAIEmbeddingSettings,
)
from app.kernel.testing.vendor import embeddings_vendor as vendor_embeddings
from scripts.embedding_eval.__main__ import (
    DEFAULT_CORPUS,
    REPORT_COLUMNS,
    RunRecord,
    base_url_host,
    build_chunks,
    build_provider,
    default_fingerprint,
    embed_in_batches,
    embed_texts,
    main,
    render_report,
    run_bench,
    slug,
    write_report,
)
from scripts.embedding_eval.corpus import CorpusError, fingerprint, load_corpus
from scripts.embedding_eval.fastembed_provider import INSTALL_HINT, FastEmbedProvider
from scripts.embedding_eval.metrics import cosine, mrr_at, rank_chunks, recall_at


def test_cosine_is_one_for_identical_vectors() -> None:
    assert cosine([1.0, 2.0], [1.0, 2.0]) == pytest.approx(1.0)


def test_cosine_is_zero_for_orthogonal_vectors() -> None:
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_cosine_is_zero_for_a_zero_vector() -> None:
    assert cosine([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_rank_chunks_keeps_every_chunk_in_its_own_slot() -> None:
    chunks = [("s1", [1.0, 0.0]), ("s1", [1.0, 0.0]), ("s2", [0.9, 0.1])]
    assert rank_chunks([1.0, 0.0], chunks) == ["s1", "s1", "s2"]


def test_rank_chunks_orders_by_chunk_score() -> None:
    chunks = [("s1", [0.0, 1.0]), ("s2", [1.0, 0.0])]
    assert rank_chunks([1.0, 0.0], chunks) == ["s2", "s1"]


def test_rank_chunks_breaks_a_tie_by_scene_id() -> None:
    chunks = [("s2", [1.0, 0.0]), ("s1", [1.0, 0.0])]
    assert rank_chunks([1.0, 0.0], chunks) == ["s1", "s2"]


def test_recall_at_counts_ranks_within_k() -> None:
    assert recall_at([1, None, 3], 5) == pytest.approx(2 / 3)
    assert recall_at([1, 3], 1) == pytest.approx(0.5)


def test_mrr_at_averages_reciprocal_ranks() -> None:
    assert mrr_at([1, None, 3], 5) == pytest.approx((1.0 + 0.0 + 1 / 3) / 3)


def test_mrr_at_is_zero_without_ranks() -> None:
    assert mrr_at([], 5) == 0.0


def _write_cases(tmp_path: Path, *, change: dict[str, object] | None = None) -> Path:
    cases: dict[str, object] = {
        "scenes": [
            {"id": "s1", "lang": "de", "text": "Der Hafen lag still.", "source": "test"},
            {"id": "s2", "lang": "fr", "text": "Le port était calme.", "source": "test"},
        ],
        "queries": [
            {
                "id": "q1",
                "lang": "de",
                "kind": "semantic",
                "text": "Wo war es ruhig?",
                "expected": ["s1"],
            }
        ],
    }
    cases.update(change or {})
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
    return path


def test_load_corpus_reads_scenes_and_queries(tmp_path: Path) -> None:
    corpus = load_corpus(_write_cases(tmp_path))
    assert [scene.id for scene in corpus.scenes] == ["s1", "s2"]
    assert corpus.queries[0].expected == ("s1",)


def test_load_corpus_rejects_an_unknown_kind(tmp_path: Path) -> None:
    path = _write_cases(
        tmp_path,
        change={
            "queries": [{"id": "q1", "lang": "de", "kind": "typo", "text": "x", "expected": ["s1"]}]
        },
    )
    with pytest.raises(CorpusError, match="kind"):
        load_corpus(path)


def test_load_corpus_rejects_an_expected_scene_that_does_not_exist(tmp_path: Path) -> None:
    path = _write_cases(
        tmp_path,
        change={
            "queries": [
                {"id": "q1", "lang": "de", "kind": "lexical", "text": "x", "expected": ["s9"]}
            ]
        },
    )
    with pytest.raises(CorpusError, match="s9"):
        load_corpus(path)


def test_load_corpus_rejects_duplicate_ids(tmp_path: Path) -> None:
    path = _write_cases(
        tmp_path,
        change={
            "scenes": [
                {"id": "s1", "lang": "de", "text": "a", "source": "t"},
                {"id": "s1", "lang": "de", "text": "b", "source": "t"},
            ]
        },
    )
    with pytest.raises(CorpusError, match="duplicate"):
        load_corpus(path)


def test_fingerprint_is_stable_and_changes_with_chunk_size(tmp_path: Path) -> None:
    corpus = load_corpus(_write_cases(tmp_path))
    assert fingerprint(corpus, 800, 5) == fingerprint(load_corpus(_write_cases(tmp_path)), 800, 5)
    assert fingerprint(corpus, 800, 5) != fingerprint(corpus, 400, 5)


def test_fingerprint_survives_german_and_french_text(tmp_path: Path) -> None:
    path = _write_cases(tmp_path)
    corpus = load_corpus(path)
    assert "Hafen" in corpus.scenes[0].text
    assert fingerprint(corpus, 800, 5) == fingerprint(load_corpus(path), 800, 5)


class _StubProvider:
    def __init__(self, width: int = 3, drop: int = 0) -> None:
        self.width = width
        self.drop = drop

    def describe(self) -> str:
        return "stub"

    def configuration_problems(self) -> list[str]:
        return []

    async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
        base = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        return [base[i % 3][: self.width] for i in range(len(texts) - self.drop)]


def test_slug_makes_a_model_id_filename_safe() -> None:
    assert slug("openai/text-embedding-3-small") == "openai-text-embedding-3-small"
    assert slug("BAAI/bge-m3") == "baai-bge-m3"


async def test_run_bench_writes_one_record(tmp_path: Path) -> None:
    corpus_path = _write_cases(tmp_path)
    written = await run_bench(
        corpus_path=corpus_path,
        chunk_size=800,
        limit=5,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=_StubProvider(),
    )
    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["schema"] == 1
    assert record["corpus"]["chunk_size"] == 800
    assert record["corpus"]["sha256"] == fingerprint(load_corpus(corpus_path), 800, 5)
    assert record["retrieval"] == {"strategy": "dense", "limit": 5}
    assert record["embedding"]["batch_size"] == 16
    assert record["per_query"][0]["id"] == "q1"
    assert record["metrics"]["recall_at_5"] == 1.0
    assert set(record["metrics"]["by_kind"]) == {"semantic"}


async def test_run_bench_refuses_a_short_provider_response(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        await run_bench(
            corpus_path=_write_cases(tmp_path),
            chunk_size=800,
            limit=5,
            note="unit",
            runs_dir=tmp_path / "runs",
            provider=_StubProvider(drop=1),
        )
    assert not (tmp_path / "runs").exists() or not any((tmp_path / "runs").iterdir())


async def test_run_bench_records_a_rank_beyond_the_limit(tmp_path: Path) -> None:
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps(
            {
                "scenes": [
                    {"id": "s1", "lang": "de", "text": "a", "source": "t"},
                    {"id": "s2", "lang": "de", "text": "b", "source": "t"},
                ],
                "queries": [
                    {"id": "q1", "lang": "de", "kind": "lexical", "text": "x", "expected": ["s2"]}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    written = await run_bench(
        corpus_path=path,
        chunk_size=800,
        limit=1,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=_StubProvider(),
    )
    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["per_query"][0]["rank"] == 2
    assert record["per_query"][0]["hit_ids"] == ["s1"]
    assert record["retrieval"]["limit"] == 1
    assert record["metrics"]["recall_at_1"] == 0.0
    assert record["metrics"]["recall_at_5"] == 0.0


def _report_record(
    *,
    created: str,
    variant: str,
    sha: str,
    recall_at_5: float,
    semantic: float,
    crosslingual: float,
) -> RunRecord:
    return cast(
        "RunRecord",
        {
            "schema": 1,
            "created": created,
            "variant": variant,
            "note": "unit",
            "corpus": {
                "file": "cases.json",
                "sha256": sha,
                "scenes": 2,
                "queries": 3,
                "chunk_size": 800,
                "limit": 5,
            },
            "embedding": {
                "provider": "stub",
                "model": variant,
                "dimensions": 3,
                "base_url_host": "",
            },
            "retrieval": {"strategy": "dense", "limit": 5},
            "metrics": {
                "recall_at_1": 0.0,
                "recall_at_5": recall_at_5,
                "mrr_at_5": 0.5,
                "by_kind": {
                    "semantic": {
                        "recall_at_1": 0.0,
                        "recall_at_5": semantic,
                        "mrr_at_5": 0.5,
                        "queries": 1,
                    },
                    "crosslingual": {
                        "recall_at_1": 0.0,
                        "recall_at_5": crosslingual,
                        "mrr_at_5": 0.5,
                        "queries": 1,
                    },
                },
            },
            "timings": {"embed_ms": 10, "query_p50_ms": 1.5},
            "per_query": [],
        },
    )


def test_render_report_orders_runs_newest_first() -> None:
    text = render_report(
        [
            _report_record(
                created="2026-12-01T10:00:00Z",
                variant="old",
                sha="aaaa",
                recall_at_5=0.1,
                semantic=0.1,
                crosslingual=0.1,
            ),
            _report_record(
                created="2026-12-02T10:00:00Z",
                variant="new",
                sha="aaaa",
                recall_at_5=0.2,
                semantic=0.2,
                crosslingual=0.2,
            ),
        ]
    )
    assert text.startswith("<!-- Generated by scripts/embedding_eval")
    assert text.index("new") < text.index("old")


def test_render_report_separates_a_foreign_fingerprint() -> None:
    text = render_report(
        [
            _report_record(
                created="2026-12-01T10:00:00Z",
                variant="current",
                sha="aaaa",
                recall_at_5=0.1,
                semantic=0.1,
                crosslingual=0.1,
            ),
            _report_record(
                created="2026-11-01T10:00:00Z",
                variant="foreign",
                sha="bbbb",
                recall_at_5=0.2,
                semantic=0.2,
                crosslingual=0.2,
            ),
        ]
    )
    assert text.index("current") < text.index("## Other corpora - bbbb")
    assert text.index("## Other corpora - bbbb") < text.index("foreign")


def test_render_report_formats_three_decimals() -> None:
    text = render_report(
        [
            _report_record(
                created="2026-12-01T10:00:00Z",
                variant="v",
                sha="aaaa",
                recall_at_5=2 / 3,
                semantic=1 / 3,
                crosslingual=1.0,
            )
        ]
    )
    assert "0.667" in text
    assert "0.333" in text
    assert "1.000" in text


def test_render_report_is_deterministic() -> None:
    records = [
        _report_record(
            created="2026-12-01T10:00:00Z",
            variant="a",
            sha="aaaa",
            recall_at_5=0.1,
            semantic=0.1,
            crosslingual=0.1,
        ),
        _report_record(
            created="2026-11-01T10:00:00Z",
            variant="b",
            sha="bbbb",
            recall_at_5=0.2,
            semantic=0.2,
            crosslingual=0.2,
        ),
    ]
    assert render_report(records) == render_report(records)


def test_committed_gold_set_is_balanced() -> None:
    corpus = load_corpus(Path("scripts/embedding_eval/corpus/cases.json"))
    assert len(corpus.scenes) == 24
    assert len(corpus.queries) == 27
    assert Counter(scene.lang for scene in corpus.scenes) == {"de": 8, "en": 8, "fr": 8}
    assert Counter(query.kind for query in corpus.queries) == {
        "lexical": 9,
        "semantic": 9,
        "crosslingual": 9,
    }
    assert all(600 <= len(scene.text) <= 1200 for scene in corpus.scenes)


SCENES_JSON = Path("scripts/embedding_eval/corpus/cases.json")


def test_committed_gold_set_names_every_scene() -> None:
    corpus = load_corpus(SCENES_JSON)
    named = {scene_id for query in corpus.queries for scene_id in query.expected}
    assert named == {scene.id for scene in corpus.scenes}


def test_committed_gold_set_splits_scenes_in_every_language() -> None:
    corpus = load_corpus(SCENES_JSON)
    for lang in ("de", "en", "fr"):
        splits = [
            scene
            for scene in corpus.scenes
            if scene.lang == lang and len(chunk_text(scene.text, 800)) > 1
        ]
        assert splits, f"no {lang} scene exercises the chunker at the default size"


class _WidthProvider:
    def __init__(self, chunk_width: int, query_width: int) -> None:
        self.chunk_width = chunk_width
        self.query_width = query_width
        self.calls = 0

    def describe(self) -> str:
        return "stub"

    def configuration_problems(self) -> list[str]:
        return []

    async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
        self.calls += 1
        width = self.chunk_width if self.calls == 1 else self.query_width
        return [[1.0] * width for _ in texts]


async def test_run_bench_refuses_widths_that_differ_between_batches(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="width"):
        await run_bench(
            corpus_path=_write_cases(tmp_path),
            chunk_size=800,
            limit=5,
            note="unit",
            runs_dir=tmp_path / "runs",
            provider=_WidthProvider(2, 3),
        )
    assert not (tmp_path / "runs").exists() or not any((tmp_path / "runs").iterdir())


async def test_run_bench_refuses_zero_width_vectors(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="zero-width"):
        await run_bench(
            corpus_path=_write_cases(tmp_path),
            chunk_size=800,
            limit=5,
            note="unit",
            runs_dir=tmp_path / "runs",
            provider=_WidthProvider(0, 0),
        )
    assert not (tmp_path / "runs").exists() or not any((tmp_path / "runs").iterdir())


class _NamedProvider(_StubProvider):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name

    def describe(self) -> str:
        return self.name


async def test_run_bench_does_not_borrow_a_model_name_for_the_fake_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "bge-m3")
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "fake")
    written = await run_bench(
        corpus_path=_write_cases(tmp_path),
        chunk_size=800,
        limit=5,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=FakeEmbeddingProvider(),
    )
    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["embedding"]["model"] == "fake"
    assert record["variant"].startswith("fake ")


async def test_run_bench_keeps_a_configured_model_for_a_real_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "bge-m3")
    written = await run_bench(
        corpus_path=_write_cases(tmp_path),
        chunk_size=800,
        limit=5,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=_NamedProvider("openai-compatible"),
    )
    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["embedding"]["model"] == "bge-m3"


async def test_run_bench_keeps_two_runs_from_the_same_minute(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    first = await run_bench(
        corpus_path=_write_cases(tmp_path),
        chunk_size=800,
        limit=5,
        note="first",
        runs_dir=runs_dir,
        provider=_StubProvider(),
    )
    second = await run_bench(
        corpus_path=_write_cases(tmp_path),
        chunk_size=800,
        limit=5,
        note="second",
        runs_dir=runs_dir,
        provider=_StubProvider(),
    )
    assert first != second
    notes = {json.loads(path.read_text(encoding="utf-8"))["note"] for path in (first, second)}
    assert notes == {"first", "second"}


def test_main_reports_an_unknown_provider_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom() -> None:
        raise RuntimeError("NARRE_EMBEDDING_PROVIDER must name an entry")

    monkeypatch.setattr(
        "scripts.embedding_eval.__main__.get_embedding_provider_from_environment", boom
    )
    assert main(["run"]) == 2


def test_write_report_refuses_an_empty_runs_dir(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    with pytest.raises(RuntimeError, match="no run records"):
        write_report(runs)
    assert not (tmp_path / "RESULTS.md").exists()


def test_write_report_skips_a_file_that_is_not_a_run_record(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    good = _report_record(
        created="2026-12-01T10:00:00Z",
        variant="good",
        sha="aaaa",
        recall_at_5=0.1,
        semantic=0.1,
        crosslingual=0.1,
    )
    (runs / "good.json").write_text(json.dumps(good), encoding="utf-8")
    (runs / "foreign.json").write_text(json.dumps({"foo": 1}), encoding="utf-8")
    written = write_report(runs)
    text = written.read_text(encoding="utf-8")
    assert "good" in text
    assert "foo" not in text


def test_render_report_names_the_provider() -> None:
    text = render_report(
        [
            _report_record(
                created="2026-12-01T10:00:00Z",
                variant="v",
                sha="aaaa",
                recall_at_5=0.1,
                semantic=0.1,
                crosslingual=0.1,
            )
        ]
    )
    assert "Provider" in text
    assert "stub" in text


def test_render_report_escapes_a_pipe_in_the_note() -> None:
    record = _report_record(
        created="2026-12-01T10:00:00Z",
        variant="v",
        sha="aaaa",
        recall_at_5=0.1,
        semantic=0.1,
        crosslingual=0.1,
    )
    record["note"] = "a | b"
    assert r"a \| b" in render_report([record])


def test_render_report_is_independent_of_input_order() -> None:
    first = _report_record(
        created="2026-12-01T10:00:00Z",
        variant="a",
        sha="aaaa",
        recall_at_5=0.1,
        semantic=0.1,
        crosslingual=0.1,
    )
    second = _report_record(
        created="2026-11-01T10:00:00Z",
        variant="b",
        sha="bbbb",
        recall_at_5=0.2,
        semantic=0.2,
        crosslingual=0.2,
    )
    assert render_report([first, second]) == render_report([second, first])


def test_render_report_makes_the_largest_group_primary() -> None:
    older_one = _report_record(
        created="2026-11-01T10:00:00Z",
        variant="older-one",
        sha="aaaa",
        recall_at_5=0.1,
        semantic=0.1,
        crosslingual=0.1,
    )
    older_two = _report_record(
        created="2026-11-02T10:00:00Z",
        variant="older-two",
        sha="aaaa",
        recall_at_5=0.2,
        semantic=0.2,
        crosslingual=0.2,
    )
    newest = _report_record(
        created="2026-12-01T10:00:00Z",
        variant="newest",
        sha="bbbb",
        recall_at_5=0.3,
        semantic=0.3,
        crosslingual=0.3,
    )
    text = render_report([older_one, older_two, newest])
    assert text.index("## Corpus aaaa") < text.index("## Other corpora - bbbb")
    assert text.index("## Other corpora - bbbb") < text.index("newest")
    assert "\n---\n" in text


def test_run_limit_rejects_zero_and_values_above_the_app_range() -> None:
    for limit in ("0", "21"):
        with pytest.raises(SystemExit):
            main(["run", "--limit", limit])


def test_write_report_skips_a_record_with_broken_nested_fields(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    good = _report_record(
        created="2026-12-01T10:00:00Z",
        variant="good",
        sha="aaaa",
        recall_at_5=0.1,
        semantic=0.1,
        crosslingual=0.1,
    )
    broken = dict(good)
    broken["metrics"] = {}
    (runs / "good.json").write_text(json.dumps(good), encoding="utf-8")
    (runs / "broken.json").write_text(json.dumps(broken), encoding="utf-8")
    text = write_report(runs).read_text(encoding="utf-8")
    assert "good" in text


def test_write_report_skips_a_record_from_a_newer_schema(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    good = _report_record(
        created="2026-12-01T10:00:00Z",
        variant="good",
        sha="aaaa",
        recall_at_5=0.1,
        semantic=0.1,
        crosslingual=0.1,
    )
    future = dict(good)
    future["schema"] = 2
    (runs / "good.json").write_text(json.dumps(good), encoding="utf-8")
    (runs / "future.json").write_text(json.dumps(future), encoding="utf-8")
    text = write_report(runs).read_text(encoding="utf-8")
    assert "good" in text


class _ZeroProvider:
    def describe(self) -> str:
        return "stub"

    def configuration_problems(self) -> list[str]:
        return []

    async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
        return [[0.0, 0.0, 0.0] for _ in texts]


async def test_run_bench_refuses_only_zero_vectors(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="zero"):
        await run_bench(
            corpus_path=_write_cases(tmp_path),
            chunk_size=800,
            limit=5,
            note="unit",
            runs_dir=tmp_path / "runs",
            provider=_ZeroProvider(),
        )
    assert not (tmp_path / "runs").exists() or not any((tmp_path / "runs").iterdir())


def test_free_path_never_reuses_a_taken_name(tmp_path: Path) -> None:
    from scripts.embedding_eval.__main__ import free_path

    runs = tmp_path / "runs"
    runs.mkdir()
    created = datetime(2026, 12, 1, 13, 41, 43, tzinfo=UTC)
    first = free_path(runs, "2026-12-01-1341-fake", created)
    first.write_text("{}", encoding="utf-8")
    second = free_path(runs, "2026-12-01-1341-fake", created)
    second.write_text("{}", encoding="utf-8")
    third = free_path(runs, "2026-12-01-1341-fake", created)
    assert first.name == "2026-12-01-1341-fake.json"
    assert second.name == "2026-12-01-1341-fake-134143.json"
    assert third.name == "2026-12-01-1341-fake-134143-2.json"


async def test_run_bench_counts_a_second_chunk_in_the_retrieval_cut(tmp_path: Path) -> None:
    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps(
            {
                "scenes": [
                    {
                        "id": "s1",
                        "lang": "de",
                        "text": "a" * 500 + "\n\n" + "b" * 400,
                        "source": "t",
                    },
                    {"id": "s2", "lang": "de", "text": "c", "source": "t"},
                ],
                "queries": [
                    {"id": "q1", "lang": "de", "kind": "lexical", "text": "x", "expected": ["s2"]}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    written = await run_bench(
        corpus_path=path,
        chunk_size=800,
        limit=2,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=_StubProvider(),
    )
    record = json.loads(written.read_text(encoding="utf-8"))
    assert record["per_query"][0]["rank"] == 3
    assert record["per_query"][0]["hit_ids"] == ["s1", "s1"]
    assert record["metrics"]["recall_at_5"] == 0.0


class _LeakyProvider:
    def describe(self) -> str:
        return "openai-compatible model=m base_url=https://user:pass@example.test/v1?token=abc"

    def configuration_problems(self) -> list[str]:
        return []

    async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]


async def test_run_bench_does_not_store_the_endpoint_description(tmp_path: Path) -> None:
    written = await run_bench(
        corpus_path=_write_cases(tmp_path),
        chunk_size=800,
        limit=5,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=_LeakyProvider(),
    )
    record = json.loads(written.read_text(encoding="utf-8"))
    assert "http" not in record["embedding"]["provider"]
    assert record["embedding"]["base_url_host"] == ""


def test_base_url_host_reads_the_providers_effective_endpoint() -> None:
    default = OpenAICompatibleEmbeddingProvider(
        OpenAIEmbeddingSettings(base_url=DEFAULT_BASE_URL, model="m", api_key="")
    )
    assert base_url_host(default) == "api.openai.com"
    custom = OpenAICompatibleEmbeddingProvider(
        OpenAIEmbeddingSettings(
            base_url="https://user:secret@gateway.test/v1", model="m", api_key=""
        )
    )
    assert base_url_host(custom) == "gateway.test"
    assert base_url_host(_StubProvider()) == ""


SCENES_V2 = Path("scripts/embedding_eval/corpus/cases-v2.json")


def test_committed_v2_gold_set_is_balanced() -> None:
    corpus = load_corpus(SCENES_V2)
    assert len(corpus.scenes) == 36
    assert len(corpus.queries) == 54
    assert Counter(scene.lang for scene in corpus.scenes) == {"de": 12, "en": 12, "fr": 12}
    assert Counter(query.kind for query in corpus.queries) == {
        "lexical": 18,
        "semantic": 18,
        "crosslingual": 18,
    }
    assert Counter(query.lang for query in corpus.queries) == {"de": 18, "en": 18, "fr": 18}
    for lang in ("de", "en", "fr"):
        assert Counter(query.kind for query in corpus.queries if query.lang == lang) == {
            "lexical": 6,
            "semantic": 6,
            "crosslingual": 6,
        }
    assert all(600 <= len(scene.text) <= 1200 for scene in corpus.scenes)


def test_committed_v2_distractors_are_never_expected() -> None:
    corpus = load_corpus(SCENES_V2)
    named = {scene_id for query in corpus.queries for scene_id in query.expected}
    unnamed = {scene.id for scene in corpus.scenes} - named
    assert unnamed == {f"{lang}-d{n}" for lang in ("de", "en", "fr") for n in range(1, 5)}


def test_committed_v2_keeps_v1_intact() -> None:
    v1 = load_corpus(SCENES_JSON)
    v2 = load_corpus(SCENES_V2)
    assert {(s.id, s.lang, s.text, s.source) for s in v1.scenes} <= {
        (s.id, s.lang, s.text, s.source) for s in v2.scenes
    }
    assert {(q.id, q.lang, q.kind, q.text, q.expected) for q in v1.queries} <= {
        (q.id, q.lang, q.kind, q.text, q.expected) for q in v2.queries
    }


class _StubEmbedder:
    def embed(self, documents: Sequence[str]) -> list[list[float]]:
        return [[1.0, 2.0] for _ in documents]


async def test_fastembed_provider_wraps_an_embedder() -> None:
    provider = FastEmbedProvider("Xenova/multilingual-e5-small", embedder=_StubEmbedder())
    assert provider.describe() == "fastembed model=Xenova/multilingual-e5-small"
    assert provider.configuration_problems() == []
    assert await provider.embed(["a", "b"]) == [[1.0, 2.0], [1.0, 2.0]]


def test_fastembed_texts_for_names_the_templated_texts() -> None:
    """The cross-check asks texts_for, so the reference embeds the same
    templated texts the primary path embeds — prefix logic stays single-sourced."""
    provider = FastEmbedProvider("intfloat/multilingual-e5-small", embedder=_StubEmbedder())
    assert provider.texts_for(["Der Hafen"], "query") == ["query: Der Hafen"]
    assert provider.texts_for(["Der Hafen"], "passage") == ["passage: Der Hafen"]


def test_fastembed_provider_reports_a_missing_model() -> None:
    assert FastEmbedProvider("").configuration_problems() == ["NARRE_EMBEDDING_MODEL is not set"]


def test_build_provider_selects_fastembed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "fastembed")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", "Xenova/multilingual-e5-small")
    provider = build_provider()
    assert isinstance(provider, FastEmbedProvider)
    assert provider.describe() == "fastembed model=Xenova/multilingual-e5-small"


def test_build_provider_requires_a_model_for_fastembed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "fastembed")
    monkeypatch.delenv("NARRE_EMBEDDING_MODEL", raising=False)
    with pytest.raises(RuntimeError, match="NARRE_EMBEDDING_MODEL"):
        build_provider()


def test_build_provider_refuses_a_missing_embedding_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("NARRE_EMBEDDING_PROVIDER", raising=False)
    monkeypatch.delenv("NARRE_ALLOW_FAKE", raising=False)
    with pytest.raises(RuntimeError, match="names no provider"):
        build_provider()


def test_build_provider_keeps_the_app_catalog_for_http_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "fake")
    monkeypatch.setenv("NARRE_ALLOW_FAKE", "1")
    assert type(build_provider()).__name__ == "FakeEmbeddingProvider"


_STOPWORDS_TEXT = """
der die das den dem des ein eine einen einem einer eines und oder aber als auch
noch nur schon sehr mehr wie was wer wo warum wann welcher welche welches wem wen
ist sind war waren wird werden wurde wurden hat haben hatte hatten kann können
soll sollen muss müssen will wollen darf dürfen nicht kein keine mit von zu zum
zur auf aus bei nach vor über unter durch für gegen ohne um im in am an er sie
es wir ihr ich du man sich sein seine seinen ihrem ihren ihre dass wenn weil ob
doch hier dort dann da so
the a an and or but if then than that this these those of to in on at by for with
from as is are was were be been being it its he she they we you i his her their
our your my me him them us do does did have has had not no such very can could
will would shall should may might must into over under about above after before
between during through up down out off again further once here there when where
why how what which who whom whose all any both each few more most other some own
same too only just
le la les un une des du de d l et ou mais si alors que qui quoi dont où quand
pourquoi comment quel quelle quels quelles est sont était étaient être été a ont
avait avaient avoir il elle ils elles on nous vous je tu se sa son ses leur leurs
ce cet cette ces cela pour par avec sans sous sur dans entre chez vers contre
pendant depuis avant après plus moins très bien tout tous toute toutes ne pas non
oui au aux en y
"""
_STOPWORDS = frozenset(_STOPWORDS_TEXT.split())


def _content_tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[^\W\d_]+", text.casefold())
        if len(token) >= 4 and token not in _STOPWORDS
    }


def test_v2_new_queries_hold_their_kind() -> None:
    v1_ids = {query.id for query in load_corpus(SCENES_JSON).queries}
    corpus = load_corpus(SCENES_V2)
    scenes = {scene.id: scene for scene in corpus.scenes}
    for query in corpus.queries:
        if query.id in v1_ids:
            continue
        scene = scenes[query.expected[0]]
        if query.kind == "lexical":
            assert _content_tokens(query.text) & _content_tokens(scene.text), query.id
        elif query.kind == "semantic":
            assert not _content_tokens(query.text) & _content_tokens(scene.text), query.id
        else:
            assert query.lang != scene.lang, query.id


class _CountingFactory:
    def __init__(self) -> None:
        self.constructions = 0

    def __call__(self, **kwargs: object) -> _StubEmbedder:
        self.constructions += 1
        return _StubEmbedder()

    @staticmethod
    def list_supported_models() -> list[dict[str, str]]:
        return [{"model": "intfloat/multilingual-e5-large"}]


async def test_fastembed_provider_loads_the_model_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _CountingFactory()
    module = types.SimpleNamespace(TextEmbedding=factory)

    def import_module(name: str) -> types.SimpleNamespace:
        return module

    monkeypatch.setattr(
        "scripts.embedding_eval.fastembed_provider.importlib",
        types.SimpleNamespace(import_module=import_module),
    )
    provider = FastEmbedProvider("intfloat/multilingual-e5-large")
    await provider.embed(["a"])
    await provider.embed(["b"])
    assert factory.constructions == 1


def test_fastembed_provider_reports_a_missing_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(name: str) -> None:
        raise ModuleNotFoundError(name)

    monkeypatch.setattr(
        "scripts.embedding_eval.fastembed_provider.importlib",
        types.SimpleNamespace(import_module=missing),
    )
    provider = FastEmbedProvider("intfloat/multilingual-e5-large")
    problems = provider.configuration_problems()
    assert problems == [INSTALL_HINT]
    assert "uv sync --extra bench" in problems[0]


def test_fastembed_provider_names_the_supported_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = types.SimpleNamespace(TextEmbedding=_CountingFactory)

    def import_module(name: str) -> types.SimpleNamespace:
        return module

    monkeypatch.setattr(
        "scripts.embedding_eval.fastembed_provider.importlib",
        types.SimpleNamespace(import_module=import_module),
    )
    problems = FastEmbedProvider("BAAI/bge-m3").configuration_problems()
    assert len(problems) == 1
    assert "BAAI/bge-m3" in problems[0]
    assert "intfloat/multilingual-e5-large" in problems[0]


def test_render_report_leads_with_the_headline_fingerprint() -> None:
    small = _report_record(
        created="2026-12-01T10:00:00Z",
        variant="headline",
        sha="cccc",
        recall_at_5=0.1,
        semantic=0.1,
        crosslingual=0.1,
    )
    bigger_one = _report_record(
        created="2026-11-01T10:00:00Z",
        variant="older-one",
        sha="aaaa",
        recall_at_5=0.2,
        semantic=0.2,
        crosslingual=0.2,
    )
    bigger_two = _report_record(
        created="2026-11-02T10:00:00Z",
        variant="older-two",
        sha="aaaa",
        recall_at_5=0.2,
        semantic=0.2,
        crosslingual=0.2,
    )
    text = render_report([small, bigger_one, bigger_two], headline_sha="cccc")
    assert text.index("## Corpus cccc") < text.index("## Other corpora - aaaa")
    assert text.index("headline") < text.index("older-two")


class _RecordingEmbedder:
    def __init__(self) -> None:
        self.seen: list[list[str]] = []

    def embed(self, documents: Sequence[str]) -> list[list[float]]:
        self.seen.append(list(documents))
        return [[1.0, 2.0] for _ in documents]


async def test_fastembed_applies_the_model_templates() -> None:
    recorder = _RecordingEmbedder()
    provider = FastEmbedProvider("intfloat/multilingual-e5-large", embedder=recorder)
    await provider.embed(["a"], role="passage")
    await provider.embed(["b"], role="query")
    assert recorder.seen == [["passage: a"], ["query: b"]]


async def test_fastembed_leaves_unlisted_models_raw() -> None:
    recorder = _RecordingEmbedder()
    provider = FastEmbedProvider(
        "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        embedder=recorder,
    )
    await provider.embed(["a"], role="query")
    assert recorder.seen == [["a"]]


async def test_run_bench_gives_the_fastembed_provider_its_roles(tmp_path: Path) -> None:
    recorder = _RecordingEmbedder()
    provider = FastEmbedProvider("intfloat/multilingual-e5-large", embedder=recorder)
    await run_bench(
        corpus_path=_write_cases(tmp_path),
        chunk_size=800,
        limit=5,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=provider,
    )
    assert all(text.startswith("passage: ") for text in recorder.seen[0])
    assert all(text.startswith("query: ") for text in recorder.seen[1])


def test_fastembed_accepts_a_model_name_in_another_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = types.SimpleNamespace(TextEmbedding=_CountingFactory)

    def import_module(name: str) -> types.SimpleNamespace:
        return module

    monkeypatch.setattr(
        "scripts.embedding_eval.fastembed_provider.importlib",
        types.SimpleNamespace(import_module=import_module),
    )
    provider = FastEmbedProvider("Intfloat/Multilingual-E5-Large")
    assert provider.configuration_problems() == []


def test_default_fingerprint_is_the_default_corpus() -> None:
    corpus = load_corpus(DEFAULT_CORPUS)
    assert default_fingerprint() == fingerprint(corpus, 800, 5)


async def test_embed_texts_passes_the_role_to_every_provider() -> None:
    class _RoleProvider:
        def __init__(self) -> None:
            self.roles: list[str] = []

        def describe(self) -> str:
            return "stub"

        def configuration_problems(self) -> list[str]:
            return []

        async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
            self.roles.append(role)
            return [[1.0, 0.0] for _ in texts]

    provider = _RoleProvider()
    await embed_texts(provider, ["a"], "query")
    await embed_texts(provider, ["b"], "passage")
    assert provider.roles == ["query", "passage"]


async def test_embed_in_batches_splits_and_keeps_order() -> None:
    class _BatchedEmbedder:
        def __init__(self) -> None:
            self.calls: list[list[str]] = []

        def embed(self, documents: Sequence[str]) -> list[list[float]]:
            self.calls.append(list(documents))
            return [[float(index)] for index, _ in enumerate(documents)]

    provider = FastEmbedProvider("intfloat/multilingual-e5-large", embedder=_BatchedEmbedder())
    vectors = await embed_in_batches(provider, ["a", "b", "c", "d", "e"], "passage", 2)
    assert len(vectors) == 5
    assert [len(call) for call in provider._embedder.calls] == [2, 2, 1]  # type: ignore[union-attr]


async def test_run_bench_embeds_in_batches(tmp_path: Path) -> None:
    class _CountingProvider:
        def __init__(self) -> None:
            self.calls = 0

        def describe(self) -> str:
            return "counting"

        def configuration_problems(self) -> list[str]:
            return []

        async def embed(self, texts: Sequence[str], role: str = "passage") -> list[list[float]]:
            self.calls += 1
            return [[1.0, 0.0] for _ in texts]

    path = tmp_path / "cases.json"
    path.write_text(
        json.dumps(
            {
                "scenes": [
                    {"id": f"s{n}", "lang": "de", "text": "a", "source": "t"} for n in (1, 2, 3)
                ],
                "queries": [
                    {"id": "q1", "lang": "de", "kind": "lexical", "text": "x", "expected": ["s1"]}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    provider = _CountingProvider()
    await run_bench(
        corpus_path=path,
        chunk_size=800,
        limit=5,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=provider,
        batch_size=2,
    )
    # Three chunks in batches of two mean two calls, plus one query call.
    assert provider.calls == 3


def test_run_rejects_an_out_of_range_batch_size() -> None:
    with pytest.raises(SystemExit):
        main(["run", "--batch-size", "0"])


def test_run_accepts_a_batch_size(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "no-such-entry")
    assert main(["run", "--batch-size", "8"]) == 2


ONNX_TEST_ASSETS = Path(__file__).resolve().parents[2] / "app" / "kernel" / "testing" / "assets"
TEST_ONNX_CATALOG = ONNX_TEST_ASSETS / "test-catalog.json"
"""The test catalog: it alone carries the ``tiny-embedder-test`` entry."""
TINY_ONNX_ASSETS = ONNX_TEST_ASSETS / "tiny-embedder"
"""The committed tiny model the test entry installs into a temp model dir."""


def _install_tiny_entry(entry: CatalogEntry, model_directory: Path) -> None:
    """The tiny model's files under ``<model_directory>/<entry.id>/``, manifest included."""
    entry_dir = model_directory / entry.id
    entry_dir.mkdir(parents=True)
    for file in entry.files:
        shutil.copy(TINY_ONNX_ASSETS / file.path, entry_dir / file.path)
    (entry_dir / "manifest.json").write_text(
        json.dumps(
            {
                "files": [
                    {"path": file.path, "sha256": file.sha256, "bytes": file.bytes}
                    for file in entry.files
                ]
            }
        ),
        encoding="utf-8",
    )


def _run_and_load(tmp_path: Path, **overrides: Any) -> dict[str, Any]:
    """One bench run over the two-scene corpus, its written record parsed back."""
    written = asyncio.run(
        run_bench(
            corpus_path=_write_cases(tmp_path),
            chunk_size=800,
            limit=5,
            note="unit",
            runs_dir=tmp_path / "runs",
            **overrides,
        )
    )
    record: dict[str, Any] = json.loads(written.read_text(encoding="utf-8"))
    return record


@pytest.fixture
def tiny_run(tmp_path: Path) -> Callable[..., dict[str, Any]]:
    """The two-scene corpus through the stub provider: one run, its record parsed.

    The keyword arguments are run_bench's cross-check flags; a test that needs
    no reference calls the helper bare.
    """

    def run(
        *,
        cross_check_base_url: str | None = None,
        cross_check_model: str | None = None,
        cross_check_api_key_env: str | None = None,
    ) -> dict[str, Any]:
        return _run_and_load(
            tmp_path,
            provider=_StubProvider(),
            cross_check_base_url=cross_check_base_url,
            cross_check_model=cross_check_model,
            cross_check_api_key_env=cross_check_api_key_env,
        )

    return run


@pytest.fixture
def tiny_onnx_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[], dict[str, Any]]:
    """The onnx edge end to end: the environment names the entry, the model is installed.

    ``NARRE_EMBEDDING_PROVIDER=onnx`` plus the test entry under a temp model dir
    is the whole edge — ``build_provider()`` already returns
    ``get_embedding_provider_from_environment()`` — so the record this run writes is the shape
    D4 reads.
    """
    entry = load_catalog(TEST_ONNX_CATALOG).entries[0]
    model_directory = tmp_path / "models"
    _install_tiny_entry(entry, model_directory)
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(TEST_ONNX_CATALOG))
    monkeypatch.setenv("NARRE_MODEL_DIR", str(model_directory))
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", entry.id)

    def run() -> dict[str, Any]:
        return _run_and_load(tmp_path, provider=build_provider())

    return run


@pytest.fixture
def reference_vendor() -> Generator[EmbeddingsVendor]:
    """The embeddings stand-in at the stub's width: the cross-check's reference.

    The stub answers at width 3, so the reference answers at 3 too: a cosine
    per pair exists only between two embeddings of one width.
    """
    with vendor_embeddings(width=3) as vendor:
        yield vendor


@pytest.fixture
def dead_vendor() -> Generator[EmbeddingsVendor]:
    """A reference whose server is already gone: the connection-refused failure."""
    with vendor_embeddings(width=3) as vendor:
        vendor.close()
        yield vendor


OLD_SCHEMA_1_RECORD = _report_record(
    created="2026-11-01T10:00:00Z",
    variant="old",
    sha="bbbb",
    recall_at_5=0.2,
    semantic=0.2,
    crosslingual=0.2,
)
"""A schema-1 record from before the cross-check: none of the new fields."""


def test_the_cross_check_field_reaches_the_record(
    tiny_run: Callable[..., dict[str, Any]], reference_vendor: EmbeddingsVendor
) -> None:
    record = tiny_run(cross_check_base_url=reference_vendor.base_url, cross_check_model="vendor")
    assert set(record["embedding"]["cross_check"]) == {
        "reference_provider",
        "reference_model",
        "mean_cosine_passages",
        "mean_cosine_queries",
        "min_cosine_passages",
        "min_cosine_queries",
    }
    assert 0.0 <= record["embedding"]["cross_check"]["mean_cosine_passages"] <= 1.0
    cross_check = record["embedding"]["cross_check"]
    # The stub's query vector pairs with the vendor's at 0.0, its passage vectors
    # do not: a passage/query swap in the cross-check flips these and fails.
    assert cross_check["mean_cosine_queries"] < cross_check["mean_cosine_passages"]
    assert cross_check["min_cosine_queries"] < cross_check["min_cosine_passages"]
    # The vendor's hashes and the stub are deterministic, so the pairs are numbers.
    assert cross_check["mean_cosine_passages"] == pytest.approx(0.762, abs=1e-3)
    assert cross_check["min_cosine_passages"] == pytest.approx(0.707, abs=1e-3)
    assert cross_check["mean_cosine_queries"] == pytest.approx(0.0, abs=1e-12)
    assert cross_check["min_cosine_queries"] == pytest.approx(0.0, abs=1e-12)


def test_the_reference_receives_the_primary_texts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The cross-check compares one text, not two.

    The reference embeds the texts the primary path embeds — for the onnx
    entry that is the role-rules' prefixed text — so the cosines measure the
    adapter against its reference and not a prefix against its absence.
    """
    import dataclasses

    entry = dataclasses.replace(
        load_catalog(TEST_ONNX_CATALOG).entries[0],
        role_rules={"passage": "pass: ", "query": "query: "},
    )
    raw = dataclasses.asdict(entry)
    if raw.get("sentence_output") is None:
        raw.pop("sentence_output", None)  # absent declares token-level; null refuses
    catalog = tmp_path / "catalog-with-rules.json"
    catalog.write_text(
        json.dumps({"catalog_version": 2, "entries": [raw]}),
        encoding="utf-8",
    )
    model_directory = tmp_path / "models"
    _install_tiny_entry(entry, model_directory)
    monkeypatch.setenv("NARRE_EMBEDDING_CATALOG", str(catalog))
    monkeypatch.setenv("NARRE_MODEL_DIR", str(model_directory))
    monkeypatch.setenv("NARRE_EMBEDDING_PROVIDER", "onnx")
    monkeypatch.setenv("NARRE_EMBEDDING_MODEL", entry.id)
    with vendor_embeddings(width=entry.dimensions) as vendor:
        _run_and_load(
            tmp_path,
            provider=build_provider(),
            cross_check_base_url=vendor.base_url,
            cross_check_model="vendor",
        )
    corpus = load_corpus(_write_cases(tmp_path))
    expected = ["pass: " + text for _scene, text in build_chunks(corpus, 800)]
    expected += ["query: " + query.text for query in corpus.queries]
    assert vendor.received_texts() == expected


def test_the_onnx_entries_batch_size_reaches_the_record(
    tiny_onnx_run: Callable[[], dict[str, Any]],
) -> None:
    record = tiny_onnx_run()  # NARRE_EMBEDDING_PROVIDER=onnx, the test entry
    assert record["embedding"]["provider_batch_size"] == 4
    assert record["embedding"]["catalog_id"] == "tiny-embedder-test"


def test_an_old_record_without_a_cross_check_still_reports(tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "old.json").write_text(json.dumps(OLD_SCHEMA_1_RECORD))
    target = write_report(runs)  # writes RESULTS.md beside the runs directory
    assert target.exists()
    assert any("cosine" in column.lower() for column in REPORT_COLUMNS)
    # The old record's own two min-cosine cells: the date's hyphens cannot produce this.
    assert "| - | - |" in target.read_text(encoding="utf-8")


def test_a_reference_that_fails_fails_the_run(
    tiny_run: Callable[..., dict[str, Any]], dead_vendor: EmbeddingsVendor
) -> None:
    with pytest.raises(RuntimeError, match="cross-check"):
        tiny_run(cross_check_base_url=dead_vendor.base_url, cross_check_model="vendor")


async def test_the_catalog_id_is_null_without_a_named_entry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An onnx provider built outside a named entry records ``null``, never ``""``."""
    entry = load_catalog(TEST_ONNX_CATALOG).entries[0]
    model_directory = tmp_path / "models"
    _install_tiny_entry(entry, model_directory)
    monkeypatch.setenv("NARRE_MODEL_DIR", str(model_directory))
    monkeypatch.delenv("NARRE_EMBEDDING_MODEL", raising=False)
    written = await run_bench(
        corpus_path=_write_cases(tmp_path),
        chunk_size=800,
        limit=5,
        note="unit",
        runs_dir=tmp_path / "runs",
        provider=OnnxEmbeddingProvider(entry, model_directory),
    )
    record: dict[str, Any] = json.loads(written.read_text(encoding="utf-8"))
    assert record["embedding"]["catalog_id"] is None
    assert record["embedding"]["provider_batch_size"] == 4


def test_the_reference_provider_normalizes_the_base_url() -> None:
    """The CLI base URL loses its trailing slash, like the app's own read."""
    from scripts.embedding_eval.__main__ import (
        _reference_provider,  # pyright: ignore[reportPrivateUsage]  the reference builder is the unit under test
    )

    built = _reference_provider("http://127.0.0.1:9/v1/", "vendor", None)
    assert built is not None
    reference, model = built
    assert reference.settings.base_url == "http://127.0.0.1:9/v1"
    assert model == "vendor"
