"""Offline dense-versus-hybrid retrieval benchmark using a deterministic Qdrant fixture."""

import argparse
import asyncio
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from qdrant_client import AsyncQdrantClient

from documind.application.advanced_retrieval import (
    BM25LexicalStrategy,
    DenseRetrievalStrategy,
    HybridRetrievalStrategy,
    RetrievalScope,
)
from documind.application.embeddings import Embedding, EmbeddingProvider
from documind.application.retrieval import SemanticSearch
from documind.application.vectors import VectorDocument
from documind.infrastructure.vectors import QdrantVectorStore

BENCHMARK = Path(__file__).resolve().parents[1] / "evaluation" / "advanced_retrieval.json"


class FixtureEmbeddingProvider(EmbeddingProvider):
    model = "retrieval-benchmark-fixture"
    version = "retrieval-benchmark-fixture:v1"
    dimensions = 3

    def __init__(self, queries: Mapping[str, Sequence[float]]):
        self.queries = queries

    async def embed(self, texts: Sequence[str]) -> list[Embedding]:
        try:
            return [Embedding(list(self.queries[text]), self.model, self.version) for text in texts]
        except KeyError:
            raise ValueError("question missing from benchmark fixture") from None


def rank_metrics(
    ranked_ids: Sequence[str], relevant_ids: Sequence[str], *, k: int
) -> tuple[float, float]:
    relevant = set(relevant_ids)
    hits = [identifier for identifier in ranked_ids[:k] if identifier in relevant]
    recall = len(hits) / len(relevant) if relevant else 0.0
    reciprocal_rank = next(
        (1.0 / rank for rank, identifier in enumerate(ranked_ids[:k], 1) if identifier in relevant),
        0.0,
    )
    return recall, reciprocal_rank


async def run_benchmark(*, k: int = 5) -> dict[str, dict[str, float]]:
    if k < 1:
        raise ValueError("k must be positive")
    benchmark: dict[str, Any] = json.loads(BENCHMARK.read_text())
    queries = {item["query"]: item["vector"] for item in benchmark["questions"]}
    provider = FixtureEmbeddingProvider(queries)
    client = AsyncQdrantClient(location=":memory:")
    try:
        store = QdrantVectorStore(
            client,
            "retrieval_benchmark",
            provider.dimensions,
            embedding_model=provider.model,
            embedding_version=provider.version,
        )
        await store.ensure_collection()
        await store.upsert(
            [
                VectorDocument(
                    item["id"],
                    item["text"],
                    Embedding(item["vector"], provider.model, provider.version),
                    {
                        "chunk_id": item["id"],
                        "document_id": "benchmark-policy",
                        "workspace_id": "benchmark-workspace",
                    },
                )
                for item in benchmark["documents"]
            ]
        )
        search = SemanticSearch(provider, store)
        dense = DenseRetrievalStrategy(search)
        hybrid = HybridRetrievalStrategy(dense, BM25LexicalStrategy(store), rrf_constant=60)
        scope = RetrievalScope("benchmark-workspace", frozenset({"benchmark-policy"}))
        totals: dict[str, list[tuple[float, float]]] = {"dense": [], "hybrid": []}
        for item in benchmark["questions"]:
            for name, strategy in (("dense", dense), ("hybrid", hybrid)):
                results = await strategy.retrieve(item["query"], scope=scope, limit=20)
                totals[name].append(
                    rank_metrics(
                        [str(result.metadata.get("chunk_id")) for result in results],
                        item["relevant_ids"],
                        k=k,
                    )
                )
        return {
            name: {
                f"recall@{k}": sum(recall for recall, _ in scores) / len(scores),
                f"mrr@{k}": sum(mrr for _, mrr in scores) / len(scores),
            }
            for name, scores in totals.items()
        }
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--k", type=int, default=5)
    args = parser.parse_args()
    result = asyncio.run(run_benchmark(k=args.k))
    print(json.dumps({"benchmark": str(BENCHMARK), "results": result}, indent=2))


if __name__ == "__main__":
    main()
