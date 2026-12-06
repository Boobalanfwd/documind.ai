"""Celery worker configuration with late acknowledgements and bounded retries."""

from urllib.parse import quote, urlsplit, urlunsplit

from celery import Celery  # type: ignore[import-untyped]

from documind.infrastructure.settings import DocumentSettings, Settings

settings = DocumentSettings()
base_settings = Settings()
redis_password = quote(base_settings.redis_password.get_secret_value(), safe="")
redis_url = f"redis://:{redis_password}@127.0.0.1:{base_settings.redis_port}"


def _configured_redis_url(value: str, database: str) -> str:
    """Use the app Redis secret for local defaults that omit credentials."""
    parsed = urlsplit(value)
    if parsed.scheme == "redis" and parsed.hostname in {"127.0.0.1", "localhost"}:
        if parsed.password is None:
            path = parsed.path or f"/{database}"
            return urlunsplit(
                (
                    parsed.scheme,
                    f":{redis_password}@{parsed.hostname}:"
                    f"{parsed.port or base_settings.redis_port}",
                    path,
                    parsed.query,
                    parsed.fragment,
                )
            )
    return value


celery_app = Celery(
    "documind",
    broker=_configured_redis_url(settings.celery_broker_url, "1")
    if settings.celery_broker_url
    else f"{redis_url}/1",
    backend=_configured_redis_url(settings.celery_result_backend, "2")
    if settings.celery_result_backend
    else f"{redis_url}/2",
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
