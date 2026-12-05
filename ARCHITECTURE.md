# DocuMind AI architecture

Design baseline. The project now includes the authenticated backend, production frontend and Phase 10 evaluation/observability described below; remaining implementation follows [the roadmap](ROADMAP.md).

## Follow one question

Suppose an employee asks “How long do I have to submit expenses?” A policy PDF says “within 30 days” on page 4. Ingestion stores the original bytes and a version ID, extracts the passage with its page, and derives a searchable vector from the text. At query time the API resolves the employee's workspace, retrieves authorized passages and gives the model a bounded set of evidence IDs and excerpts. An acceptable result attaches “30 days” to the excerpt on page 4. If a second applicable policy says “14 days,” the result should show both excerpts and explain the discrepancy. Effective dates and applicability matter before two statements can be called conflicting.

## Runtime and dependency boundaries

Phase 5 implements the document-ingestion boundary in [the ingestion guide](docs/architecture/document-ingestion.md): FastAPI validates and stores uploads, PostgreSQL owns lifecycle state and a transactional outbox, Celery/Redis carries background work, Docling is an optional structure/OCR adapter, and Qdrant receives generation-tagged chunks through the existing vector-store abstraction. The current authentication is one server-configured API key/owner and is intended for local single-owner use pending the identity phase.

Phase 6 adds an [advanced retrieval layer](docs/architecture/advanced-retrieval.md) beside the baseline. Baseline parent vectors and advanced child vectors live in separate Qdrant collections. Dense retrieval, exact BM25 over authorized payloads, RRF fusion, optional local cross-encoder reranking, multi-query rewriting, parent hydration and token-aware context selection are independently composable. The active authorization scope is resolved from PostgreSQL before search and is checked again on returned payloads.

Phase 8 adds registered users, rotating refresh tokens, workspace membership, scoped document/RAG APIs, persisted conversations and citations. PostgreSQL holds relational records, Redis applies request limits, and an outbox plus idempotent Celery jobs coordinates object storage and Qdrant. Authenticated API requests carry a bearer access token and `X-Workspace-ID`. See [the production backend guide](docs/architecture/production-backend.md) for the ER diagram, migrations, endpoints and recovery flow.

Phase 9 adds the responsive [production frontend](docs/architecture/production-frontend.md): the browser uses a same-origin Next.js API proxy with HttpOnly session cookies, workspace selection, document upload/progress, persisted grounded chat, citations, feedback, usage summary and user preferences. Backend membership checks remain authoritative for every protected request.

Phase 10 adds [RAG evaluation and observability](docs/architecture/rag-evaluation-observability.md). Deterministic offline benchmarks report retrieval/citation/abstention metrics and fixture latency; request metrics track token use, stage latency and configured cost without storing source content. Bounded embedding and retrieval caches are isolated by workspace and document version. Ragas and Langfuse integrations are optional.

The Next.js client calls a versioned FastAPI API behind Nginx. The API and Celery workers run separate processes built from one Python application. A composition root constructs concrete repositories and model clients at startup and injects them into use cases. HTTP handlers validate inputs, call a use case and serialize its result. Workers call the same application layer. Business rules can be tested with small in-memory substitutes. Introduce a protocol when a use case actually needs an external capability.

| Responsibility  | Planned dependencies and purpose                                                                                                                                                                                                          |
| --------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Browser         | Next.js supplies routing and rendering, TypeScript checks client contracts, Tailwind CSS styles the interface, and shadcn/ui supplies editable interaction components.                                                                    |
| HTTP            | FastAPI serves versioned routes. Pydantic validates request, response and configuration values. Central handlers map application errors to stable codes and request IDs.                                                                  |
| Durable records | PostgreSQL owns memberships, versions, job state and evidence metadata. SQLAlchemy manages queries and transaction boundaries. Alembic versions schema changes.                                                                           |
| Originals       | A private MinIO or S3 bucket retains original files at immutable version-specific keys. Authorized downloads resolve the key server-side.                                                                                                 |
| Work queue      | Redis carries task messages. Celery schedules ingestion outside the request timeout and lets operators scale workers separately.                                                                                                          |
| Extraction      | Native text readers handle simple formats first. Docling supplies structured conversion for complex documents and OCR. Fixtures must establish the fidelity of each locator before a format is enabled.                                   |
| Retrieval       | OpenAI embeddings map text to vectors. Qdrant indexes vectors and tenant payload fields. Optional local embeddings require their own compatible index. BGE reranks a bounded candidate set by scoring each question and passage together. |
| Answers         | Native Python orchestrates retrieval, prompt construction and validation. OpenAI supplies generation, with Ollama planned as an optional adapter tested against the same output contract.                                                 |
| Quality         | Pytest checks use cases and service integrations. Playwright exercises real browser journeys. Ragas complements labeled retrieval and citation tests. Langfuse records redacted traces, timings and model usage.                          |
| Delivery        | Docker packages services, Compose starts a reproducible stack, Nginx terminates or forwards edge traffic, and GitHub Actions runs locked builds and tests.                                                                                |

