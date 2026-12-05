"""Embedding contracts and vector math kept in the application layer."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from math import sqrt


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
