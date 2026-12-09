#!/usr/bin/env bash
set -u

port=${PORT:-8000}
# On the combined Render service, avoid persisting dependency caches at runtime.
export UV_NO_CACHE=1
export UV_NO_SYNC=1
export PYTHONDONTWRITEBYTECODE=1
export MALLOC_ARENA_MAX=${MALLOC_ARENA_MAX:-2}
celery=(celery -A documind.infrastructure.celery_app:celery_app)
pids=()

stop_children() {
    trap '' TERM INT
    kill -TERM "${pids[@]}" 2>/dev/null || true
    wait "${pids[@]}" 2>/dev/null || true
}

trap 'stop_children; exit 0' TERM INT

uvicorn documind.main:create_app --factory --host 0.0.0.0 --port "$port" --no-access-log &
api_pid=$!
pids+=("$api_pid")

# Uvicorn opens the listening socket after the API migrates the database and initializes storage.
until (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; do
    if ! kill -0 "$api_pid" 2>/dev/null; then
        echo "FastAPI exited before startup completed." >&2
        exit 1
    fi
    sleep 1
done

"${celery[@]}" worker --loglevel=INFO --queues=document-ingestion --concurrency=1 --max-tasks-per-child=1 --without-mingle --without-gossip &
pids+=("$!")
"${celery[@]}" beat --loglevel=INFO --schedule=/tmp/celerybeat-schedule --pidfile= &
pids+=("$!")

wait -n "${pids[@]}"
status=$?
echo "A backend process exited with status $status. Stopping the remaining processes." >&2
stop_children
exit 1
