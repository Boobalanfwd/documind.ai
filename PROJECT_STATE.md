# DocuMind AI project state

## Current scope

Phase 0 established the design baseline. Phase 1 adds the first executable vertical slice: a browser displays the status of four real infrastructure services through a versioned Python API. Phase 2 adds model generation through official SDKs. Phase 3 adds embedding providers and native Qdrant vector search. Phase 4 adds a local PDF RAG engine with explicit document scoping. Identity, tenant access and durable ingestion remain future milestones.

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

Suggested commit: `feat: establish DocuMind AI monorepo and verify infrastructure readiness`. The subsequently approved Phase 2 is recorded below.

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

## Phase 2 acceptance · provider integration

| Criterion | Evidence |
|---|---|
| Configuration switches providers | Tested the async client factory with both LLM_PROVIDER values. OpenAI and Ollama model names and generation settings are configurable independently of the health stack. |
| Basic chatbot and streaming | CLI tests cover fragments, multiple turns, assistant history, reset and clean exit. A mid-stream failure closes the iterator and incurs no replay. |
| Validated JSON | Both SDKs receive the generated schema. Pydantic rejects an incorrectly typed field. Truncation and refusal tests verify safe failures. |
| Usage accounting | Tests cover present and missing counts and the sanitized usage event for a refused request. |
| Timeout, retry and API behavior | Tests exercise the total deadline, transient retries, authentication rejection, retry exhaustion and the development route's status/error envelope. Production and disabled configurations omit the route. |
| Regression results | 23 offline backend tests and one live Phase 1 infrastructure test passed locally. Ruff lint and formatting, strict mypy and the lockfile check passed. |

Files added include the [provider contract and application service](backend/documind/application/llm.py), [official SDK adapters and factory](backend/documind/infrastructure/llm.py), [chatbot](backend/documind/cli.py), [development route](backend/documind/presentation/generation.py), [SDK contract tests](backend/tests/integration/test_llm_sdks.py), [entry-point tests](backend/tests/integration/test_llm_entrypoints.py) and [learning guide](docs/architecture/llm-fundamentals.md). Configuration, exception handling, the application factory, dependency manifest and lock, Makefile, environment example, README and the four project documents were updated.

The locked SDKs are openai 3.65.0 and ollama 0.6.5. Development testing used simulated provider HTTP responses with the real SDK parsers. No paid inference request was made. The Ollama executable was absent on this host, so local model inference remains unverified. Server behavior, model access, sampling options and schema support depend on the configured model. The development API returns buffered text or JSON; the CLI exposes incremental streaming. Usage logs are per-call counters and do not constitute a billing ledger. The existing upstream OpenTelemetry deprecation warning persists. Hosted CI was not run.

Suggested commit: `feat: add async LLM providers and development chatbot`. Phase 3 implementation evidence follows.

## Phase 3 acceptance · embeddings and vector database

| Criterion | Evidence |
|---|---|
| Embedding contracts and providers | Async batch `EmbeddingProvider`; OpenAI embeddings via official SDK; optional Model2Vec adapter in the `local-embeddings` extra. Embeddings include model/version identity. |
| Vector operations | Native async Qdrant adapter creates and checks cosine collections, upserts deterministic UUIDv5 IDs, searches with payload filters and deletes by stable source ID. |
| Semantic-search flow | `make vector-demo` indexes sample sentences, searches a natural-language query and repeats under a topic filter. |
| Compatibility | Dimension, distance and model/version mismatches raise stable application errors; raw adapter diagnostics are not exposed. |
| Verification | Offline vector math tests and native Qdrant in-memory integration exercise insert/search/filter/delete and mismatch paths. Ruff and strict mypy are included in the gate. |

See [embeddings and vector search](docs/architecture/embeddings-and-vector-search.md) for the tutorial and query journey. Paid OpenAI calls and a remote Qdrant service are not needed for offline tests. Suggested commit: `feat: add embeddings and Qdrant semantic search`.

## Phase 4 acceptance · basic retrieval-augmented generation

| Criterion | Evidence |
|---|---|
| PDF text and pages | `PDFParser` extracts each page independently and preserves one-based page references; encrypted, malformed, oversized and textless inputs return stable error codes. |
| Token chunking and index | Configurable `tiktoken` windows default to 512 tokens with 64-token overlap. Each chunk is embedded and stored with document, page, token-range and source metadata. |
| Scoped Top-K retrieval | The use case requires both a selected document and the caller's authorized document IDs, then filters Qdrant by the selected document ID. |
| Bounded grounded generation | The context builder enforces a token budget. Strict structured output returns source chunk IDs; citations are resolved against backend payloads. Low relevance, unanswerable model output and invalid citations are handled explicitly. |
| Demonstration and evaluation | `make rag-demo` indexes the sample two-page policy and answers from it. The JSONL dataset has three supported and one unsupported question. |
| Verification | Pytest covers page extraction, chunk overlap, context budget, Qdrant scope, citations, access denial, model abstention, no-evidence abstention and invalid citations. |

