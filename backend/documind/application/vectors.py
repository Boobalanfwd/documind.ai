"""Vector storage contracts."""

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from documind.application.embeddings import Embedding


class VectorStoreError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class VectorDocument:
    id: str
    text: str
    embedding: Embedding
    metadata: Mapping[str, Any]


@dataclass(frozen=True)
class SearchResult:
    id: str
    text: str
    score: float
    metadata: dict[str, Any]


class VectorStore(ABC):
    @abstractmethod
    async def ensure_collection(self) -> None: ...

    @abstractmethod
    async def upsert(self, documents: Sequence[VectorDocument]) -> None: ...

    @abstractmethod
    async def search(
        self, vector: Sequence[float], *, limit: int, filters: Mapping[str, Any] | None = None
    ) -> list[SearchResult]: ...

    @abstractmethod
    async def delete(self, ids: Sequence[str]) -> None: ...

    @abstractmethod
    async def delete_by_filter(self, filters: Mapping[str, Any]) -> None: ...
