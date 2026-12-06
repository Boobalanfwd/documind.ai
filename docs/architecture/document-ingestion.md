# Phase 5 · Document ingestion

This phase extends the Phase 3 `EmbeddingProvider` / `VectorStore` seam and the Phase 4 RAG chunk and citation metadata. The upload request stores the original and commits a document row plus an outbox entry; a Celery worker extracts, chunks, embeds and indexes it after the HTTP request returns. Retrieval remains a separate operation: indexing prepares evidence, while a question later selects evidence within an authorized document scope.

## Extracting evidence

A parser turns source bytes into ordered `ParsedBlock` values. Each block keeps its text, kind, heading path and best available location. Plain text and Markdown use a UTF-8 parser; Markdown headings form a heading path. CSV rows use row numbers, and XLSX rows use sheet names and row numbers. The optional Docling adapter handles PDF, DOCX, PPTX and text-bearing images. It preserves available PDF page / presentation slide provenance, section headings and tables. Scanned PDFs and images use OCR when Docling and its OCR models are installed.

OCR recognizes pixels as text; it cannot guarantee exact recognition. Structure-aware extraction tries to keep headings, paragraphs and tables meaningful before token windows are made. The recursive chunker packs extracted blocks up to the configured limit (512 tokens by default), carrying 64 tokens of overlap. Each chunk retains location, heading path, extraction kind and a deterministic ID derived from document, generation and ordinal. Overlap helps when a fact crosses a boundary; it also increases indexed tokens and may repeat evidence.

`RecursiveTextChunker` is also available for content that should prefer paragraph, line, sentence and word boundaries before falling back to token windows. `StructureAwareChunker` remains the ingestion default because it preserves block-level source metadata while enforcing a fixed token window.

Dense embeddings represent semantic content in a fixed-dimensional model space. Every batch passes through the established provider abstraction, then Qdrant verifies the collection dimensions, cosine metric and embedding model/version. The adapter writes the embedding identity and metadata as a payload in the configured Phase 4 RAG collection, so the existing document-scoped semantic-search engine can retrieve these chunks. It uses deterministic point IDs, so retrying a generation overwrites the same points. A generation is marked `INDEXED` only after all chunks have been upserted.

## Request, queue and retry path

1. The authenticated API reads at most the configured byte limit, checks an extension allowlist and content signature/container, derives the MIME type itself and calculates SHA-256. It does not trust the browser's content type or path.
2. PostgreSQL reserves a row unique on `(owner_id, sha256)`. The original is written to a server-generated key in the private S3/MinIO bucket. The row status changes to `QUEUED` and an outbox event is committed together.
3. The request publishes a Celery task as a fast path. A Celery Beat dispatcher retries pending outbox messages, stale processing leases and DELETING rows, so a broker interruption after the DB commit or a killed worker does not silently lose the work. Workers use late acknowledgements, bounded timeouts and retries.
4. The worker checks the stored byte count and checksum again, extracts, chunks, embeds in batches and writes Qdrant points. Status and progress move through `EXTRACTING`, `CHUNKING`, `EMBEDDING`, `INDEXING` and `INDEXED`. Failed generations are cleaned from Qdrant before the error is finalized; cleanup errors remain retryable.
5. Reindex uses the retry operation to increment the generation. It creates a new set of deterministic point IDs and removes old generations after the replacement is indexed. Deletion first marks `DELETING`, then removes matching Qdrant points and the object; repeating either operation is safe.

PostgreSQL, object storage and Qdrant do not share one transaction. The workflow uses explicit `UPLOADED` and `DELETING` states, a transactional outbox, checksums, deterministic IDs and repeatable cleanup to converge after partial failure. The original file remains available for a retry until deletion succeeds. Monitor rows stuck in `UPLOADED`, `QUEUED` or `DELETING`; this starter implementation does not yet include an operator dashboard or a general reconciliation UI.

## Run it

Start dependencies and the API, then run a worker and scheduler in separate terminals:

```sh
make infra
make api
make worker
make scheduler
```

Register a user (passwords must contain at least 12 characters), then use the returned access token and workspace ID:

