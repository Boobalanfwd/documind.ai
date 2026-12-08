"""Lifecycle factory for the standalone semantic-search demonstration."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import openai
from qdrant_client import AsyncQdrantClient

from documind.application.embeddings import (
    CachedEmbeddingProvider,
    Embedding,
    EmbeddingError,
    EmbeddingProvider,
)
from documind.application.observability import BoundedTTLCache
from documind.application.retrieval import SemanticSearch
from documind.infrastructure.embeddings import Model2VecEmbeddingProvider, OpenAIEmbeddingProvider
from documind.infrastructure.settings import EmbeddingSettings
from documind.infrastructure.vectors import QdrantVectorStore

_EMBEDDING_CACHE: BoundedTTLCache[Embedding] = BoundedTTLCache(capacity=8192, ttl_seconds=3600)


@asynccontextmanager
async def open_semantic_search(settings: EmbeddingSettings) -> AsyncIterator[SemanticSearch]:
    provider: EmbeddingProvider
    if settings.embedding_provider == "model2vec":
        if settings.local_embedding_model == "":
            raise EmbeddingError("invalid_embedding_configuration")
        provider = Model2VecEmbeddingProvider(settings.local_embedding_model)
    else:
        key = (
            settings.gemini_api_key
            if settings.embedding_provider == "gemini"
            else settings.openai_api_key
        )
        if not key or not key.get_secret_value().strip():
            raise EmbeddingError("provider_key_missing")
        async with openai.AsyncOpenAI(
            api_key=key.get_secret_value(),
            base_url=(
                "https://generativelanguage.googleapis.com/v1beta/openai/"
                if settings.embedding_provider == "gemini"
                else None
            ),
            timeout=settings.embedding_timeout_seconds,
            max_retries=0,
        ) as client:
            async with _open_store(settings, OpenAIEmbeddingProvider(client, settings)) as service:
                yield service
        return
    async with _open_store(settings, provider) as service:
        yield service


@asynccontextmanager
async def _open_store(
    settings: EmbeddingSettings, provider: EmbeddingProvider
) -> AsyncIterator[SemanticSearch]:
    client = AsyncQdrantClient(
        url=str(settings.qdrant_url) if settings.qdrant_url else None,
        host=None if settings.qdrant_url else settings.qdrant_host,
        port=None if settings.qdrant_url else settings.qdrant_port,
        https=settings.qdrant_https,
        api_key=settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None,
        timeout=int(settings.embedding_timeout_seconds),
    )
    try:
        provider = CachedEmbeddingProvider(provider, cache=_EMBEDDING_CACHE)
        store = QdrantVectorStore(
            client,
            settings.vector_collection,
            provider.dimensions,
            embedding_model=provider.model,
            embedding_version=provider.version,
        )
        yield SemanticSearch(provider, store)
    finally:
        await client.close()
