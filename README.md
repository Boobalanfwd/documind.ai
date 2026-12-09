# DocuMind AI

A document intelligence monorepo. Phase 1 delivers a Next.js system-health page, a versioned FastAPI service and four local infrastructure services. Phase 2 adds a streaming Python chatbot and an opt-in development endpoint backed by OpenAI or Ollama. See [chat setup](#phase-2--development-chatbot) and the [inference walkthrough](docs/architecture/llm-fundamentals.md).

## Start locally

Use Node.js 24 with npm, Python 3.13 (uv can install it), the uv CLI, Make, and a running Docker engine with Compose v2 or newer. The bootstrap script also needs a python3 command. Run from the repository root. If using nvm, run `nvm install` and `nvm use` first.

```sh
make setup
make infra
make api
```

In a second terminal with Node 24 active, run `make api`; in a third, run `make web`. Open [the DocuMind workspace](http://127.0.0.1:3000), create an account, upload a supported document, and ask a question in AI workspace. API documentation is available at [Swagger UI](http://127.0.0.1:8000/docs).

```sh
curl -i http://127.0.0.1:8000/api/v1/health/live
curl -i http://127.0.0.1:8000/api/v1/health/ready
```

The first request should return 200 and `{"status":"alive"}`. The second returns 200 once all services respond, or 503 with per-service availability. Both include an X-Request-ID header. The first infrastructure startup downloads images and compiles MinIO from upstream source inside Docker. Allow several minutes, several GB of free disk space and network access. Later runs reuse cached layers.

## Configuration and lifecycle

`make setup` creates a private, ignored root .env from [.env.example](.env.example) with independent generated credentials, including `AUTH_SECRET_KEY`. Re-running setup preserves existing values. It installs the backend using uv.lock and the frontend using npm ci. Environment variables override the local backend settings. API and web processes bind to loopback. Set the optional server-side `API_BASE_URL` when launching Next.js if the API uses a different address. Browser authentication uses same-origin HttpOnly cookies; the frontend API proxy attaches bearer tokens and the active workspace on the server.

Default infrastructure ports are 15432 (PostgreSQL), 16333 (Qdrant), 16379 (Redis) and 19000 (MinIO). Edit their entries in .env before `make infra` if a port is busy, then restart the API. Keep .env with the associated local volumes. On an existing PostgreSQL volume, rotate the database password before changing its configured value. To stop development, interrupt the application terminals and run `make down`, which preserves named volumes.

## Deploy the API, worker, and scheduler together

Configure the existing backend service to build the Dockerfile at `backend/Dockerfile` with `backend` as the build context. If your host uses a service root directory, set it to `backend` and select `Dockerfile` there. Use the image's default startup command, or set the service command to `bash /app/start-backend.sh` if it requires one. Push to your deployment branch after saving those settings.

If your existing service already installs Python dependencies with uv and can run multiple long-lived processes, you can keep its native build and set its start command to `uv run --locked bash start-backend.sh` from the `backend` directory.

The API listens on the host's `PORT` or port 8000 by default. Use `/api/v1/health/live` for HTTP health checks. After the API initializes PostgreSQL and object storage, the startup script launches the ingestion worker and scheduler. If any of the three processes exits, the container stops so the host can restart it.

Keep the backend service at **one replica** with scale-to-zero disabled. Stop the previous instance before starting its replacement so two schedulers never publish to the same queue. Stop the standalone scheduler and worker when switching to this setup. Configure your existing backend environment variables and secrets in the hosting dashboard, including the database, Redis, Qdrant, object storage, embedding credentials, and `AUTH_SECRET_KEY`. Add parser or embedding extras with the build arguments described below if your backend requires them.

Build and run the combined image locally with a private deployment environment file:

```sh
docker build -t documind-backend -f backend/Dockerfile backend
docker run --rm --env-file .env.deploy -p 127.0.0.1:8000:8000 documind-backend
```

## Deploy the ingestion worker and scheduler separately

Run these commands from the repository root on a Docker host. A private `.env.deploy` supplies runtime settings to both containers. To use a different file, set `DOCUMIND_WORKER_ENV_FILE` to its path.

```sh
docker compose -f compose.workers.yaml build worker
docker compose -f compose.workers.yaml up -d
docker compose -f compose.workers.yaml logs -f worker scheduler
```

Use the same PostgreSQL database, Celery broker and result backend, Qdrant collections, object bucket, and embedding model and dimensions as the deployed API. Apply the backend migrations to that PostgreSQL database before starting the worker. Set `DATABASE_URL`, `REDIS_URL`, `QDRANT_URL`, `QDRANT_API_KEY`, `OBJECT_ENDPOINT`, `OBJECT_ACCESS_KEY_ID`, `OBJECT_SECRET_ACCESS_KEY`, `OBJECT_REGION`, `DOCUMENT_BUCKET`, and the embedding provider's settings in the runtime environment. Use endpoints reachable from the containers. If the API specifies `CELERY_BROKER_URL` or `CELERY_RESULT_BACKEND`, copy those settings. Otherwise Celery uses `REDIS_URL`, which must be a `redis://` or `rediss://` connection URL. For `APP_ENV=production`, enable `MALWARE_SCAN_ENABLED=true` and set `MALWARE_SCAN_HOST` and `MALWARE_SCAN_PORT` for the reachable ClamAV service used by the API.

For a host that pulls images from a registry, build and push the image for the host's CPU architecture.

```sh
docker buildx build --platform linux/amd64 --push \
  --target worker -f backend/Dockerfile -t REGISTRY/NAMESPACE/documind-worker:VERSION backend
```

On a remote Docker Compose host, set `DOCUMIND_WORKER_IMAGE` to that image tag and run `docker compose -f compose.workers.yaml up -d --no-build --pull always` with your private environment file. On a container platform, configure two background services from the same image. Use the default command for the worker and override the scheduler's command arguments with `beat --loglevel=INFO --schedule=/tmp/celerybeat-schedule --pidfile=`. Keep exactly one scheduler replica. Both services run continuously without an HTTP port. Allow the worker enough shutdown time for in-flight jobs. The Compose file gives it 17 minutes.

The default image uses the built-in parsers, including the text PDF fallback. To include Docling for layout extraction, OCR, and additional formats, use `DOCUMENT_PARSERS=true` with the Compose build or `--build-arg DOCUMENT_PARSERS=true` with Buildx. Docling can download model assets on first use. To use Model2Vec embeddings, enable `LOCAL_EMBEDDINGS=true` the same way. These extras increase the image size.

## Verification

| Command                                          | Prerequisite                  | What it exercises                                                                                                                                            |
| ------------------------------------------------ | ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `make check`                                     | Setup                         | Ruff lint/format, strict mypy, ESLint, Prettier and TypeScript                                                                                               |
| `make test`                                      | Setup                         | Backend unit and offline integration tests                                                                                                                   |
| `make live`                                      | Infrastructure ready          | Real app lifespan and connectivity to all four services through the HTTP route                                                                               |
| `make build`                                     | Setup                         | Next.js production build                                                                                                                                     |
| `cd frontend && npm run test:components`         | Setup                         | Shared answer-status and document-status component labels                                                                                                    |
| `cd frontend && npx playwright install chromium` | Setup                         | Installs the browser used by end-to-end tests                                                                                                                |
| `make browser`                                   | Setup and Playwright Chromium | Component tests plus browser tests for auth protection, upload/index progress, chat, answer/citations, feedback and mobile layout using mocked API responses |
| `make build`                                     | Setup                         | Optimized Next.js production build                                                                                                                           |

On Linux, use `npx playwright install --with-deps chromium` to install required system libraries. To use an already installed Chrome, run `PLAYWRIGHT_CHANNEL=chrome make browser`. CI runs the same gates on Ubuntu. To diagnose a 503, inspect the readiness service map, run `docker compose ps`, then inspect the affected service's logs locally. Do not share interpolated Compose configuration or private environment files.

## Learn the architecture

Start with the [deployment and request diagrams](docs/architecture/foundation.md), follow the [application factory](backend/documind/main.py) into the [readiness use case](backend/documind/application/health.py), then compare its [unit tests](backend/tests/unit/test_foundation.py) with the [HTTP and infrastructure tests](backend/tests/integration/test_http.py). The [foundation decision record](docs/adr/0001-foundation.md) gives alternatives, costs, common failures and interview prompts. The [system design](ARCHITECTURE.md), [decision index](DECISIONS.md), [roadmap](ROADMAP.md) and [project state](PROJECT_STATE.md) track later design goals and phase gates.

The tested toolchain uses Python 3.13, uv 0.12.3 and Node 24. The MinIO compilation step took about 6½ minutes on the first local build, in addition to downloads and image export. PostgreSQL, Redis and Qdrant images are pinned by registry digest.

## Phase 2 · Development chatbot

From the repository root, run `cd backend && uv sync --locked` and return to the root. The CLI runs independently of Compose. Settings can be supplied as shell environment variables or in the private root .env. Existing checkouts can use the defaults without regenerating their .env.

| Backend | Setup                                                                                                                                                                                    |
| ------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| OpenAI  | Set LLM_PROVIDER=openai and supply OPENAI_API_KEY privately. OPENAI_MODEL defaults to gpt-4.1-mini. Actual hosted generations can incur charges.                                         |
| Ollama  | Install and start Ollama locally, run `ollama pull llama3.2:3b`, then set LLM_PROVIDER=ollama. OLLAMA_MODEL selects the pulled model and OLLAMA_HOST defaults to http://127.0.0.1:11434. |

```sh
make chat
make chat CHAT_ARGS=--json
```

Use /reset to clear history or /exit to leave. Text mode streams to stdout. Usage events go to stderr. JSON mode returns a validated object per turn. Set LLM_MAX_OUTPUT_TOKENS, LLM_TEMPERATURE, LLM_TIMEOUT_SECONDS and LLM_RETRIES to tune behavior. Leave temperature unset for models with restricted sampling controls.

To start a fresh local API instance with the development route enabled, run the following. Stop an existing API process on port 8000 first. The API also needs the Phase 1 environment generated by `make env`.

```sh
APP_ENV=development DEV_GENERATION_ENABLED=true LLM_PROVIDER=ollama make api
curl --fail-with-body http://127.0.0.1:8000/api/v1/dev/generate \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"What does HTTP 503 mean?","mode":"json"}'
```

Use mode text for an ordinary answer. Both modes return value and usage. The route is opt-in and absent from production routing and OpenAPI. Keep this unmetered development endpoint on loopback. The CLI and API send the supplied text to the selected provider. The integration tests mock the network and require no provider credentials. Run `make test` to exercise them. See the [LLM fundamentals and lifecycle guide](docs/architecture/llm-fundamentals.md).

## Phase 3 · Embeddings and vector search

The semantic-search demo uses OpenAI embeddings by default and the native Qdrant Python client. Set `OPENAI_API_KEY` privately, start infrastructure with `make infra`, then run `make vector-demo`. It indexes repeatable sample IDs and demonstrates a metadata filter. For local embeddings, set `EMBEDDING_PROVIDER=model2vec` and install the optional package with `cd backend && uv sync --extra local-embeddings`. The provider downloads its model on first use. See the [embeddings and vector-search walkthrough](docs/architecture/embeddings-and-vector-search.md) for similarity math, dimensions, ANN/HNSW, payload filters and the query path. Unit and mocked SDK tests need no credentials; live Qdrant integration is marked `live`.

## Phase 4 · PDF question answering

Phase 4 adds a native Python RAG pipeline. With `make infra`, `OPENAI_API_KEY` and `LLM_PROVIDER=openai` configured, run `make rag-demo RAG_ARGS='tests/fixtures/sample_policy.pdf --question "How long do employees have to submit expense reports?"'` from the repository root. The Make target runs inside `backend/`. The CLI indexes the PDF, embeds page-preserving chunks, retrieves only that document, builds a bounded context and prints the grounded answer with backend-resolved page citations. Omit `--question` for an interactive session. Try the evaluation examples in `backend/evaluation/rag_questions.jsonl`, including the salary question that should abstain. Read the [RAG walkthrough](docs/architecture/rag-fundamentals.md) for ingestion versus retrieval, chunk overlap, Top-K, context construction, hallucinations and grounding.

## Phase 5 · Production-oriented document ingestion

Phase 5 adds document upload, checksum deduplication, private MinIO/S3 storage, PostgreSQL lifecycle records and a Celery/Redis worker pipeline. Phase 8 replaces its development shared-key boundary with user access tokens and workspace membership. With services running, upload/status/download/retry/delete routes require a Bearer access token and `X-Workspace-ID`.

PDF, DOCX, PPTX and text-bearing images use the optional Docling adapter. Install it with `cd backend && uv sync --locked --extra document-parsers`; OCR/layout model assets may be downloaded at worker start. XLSX, CSV, UTF-8 TXT and Markdown use bounded parsers. Supported extensions and extraction limitations are listed in the [document ingestion guide](docs/architecture/document-ingestion.md). Phase 8 replaces the initial single-owner auth boundary with registered users and workspace membership.

## Phase 6 · Advanced RAG and retrieval optimization

Phase 6 keeps the Phase 4 `make rag-demo` dense pipeline as a baseline. It adds the `/api/v1/rag/answer` endpoint across one or more authorized indexed documents, hybrid Qdrant dense + BM25 lexical retrieval with RRF, optional BGE reranking, conversational query rewriting, multi-query fusion and parent-child retrieval. Reindex existing Phase 5 documents once with `POST /api/v1/documents/{id}/retry` to populate workspace metadata and child vectors. The [advanced retrieval walkthrough](docs/architecture/advanced-retrieval.md) explains the query path, settings and limitations.

Run `make retrieval-benchmark` for the deterministic offline dense/hybrid comparison. Its current fixture Recall@5/MRR@5 is dense 0.00/0.00 and hybrid 1.00/1.00; the corpus is intentionally adversarial and this result demonstrates the code path, not expected production relevance. BGE is optional: `cd backend && uv sync --locked --extra reranking`, then set `RAG_RERANKER_ENABLED=true`. Phase 8 adds registered users and per-workspace authorization.

## Phase 7 · Grounded answer generation

The answer API requests claim-level citations, checks cited chunks against retrieved context, and uses a bounded second LLM pass to detect unsupported claims and contradictions. Failed validation returns a safe insufficient-evidence answer with an explicit status. Set `RAG_STRICT_EXTRACTIVE_MODE=true` to return quoted retrieved passages without generated synthesis. Verification trades coverage and latency for stronger grounding; it cannot guarantee truth or perfect hallucination detection. `make calibrate-retrieval` demonstrates dense score threshold tuning using labeled examples; replace its fixture with representative domain data before selecting production thresholds. See the [grounded answer reliability guide](docs/architecture/grounded-answer-reliability.md) for faithfulness versus factual correctness, prompt injection, adversarial cases and verifier limitations.

## Phase 8 · Production FastAPI backend

Register at `/api/v1/auth/register` or log in at `/api/v1/auth/login`. The response includes a short-lived access token, a rotating opaque refresh token, and the initial workspace. Send `Authorization: Bearer <access_token>` and `X-Workspace-ID: <workspace_id>` to workspace-scoped APIs. Use `/api/v1/workspaces` to create/list workspaces, `/api/v1/conversations` for persisted chats, `/api/v1/rag/answer` for validated answers, and `/api/v1/documents` for uploads and paginated document lists. Progress SSE is available at `/api/v1/documents/{id}/events`; validated answer SSE sends one complete event at `/api/v1/rag/answer/stream`.

PostgreSQL is managed by Alembic and SQLAlchemy models. The OpenAPI document is served at `/openapi.json`; the generated example collection is [postman/DocuMind-API.postman_collection.json](postman/DocuMind-API.postman_collection.json). Read [Production backend](docs/architecture/production-backend.md) for entity relationships, token rotation, tenant boundaries, local requests and migration/recovery behavior. Existing Phase 5/6 records migrate into locked legacy identities; reindex them after securely assigning those records to an authenticated workspace member.

## Phase 9 · Production-oriented frontend

The Next.js app provides landing, login/registration, dashboard, document library, AI chat, usage and settings pages. Its same-origin proxy uses HttpOnly rotating-token cookies. Usage is workspace-scoped and includes measured token counts, configured cost estimates, and latency percentiles. The [frontend guide](docs/architecture/production-frontend.md) covers session flow, states, limitations and tests.

Run `make browser` for the eleven isolated component tests and five Playwright flows. The Playwright fixtures mock API responses, so they validate the browser path without replacing the Phase 8 live backend integration gate.

## Phase 10 · RAG evaluation, observability and optimization

`make phase10-eval` reproduces the checked-in 100-question controlled benchmark and writes a JSON report plus SVG comparison chart. Metrics include Recall@K, MRR@K, relevant top-result accuracy, held-out abstention accuracy, and fixture retrieval p50/p95/p99. The report clearly distinguishes its deterministic hash-vector and token-overlap fixtures from production model results. Request traces and workspace usage aggregates record stage latency and provider token use without recording prompts or document content. Langfuse and Ragas remain optional (`uv sync --locked --extra observability` / `--extra evaluation`). See the [evaluation and observability guide](docs/architecture/rag-evaluation-observability.md) for methodology, measured results, costs, cache isolation, and benchmark limitations.
