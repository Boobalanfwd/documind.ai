.PHONY: env setup infra down api worker scheduler web build check test live browser vector-demo rag-demo retrieval-benchmark calibrate-retrieval phase10-eval

env:
	python3 scripts/local_env.py

setup: env
	cd backend && uv sync --locked
	cd frontend && npm ci

infra: env
	docker compose up -d --build --wait --wait-timeout 120

down:
	docker compose down

api:
	cd backend && uv run --locked uvicorn documind.main:create_app --factory --host 127.0.0.1 --no-access-log

worker:
	cd backend && uv run --locked celery -A documind.infrastructure.celery_app:celery_app worker --loglevel=INFO --queues=document-ingestion

scheduler:
	cd backend && uv run --locked celery -A documind.infrastructure.celery_app:celery_app beat --loglevel=INFO

web:
	cd frontend && npm run dev

build:
	cd frontend && npm run build

check:
	cd backend && uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked mypy
	cd frontend && npm run lint && npm run format:check && npm run typecheck

test:
	cd backend && uv run --locked pytest -q -m 'not live'

live:
	cd backend && uv run --locked pytest -q -m live

browser:
	cd frontend && npm run test:components && npm test

.PHONY: chat
chat:
	cd backend && uv run --locked python -m documind.cli $(CHAT_ARGS)

vector-demo:
	cd backend && uv run --locked python -m documind.vector_demo $(VECTOR_ARGS)

rag-demo:
	cd backend && uv run --locked python -m documind.rag_cli $(RAG_ARGS)

retrieval-benchmark:
	cd backend && uv run --locked python -m documind.retrieval_benchmark $(BENCHMARK_ARGS)

calibrate-retrieval:
	cd backend && uv run --locked python -m documind.retrieval_calibration $(CALIBRATION_ARGS)

phase10-eval:
	cd backend && uv run --locked python -m documind.phase10_evaluation
