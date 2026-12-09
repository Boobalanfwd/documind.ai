#!/usr/bin/env bash
set -eu

# Only this combined service uses the durable PostgreSQL job processor.
export DOCUMIND_EMBEDDED_JOBS=1
export UV_NO_CACHE=1
export UV_NO_SYNC=1
export PYTHONDONTWRITEBYTECODE=1
export MALLOC_ARENA_MAX=${MALLOC_ARENA_MAX:-2}
export OPENBLAS_NUM_THREADS=1
export OMP_NUM_THREADS=1

exec uvicorn documind.main:create_app --factory --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log
