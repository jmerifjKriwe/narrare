"""Cosine ranking and retrieval metrics for the embedding eval bench."""

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Return the cosine similarity, or 0.0 when either vector has no length."""
    norm_a = math.sqrt(math.fsum(value * value for value in a))
    norm_b = math.sqrt(math.fsum(value * value for value in b))
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    dot = math.fsum(left * right for left, right in zip(a, b, strict=True))
    return dot / (norm_a * norm_b)


def rank_chunks(
    query: Sequence[float],
    chunks: Sequence[tuple[str, Sequence[float]]],
) -> list[str]:
    """Order scene ids by chunk score, one entry per chunk, as the app returns them.

    The app applies its cut to individual chunks and never folds two chunks of one
    scene together, so a scene with two good chunks can occupy two of the slots.
    """
    scored = [(scene_id, cosine(query, vector)) for scene_id, vector in chunks]
    scored.sort(key=lambda item: (-item[1], item[0]))
    return [scene_id for scene_id, _score in scored]


def recall_at(ranks: Sequence[int | None], k: int) -> float:
    """Share of queries whose first hit sits within the first ``k`` ranks."""
    if not ranks:
        return 0.0
    hits = sum(1 for rank in ranks if rank is not None and rank <= k)
    return hits / len(ranks)


def mrr_at(ranks: Sequence[int | None], k: int) -> float:
    """Mean reciprocal rank of the first hit within the first ``k`` ranks."""
    if not ranks:
        return 0.0
    total = math.fsum(1.0 / rank for rank in ranks if rank is not None and rank <= k)
    return total / len(ranks)
