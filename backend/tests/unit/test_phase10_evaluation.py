from __future__ import annotations

import asyncio
from collections.abc import Sequence

from documind.application.advanced_rag import TokenAwareHistorySelector
from documind.application.advanced_retrieval import (
    CachedRetrievalStrategy,
    RetrievalScope,
    RetrievalStrategy,
)
from documind.application.embeddings import CachedEmbeddingProvider, Embedding, EmbeddingProvider
from documind.application.llm import Message
from documind.application.observability import (
    BoundedTTLCache,
    collect_request_metrics,
    latency_summary,
    measure_stage,
    record_usage,
)
from documind.application.vectors import SearchResult
from documind.phase10_evaluation import load_dataset, run_evaluation


class CountedEmbeddingProvider(EmbeddingProvider):
    model = "fixture"
    version = "fixture:v1"
    dimensions = 2

    def __init__(self) -> None:
        self.calls = 0

    async def embed(self, texts: Sequence[str]) -> list[Embedding]:
        self.calls += 1
        return [Embedding([1.0, 0.0], self.model, self.version) for _ in texts]


class WhitespaceEncoding:
    @staticmethod
    def encode(text: str, *, disallowed_special: tuple[()] = ()) -> list[str]:
        del disallowed_special
        return text.split()

    @staticmethod
    def decode(tokens: list[str]) -> str:
        return " ".join(tokens)


class StaticRetrieval(RetrievalStrategy):
    def __init__(self) -> None:
        self.calls = 0

    async def retrieve(
        self, query: str, *, scope: RetrievalScope, limit: int
    ) -> list[SearchResult]:
        self.calls += 1
        return [
            SearchResult(
                "c1",
                "evidence",
                0.5,
                {
                    "chunk_id": "c1",
                    "document_id": "d1",
                    "workspace_id": scope.workspace_id,
                },
            )
        ][:limit]


def test_phase10_benchmark_has_one_hundred_labeled_questions_and_valid_evidence() -> None:
    documents, questions = load_dataset()
    assert len(questions) == 100
    assert len(documents) >= 10
    assert {question["category"] for question in questions} >= {
        "answerable",
        "unanswerable",
        "multi_document",
        "conflicting",
        "numerical",
        "adversarial",
    }


def test_evaluator_compares_five_pipelines_and_candidate_limits() -> None:
    report = run_evaluation()
    assert report["dataset"]["question_count"] == 100
    assert len(report["pipelines"]) == 5
    assert all(
        set(result["recall_at_k"]) == {"5", "10", "20"} for result in report["pipelines"].values()
    )
    assert all(
        set(result["context_precision_at_k"]) == {"5", "10", "20"}
        for result in report["pipelines"].values()
    )
    assert all(result["latency_ms"]["count"] == 100 for result in report["pipelines"].values())


def test_embedding_cache_reuses_vectors_by_version_and_content_digest() -> None:
    provider = CountedEmbeddingProvider()
    cache = CachedEmbeddingProvider(provider, cache=BoundedTTLCache(capacity=8, ttl_seconds=30))

    async def work() -> None:
        first = await cache.embed(["private text"])
        second = await cache.embed(["private text"])
        assert first == second

    asyncio.run(work())
    assert provider.calls == 1


def test_retrieval_cache_isolated_by_workspace_and_document_version() -> None:
    strategy = StaticRetrieval()
    cache = BoundedTTLCache[list[SearchResult]](capacity=8, ttl_seconds=30)
    cached = CachedRetrievalStrategy(strategy, cache=cache, namespace="hybrid:20")

    async def work() -> None:
        scope_v1 = RetrievalScope("w1", frozenset({"d1"}), {"d1": "1:sha-a"})
        scope_v2 = RetrievalScope("w1", frozenset({"d1"}), {"d1": "2:sha-b"})
        scope_other_workspace = RetrievalScope("w2", frozenset({"d1"}), {"d1": "1:sha-a"})
        await cached.retrieve("question", scope=scope_v1, limit=5)
        await cached.retrieve("question", scope=scope_v1, limit=5)
        await cached.retrieve("question", scope=scope_v2, limit=5)
        await cached.retrieve("question", scope=scope_other_workspace, limit=5)

    asyncio.run(work())
    assert strategy.calls == 3


def test_latency_summary_uses_nearest_rank_percentiles() -> None:
    assert latency_summary([1, 2, 3, 4, 100]) == {
        "count": 5.0,
        "p50_ms": 3,
        "p95_ms": 100,
        "p99_ms": 100,
    }


def test_request_metrics_aggregate_usage_and_leave_incomplete_cost_unknown() -> None:
    with collect_request_metrics() as metrics:
        with measure_stage("retrieval", {"candidate_count": 3}):
            pass
        record_usage(input_tokens=12, output_tokens=4, estimated_cost_usd=0.001)
        record_usage(embedding_tokens=20, estimated_cost_usd=None)
    assert metrics.input_tokens == 12
    assert metrics.output_tokens == 4
    assert metrics.embedding_tokens == 20
    assert metrics.stages_ms["retrieval"] >= 0
    assert metrics.estimated_cost_usd == 0.001
    assert metrics.cost_estimate_complete is False


def test_history_budget_keeps_recent_turns_and_clips_oversized_latest_message() -> None:
    selector = TokenAwareHistorySelector(WhitespaceEncoding(), token_budget=3)  # type: ignore[arg-type]
    selected = selector.select(
        [Message("user", "old context goes here"), Message("assistant", "new facts matter")]
    )
    assert selected == [Message("assistant", "facts matter")]
