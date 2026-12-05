"""Composition root for the native PDF RAG pipeline."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

import tiktoken

from documind.application.advanced_rag import AdvancedRAGConfig, AdvancedRAGEngine
from documind.application.advanced_retrieval import (
    BM25LexicalStrategy,
    CachedRetrievalStrategy,
    DenseRetrievalStrategy,
    HybridRetrievalStrategy,
    LexicalCorpus,
    ParentChildStrategy,
    RetrievalStrategy,
)
from documind.application.observability import BoundedTTLCache
from documind.application.rag import FixedTokenChunker, RAGEngine, RAGError
from documind.application.reranking import Reranker
from documind.application.vectors import SearchResult
from documind.infrastructure.claim_verification import LLMClaimVerifier
from documind.infrastructure.llm import open_generator
from documind.infrastructure.pdf import PDFIngestor, PDFParser
from documind.infrastructure.query_rewriting import GeneratorQueryRewriter
from documind.infrastructure.settings import EmbeddingSettings, LLMSettings, RAGSettings
from documind.infrastructure.vector_search import open_semantic_search

_RETRIEVAL_CACHE: BoundedTTLCache[list[SearchResult]] = BoundedTTLCache(
    capacity=4096, ttl_seconds=120
)


@asynccontextmanager
async def open_rag(
    rag_settings: RAGSettings,
    embedding_settings: EmbeddingSettings,
    llm_settings: LLMSettings,
) -> AsyncIterator[tuple[RAGEngine, PDFIngestor]]:
    try:
        chunk_encoding = tiktoken.encoding_for_model(rag_settings.rag_chunk_tokenizer_model)
        context_encoding = tiktoken.encoding_for_model(rag_settings.rag_context_tokenizer_model)
    except Exception:
        raise RAGError("tokenizer_unavailable") from None

    # Keep RAG points in their own collection and avoid mixing them with the Phase 3 demo.
    embedding_settings = embedding_settings.model_copy(
        update={"vector_collection": rag_settings.rag_collection}
    )
    async with (
        open_semantic_search(embedding_settings) as search,
        open_generator(llm_settings) as generator,
    ):
        engine = RAGEngine(
            search,
            generator,
            context_encoding,
            top_k=rag_settings.rag_top_k,
            context_budget_tokens=rag_settings.rag_context_budget_tokens,
            minimum_score=rag_settings.rag_min_relevance_score,
            claim_verifier=LLMClaimVerifier(generator),
            max_validation_attempts=rag_settings.rag_validation_attempts,
            strict_extractive=rag_settings.rag_strict_extractive_mode,
        )
        ingestor = PDFIngestor(
            search,
            FixedTokenChunker(
                chunk_encoding,
                chunk_size=rag_settings.rag_chunk_size_tokens,
                overlap=rag_settings.rag_chunk_overlap_tokens,
            ),
            PDFParser(
                max_bytes=rag_settings.rag_max_pdf_bytes,
                max_pages=rag_settings.rag_max_pdf_pages,
            ),
        )
        yield engine, ingestor


@asynccontextmanager
async def open_advanced_rag(
    rag_settings: RAGSettings,
    embedding_settings: EmbeddingSettings,
    llm_settings: LLMSettings,
) -> AsyncIterator[AdvancedRAGEngine]:
    """Compose the advanced strategy beside, not in place of, the Phase 4 baseline."""
    try:
        context_encoding = tiktoken.encoding_for_model(rag_settings.rag_context_tokenizer_model)
    except Exception:
        raise RAGError("tokenizer_unavailable") from None
    embedding_settings = embedding_settings.model_copy(
        update={"vector_collection": rag_settings.rag_advanced_collection}
    )
    async with (
        open_semantic_search(embedding_settings) as search,
        open_generator(llm_settings) as generator,
    ):
        dense = DenseRetrievalStrategy(search)
        lexical = BM25LexicalStrategy(
            cast(LexicalCorpus, search.vectors),
            max_corpus_points=rag_settings.rag_bm25_max_corpus_points,
        )
        strategy: RetrievalStrategy = (
            HybridRetrievalStrategy(dense, lexical, rrf_constant=rag_settings.rag_rrf_constant)
            if rag_settings.rag_strategy == "hybrid"
            else dense
        )
        if rag_settings.rag_parent_child_enabled:
            strategy = ParentChildStrategy(strategy)
        strategy = CachedRetrievalStrategy(
            strategy,
            cache=_RETRIEVAL_CACHE,
            namespace=(
                f"{rag_settings.rag_strategy}:{rag_settings.rag_parent_child_enabled}:"
                f"{rag_settings.rag_candidate_limit}:{rag_settings.rag_rrf_constant}:"
                f"{rag_settings.rag_reranker_enabled}:{rag_settings.rag_reranker_model}:"
                f"{embedding_settings.embedding_provider}:{embedding_settings.embedding_model}:"
                f"{embedding_settings.local_embedding_model}:"
                f"{embedding_settings.embedding_dimensions}:{rag_settings.rag_advanced_collection}"
            ),
        )
        reranker: Reranker | None = None
        if rag_settings.rag_reranker_enabled:
            from documind.infrastructure.reranking import open_bge_reranker

            reranker = open_bge_reranker(rag_settings.rag_reranker_model)
        baseline = RAGEngine(
            search,
            generator,
            context_encoding,
            top_k=rag_settings.rag_top_k,
            context_budget_tokens=rag_settings.rag_context_budget_tokens,
            minimum_score=rag_settings.rag_min_relevance_score,
            claim_verifier=LLMClaimVerifier(generator),
            max_validation_attempts=rag_settings.rag_validation_attempts,
            strict_extractive=rag_settings.rag_strict_extractive_mode,
        )
        yield AdvancedRAGEngine(
            baseline,
            strategy,
            config=AdvancedRAGConfig(
                candidate_limit=rag_settings.rag_candidate_limit,
                context_top_k=rag_settings.rag_context_top_k,
                query_variants=rag_settings.rag_query_variants,
                context_budget_tokens=rag_settings.rag_context_budget_tokens,
                history_token_budget=rag_settings.rag_history_token_budget,
                rrf_constant=rag_settings.rag_rrf_constant,
                compression_enabled=rag_settings.rag_context_compression_enabled,
            ),
            reranker=reranker,
            query_rewriter=(
                GeneratorQueryRewriter(generator)
                if rag_settings.rag_query_rewriting_enabled
                else None
            ),
        )
