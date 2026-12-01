"""Tests for the embedding eval bench."""

import json
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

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
