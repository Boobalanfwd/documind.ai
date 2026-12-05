# Delivery roadmap

Each numbered phase requires explicit approval before implementation. Introduce and lock stable dependencies when first needed, check their official compatibility guidance and exercise the resolved combination in CI. Extend all four project documents at each gate. Record learning notes, tradeoffs, commands, actual test results, limitations and the proposed commit message.

| Phase | Scope | Evidence required at the gate |
|---|---|---|
| 0 · Architecture baseline | Project state, design, decisions and delivery sequence | Four readable, linked documents with a clear first implementation gate |
| 1 · Project foundation and system architecture | Next.js and FastAPI monorepo, four clean layers, Compose infrastructure, real readiness probes, lockfiles, quality tools, CI and diagrams | Pytest unit tests for settings and error mapping, HTTP integration tests for success, failure and request correlation, reproducible startup |
| 2 · Identity and persistence | PostgreSQL, migrations, tenant membership, authenticated repository operations | Fresh database migration, authenticated access, cross-tenant denial and pooled-connection isolation tests under runtime role |
| 3 · Upload and ingestion | Private object storage, document versions, Redis/Celery, TXT and Markdown paragraph extraction | Real upload-to-worker integration, retry after partial failure, format/size rejection and tenant-scoped status/download |
| 4 · First grounded answer | OpenAI embeddings, Qdrant semantic retrieval, native Python generation, provenance, claim checks, conflicts and abstention | Known-answer, unsupported, contradictory, injected-text, invalid-citation and unauthorized-source fixtures; live service integration recorded separately from deterministic provider tests |
| 5 · Document coverage | PDF and DOCX, then PPTX, XLSX, CSV and scanned PDF/OCR | Per-format golden fixtures verify exact locators and quotations, OCR uncertainty and parser resource limits |
| 6 · Retrieval quality | Hybrid search, BGE reranking, optional Ollama and local embeddings, Ragas and Langfuse | Compare against dense baseline on labeled data, report retrieval recall, claim support, abstention, latency and cost; verify trace redaction |
| 7 · Browser experience | Next.js upload, job progress, questions, answer states and citation navigation | Playwright uploads a fixture, asks a question and opens the correct passage; unauthorized citation and failure flows covered |
| 8 · Deployment and operations | Hardened Docker images, Compose, Nginx, delivery workflow, backup and recovery | Clean-stack smoke test, migration and restore drills, load results, secret handling and release/rollback rehearsal |

The approved Phase 1 scope includes the frontend shell and all four infrastructure services. Phase 2 requires separate approval.