The step-by-step explanation is [RAG fundamentals](docs/architecture/rag-fundamentals.md). These tests use generated text PDFs, a deterministic embedding fixture, the real Qdrant in-memory client and the Phase 2 structured-output validator. A paid generation call and live service stack were not used. The CLI treats the provided PDF as the only authorized document; shared services must supply `authorized_document_ids` from real identity checks before use. The tiktoken model vocabulary downloads on first use unless cached. Suggested commit: `feat: add document-scoped PDF RAG pipeline`.

## Phase 5 acceptance · production-oriented document ingestion

| Criterion | Evidence |
|---|---|
| Finite format and parser boundary | `DocumentParser` contract and allowlisted registry; UTF-8 text/Markdown, CSV and XLSX adapters; optional Docling parser for PDF, scanned PDF, DOCX, PPTX and text images. Signature, MIME derivation, byte, archive, row/cell and PDF page limits reject unsafe or unsupported input. |
| Source structure | Parser blocks retain text kind, heading path and available page/slide/sheet/row/line provenance. Chunk payloads retain source filename/checksum, parser, generation and embedding model/version. |
| Asynchronous, retryable indexing | PostgreSQL document statuses plus transactional outbox; Redis/Celery worker and beat dispatcher; bounded batches, deterministic generation IDs, retry/reindex, progress and generation cleanup. |
| Original file lifecycle | Boto3 S3-compatible MinIO adapter stores originals at server-generated private keys. Authenticated status/download/retry/delete endpoints are scoped to the configured owner. Qdrant payload deletion and object deletion are repeatable, and DELETING records are redispatched. |
| Verification | Unit tests cover signatures, parser bounds, text/Markdown/CSV extraction, chunk determinism, checksum integrity and partial vector failure. Native in-memory Qdrant verifies generation-filter deletion. `ruff`, strict `mypy` and offline pytest run as repository gates. |

See [Document ingestion](docs/architecture/document-ingestion.md) for the internal flow, local commands, supported formats and extraction limitations. The local venv used locked base dependencies; Docling OCR extraction itself was not run because the optional parser extra and OCR models are not installed. No live PostgreSQL/Redis/MinIO/Qdrant upload-to-worker workflow was run in this environment. Authentication is a shared bearer key for one configured owner, not multi-tenant identity. Suggested commit: `feat: add async document ingestion pipeline`.

## Phase 6 acceptance · advanced RAG and retrieval optimization

| Criterion | Evidence |
|---|---|
| Pluggable baseline and lexical/hybrid search | `RetrievalStrategy` has dense, BM25 lexical, hybrid and multi-query implementations. BM25 reads only the scoped Qdrant payload corpus; RRF merges rankings without mixing score scales. The Phase 4 `RAGEngine` and `RAG_COLLECTION` remain the dense baseline. |
| Reranking and context | Optional `BGEReranker` uses a local SentenceTransformers cross-encoder. Candidate and context limits are configurable. Advanced indexing stores child vectors in a separate collection; parent hydration returns source metadata and parent text. Duplicate removal, token budgets and optional extractive compression are implemented. |
| Conversational and multi-document retrieval | Structured query rewriting emits up to three formulations for history-backed follow-ups. The `/api/v1/rag/answer` route resolves selected document records by authenticated owner and workspace before any retrieval; strategy filters and result checks enforce the same scope. |
| Measurement | `make retrieval-benchmark` runs dense and hybrid over the same controlled questions and corpus, reporting Recall@5 and MRR@5. Current fixture: dense 0.00/0.00, hybrid 1.00/1.00. It is an adversarial code-path fixture and not a production quality estimate. |
| Verification | Offline tests cover BM25, RRF, hybrid Qdrant filtering, parent-child hydration, query rewriting, reranking selection, context limits/compression, citation metadata and benchmark metrics. `make check test` is the repository gate. |

Read [Advanced retrieval](docs/architecture/advanced-retrieval.md) for BM25, sparse-vector concepts, RRF, reranking, conversational query flow, tuning and benchmark interpretation. BM25 currently scans a bounded Qdrant corpus (10,000-point default) instead of persisting sparse embeddings; larger corpora need a native sparse index or another lexical index. BGE stays opt-in and requires model download. Existing Phase 5 records need one retry/reindex to populate workspace metadata and advanced child vectors. Workspace auth still uses the Phase 5 shared key and configured owner; real tenant identity remains future work. Live service and OCR/model integrations were not exercised. Suggested commit: `feat: add hybrid retrieval and advanced RAG`.

## Phase 7 acceptance · grounded answer generation

