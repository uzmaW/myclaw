"""Pure retrieval helpers shared by the deterministic evaluation and tests."""

from __future__ import annotations

import math
from typing import Any, Sequence


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(left, right))
    left_norm = math.sqrt(sum(float(a) ** 2 for a in left))
    right_norm = math.sqrt(sum(float(b) ** 2 for b in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


def rank_passages(
    query_vector: Sequence[float],
    passages: list[dict[str, Any]],
    *,
    top_k: int = 3,
    min_score: float = 0.25,
) -> dict[str, Any]:
    """Rank by cosine similarity and abstain when the best match is too weak."""
    scored = []
    for passage in passages:
        scored.append(
            {
                **{k: v for k, v in passage.items() if k != "embedding"},
                "score": cosine_similarity(query_vector, passage["embedding"]),
            }
        )
    scored.sort(key=lambda row: row["score"], reverse=True)
    best_score = scored[0]["score"] if scored else 0.0
    if not scored or best_score < min_score:
        return {
            "passages": [],
            "abstained": True,
            "best_score": best_score,
            "min_score": min_score,
        }
    accepted = [row for row in scored[: max(1, top_k)] if row["score"] >= min_score]
    return {
        "passages": accepted,
        "abstained": not accepted,
        "best_score": best_score,
        "min_score": min_score,
    }


__all__ = ["cosine_similarity", "rank_passages"]
