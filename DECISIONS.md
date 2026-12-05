# Design decisions and mentor notes

These decisions guide future implementation. Each entry pairs the mechanism with its cost and a question that can be answered from the design.

## 1. One application with separate worker processes

A modular monolith shares code and domain rules across entry points. A worker pool can grow while API capacity stays constant. Injecting a repository lets ingestion tests exercise version transitions without starting PostgreSQL. The tradeoff is coordinated releases and schema compatibility during rolling updates. Separate microservices allow independent releases but introduce network contracts and additional failure modes. Interview question — What happens to a queued job when a newer worker starts consuming old messages?

## 2. Tenant scope travels with every operation

The server derives a tenant context from authenticated membership. Repositories require that context, PostgreSQL row policies constrain the runtime role, and Qdrant filters candidates during retrieval. Configure the database runtime role without ownership or row-security bypass and set tenant context transaction-locally when pooling connections. Shared stores reduce operating cost but a missed filter can expose data. Dedicated tenant databases and collections increase isolation and provisioning overhead. Interview question — Why can a passing test under the migration role hide a tenancy bug? [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) · [Qdrant multitenancy](https://qdrant.tech/documentation/manage-data/multitenancy/)

## 3. Retryable ingestion with a durable job record

A durable event written with the version record closes the gap between committing metadata and publishing a task. Redelivery can repeat work after a worker writes vectors and crashes. Stable IDs, generation checks and reconciliation make replay safe while adding bookkeeping. Synchronous ingestion is simpler for small files but ties conversion to an HTTP deadline. Interview question — Which writes must be safe to repeat if the worker dies before acknowledging its message? [Celery task semantics](https://docs.celeryq.dev/en/stable/userguide/tasks.html)

## 4. Preserve provenance before chunking

Provenance records where extracted content came from. Save version-specific source spans, then let searchable chunks reference them. This preserves verifiability across reindexing and costs storage. Flattening an entire document to text first is simpler, but page boundaries, merged cells and repeated headers can become ambiguous. Never guess a locator from the chunk number. Interview question — How would you cite a sentence from a chunk crossing a page boundary? [Docling document structure](https://docling-project.github.io/docling/concepts/docling_document/)

## 5. Retrieve first and verify each claim

An embedding encodes text into coordinates learned by a model. Nearby vectors can surface paraphrases but also passages with a different number or negation. Lexical scores help find part numbers. A cross-encoder jointly scores a query and candidate, which improves precision at the cost of inference latency. Start with dense retrieval so later quality gains can be measured. An extractive answer that returns only quotations is a simpler alternative to generated synthesis. Validate that citations exist and that the cited text supports each claim. Even an evaluator can misjudge support. Interview question — How would you diagnose a wrong answer when the correct passage was present in the prompt?

## Phase 1 implementation record

The [foundation ADR](docs/adr/0001-foundation.md) records the current boundaries, dependency management, development topology, operational tradeoffs and interview exercises.

## Phase 2 · One event contract for both SDKs

The approved generation slice uses the official openai and ollama packages for authentication, framing and typed response decoding. Application code consumes text fragments and one terminal completion. Collecting that stream serves text and schema-constrained requests without duplicating three separate implementations per provider. The cost is that even a short answer traverses the streaming parser. OpenAI Chat Completions provides role-based messages, streamed usage and strict JSON schemas in one API. A future Responses API adapter can implement the same interface.

One application-level loop owns a total deadline and a small retry budget. SDK retries are disabled for OpenAI. Transient failures may retry before any text has been released; a subsequent failure terminates that turn. This avoids replay in the UI but cannot guarantee exactly-once provider billing. Structured responses undergo local Pydantic validation. Usage records omit prompts, completions and credentials. Keeping them in logs provides development visibility; billing reconciliation will need durable accounting.

The route is opt-in and mounted only in development. Per-request SDK clients simplify cleanup and keep Phase 1 health checks independent of provider credentials. A high-throughput service would benefit from lifespan-managed connection pools. CLI history stays in process. The approved scope introduces no persistent chat data or retrieval. See the [mentor guide](docs/architecture/llm-fundamentals.md).

## Phase 3 · Keep embedding and storage contracts independent

Embedding and vector-store interfaces are separate application contracts. That allows deterministic provider substitutes and Qdrant's in-memory mode to exercise retrieval without network credentials. OpenAI embeddings use the official SDK; Model2Vec is optional. The vector adapter uses the native Qdrant client directly, keeping payload filters and collection configuration visible for learning. This slice does not yet provide tenant policy or hybrid retrieval. Stable caller IDs map to UUIDv5 point IDs for idempotent re-indexing. Model/version metadata is checked to prevent different vector spaces from being mixed. See the [embeddings and retrieval guide](docs/architecture/embeddings-and-vector-search.md).

## Phase 4 · Keep document evidence and access scope explicit

The PDF parser returns page-labeled text, and the chunker never crosses a page boundary. Qdrant stores each chunk's stable ID and page in its payload. The caller must supply the selected document and allowed IDs, while the store query applies the document filter too. This duplicates the boundary check intentionally: application code rejects unauthorized requests before embedding, and Qdrant constrains candidates. Identity and membership still need a trusted implementation in a later phase. The generator returns chunk IDs only; backend payloads provide the citation page and excerpt. The tradeoff is a compact basic baseline rather than OCR, full conflict resolution or claim-level entailment checking. See the [RAG guide](docs/architecture/rag-fundamentals.md).
