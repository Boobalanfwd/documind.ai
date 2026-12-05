# DocuMind AI

A document intelligence monorepo. Phase 1 delivers a Next.js system-health page, a versioned FastAPI service and four local infrastructure services. The overview and diagrams distinguish this runnable foundation from the planned document platform.

## Start locally

Use Node.js 24 with npm, Python 3.13 (uv can install it), the uv CLI, Make, and a running Docker engine with Compose v2 or newer. The bootstrap script also needs a python3 command. Run from the repository root. If using nvm, run `nvm install` and `nvm use` first.

```sh
make setup
make infra
make api
```

In a second terminal with Node 24 active, run `make web`. Open [the status page](http://127.0.0.1:3000). Select **Refresh status** to request a new reading. API documentation is available at [Swagger UI](http://127.0.0.1:8000/docs).

```sh
curl -i http://127.0.0.1:8000/api/v1/health/live
curl -i http://127.0.0.1:8000/api/v1/health/ready
```

The first request should return 200 and `{"status":"alive"}`. The second returns 200 once all services respond, or 503 with per-service availability. Both include an X-Request-ID header. The first infrastructure startup downloads images and compiles MinIO from upstream source inside Docker. Allow several minutes, several GB of free disk space and network access. Later runs reuse cached layers.

## Configuration and lifecycle

`make setup` creates a private, ignored root .env from [.env.example](.env.example) with independent generated credentials. Re-running setup preserves existing values. It installs the backend using uv.lock and the frontend using npm ci. Environment variables override the local backend settings. API and web processes bind to loopback. Set the optional server-side API_BASE_URL when launching Next.js if the API uses a different address.

Default infrastructure ports are 15432 (PostgreSQL), 16333 (Qdrant), 16379 (Redis) and 19000 (MinIO). Edit their entries in .env before `make infra` if a port is busy, then restart the API. Keep .env with the associated local volumes. On an existing PostgreSQL volume, rotate the database password before changing its configured value. To stop development, interrupt the application terminals and run `make down`, which preserves named volumes.

## Verification

| Command | Prerequisite | What it exercises |
|---|---|---|
| `make check` | Setup | Ruff lint/format, strict mypy, ESLint, Prettier and TypeScript |
| `make test` | Setup | Settings, dependency failure/timeout, liveness, readiness, correlation and sanitized HTTP errors |
| `make live` | Infrastructure ready | Real app lifespan and connectivity to all four services through the HTTP route |
| `make build` | Setup | Next.js production build |
| `cd frontend && npx playwright install chromium` | Setup | Installs the browser used by the smoke test |
| `make browser` | Production build, live API and infrastructure | Starts a separate production frontend on port 3101 and verifies four connected services in the browser |

On Linux, use `npx playwright install --with-deps chromium` to install required system libraries. To use an already installed Chrome, run `PLAYWRIGHT_CHANNEL=chrome make browser`. CI runs the same gates on Ubuntu. To diagnose a 503, inspect the readiness service map, run `docker compose ps`, then inspect the affected service's logs locally. Do not share interpolated Compose configuration or private environment files.

## Learn the architecture

Start with the [deployment and request diagrams](docs/architecture/foundation.md), follow the [application factory](backend/documind/main.py) into the [readiness use case](backend/documind/application/health.py), then compare its [unit tests](backend/tests/unit/test_foundation.py) with the [HTTP and infrastructure tests](backend/tests/integration/test_http.py). The [foundation decision record](docs/adr/0001-foundation.md) gives alternatives, costs, common failures and interview prompts. The [system design](ARCHITECTURE.md), [decision index](DECISIONS.md), [roadmap](ROADMAP.md) and [project state](PROJECT_STATE.md) track later design goals and phase gates.

The tested toolchain uses Python 3.13, uv 0.12.3 and Node 24. The MinIO compilation step took about 6½ minutes on the first local build, in addition to downloads and image export. PostgreSQL, Redis and Qdrant images are pinned by registry digest.