## Data flow and failure handling

1. Resolve identity and authorized workspace membership before accepting document operations. Apply size and type limits while streaming uploads. Keep extraction in resource-limited workers with restricted network access.
2. Persist a version record and an ingestion event together in PostgreSQL. A dispatcher publishes committed events. Reconcile abandoned uploads and unpublished work after crashes.
3. A worker reloads the version and job from the database. Persist canonical evidence spans before embedding. Record extractor, chunker and embedding versions. Use deterministic point IDs and conditional job transitions so concurrent retries converge. Publish a searchable generation only after all expected writes succeed.
4. Retrieve within the authorized tenant and hydrate candidates against current membership, document access and active versions before sending any text to a model. Invalidate access immediately on deletion, then remove derived data asynchronously.
5. Use dense similarity for paraphrases and lexical retrieval for exact identifiers. Fuse ranked lists, rerank the shortlist and fit deduplicated excerpts into a token budget. Evaluate thresholds on labeled questions, including questions with no answer.
6. Treat document text as untrusted quoted evidence. Give the answer generator no tools or secrets. Require claim-level evidence IDs, resolve each ID within the supplied set, check quotes against canonical spans, and assess semantic support including qualifiers, units and exceptions. A matching quotation alone cannot establish entailment. Withhold unsupported answers. Return conflicting supported claims with their respective citations.
7. Resolve a clicked citation against the immutable version under a fresh authorization check. Track retrieval and generation latency separately. Bound retries, candidate count, context size and generated tokens. Scope caches by authorization and version to prevent stale or cross-tenant reuse.

| Format              | Citation a reader can verify                                                  |
| ------------------- | ----------------------------------------------------------------------------- |
| PDF or scan         | Original page number and quoted span, plus bounding region when reliable      |
| DOCX, TXT, Markdown | Paragraph or heading path and span in versioned extracted text                |
| PPTX                | Slide number and text element or excerpt                                      |
| XLSX                | Worksheet name and cell range                                                 |
| CSV                 | Logical record range and column names, accounting for multiline quoted fields |

A chunk may contain several source spans. Each displayed claim must point to the supporting span. If extraction loses its locator or OCR confidence is inadequate, withhold that evidence. Provider processing, retention and tracing settings require review before sending tenant content outside the deployment.

## Implemented foundation

The deployed Phase 1 path is the browser-to-infrastructure health check. The document question above describes the target architecture for later phases. See the [deployment and request diagrams](docs/architecture/foundation.md) for active components, layer dependencies and probe semantics.

## Target topology across phases

```mermaid
flowchart LR
    Browser --> Edge[Nginx]
    Edge --> Web[Next.js]
    Edge --> API[FastAPI]
    Web --> API
    API --> DB[(PostgreSQL)]
    API --> Files[(MinIO or S3)]
    DB --> Dispatch[Outbox dispatcher]
    Dispatch --> Broker[(Redis)]
    Broker --> Worker[Celery ingestion worker]
    Worker --> Files
    Worker --> Extract[Docling and OCR]
    Worker --> DB
    Worker --> Embed[Embedding provider]
    Worker --> Index[(Qdrant)]
    API --> Embed
    API --> Index
    API --> Rank[BGE reranker]
    API --> Model[Generation provider]
    API -. redacted trace .-> Trace[Langfuse]
    Worker -. redacted trace .-> Trace
```

