"""Small orchestration service joining embedding and vector-store contracts."""

from collections.abc import Mapping, Sequence
from typing import Any

from documind.application.embeddings import Embedding, EmbeddingError, EmbeddingProvider
from documind.application.vectors import SearchResult, VectorDocument, VectorStore


class SemanticSearch:
    def __init__(self, embeddings: EmbeddingProvider, vectors: VectorStore, batch_size: int = 64):
        self.embeddings = embeddings
        self.vectors = vectors
        self.batch_size = batch_size

    async def index(self, documents: Sequence[tuple[str, str, Mapping[str, Any]]]) -> None:
        await self.vectors.ensure_collection()
        for start in range(0, len(documents), self.batch_size):
            batch = documents[start : start + self.batch_size]
            encoded = await self.embeddings.embed([text for _, text, _ in batch])
            if len(encoded) != len(batch):
                raise EmbeddingError("invalid_provider_response")
            self._validate_embeddings(encoded)
            await self.vectors.upsert(
                [
                    VectorDocument(identifier, text, embedding, metadata)
                    for (identifier, text, metadata), embedding in zip(batch, encoded, strict=True)
                ]
            )

    async def search(
        self, query: str, *, limit: int = 5, filters: Mapping[str, Any] | None = None
    ) -> list[SearchResult]:
        await self.vectors.ensure_collection()
        encoded = await self.embeddings.embed([query])
        if len(encoded) != 1:
            raise EmbeddingError("invalid_provider_response")
        self._validate_embeddings(encoded)
        return await self.vectors.search(encoded[0].values, limit=limit, filters=filters)

    def _validate_embeddings(self, embeddings: Sequence[Embedding]) -> None:
        for embedding in embeddings:
            if len(embedding.values) != self.embeddings.dimensions:
                raise EmbeddingError("incompatible_vector_dimensions")
            if (
                embedding.model != self.embeddings.model
                or embedding.version != self.embeddings.version
            ):
                raise EmbeddingError("incompatible_embedding_model")
