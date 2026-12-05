"""Celery worker configuration with late acknowledgements and bounded retries."""

from urllib.parse import quote

from celery import Celery  # type: ignore[import-untyped]

from documind.infrastructure.settings import DocumentSettings, Settings

settings = DocumentSettings()
base_settings = Settings()
redis_password = quote(base_settings.redis_password.get_secret_value(), safe="")
redis_url = f"redis://:{redis_password}@127.0.0.1:{base_settings.redis_port}"
celery_app = Celery(
    "documind",
    broker=settings.celery_broker_url or f"{redis_url}/1",
    backend=settings.celery_result_backend or f"{redis_url}/2",
    include=["documind.infrastructure.ingestion_tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_track_started=True,
    task_default_queue="document-ingestion",
    worker_prefetch_multiplier=1,
    broker_transport_options={"visibility_timeout": 3600},
    result_backend_transport_options={"visibility_timeout": 3600},
    visibility_timeout=3600,
    task_soft_time_limit=900,
    task_time_limit=960,
    beat_schedule={
        "dispatch-document-outbox": {
            "task": "documind.dispatch_outbox",
            "schedule": 30.0,
        }
    },
)
