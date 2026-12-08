import asyncio
from collections.abc import Sequence

import pytest

from documind.application.advanced_rag import (
    AdvancedRAGConfig,
    AdvancedRAGEngine,
    QueryRewriter,
    SentenceContextCompressor,
    TokenAwareContextSelector,
)
from documind.application.advanced_retrieval import (
    BM25Scorer,
    HybridRetrievalStrategy,
    ParentChildStrategy,
    ReciprocalRankFusion,
    RetrievalError,
    RetrievalScope,
    RetrievalStrategy,
    ensure_scope,
)
from documind.application.llm import GenerationError, Message
from documind.application.reranking import Reranker
from documind.application.vectors import SearchResult


class ByteEncoding:
    def encode(self, text: str, disallowed_special: tuple[str, ...] = ()) -> list[int]:
        del disallowed_special
        return list(text.encode())


class FixtureStrategy(RetrievalStrategy):
    def __init__(self, results: Sequence[SearchResult]):
        self.results = list(results)
        self.last_scope: RetrievalScope | None = None

    async def retrieve(
        self, query: str, *, scope: RetrievalScope, limit: int
    ) -> list[SearchResult]:
        self.last_scope = scope
        return self.results[:limit]


def result(
    identity: str,
    text: str,
    score: float,
    *,
    document: str = "doc-1",
    workspace: str = "ws-1",
    **metadata: object,
) -> SearchResult:
    return SearchResult(
        identity,
        text,
        score,
        {
            "chunk_id": identity,
            "document_id": document,
            "workspace_id": workspace,
            **metadata,
        },
    )


def test_bm25_ranks_keyword_match_and_uses_length_normalization() -> None:
    docs = [
        result("short", "ZX-9000 policy retention.", 0),
        result("long", "ZX-9000 " + "unrelated details " * 50, 0),
        result("other", "Travel expense reimbursement receipt.", 0),
    ]
    ranked = BM25Scorer.rank("ZX-9000", docs, limit=2)
    assert [item.id for item in ranked] == ["short", "long"]
    assert ranked[0].score > ranked[1].score


def test_rrf_merges_duplicate_chunks_without_comparing_score_scales() -> None:
    dense = [result("a", "Alpha", 0.99), result("b", "Beta", 0.7)]
    lexical = [result("b", "Beta", 12.5), result("c", "Gamma", 8.0)]
    fused = ReciprocalRankFusion(constant=1).fuse([dense, lexical], limit=3)
    assert [item.metadata["chunk_id"] for item in fused] == ["b", "a", "c"]
    assert fused[0].score == pytest.approx(1 / 3 + 1 / 2)


def test_scope_requires_workspace_and_authorized_document_metadata() -> None:
    scope = RetrievalScope("ws-1", frozenset({"doc-1"}))
    ensure_scope([result("ok", "authorized", 0.9)], scope)
    with pytest.raises(RetrievalError, match="retrieval_workspace_scope_violation"):
        ensure_scope([result("leak", "other workspace", 0.9, workspace="ws-2")], scope)
    with pytest.raises(RetrievalError, match="empty_retrieval_scope"):
        RetrievalScope("ws-1", frozenset())


def test_hybrid_runs_dense_and_bm25_under_same_scope_and_fuses() -> None:
    async def run() -> None:
        scope = RetrievalScope("ws-1", frozenset({"doc-1", "doc-2"}))
        dense = FixtureStrategy([result("semantic", "a paraphrase", 0.9)])
        lexical = FixtureStrategy([result("exact", "exact identifier", 2.2)])
        hybrid = HybridRetrievalStrategy(dense, lexical, rrf_constant=1)
        ranked = await hybrid.retrieve("query", scope=scope, limit=5)
        assert {item.id for item in ranked} == {"semantic", "exact"}
        assert dense.last_scope == lexical.last_scope == scope

    asyncio.run(run())


def test_parent_child_results_expand_to_parent_and_deduplicate() -> None:
    async def run() -> None:
        scope = RetrievalScope("ws-1", frozenset({"doc-1"}))
        children = FixtureStrategy(
            [
                result(
                    "child-1",
                    "first child",
                    0.9,
                    parent_chunk_id="parent-1",
                    parent_text="The complete parent passage.",
                ),
                result(
                    "child-2",
                    "second child",
                    0.8,
                    parent_chunk_id="parent-1",
                    parent_text="The complete parent passage.",
                ),
            ]
        )
        parents = await ParentChildStrategy(children).retrieve("query", scope=scope, limit=5)
        assert len(parents) == 1
        assert parents[0].id == "parent-1"
        assert parents[0].text == "The complete parent passage."
        assert parents[0].metadata["retrieved_child_chunk_id"] == "child-1"

    asyncio.run(run())


