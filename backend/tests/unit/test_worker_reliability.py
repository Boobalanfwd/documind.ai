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
