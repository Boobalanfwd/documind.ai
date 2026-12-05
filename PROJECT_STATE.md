# DocuMind AI project state

## Current scope

Phase 0 established the design baseline. Phase 1 adds the first executable vertical slice: a browser displays the status of four real infrastructure services through a versioned Python API. The expanded Phase 1 scope was approved on 5 December 2026. All document ingestion, tenant data access, retrieval and generation remain future milestones.

## Implementation inventory

| Area | Files and responsibility |
|---|---|
| Bootstrap | [README](README.md), [Makefile](Makefile), [.env.example](.env.example), [private environment generator](scripts/local_env.py), .gitignore and .nvmrc |
| Infrastructure | [Compose](compose.yaml) and the [MinIO source build](infra/minio/Dockerfile) |
| Backend | [Python project and tool configuration](backend/pyproject.toml), backend/uv.lock, backend/.python-version and the four packages under backend/documind |
| Frontend | frontend/app, package manifest and lock, TypeScript, ESLint, PostCSS and Prettier configuration |
| Tests and CI | backend/tests, frontend/tests, [Playwright configuration](frontend/playwright.config.ts) and the [foundation workflow](.github/workflows/foundation.yml) |
| Architecture and learning | [System design](ARCHITECTURE.md), [Mermaid diagrams](docs/architecture/foundation.md), [decision index](DECISIONS.md), [Phase 1 ADR](docs/adr/0001-foundation.md) and [roadmap](ROADMAP.md) |

## Security and operations

Local secrets are generated separately per checkout with owner-only file permissions. All published ports bind to loopback. HTTP error responses and access events omit raw exception messages and request inputs. Infrastructure credentials are available to the local Docker administrator. This development topology assumes a trusted machine. User identity, tenant enforcement, public ingress and production secret management have separate phase gates.

## Reproduction and handoff

Use the [setup and verification commands](README.md) from a clean checkout. The first source build is slower than subsequent cached runs. MinIO community upstream is archived and this local container will need a maintenance decision before production use. Its readiness probe checks service availability; authenticated S3 operations will be tested when object storage enters application workflows. [MinIO source and distribution guidance](https://github.com/minio/minio)

Suggested commit: `feat: establish DocuMind AI monorepo and verify infrastructure readiness`. Phase 2 requires explicit approval.

## Phase 1 acceptance · passed locally on 5 December 2026

| Criterion | Verification result |
|---|---|
| Reproducible setup | Ran make setup with the final lockfiles. uv resolved the locked environment and npm ci installed the frontend. npm ls validated peer dependencies. A second make infra reused the MinIO build cache and started the digest-pinned services. |
| Frontend starts | Next.js production build passed. The production server started on port 3000 and Playwright launched a separate instance on port 3101. |
| Backend starts | Uvicorn started the FastAPI factory and completed its lifespan startup on port 8000. |
| Infrastructure starts and connects | Compose started PostgreSQL, Qdrant, Redis and MinIO. The live integration test passed with all four service flags true. |
| Health contract | Real HTTP liveness returned 200 while dependencies were unavailable. Readiness returned 503 during startup and 200 after service initialization. Both responses carried a request ID. |
| Automated checks | Four deterministic Pytest cases, one live Pytest integration case and one Chrome Playwright case passed. Ruff lint/format, strict mypy, ESLint, Prettier and TypeScript passed. |
| Credentials | Git ignored .env and generated directories. A local comparison found none of the generated secrets in the versionable files. No Git commit or push was made. |

Hosted GitHub Actions execution remains unverified. FastAPI emitted an upstream OpenTelemetry deprecation warning during Pytest. It did not affect the results. The frontend uses Webpack because Turbopack's CSS worker socket failed on the verification machine.
