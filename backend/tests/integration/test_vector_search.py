import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from qdrant_client import AsyncQdrantClient, models

from documind.application.advanced_retrieval import (
    BM25LexicalStrategy,
    DenseRetrievalStrategy,
    HybridRetrievalStrategy,
    RetrievalScope,
)
from documind.application.embeddings import Embedding, EmbeddingError, EmbeddingProvider
from documind.application.retrieval import SemanticSearch
from documind.application.vectors import VectorDocument, VectorStoreError
from documind.infrastructure.vectors import QdrantVectorStore, deterministic_vector_id


@asynccontextmanager
async def memory_client():
    client = AsyncQdrantClient(location=":memory:")
    try:
        yield client
    finally:
        await client.close()


class SentenceVectors(EmbeddingProvider):
    model = "test-semantic"
    version = "test-semantic:v1"
    dimensions = 3
    mapping = {
        "Expenses are due within thirty days of a business trip.": [1.0, 0.0, 0.0],
        "Attach receipts to a purchase reimbursement request.": [0.9, 0.1, 0.0],
        "Reset your password and enable multi-factor security.": [0.0, 0.0, 1.0],
        "When must I submit travel expenses?": [0.95, 0.05, 0.0],
    }

    async def embed(self, texts):
        try:
            return [Embedding(self.mapping[text], self.model, self.version) for text in texts]
        except KeyError:
            raise EmbeddingError("unknown_fixture_text") from None


def test_qdrant_native_memory_semantic_search_filter_delete_and_compatibility():
    async def run():
        async with memory_client() as client:
            vectors = QdrantVectorStore(
                client,
                "phase3_test",
                3,
                distance=models.Distance.COSINE,
                embedding_model="test-semantic",
                embedding_version="test-semantic:v1",
            )
            search = SemanticSearch(SentenceVectors(), vectors, batch_size=2)
            docs = [
                (
                    "expense",
                    "Expenses are due within thirty days of a business trip.",
                    {"topic": "policy"},
                ),
                (
                    "receipt",
                    "Attach receipts to a purchase reimbursement request.",
                    {"topic": "policy"},
                ),
                (
                    "security",
                    "Reset your password and enable multi-factor security.",
                    {"topic": "security"},
                ),
            ]
            await search.index(docs)
            results = await search.search("When must I submit travel expenses?", limit=3)
            assert results[0].text == docs[0][1]
            assert results[0].metadata["embedding_model"] == "test-semantic"
            policy = await search.search(
                "When must I submit travel expenses?", limit=3, filters={"topic": "policy"}
            )
            assert len(policy) == 2 and all(item.metadata["topic"] == "policy" for item in policy)
            assert deterministic_vector_id("expense") == deterministic_vector_id("expense")
            await vectors.delete(["expense"])
            remaining = await search.search("When must I submit travel expenses?", limit=3)
            assert len(remaining) == 2
            with pytest.raises(VectorStoreError, match="incompatible_vector_dimensions"):
                await vectors.search([1.0, 0.0], limit=1)

    asyncio.run(run())


def test_incompatible_existing_collection_dimension_and_metric():
    async def run():
        async with memory_client() as client:
            await client.create_collection(
                "wrong", vectors_config=models.VectorParams(size=4, distance=models.Distance.DOT)
            )
            store = QdrantVectorStore(
                client,
                "wrong",
                3,
                distance=models.Distance.COSINE,
                embedding_model="m",
                embedding_version="m:v1",
            )
            with pytest.raises(VectorStoreError, match="incompatible_vector_dimensions"):
                await store.ensure_collection()

    asyncio.run(run())


def test_incompatible_collection_distance_and_embedding_model():
    async def run():
        async with memory_client() as client:
            await client.create_collection(
                "wrong_distance",
                vectors_config=models.VectorParams(size=3, distance=models.Distance.DOT),
            )
            wrong_distance = QdrantVectorStore(
                client,
                "wrong_distance",
                3,
                distance=models.Distance.COSINE,
                embedding_model="m",
                embedding_version="m:v1",
            )
            with pytest.raises(VectorStoreError, match="incompatible_vector_distance"):
                await wrong_distance.ensure_collection()

            existing = QdrantVectorStore(
                client,
                "wrong_model_existing",
                3,
                embedding_model="old-model",
                embedding_version="old-model:v1",
            )
            await existing.ensure_collection()
            await existing.upsert(
                [
                    VectorDocument(
                        "point", "existing", Embedding([1, 0, 0], "old-model", "old-model:v1"), {}
                    )
                ]
            )
            new_model = QdrantVectorStore(
                client,
                "wrong_model_existing",
                3,
                embedding_model="new-model",
                embedding_version="new-model:v1",
            )
            with pytest.raises(VectorStoreError, match="incompatible_embedding_model"):
                await new_model.ensure_collection()

    asyncio.run(run())


