"""Embedding contracts and vector math kept in the application layer."""

import json
import logging
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from math import sqrt

from documind.application.observability import BoundedTTLCache, stable_hash

logger = logging.getLogger("documind.usage")


class EmbeddingError(Exception):
    """A safe, provider-independent embedding failure."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Embedding:
    values: list[float]
    model: str
    version: str


class EmbeddingProvider(ABC):
    """Turns text batches into vectors in one stable model space."""

    model: str
    version: str
    dimensions: int

    @abstractmethod
    async def embed(self, texts: Sequence[str]) -> list[Embedding]: ...


class CachedEmbeddingProvider(EmbeddingProvider):
    """Reuse vectors by model/version and content hash without retaining document text as a key."""

    def __init__(
        self,
        provider: EmbeddingProvider,
        *,
        cache: BoundedTTLCache[Embedding] | None = None,
    ):
        self.provider = provider
        self.model, self.version, self.dimensions = (
            provider.model,
            provider.version,
            provider.dimensions,
        )
        self.cache = cache or BoundedTTLCache(capacity=8192, ttl_seconds=3600)

    async def embed(self, texts: Sequence[str]) -> list[Embedding]:
        if not texts or any(not text.strip() for text in texts):
            raise EmbeddingError("invalid_embedding_input")
        keys = [stable_hash(f"{self.model}\0{self.version}\0{text}") for text in texts]
        output: list[Embedding | None] = [self.cache.get(key) for key in keys]
        missing_positions = [index for index, value in enumerate(output) if value is None]
        logger.info(
            json.dumps(
                {
                    "event": "embedding_cache",
                    "model": self.model,
                    "requested": len(texts),
                    "hits": len(texts) - len(missing_positions),
                    "misses": len(missing_positions),
                }
            )
        )
        if missing_positions:
            missing = [texts[index] for index in missing_positions]
            embedded = await self.provider.embed(missing)
            if len(embedded) != len(missing):
                raise EmbeddingError("invalid_provider_response")
            for index, value in zip(missing_positions, embedded, strict=True):
                if value.model != self.model or value.version != self.version:
                    raise EmbeddingError("incompatible_embedding_model")
                if len(value.values) != self.dimensions:
                    raise EmbeddingError("incompatible_vector_dimensions")
                self.cache.put(keys[index], value)
                output[index] = value
        return [
            Embedding(list(value.values), value.model, value.version)
            for value in output
            if value is not None
        ]


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """Return cosine similarity without numerical libraries."""
    if len(left) != len(right):
        raise ValueError("vectors must have the same dimensions")
    if not left:
        raise ValueError("vectors must not be empty")
    left_norm = sqrt(sum(value * value for value in left))
    right_norm = sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        raise ValueError("cosine similarity is undefined for a zero vector")
    return sum(a * b for a, b in zip(left, right, strict=True)) / (left_norm * right_norm)


def dot_product(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        raise ValueError("vectors must have the same dimensions")
    return sum(a * b for a, b in zip(left, right, strict=True))


def euclidean_distance(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        raise ValueError("vectors must have the same dimensions")
    return sqrt(sum((a - b) ** 2 for a, b in zip(left, right, strict=True)))
