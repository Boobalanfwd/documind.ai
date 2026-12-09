FROM ghcr.io/astral-sh/uv:0.12.3 AS uv
FROM python:3.13-slim-bookworm AS runtime

WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    UV_PYTHON_DOWNLOADS=never

COPY pyproject.toml uv.lock ./
ARG DOCUMENT_PARSERS=false
ARG LOCAL_EMBEDDINGS=false
RUN set --; \
    if [ "$DOCUMENT_PARSERS" = true ]; then \
        apt-get update \
        && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 \
        && rm -rf /var/lib/apt/lists/* || exit 1; \
        set -- "$@" --extra document-parsers; \
    fi; \
    if [ "$LOCAL_EMBEDDINGS" = true ]; then \
        set -- "$@" --extra local-embeddings; \
    fi; \
    uv sync --locked --no-dev --no-install-project --no-cache "$@"

RUN useradd --create-home --uid 10001 documind
COPY documind/ ./documind/
USER documind

FROM runtime AS worker
ENTRYPOINT ["celery", "-A", "documind.infrastructure.celery_app:celery_app"]
CMD ["worker", "--loglevel=INFO", "--queues=document-ingestion", "--concurrency=1"]

FROM runtime AS backend
COPY alembic.ini ./
COPY alembic/ ./alembic/
COPY start-backend.sh ./
EXPOSE 8000
CMD ["bash", "/app/start-backend.sh"]
