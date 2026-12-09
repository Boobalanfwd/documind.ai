"""Celery entry points; deterministic point IDs and generation fencing make retries safe."""

from typing import Any
from uuid import UUID

from qdrant_client import AsyncQdrantClient

from documind.application.documents import DocumentError, DocumentStatus
from documind.application.embeddings import EmbeddingError
from documind.infrastructure.celery_app import celery_app
from documind.infrastructure.ingestion import run
from documind.infrastructure.object_storage import S3ObjectStorage
from documind.infrastructure.runtime import open_ingestion_pipeline, repository
from documind.infrastructure.settings import EmbeddingSettings, RAGSettings, Settings
from documind.infrastructure.vectors import QdrantVectorStore


@celery_app.task(bind=True, name="documind.ingest_document", acks_late=True, max_retries=3)  # type: ignore[untyped-decorator]
def ingest_document(self: Any, document_id: str, generation: int, workspace_id: str) -> None:
    try:
        run(_process(UUID(document_id), generation, workspace_id))
    except DocumentError:
        return
    except EmbeddingError as exc:
        if exc.code in {
            "provider_key_missing",
            "provider_model_missing",
            "provider_quota_exhausted",
            "provider_authentication",
        }:
            run(
                repository().progress(
                    UUID(document_id), generation, DocumentStatus.FAILED, 100, error_code=exc.code
                )
            )
            return
        raise
    except Exception as exc:
        # Celery uses exponential retry delay; document FAILED is persisted by the pipeline only
        # for terminal parser errors. Transient failures are re-queued with identical point IDs.
        if int(getattr(self.request, "retries", 0)) >= 3:
            run(
                repository().progress(
                    UUID(document_id),
                    generation,
                    DocumentStatus.FAILED,
                    100,
                    error_code="worker_failed",
                )
            )
            raise
        raise self.retry(
            exc=exc, countdown=2 ** int(getattr(self.request, "retries", 0)), max_retries=3
        ) from exc


async def _process(document_id: UUID, generation: int, workspace_id: str) -> None:
    repo = repository()
    row = await repo.get_any(document_id)
    if row is None or str(row["workspace_id"]) != workspace_id or row["generation"] != generation:
        return
    try:
        async with open_ingestion_pipeline() as pipeline:
            await pipeline.process(document_id, generation)
    except DocumentError as exc:
        # Pipeline setup can fail before process() claims the document and records its status.
        await repo.progress(
            document_id,
            generation,
            DocumentStatus.FAILED,
            100,
            expected_status=DocumentStatus.QUEUED,
            error_code=exc.code,
        )
        raise


@celery_app.task(
    name="documind.delete_document",
    acks_late=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=5,
)  # type: ignore[untyped-decorator]
def delete_document(document_id: str, workspace_id: str) -> None:
    run(_delete(UUID(document_id), workspace_id))


async def _delete(document_id: UUID, workspace_id: str) -> None:
    repo = repository()
    row = await repo.get_any(document_id)
    if row is None:
        return
    if str(row["workspace_id"]) != workspace_id:
        raise ValueError("background_workspace_scope_mismatch")
    base, embedding, rag = Settings(), EmbeddingSettings(), RAGSettings()
    client = AsyncQdrantClient(
        url=str(embedding.qdrant_url) if embedding.qdrant_url else None,
        host=None if embedding.qdrant_url else embedding.qdrant_host,
        port=None if embedding.qdrant_url else embedding.qdrant_port,
        https=embedding.qdrant_https,
        api_key=embedding.qdrant_api_key.get_secret_value()
        if embedding.qdrant_api_key
        else base.qdrant_api_key.get_secret_value(),
        timeout=int(embedding.embedding_timeout_seconds),
    )
    try:
        # Deletion does not need an embedding or generation-provider credential.
        for collection in (rag.rag_collection, rag.rag_advanced_collection):
            vectors = QdrantVectorStore(
                client,
                collection,
                embedding.embedding_dimensions,
                embedding_model="unused-for-delete",
                embedding_version="unused-for-delete",
            )
            await vectors.delete_by_filter(
                {"workspace_id": workspace_id, "document_id": str(document_id)}
            )
        object_key = str(row["object_key"])
        allowed_prefixes = (f"{workspace_id}/", f"{row['owner_id']}/")
        if not object_key.startswith(allowed_prefixes):
            raise ValueError("object_storage_scope_mismatch")
        await S3ObjectStorage.from_env().delete(object_key)
        await repo.delete_record(document_id, str(row["owner_id"]))
    finally:
        await client.close()


@celery_app.task(name="documind.dispatch_outbox")  # type: ignore[untyped-decorator]
def dispatch_outbox() -> None:
    run(_dispatch())


async def _dispatch() -> None:
    repo = repository()
    await repo.recover_stale_uploads()
    for row in await repo.claim_outbox():
        task = ingest_document.delay(
            str(row["document_id"]), int(row["generation"]), str(row["workspace_id"])
        )
        await repo.mark_dispatched(row["document_id"], int(row["generation"]), task.id)
    for row in await repo.claim_deletions():
        delete_document.delay(str(row["id"]), str(row["workspace_id"]))
    for row in await repo.claim_stale_processing():
        ingest_document.delay(
            str(row["document_id"]), int(row["generation"]), str(row["workspace_id"])
        )
