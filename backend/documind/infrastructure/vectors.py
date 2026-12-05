"""Qdrant vector-store adapter using the native async Python client."""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from qdrant_client import AsyncQdrantClient, models

from documind.application.vectors import SearchResult, VectorDocument, VectorStore, VectorStoreError


def deterministic_vector_id(value: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"documind:{value}"))


class QdrantVectorStore(VectorStore):
    def __init__(
        self,
        client: AsyncQdrantClient,
        collection: str,
        dimensions: int,
        *,
        distance: models.Distance = models.Distance.COSINE,
        embedding_model: str,
        embedding_version: str,
    ):
        self.client = client
        self.collection = collection
        self.dimensions = dimensions
        self.distance = distance
        self.embedding_model = embedding_model
        self.embedding_version = embedding_version

    async def ensure_collection(self) -> None:
        try:
            if not await self.client.collection_exists(self.collection):
                await self.client.create_collection(
                    collection_name=self.collection,
                    vectors_config=models.VectorParams(
                        size=self.dimensions, distance=self.distance
                    ),
                )
                return
            info = await self.client.get_collection(self.collection)
            vectors = info.config.params.vectors
            if not isinstance(vectors, models.VectorParams):
                raise VectorStoreError("incompatible_collection_config")
            if vectors.size != self.dimensions:
                raise VectorStoreError("incompatible_vector_dimensions")
            if vectors.distance != self.distance:
                raise VectorStoreError("incompatible_vector_distance")
            points, _ = await self.client.scroll(
                collection_name=self.collection,
                limit=1,
                with_payload=["embedding_model", "embedding_version"],
                with_vectors=False,
            )
            if points:
                payload = points[0].payload or {}
                if (
                    payload.get("embedding_model") != self.embedding_model
                    or payload.get("embedding_version") != self.embedding_version
                ):
                    raise VectorStoreError("incompatible_embedding_model")
        except VectorStoreError:
            raise
        except Exception:
            raise VectorStoreError("vector_store_unavailable") from None

    async def upsert(self, documents: Sequence[VectorDocument]) -> None:
        if not documents:
            return
        points = []
        for document in documents:
            if len(document.embedding.values) != self.dimensions:
                raise VectorStoreError("incompatible_vector_dimensions")
            if (
                document.embedding.model != self.embedding_model
                or document.embedding.version != self.embedding_version
            ):
                raise VectorStoreError("incompatible_embedding_model")
            payload: dict[str, Any] = {
                **dict(document.metadata),
                "text": document.text,
                "embedding_model": document.embedding.model,
                "embedding_version": document.embedding.version,
            }
            points.append(
                models.PointStruct(
                    id=deterministic_vector_id(document.id),
                    vector=document.embedding.values,
                    payload=payload,
                )
            )
        try:
            await self.client.upsert(collection_name=self.collection, points=points, wait=True)
        except Exception:
            raise VectorStoreError("vector_store_write_failed") from None

    async def search(
        self, vector: Sequence[float], *, limit: int, filters: Mapping[str, Any] | None = None
    ) -> list[SearchResult]:
        if len(vector) != self.dimensions:
            raise VectorStoreError("incompatible_vector_dimensions")
        if limit < 1:
            raise VectorStoreError("invalid_search_limit")
        query_conditions = [
            models.FieldCondition(
                key="embedding_model", match=models.MatchValue(value=self.embedding_model)
            ),
            models.FieldCondition(
                key="embedding_version", match=models.MatchValue(value=self.embedding_version)
            ),
        ]
        if filters:
            query_filter = models.Filter(
                must=query_conditions
                + [
                    models.FieldCondition(key=key, match=models.MatchValue(value=value))
                    for key, value in filters.items()
                ]
            )
        else:
            query_filter = models.Filter(must=query_conditions)
        try:
            response = await self.client.query_points(
                collection_name=self.collection,
                query=list(vector),
                query_filter=query_filter,
                limit=limit,
                with_payload=True,
            )
            return [
                SearchResult(
                    id=str(point.id),
                    text=str((point.payload or {}).get("text", "")),
                    score=float(point.score),
                    metadata={
                        key: value for key, value in (point.payload or {}).items() if key != "text"
                    },
                )
                for point in response.points
            ]
        except Exception:
            raise VectorStoreError("vector_store_search_failed") from None

    async def delete(self, ids: Sequence[str]) -> None:
        if not ids:
            return
        try:
            await self.client.delete(
                collection_name=self.collection,
                points_selector=models.PointIdsList(
                    points=[deterministic_vector_id(value) for value in ids]
                ),
                wait=True,
            )
        except Exception:
            raise VectorStoreError("vector_store_delete_failed") from None

    async def delete_by_filter(self, filters: Mapping[str, Any]) -> None:
        if not filters:
            raise VectorStoreError("empty_delete_filter")
        try:
            if not await self.client.collection_exists(self.collection):
                return
            await self.client.delete(
                collection_name=self.collection,
                points_selector=models.FilterSelector(
                    filter=models.Filter(
                        must=[
                            models.FieldCondition(key=key, match=models.MatchValue(value=value))
                            for key, value in filters.items()
                        ]
                    )
                ),
                wait=True,
            )
        except Exception:
            raise VectorStoreError("vector_store_delete_failed") from None