This diagram maps planned process boundaries. The dispatcher, worker, extraction and model paths enter with their respective roadmap phases. The API and worker will import the same application modules. Storage adapters will implement operations required by use cases; repository interfaces belong alongside the use cases that consume them.

## Phase 2 generation path

The CLI and development API inject an application Generator with a concrete LLMProvider. The CLI owns a client for a chat session; the API opens one for each development request and closes it on exit. The application owns retries, deadlines, completion checks, schema validation and token-usage events. Adapters own wire formats and SDK errors. Read the [request-response walkthrough](docs/architecture/llm-fundamentals.md) for the inference steps between request serialization and the returned tokens.

```mermaid
flowchart LR
    CLI[CLI with in-memory history] --> G[Generator]
    API[Opt-in development route] --> G
    G --> P[LLMProvider interface]
    P --> OA[OpenAI async SDK]
    P --> OL[Ollama async SDK]
    OA --> Remote[Hosted inference]
    OL --> Local[Local inference]
```

## Phase 3 vector-search path

The standalone demo composes a batch `EmbeddingProvider` with the `VectorStore` interface through `SemanticSearch`. Adapters use the official OpenAI SDK, optional local Model2Vec package and native Qdrant Python client. Qdrant owns dense-vector indexing and payload filtering; the application owns batching and text-to-vector orchestration. The [walkthrough](docs/architecture/embeddings-and-vector-search.md) explains metric choice, HNSW, collection compatibility, stable point IDs and the query lifecycle.

```mermaid
flowchart LR
    Demo[Semantic-search demo] --> Search[SemanticSearch]
    Search --> Embedding[EmbeddingProvider]
    Embedding --> OpenAI[OpenAI SDK]
    Embedding --> Local[Model2Vec local model]
    Search --> Store[VectorStore]
    Store --> Qdrant[Native Qdrant client]
    Qdrant --> Collection[(Dense collection and payload)]
```

## Phase 4 document-grounded answer path

PDF ingestion and question answering share the Phase 3 embedding and Qdrant contracts. Ingestion preserves page numbers, chunks each page with token overlap, and stores stable chunk IDs. Retrieval embeds the question and applies a document payload filter. The application checks the caller's allowed document IDs before search, packs the top results under a token budget, asks the existing Generator for strict structured output and resolves every citation from backend payloads.

```mermaid
flowchart LR
    PDF[Selected PDF] --> Parser[Page-preserving parser]
    Parser --> Chunker[512-token chunks / 64 overlap]
    Chunker --> Embed[EmbeddingProvider]
    Embed --> Qdrant[(Qdrant with document and page payload)]
    Question --> Auth[Selected ID is in allowed IDs]
    Auth --> QueryEmbed[Question embedding]
    QueryEmbed --> Search[Top-K filtered by document ID]
    Qdrant --> Search
    Search --> Context[Token-budgeted JSON context]
    Context --> Generator[Strict grounded Generator]
    Generator --> Resolve[Validate chunk IDs and resolve page metadata]
    Resolve --> Answer[Answer or abstention with citations]
```

## Phase 7 claim validation path

Phase 7 keeps generation buffered until claim and citation checks complete. Every claim cites retrieved chunk IDs; the verifier sees the same untrusted evidence and reports support or direct conflicts. Invalid IDs never reach the response. A failed claim may trigger one bounded regeneration, and unresolved output is withheld. The configured extractive mode returns quoted retrieved passages without asking an LLM to synthesize an answer. See the [grounded answer reliability guide](docs/architecture/grounded-answer-reliability.md) for limits and adversarial tests.

```mermaid
flowchart LR
    Context[Authorized retrieved context] --> Generator[Structured claim generation]
    Generator --> IDs[Validate claim chunk IDs]
    IDs --> Verifier[Claim support and conflict check]
    Verifier -->|Unsupported| Retry[One bounded regeneration]
    Retry --> Generator
    Verifier -->|Supported| Resolve[Resolve citations from backend records]
    Resolve --> Status[Answer, partial, conflict or abstention status]
```
