"""Tests for the embedding eval bench."""

import pytest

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
