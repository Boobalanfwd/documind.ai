"""Celery worker configuration with late acknowledgements and bounded retries."""

from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from celery import Celery  # type: ignore[import-untyped]

from documind.infrastructure.settings import DocumentSettings, Settings

settings = DocumentSettings()
base_settings = Settings()


def _configured_redis_url(value: str | None, database: int) -> str:
    if not value:
        value = base_settings.redis_connection_url(database)
    parsed = urlsplit(value)
    if parsed.scheme not in {"redis", "rediss"}:
        return value
    if (
        parsed.scheme == "redis"
        and parsed.hostname in {"127.0.0.1", "localhost"}
        and parsed.password is None
        and base_settings.redis_password is not None
    ):
        password = quote(base_settings.redis_password.get_secret_value(), safe="")
        parsed = parsed._replace(
            netloc=f":{password}@{parsed.hostname}:{parsed.port or base_settings.redis_port}",
            path=parsed.path or f"/{database}",
        )
    if parsed.scheme == "rediss":
        query = parse_qsl(parsed.query, keep_blank_values=True)
        if not any(key == "ssl_cert_reqs" for key, _ in query):
            query.append(("ssl_cert_reqs", "required"))
        parsed = parsed._replace(query=urlencode(query))
    return urlunsplit(parsed)


celery_app = Celery(
    "documind",
    broker=_configured_redis_url(settings.celery_broker_url, 1),
    backend=_configured_redis_url(settings.celery_result_backend, 2),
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
