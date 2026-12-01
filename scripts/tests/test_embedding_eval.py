"""Tests for the embedding eval bench."""

import json
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Sequence

from scripts.embedding_eval.__main__ import RunRecord, render_report, run_bench, slug
from scripts.embedding_eval.corpus import CorpusError, fingerprint, load_corpus
from scripts.embedding_eval.metrics import cosine, mrr_at, rank_scenes, recall_at


def test_cosine_is_one_for_identical_vectors() -> None:
    assert cosine([1.0, 2.0], [1.0, 2.0]) == pytest.approx(1.0)


def test_cosine_is_zero_for_orthogonal_vectors() -> None:
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_cosine_is_zero_for_a_zero_vector() -> None:
    assert cosine([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_rank_scenes_keeps_one_slot_per_scene() -> None:
    chunks = [("s1", [1.0, 0.0]), ("s1", [1.0, 0.0]), ("s2", [0.9, 0.1])]
    assert rank_scenes([1.0, 0.0], chunks) == ["s1", "s2"]


def test_rank_scenes_orders_by_best_chunk_per_scene() -> None:
    chunks = [("s1", [0.0, 1.0]), ("s2", [1.0, 0.0])]
    assert rank_scenes([1.0, 0.0], chunks) == ["s2", "s1"]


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

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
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
    assert record["metrics"]["recall_at_1"] == 0.0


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
    assert text.index("current") < text.index("## Other corpora (not comparable)")
    assert text.index("## Other corpora (not comparable)") < text.index("foreign")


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
