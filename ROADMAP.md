# Delivery roadmap

Each numbered phase requires explicit approval before implementation. Introduce and lock stable dependencies when first needed, check their official compatibility guidance and exercise the resolved combination in CI. Extend all four project documents at each gate. Record learning notes, tradeoffs, commands, actual test results, limitations and the proposed commit message.

| Phase | Scope | Evidence required at the gate |
|---|---|---|
| 0 · Architecture baseline | Project state, design, decisions and delivery sequence | Four readable, linked documents with a clear first implementation gate |
| 1 · Project foundation and system architecture | Next.js and FastAPI monorepo, four clean layers, Compose infrastructure, real readiness probes, lockfiles, quality tools, CI and diagrams | Pytest unit tests for settings and error mapping, HTTP integration tests for success, failure and request correlation, reproducible startup |
| 2 · LLM fundamentals and providers | Async OpenAI and Ollama adapters, streaming CLI, development generation route, structured output and usage | Offline SDK contract, retry, validation and entry-point tests |
| 3 · Embeddings and vector database | Python cosine implementation, OpenAI and optional local embedding providers, native Qdrant adapter, deterministic IDs, metadata filters and semantic-search demo | Vector math and provider contract tests, Qdrant in-memory integration for insert/search/filter/delete, incompatible dimensions/model checks and documented query lifecycle |
| 4 · Basic RAG engine | Native Python PDF parsing, page-aware 512/64 token chunks, filtered Top-K retrieval, bounded context, grounded structured answers, citations and abstention | In-memory Qdrant pipeline tests cover page provenance, overlap, authorization scope, citation resolution, invalid citations, unanswerable questions and model failures |
| 5 · Identity and persistence | PostgreSQL, migrations, tenant membership, authenticated repository operations | Fresh database migration, authenticated access, cross-tenant denial and pooled-connection isolation tests under runtime role |
| 6 · Upload and ingestion | Private object storage, document versions, Redis/Celery and general document ingestion | Real upload-to-worker integration, retry after partial failure, format/size rejection and tenant-scoped status/download |
| 7 · Grounding quality | Claim checks, conflicts, prompt-injection fixtures, richer provenance and calibrated abstention | Known-answer, unsupported, contradictory, injected-text, invalid-citation and unauthorized-source fixtures; live service integration recorded separately from deterministic provider tests |
| 8 · Document coverage | DOCX, then PPTX, XLSX, CSV and scanned PDF/OCR | Per-format golden fixtures verify exact locators and quotations, OCR uncertainty and parser resource limits |
| 9 · Retrieval quality | Hybrid search, BGE reranking, local embedding models and provider quality comparison, Ragas and Langfuse | Compare against dense baseline on labeled data, report retrieval recall, claim support, abstention, latency and cost; verify trace redaction |
| 10 · Browser experience | Next.js upload, job progress, questions, answer states and citation navigation | Playwright uploads a fixture, asks a question and opens the correct passage; unauthorized citation and failure flows covered |
| 11 · Deployment and operations | Hardened Docker images, Compose, Nginx, delivery workflow, backup and recovery | Clean-stack smoke test, migration and restore drills, load results, secret handling and release/rollback rehearsal |

The approved Phase 1 scope includes the frontend shell and all four infrastructure services. Phase 2 introduced generation providers. Phase 3 added embeddings and vector storage. Phase 4 adds a basic local PDF RAG engine; it passes an explicit allowed-document set at the application boundary. Identity and persistence follows in Phase 5.
