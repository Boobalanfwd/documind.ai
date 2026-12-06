"""Per-task dependency composition; clients are opened and closed for every worker task."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import openai
from psycopg.conninfo import make_conninfo
from qdrant_client import AsyncQdrantClient

from documind.application.embeddings import EmbeddingError, EmbeddingProvider
from documind.application.retrieval import SemanticSearch
from documind.infrastructure.application_repository import ApplicationRepository
from documind.infrastructure.document_repository import DocumentRepository
from documind.infrastructure.embeddings import Model2VecEmbeddingProvider, OpenAIEmbeddingProvider
from documind.infrastructure.ingestion import IngestionPipeline
from documind.infrastructure.object_storage import S3ObjectStorage
from documind.infrastructure.settings import (
    DocumentSettings,
    EmbeddingSettings,
    RAGSettings,
    Settings,
)
from documind.infrastructure.vectors import QdrantVectorStore


def repository() -> DocumentRepository:
    base = Settings()
    return DocumentRepository(
        make_conninfo(
            host="127.0.0.1",
            port=base.postgres_port,
            dbname=base.postgres_db,
            user=base.postgres_user,
            password=base.postgres_password.get_secret_value(),
        )
    )


def application_repository() -> ApplicationRepository:
    base = Settings()
    return ApplicationRepository(
        make_conninfo(
            host="127.0.0.1",
            port=base.postgres_port,
            dbname=base.postgres_db,
            user=base.postgres_user,
            password=base.postgres_password.get_secret_value(),
        )
    )


@asynccontextmanager
async def open_ingestion_pipeline() -> AsyncIterator[IngestionPipeline]:
    base, docs, embedding = Settings(), DocumentSettings(), EmbeddingSettings()
    rag = RAGSettings()
    repo = repository()
    storage = S3ObjectStorage.from_env()
    provider: EmbeddingProvider
    if embedding.embedding_provider == "model2vec":
        provider = Model2VecEmbeddingProvider(embedding.local_embedding_model)
    else:
        key = (
            embedding.gemini_api_key
            if embedding.embedding_provider == "gemini"
            else embedding.openai_api_key
        )
        if not key or not key.get_secret_value().strip():
            raise EmbeddingError("provider_key_missing")
        async with openai.AsyncOpenAI(
            api_key=key.get_secret_value(),
            base_url=(
                "https://generativelanguage.googleapis.com/v1beta/openai/"
                if embedding.embedding_provider == "gemini"
                else None
            ),
            timeout=embedding.embedding_timeout_seconds,
            max_retries=0,
        ) as openai_client:
            async with _with_vector_client(
                base,
                docs,
                rag,
                embedding,
                OpenAIEmbeddingProvider(openai_client, embedding),
                repo,
                storage,
            ) as pipeline:
                yield pipeline
        return
    async with _with_vector_client(base, docs, rag, embedding, provider, repo, storage) as pipeline:
        yield pipeline


@asynccontextmanager
async def _with_vector_client(
    base: Settings,
    docs: DocumentSettings,
    rag: RAGSettings,
    embedding: EmbeddingSettings,
    provider: EmbeddingProvider,
    repo: DocumentRepository,
    storage: S3ObjectStorage,
) -> AsyncIterator[IngestionPipeline]:
    client = AsyncQdrantClient(
        host=embedding.qdrant_host,
        port=embedding.qdrant_port,
        https=embedding.qdrant_https,
        api_key=embedding.qdrant_api_key.get_secret_value()
        if embedding.qdrant_api_key
        else base.qdrant_api_key.get_secret_value(),
        timeout=int(embedding.embedding_timeout_seconds),
    )
    try:
        store = QdrantVectorStore(
            client,
            rag.rag_collection,
            provider.dimensions,
            embedding_model=provider.model,
            embedding_version=provider.version,
        )
        advanced_store = QdrantVectorStore(
            client,
            rag.rag_advanced_collection,
            provider.dimensions,
            embedding_model=provider.model,
            embedding_version=provider.version,
        )
        await store.ensure_collection()
        await advanced_store.ensure_collection()
        search = SemanticSearch(provider, store)
        advanced_search = SemanticSearch(provider, advanced_store)
        yield IngestionPipeline(
            repo,
            storage,
            search,
            max_pdf_pages=docs.document_max_pdf_pages,
            max_image_pixels=docs.document_max_image_pixels,
            chunk_size=docs.document_chunk_size_tokens,
            overlap=docs.document_chunk_overlap_tokens,
            tokenizer_model=rag.rag_chunk_tokenizer_model,
            advanced_search=advanced_search,
            child_chunk_size=rag.rag_child_chunk_size_tokens,
            child_chunk_overlap=rag.rag_child_chunk_overlap_tokens,
        )
    finally:
        await client.close()