```sh
REGISTERED=$(curl -sS http://127.0.0.1:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"reader@example.com","password":"correct horse battery staple"}')
ACCESS_TOKEN=$(printf '%s' "$REGISTERED" | jq -r .access_token)
WORKSPACE_ID=$(printf '%s' "$REGISTERED" | jq -r .workspace.id)
curl -i -X POST http://127.0.0.1:8000/api/v1/documents \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H "X-Workspace-ID: $WORKSPACE_ID" \
  -F "file=@docs/examples/sample_policy.md"
```

Use the returned document ID with `GET /api/v1/documents/{id}` to follow status, `GET /{id}/progress` or SSE `GET /{id}/events` for job progress, `GET /{id}/download` to download the original, `POST /{id}/retry` to create a new generation, and `DELETE /{id}` for asynchronous deletion. Every request must include the access token and selected workspace header. Workspace roles and document ownership control membership, retry and deletion permissions.

For semantic parsing of PDF, DOCX, PPTX, or image files, install the optional heavy dependencies with `cd backend && uv sync --locked --extra document-parsers`. Docling may download layout and OCR model assets the first time a worker starts. Run only trusted parser code with process/container memory, CPU and wall-clock limits; the Celery limits in this phase bound task time, while a dedicated sandbox/container resource policy is still needed for hostile inputs.

## Supported formats and limits

The allowlist is finite: PDF, DOCX, PPTX, XLSX, CSV, TXT, Markdown, PNG, JPEG, TIFF, BMP and WEBP. This is not arbitrary file support. PDF/DOCX/PPTX/image conversion requires the optional Docling extra; without it the worker records `docling_extra_required`. CSV and XLSX have native tabular adapters. TXT and Markdown are UTF-8 only. ZIP-based Office uploads are checked for their expected package member, entry count and total expanded size. Upload bytes, PDF pages, CSV rows/columns, XLSX cell count, archive expansion, token chunk size and OCR task wall time are bounded.

Known extraction limitations:

- OCR quality depends on scan resolution, skew, language and handwriting. Handwriting, unusual scripts, rotated pages and low-quality scans may be incomplete or wrong; always inspect sources for high-stakes use.
- Tables are retained as extracted table text/Markdown when Docling exposes them; complex merged cells, nested tables, charts, diagrams, equations, reading order and layout styling can be lost.
- DOCX pagination can differ by renderer and may not have stable page provenance. PPTX slide numbers are preserved where Docling exposes provenance. XLSX stores visible cell values by sheet and row; formulas are not recalculated, charts, comments, formatting, hidden-cell semantics and workbook relationships are not represented. CSV uses logical record numbers; quoted line breaks can span physical lines.
- Password-protected/encrypted files, macros, embedded attachments, audio/video, HTML, RTF, legacy Office formats and archives-as-documents are unsupported. The system does not execute macros or follow embedded external links.
- The initial chunk metadata carries one primary source location per chunk. A chunk spanning multiple pages/sheets does not yet carry a full per-span source map, so citation precision is bounded by the parser's provenance.
- OCR/model dependencies are optional and heavyweight. Worker task limits alone do not replace OS/container memory, CPU, filesystem and network isolation.
- Phase 5 originally used a shared bearer key; Phase 8 replaces that boundary with signed user access tokens and workspace membership. Keep TLS, secret management, private infrastructure networking, and parser resource limits enabled in deployments.

## Concepts to remember

- Parsing is format-aware conversion; OCR is image-to-text recognition. OCR is one extraction technique, not a substitute for validating the result.
- A message broker carries small task messages; workers do slow work outside API requests. Celery retry alone does not provide exactly-once execution, which is why tasks are idempotent.
- SHA-256 fingerprints bytes for integrity and duplicate detection. It does not prove that two differently encoded files contain the same meaning.
- A payload is searchable metadata attached to a vector. Qdrant filters should include authorization/document scope before the language model receives content.

### Local storage and processing recovery

`make env` creates a persistent `MINIO_KMS_SECRET_KEY` in the private `.env` file,
including for existing environments. Recreate MinIO with `docker compose up -d minio`
after generating it. Keep this key with your local backups: encrypted objects require
the same key to be read. Uploads retain AES256 server-side encryption.

If a previous storage write failed, upload the original file again; this repairs the
existing failed record before queueing it. Retrying processing alone cannot restore
missing file contents. Text PDFs use the installed pypdf reader; scanned PDFs and
other Docling formats still require the `document-parsers` extra. Provider quota
failures are shown explicitly and require restoring API credits before retrying.