def test_token_context_deduplicates_chunks_and_respects_budget() -> None:
    selector = TokenAwareContextSelector(ByteEncoding(), token_budget=200)
    chunks = [
        result("one", "A unique answer passage.", 1),
        result("two", "  A UNIQUE answer passage.  ", 0.9),
        result("three", "Another answer passage.", 0.8),
    ]
    selected = selector.select(chunks, top_k=5)
    assert [item.id for item in selected] == ["one", "three"]
    assert sum(len(ByteEncoding().encode(item.text)) for item in selected) <= 200


def test_compression_keeps_source_text_for_citation() -> None:
    chunks = [
        result(
            "one",
            "The retention window is 90 days. Unrelated details explain the history.",
            1,
        )
    ]
    compressed = SentenceContextCompressor().compress("retention window", chunks)
    assert compressed[0].text == "The retention window is 90 days."
    assert compressed[0].metadata["citation_text"] == chunks[0].text


def test_advanced_limits_are_tunable_and_validated() -> None:
    settings = AdvancedRAGConfig(candidate_limit=20, context_top_k=5)
    assert (settings.candidate_limit, settings.context_top_k) == (20, 5)
    with pytest.raises(ValueError, match="cannot exceed"):
        AdvancedRAGConfig(candidate_limit=4, context_top_k=5)


@pytest.mark.parametrize("rewrite_unavailable", [False, True])
def test_conversational_advanced_rag_rewrites_and_reranks_multiple_authorized_documents(
    rewrite_unavailable: bool,
) -> None:
    class Rewriter(QueryRewriter):
        seen_history: Sequence[Message] = ()

        async def rewrite(self, question: str, history: Sequence[Message]) -> list[str]:
            self.seen_history = history
            if rewrite_unavailable:
                raise GenerationError("provider_unavailable", retryable=True)
            return ["expense report submission deadline", "travel form due date"]

    class QueryStrategy(RetrievalStrategy):
        def __init__(self) -> None:
            self.queries: list[str] = []

        async def retrieve(
            self, query: str, *, scope: RetrievalScope, limit: int
        ) -> list[SearchResult]:
            self.queries.append(query)
            doc_id = sorted(scope.authorized_document_ids)[len(self.queries) % 2]
            return [
                result(
                    f"chunk-{len(self.queries)}",
                    f"Supported fact from {doc_id} for {query}.",
                    1,
                    document=doc_id,
                )
            ]

    class StableReranker(Reranker):
        async def rerank(
            self, query: str, candidates: Sequence[SearchResult], *, limit: int
        ) -> list[SearchResult]:
            return list(reversed(candidates))[:limit]

    class BaselineStub:
        def __init__(self) -> None:
            self.received: list[SearchResult] = []
            self.context = type("Context", (), {"encoding": ByteEncoding()})()

        async def answer_from_results(
            self,
            question: str,
            results: Sequence[SearchResult],
            *,
            authorized_document_ids: Sequence[str],
            scope_label: str,
            conversation_history: Sequence[Message],
        ) -> str:
            self.received = list(results)
            assert question == "What is the deadline for it?"
            assert set(authorized_document_ids) == {"doc-a", "doc-b"}
            assert scope_label == "workspace ws-1"
            assert conversation_history
            return "grounded response"

    async def run() -> None:
        history = [Message("user", "We were discussing travel expenses.")]
        scope = RetrievalScope("ws-1", frozenset({"doc-a", "doc-b"}))
        strategy, rewriter, baseline = QueryStrategy(), Rewriter(), BaselineStub()
        engine = AdvancedRAGEngine(
            baseline,  # type: ignore[arg-type]
            strategy,
            config=AdvancedRAGConfig(
                candidate_limit=4,
                context_top_k=2,
                context_budget_tokens=1000,
            ),
            reranker=StableReranker(),
            query_rewriter=rewriter,
        )
        response = await engine.answer("What is the deadline for it?", scope=scope, history=history)
        assert response == "grounded response"
        assert rewriter.seen_history == history
        if rewrite_unavailable:
            assert strategy.queries == [
                "We were discussing travel expenses.\nWhat is the deadline for it?",
                "What is the deadline for it?",
            ]
        else:
            assert strategy.queries == [
                "expense report submission deadline",
                "travel form due date",
            ]
        assert {item.metadata["document_id"] for item in baseline.received} == {"doc-a", "doc-b"}

    asyncio.run(run())
