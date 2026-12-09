import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from documind.application.documents import DocumentError, DocumentStatus
from documind.infrastructure import ingestion_tasks
from documind.infrastructure.celery_app import celery_app
from documind.infrastructure.ingestion_tasks import delete_document, ingest_document


def test_celery_worker_redelivery_and_retries_are_bounded():
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.task_reject_on_worker_lost is True
    assert celery_app.conf.worker_prefetch_multiplier == 1
    assert celery_app.conf.task_soft_time_limit == 900
    assert celery_app.conf.task_time_limit == 960
    assert ingest_document.acks_late is True
    assert ingest_document.max_retries == 3
    assert delete_document.acks_late is True
    assert delete_document.max_retries == 5
    assert delete_document.retry_backoff is True


def test_ingestion_setup_error_marks_only_the_queued_generation_failed(monkeypatch):
    document_id = uuid4()
    workspace_id = str(uuid4())
    progress = AsyncMock()
    repo = SimpleNamespace(
        get_any=AsyncMock(return_value={"workspace_id": workspace_id, "generation": 1}),
        progress=progress,
    )

    pipeline_context = MagicMock()
    pipeline_context.__aenter__.side_effect = DocumentError("tokenizer_unavailable")
    monkeypatch.setattr(ingestion_tasks, "repository", lambda: repo)
    monkeypatch.setattr(ingestion_tasks, "open_ingestion_pipeline", lambda: pipeline_context)

    with pytest.raises(DocumentError, match="tokenizer_unavailable"):
        asyncio.run(ingestion_tasks._process(document_id, 1, workspace_id))

    progress.assert_awaited_once_with(
        document_id,
        1,
        DocumentStatus.FAILED,
        100,
        expected_status=DocumentStatus.QUEUED,
        error_code="tokenizer_unavailable",
    )
