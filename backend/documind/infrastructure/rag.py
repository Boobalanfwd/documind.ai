"""Composition root for the native PDF RAG pipeline."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import tiktoken

from documind.application.rag import FixedTokenChunker, RAGEngine, RAGError
from documind.infrastructure.llm import open_generator
from documind.infrastructure.pdf import PDFIngestor, PDFParser
from documind.infrastructure.settings import EmbeddingSettings, LLMSettings, RAGSettings
from documind.infrastructure.vector_search import open_semantic_search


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
