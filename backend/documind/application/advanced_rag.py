"""Advanced RAG orchestration while leaving the Phase 4 RAGEngine as baseline."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

import tiktoken
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from documind.application.advanced_retrieval import (
    MultiQueryStrategy,
    RetrievalScope,
    RetrievalStrategy,
    ensure_scope,
)
from documind.application.llm import GenerationError, Message
from documind.application.observability import measure_stage
from documind.application.rag import RAGEngine, RAGResponse
from documind.application.reranking import Reranker
from documind.application.vectors import SearchResult


class QueryRewriter(ABC):
    @abstractmethod
    async def rewrite(self, question: str, history: Sequence[Message]) -> list[str]: ...


class RewriteOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    queries: list[StrictStr] = Field(min_length=1, max_length=3)


class TokenAwareContextSelector:
    def __init__(self, encoding: tiktoken.Encoding, token_budget: int):
        if token_budget < 1:
            raise ValueError("context token budget must be positive")
        self.encoding, self.token_budget = encoding, token_budget

    def select(self, results: Sequence[SearchResult], *, top_k: int) -> list[SearchResult]:
        seen_ids: set[str] = set()
        seen_text: set[str] = set()
        selected: list[SearchResult] = []
        used = 0
        for result in results:
            chunk_id = str(result.metadata.get("chunk_id", result.id))
            normalized = " ".join(result.text.casefold().split())
            if chunk_id in seen_ids or not normalized or normalized in seen_text:
                continue
            record = json.dumps(
                {
                    "source_chunk_id": chunk_id,
                    "page_number": result.metadata.get("page_number"),
                    "text": result.text,
                },
                ensure_ascii=False,
            )
            cost = len(self.encoding.encode(record, disallowed_special=()))
            if used + cost > self.token_budget:
                continue
            selected.append(result)
            seen_ids.add(chunk_id)
            seen_text.add(normalized)
            used += cost
            if len(selected) == top_k:
                break
        return selected


class TokenAwareHistorySelector:
    """Keep the newest complete turns that fit, clipping only a single oversized newest turn."""

    def __init__(self, encoding: tiktoken.Encoding, token_budget: int):
        if token_budget < 1:
            raise ValueError("history token budget must be positive")
        self.encoding, self.token_budget = encoding, token_budget

    def select(self, history: Sequence[Message]) -> list[Message]:
        selected: list[Message] = []
        remaining = self.token_budget
        for message in reversed(history):
            prefix = f"{message.role}: "
            prefix_tokens = len(self.encoding.encode(prefix, disallowed_special=()))
            content_tokens = self.encoding.encode(message.content, disallowed_special=())
            cost = prefix_tokens + len(content_tokens)
            if cost <= remaining:
                selected.append(message)
                remaining -= cost
                continue
            if not selected and remaining > prefix_tokens:
                clipped = self.encoding.decode(content_tokens[-(remaining - prefix_tokens) :])
                selected.append(Message(message.role, clipped))
            break
        return list(reversed(selected))


class SentenceContextCompressor:
    """Experimental extractive compression; original text remains attached for citations."""

    sentence = re.compile(r"(?<=[.!?])\s+")
    term = re.compile(r"[\w]+", re.UNICODE)

    def compress(self, query: str, results: Sequence[SearchResult]) -> list[SearchResult]:
        query_terms = set(self.term.findall(query.casefold()))
        compressed: list[SearchResult] = []
        for result in results:
            sentences = [part.strip() for part in self.sentence.split(result.text) if part.strip()]
            relevant = [
                sentence
                for sentence in sentences
                if query_terms & set(self.term.findall(sentence.casefold()))
            ]
            if not relevant or len(relevant) == len(sentences):
                compressed.append(result)
                continue
            metadata = dict(result.metadata)
            metadata["citation_text"] = result.text
            compressed.append(SearchResult(result.id, " ".join(relevant), result.score, metadata))
        return compressed


@dataclass(frozen=True)
class AdvancedRAGConfig:
    candidate_limit: int = 20
    context_top_k: int = 5
    query_variants: int = 3
    context_budget_tokens: int = 3000
    history_token_budget: int = 1200
    rrf_constant: int = 60
    compression_enabled: bool = False

    def __post_init__(self) -> None:
        if min(self.candidate_limit, self.context_top_k, self.query_variants) < 1:
            raise ValueError("retrieval limits must be positive")
        if self.context_top_k > self.candidate_limit:
            raise ValueError("context top-k cannot exceed candidate limit")
        if self.query_variants > 3:
            raise ValueError("query variants cannot exceed three")


class AdvancedRAGEngine:
    def __init__(
        self,
        baseline: RAGEngine,
        strategy: RetrievalStrategy,
        *,
        config: AdvancedRAGConfig,
        reranker: Reranker | None = None,
        query_rewriter: QueryRewriter | None = None,
    ):
        self.baseline = baseline
        self.strategy = strategy
        self.config = config
        self.reranker = reranker
        self.query_rewriter = query_rewriter
        self.multi_query = MultiQueryStrategy(strategy, rrf_constant=config.rrf_constant)
        self.selector = TokenAwareContextSelector(
            baseline.context.encoding, config.context_budget_tokens
        )
        self.history_selector = TokenAwareHistorySelector(
            baseline.context.encoding, config.history_token_budget
        )
        self.compressor = SentenceContextCompressor()

    async def answer(
        self,
        question: str,
        *,
        scope: RetrievalScope,
        history: Sequence[Message] = (),
    ) -> RAGResponse:
        if not question.strip():
            raise ValueError("invalid_question")
        history = self.history_selector.select(history)
        queries = [question]
        if self.query_rewriter and history:
            try:
                rewritten = await self.query_rewriter.rewrite(question, history)
            except GenerationError as exc:
                if not exc.retryable and exc.code not in {
                    "provider_timeout",
                    "provider_rejected_request",
                    "provider_stream_error",
                }:
                    raise
                # Preserve follow-up context when optional rewriting is unavailable.
                previous_question = next(
                    (message.content for message in reversed(history) if message.role == "user"),
                    "",
                )
                rewritten = [f"{previous_question}\n{question}".strip(), question]
            cleaned = dict.fromkeys(query.strip() for query in rewritten if query.strip())
            queries = list(cleaned)[: self.config.query_variants] or queries
        with measure_stage(
            "retrieval",
            {"candidate_limit": self.config.candidate_limit, "query_count": len(queries)},
        ):
            candidates = await self.multi_query.retrieve_queries(
                queries, scope=scope, limit=self.config.candidate_limit
            )
        ensure_scope(candidates, scope)
        rerank_query = queries[0] if history and self.query_rewriter else question
        if self.reranker:
            with measure_stage(
                "reranking",
                {"candidate_count": len(candidates), "reranker": type(self.reranker).__name__},
            ):
                candidates = await self.reranker.rerank(
                    rerank_query, candidates, limit=self.config.candidate_limit
                )
        candidates = candidates[: self.config.candidate_limit]
        if self.config.compression_enabled:
            candidates = self.compressor.compress(rerank_query, candidates)
        with measure_stage("context_selection", {"candidate_count": len(candidates)}):
            selected = self.selector.select(candidates, top_k=self.config.context_top_k)
        return await self.baseline.answer_from_results(
            question,
            selected,
            authorized_document_ids=scope.authorized_document_ids,
            scope_label=f"workspace {scope.workspace_id}",
            conversation_history=history[-6:],
        )
