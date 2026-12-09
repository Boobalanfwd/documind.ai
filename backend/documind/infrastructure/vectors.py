"""Qdrant vector-store adapter using the native async Python client."""

import logging
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from qdrant_client import AsyncQdrantClient, models

from documind.application.vectors import SearchResult, VectorDocument, VectorStore, VectorStoreError

logger = logging.getLogger(__name__)

_DELETION_PAYLOAD_INDEXES = {
    "workspace_id": models.PayloadSchemaType.KEYWORD,
    "document_id": models.PayloadSchemaType.KEYWORD,
    "generation": models.PayloadSchemaType.INTEGER,
}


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
            info = await self.client.get_collection(self.collection)
            vectors = info.config.params.vectors
            if not isinstance(vectors, models.VectorParams):
                raise VectorStoreError("incompatible_collection_config")
            if vectors.size != self.dimensions:
                raise VectorStoreError("incompatible_vector_dimensions")
            if vectors.distance != self.distance:
                raise VectorStoreError("incompatible_vector_distance")
            strict = info.config.strict_mode_config
            if strict and strict.enabled and strict.unindexed_filtering_retrieve is False:
                indexes = {
                    **_DELETION_PAYLOAD_INDEXES,
                    "embedding_model": models.PayloadSchemaType.KEYWORD,
                    "embedding_version": models.PayloadSchemaType.KEYWORD,
                }
                for field_name, field_schema in indexes.items():
                    if field_name not in info.payload_schema:
                        await self.client.create_payload_index(
                            collection_name=self.collection,
                            field_name=field_name,
                            field_schema=field_schema,
                            wait=True,
                        )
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
        except Exception as exc:
            logger.warning("vector_store_unavailable: %s", type(exc).__name__)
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
        query_filter = self._make_filter(filters, query_conditions)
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
        except Exception as exc:
            logger.warning("vector_store_search_failed: %s", type(exc).__name__)
            raise VectorStoreError("vector_store_search_failed") from None

    async def scroll(self, *, filters: Mapping[str, Any], max_points: int) -> list[SearchResult]:
        """Fetch a bounded authorized corpus for lexical BM25 ranking."""
        if max_points < 1:
            raise VectorStoreError("invalid_lexical_corpus_limit")
        conditions = [
            models.FieldCondition(
                key="embedding_model", match=models.MatchValue(value=self.embedding_model)
            ),
            models.FieldCondition(
                key="embedding_version", match=models.MatchValue(value=self.embedding_version)
            ),
        ]
        await self.ensure_collection()
        query_filter = self._make_filter(filters, conditions)
        found: list[SearchResult] = []
        offset: Any = None
        try:
            while True:
                points, offset = await self.client.scroll(
                    collection_name=self.collection,
                    scroll_filter=query_filter,
                    limit=min(256, max_points + 1 - len(found)),
                    offset=offset,
                    with_payload=True,
                    with_vectors=False,
                )
                for point in points:
                    payload = point.payload or {}
                    found.append(
                        SearchResult(
                            id=str(point.id),
                            text=str(payload.get("text", "")),
                            score=0.0,
                            metadata={
                                key: value for key, value in payload.items() if key != "text"
                            },
                        )
                    )
                    if len(found) > max_points:
                        raise VectorStoreError("lexical_corpus_too_large")
                if offset is None:
                    return found
        except VectorStoreError:
            raise
        except Exception as exc:
            logger.warning("vector_store_scroll_failed: %s", type(exc).__name__)
            raise VectorStoreError("vector_store_scroll_failed") from None

    def _make_filter(
        self,
        filters: Mapping[str, Any] | None,
        required: list[models.FieldCondition] | None = None,
    ) -> models.Filter:
        conditions = list(required or [])
        for key, value in (filters or {}).items():
            if isinstance(value, Mapping) and "$in" in value:
                terms = value["$in"]
                if not isinstance(terms, list) or not terms:
                    raise VectorStoreError("invalid_metadata_filter")
                match: models.Match = models.MatchAny(any=terms)
            else:
                match = models.MatchValue(value=value)
            conditions.append(models.FieldCondition(key=key, match=match))
        return models.Filter(must=conditions)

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
            info = await self.client.get_collection(self.collection)
            strict = info.config.strict_mode_config
            if strict and strict.enabled and strict.unindexed_filtering_update is False:
                for field_name in filters.keys() & _DELETION_PAYLOAD_INDEXES.keys():
                    if field_name not in info.payload_schema:
                        await self.client.create_payload_index(
                            collection_name=self.collection,
                            field_name=field_name,
                            field_schema=_DELETION_PAYLOAD_INDEXES[field_name],
                            wait=True,
                        )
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