def test_upsert_rejects_other_embedding_model():
    async def run():
        async with memory_client() as client:
            store = QdrantVectorStore(
                client,
                "wrong_model",
                3,
                embedding_model="expected",
                embedding_version="expected:v1",
            )
            await store.ensure_collection()
            document = VectorDocument("x", "text", Embedding([1, 0, 0], "other", "other:v1"), {})
            with pytest.raises(VectorStoreError, match="incompatible_embedding_model"):
                await store.upsert([document])

    asyncio.run(run())


def test_qdrant_deletes_document_generation_by_payload_filter():
    async def run():
        async with memory_client() as client:
            store = QdrantVectorStore(
                client,
                "delete_by_filter",
                3,
                embedding_model="filter-model",
                embedding_version="filter-model:v1",
            )
            await store.ensure_collection()
            await store.upsert(
                [
                    VectorDocument(
                        f"doc:g{generation}:chunk",
                        f"generation {generation}",
                        Embedding([1, 0, 0], "filter-model", "filter-model:v1"),
                        {"document_id": "doc", "generation": generation},
                    )
                    for generation in (1, 2)
                ]
            )

            await store.delete_by_filter({"document_id": "doc", "generation": 1})
            remaining = await store.search(
                [1, 0, 0],
                limit=10,
                filters={"document_id": "doc"},
            )
            assert len(remaining) == 1
            assert remaining[0].metadata["generation"] == 2

    asyncio.run(run())


def test_filtered_delete_creates_missing_payload_index_in_strict_mode():
    client = AsyncMock(spec=AsyncQdrantClient)
    client.collection_exists.return_value = True
    client.get_collection.return_value = SimpleNamespace(
        config=SimpleNamespace(
            strict_mode_config=models.StrictModeConfig(
                enabled=True, unindexed_filtering_update=False
            )
        ),
        payload_schema={"workspace_id": models.PayloadSchemaType.KEYWORD},
    )
    store = QdrantVectorStore(
        client, "documents", 3, embedding_model="fixture", embedding_version="fixture:v1"
    )

    asyncio.run(store.delete_by_filter({"workspace_id": "workspace", "document_id": "document"}))

    client.create_payload_index.assert_awaited_once_with(
        collection_name="documents",
        field_name="document_id",
        field_schema=models.PayloadSchemaType.KEYWORD,
        wait=True,
    )
    client.delete.assert_awaited_once()


def test_qdrant_bm25_and_dense_hybrid_share_authorized_workspace_filters():
    class BenchmarkEmbeddings(EmbeddingProvider):
        model = "phase6-fixture"
        version = "phase6-fixture:v1"
        dimensions = 2
        vectors = {
            "What is ZX-9000's retention period?": [1.0, 0.0],
            "ZX-9000 retention is ninety days.": [0.2, 0.98],
            "Records are kept for three months.": [0.99, 0.1],
            "ZX-9000 retention is infinite.": [0.1, 0.99],
        }

        async def embed(self, texts):
            return [Embedding(self.vectors[text], self.model, self.version) for text in texts]

    async def run():
        async with memory_client() as client:
            store = QdrantVectorStore(
                client,
                "phase6_hybrid",
                2,
                embedding_model=BenchmarkEmbeddings.model,
                embedding_version=BenchmarkEmbeddings.version,
            )
            search = SemanticSearch(BenchmarkEmbeddings(), store)
            await search.index(
                [
                    (
                        "target",
                        "ZX-9000 retention is ninety days.",
                        {
                            "chunk_id": "target",
                            "document_id": "doc-a",
                            "workspace_id": "ws-a",
                        },
                    ),
                    (
                        "semantic",
                        "Records are kept for three months.",
                        {
                            "chunk_id": "semantic",
                            "document_id": "doc-b",
                            "workspace_id": "ws-a",
                        },
                    ),
                    (
                        "outside",
                        "ZX-9000 retention is infinite.",
                        {
                            "chunk_id": "outside",
                            "document_id": "doc-secret",
                            "workspace_id": "ws-secret",
                        },
                    ),
                ]
            )
            scope = RetrievalScope("ws-a", frozenset({"doc-a", "doc-b"}))
            dense = DenseRetrievalStrategy(search)
            lexical = BM25LexicalStrategy(store)
            dense_top = await dense.retrieve(
                "What is ZX-9000's retention period?", scope=scope, limit=1
            )
            hybrid_top = await HybridRetrievalStrategy(dense, lexical, rrf_constant=1).retrieve(
                "What is ZX-9000's retention period?", scope=scope, limit=2
            )

            assert dense_top[0].metadata["chunk_id"] == "semantic"
            assert hybrid_top[0].metadata["chunk_id"] == "target"
            assert all(item.metadata["workspace_id"] == "ws-a" for item in hybrid_top)
            assert all(item.metadata["document_id"] != "doc-secret" for item in hybrid_top)

    asyncio.run(run())
