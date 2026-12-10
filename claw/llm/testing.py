"""Deterministic, offline embeddings for retrieval tests and evaluations."""

from __future__ import annotations

import hashlib
import math
import re


def deterministic_embedding(text: str, dimensions: int = 384) -> list[float]:
    """A repeatable bag-of-words vector with the same shape as the real model.

    This is intentionally not a semantic model. It gives tests stable lexical
    retrieval without network access, model files, or random state.
    """
    if dimensions < 1:
        raise ValueError("dimensions must be positive")
    vector = [0.0] * dimensions
    for token in re.findall(r"[\w-]+", (text or "").lower()):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        number = int.from_bytes(digest, "big")
        index = number % dimensions
        sign = 1.0 if number & (1 << 63) else -1.0
        vector[index] += sign * (1.0 + min(len(token), 16) / 16.0)
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


class DeterministicEmbedder:
    """Drop-in test double for LLMClient's embed/embed_one methods."""

    def __init__(self, dimensions: int = 384):
        self.dimensions = dimensions

    async def embed(self, texts: str | list[str]) -> list[list[float]]:
        if isinstance(texts, str):
            texts = [texts]
        return [deterministic_embedding(text, self.dimensions) for text in texts]

    async def embed_one(self, text: str) -> list[float]:
        return deterministic_embedding(text, self.dimensions)


__all__ = ["DeterministicEmbedder", "deterministic_embedding"]