| Criterion | Evidence |
|---|---|
| Grounded structured answers | System and verifier prompts treat document text and history as untrusted data. Generation requests short factual claims with exact source chunk IDs; only claims surviving validation are returned. |
| Evidence and citations | Empty context abstains. Claim chunk IDs must resolve to retrieved context. Filenames are resolved from owner-authorized PostgreSQL records; pages/slides/sheets/rows/lines resolve from indexed source metadata. |
| Verification and conflicts | An optional-in-application, production-wired LLM verifier checks each claim, bounded regeneration removes unsupported claims, partial answers are marked, and direct contradictions return citations for both sides. Validation failure returns no generated text. |
| Strict mode and statuses | Extractive mode returns quoted retrieved passages without generation. API answers include ANSWERED, PARTIALLY_ANSWERED, INSUFFICIENT_EVIDENCE, CONFLICTING_EVIDENCE or VALIDATION_FAILED. Generation is buffered; unverified tokens are never streamed. |
| Calibration and adversarial tests | `make calibrate-retrieval` reports a precision/recall/F1 threshold candidate from labeled score examples. Tests cover fabricated citations, unsupported claims and bounded retry, cross-document conflict, prompt-injection instructions, extractive mode, no evidence and authorization. |

See [Grounded answer reliability](docs/architecture/grounded-answer-reliability.md) for hallucination causes, faithfulness versus correctness, retrieval versus answer confidence, prompt-injection boundaries, verifier limitations, adversarial cases and the coverage/reliability trade-off. The calibration fixture is synthetic and should be replaced with representative labeled data. LLM verification is probabilistic and does not guarantee factual correctness or prevent every hallucination. The current verifier is an additional generation call, so enabled API responses have higher latency and token cost. Suggested commit: `feat: validate grounded claims and report answer status`.

## Phase 8 acceptance · production-oriented FastAPI backend

| Criterion | Evidence |
|---|---|
| Durable schema and clean boundaries | SQLAlchemy mappings and an Alembic migration cover users, rotating refresh tokens, workspaces/members, documents/versions/chunks/jobs, conversations/messages/citations, feedback, usage and audit logs. PostgreSQL repositories implement account/workspace/chat operations; the existing document repository remains the ingestion adapter. |
| Authentication and workspace access | Registration creates a workspace and owner membership. Passwords use salted scrypt; access tokens are signed and short-lived; refresh tokens are opaque, hashed at rest, rotated transactionally and revoke their family on reuse. Authenticated requests resolve workspace membership before route work. |
| Tenant-scoped operations | Document queries, citations, conversations, feedback, Qdrant filters, object-key prefixes and worker tasks carry workspace scope. Upload/delete state and the outbox are transactional; retries and deletion cleanup are idempotent. |
| API surface | Versioned auth, workspace/member, document, conversation/message, RAG, citation and feedback routes use bounded pagination, consistent request-ID error envelopes, Redis rate limits, progress/validated-answer SSE, and generated OpenAPI. Postman requests are in `postman/DocuMind-API.postman_collection.json`. |
| Verification | Unit/integration tests cover auth primitives, OpenAPI security, workspace-scoped RAG, existing ingestion and RAG behavior. `make check` and `make test` are the offline gates. Alembic SQL generation checks migration rendering; live PostgreSQL/Redis/S3/Qdrant behavior requires `make live` with the service stack. |

See [Production backend](docs/architecture/production-backend.md) for the ER diagram, route contract, token flow, tenant boundary, recovery behavior and legacy migration instructions. PostgreSQL row-level security is not enabled: tenant isolation depends on repository scope checks and a least-privilege DB role. Historical single-owner documents migrate into disabled legacy identities and require operator transfer plus reindex before use by registered accounts. Usage rows currently capture request duration, not exact tokens for every LLM/verifier call. Suggested commit: `feat: add production-oriented authenticated API`.

## Phase 9 acceptance · production-oriented frontend

| Criterion | Evidence |
|---|---|
| Responsive enterprise UI | Landing, login/register, workspace overview, document library, AI chat, usage and settings routes use feature folders, Tailwind styling, reusable components and Lucide icons. Light/dark themes, keyboard-accessible controls and mobile bottom navigation are included. |
| Secure API and session flow | Typed API contracts call a same-origin Next.js route handler. Access/refresh tokens are kept in HttpOnly cookies, refresh rotation is proxied on API 401, workspace ID remains server-held, and protected routes redirect when there is no session cookie. Backend authorization remains authoritative. |
| Upload and progress | Drag/drop or file selection reports byte upload progress. Document search/filter, status labels, PDF preview, retry/delete actions, progress EventSource reconnects and polling fallback are implemented. |
| Chat and citations | Workspace history persists and loads citations from the API. Users select multiple indexed files, receive validated-answer SSE, see distinct answer states, copy answers, submit feedback, and open source excerpts/pages. Bounding-box metadata is overlaid when supplied; current parsers generally provide page/location references only. |
| Verification | Ten isolated component-render tests cover document/answer labels and server proxy token handling/refresh. Four Playwright tests cover landing/form validation, auth-route protection, mocked upload/index/chat/citation/copy/feedback flow, and mobile overflow. `npm run lint`, `npm run format:check`, `npm run typecheck`, `npm run build`, component tests and Playwright passed. |

See [Production frontend](docs/architecture/production-frontend.md) for the session proxy, API usage, responsive layout, answer-state semantics and limitations. The browser workflow tests mock backend responses; a live upload-to-answer workflow still depends on the Phase 8 service integration environment. Usage shows workspace document/chat/job counts because the backend does not expose token billing totals. Profile/password changes are not exposed by the backend. Suggested commit: `feat: add production document workspace frontend`.
