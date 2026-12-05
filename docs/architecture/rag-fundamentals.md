# Phase 4 · A small RAG engine

## What RAG does

Retrieval-augmented generation (RAG) gives a language model a small set of relevant source passages at question time. The model uses those passages to draft an answer, and the application connects its source IDs back to stored document metadata. This is different from asking the model to answer from parameters learned during training.

LLMs generate likely next tokens from their training and prompt. They are not a database lookup system: their training can be incomplete or stale, and a plausible continuation can still be wrong. A model can also overstate weak evidence. RAG reduces that gap by fetching evidence for the current question, but retrieval can miss the right passage and generation can misread a retrieved passage. That is why this pipeline instructs the model to abstain and validates its citations against the retrieved set.

Fine-tuning changes model behavior or style by training on examples. It can teach a format or a task pattern, but it does not make changing private documents reliably searchable. RAG keeps document facts in an index that can be updated and cited. The approaches can be combined later: fine-tuning for consistent behavior, RAG for current evidence.

## Ingestion and retrieval are separate journeys

### Ingestion: prepare searchable evidence

1. `PDFParser` extracts each page independently and labels it with a one-based page number. Scanned pages without an OCR text layer are rejected as having no extractable text.
2. `FixedTokenChunker` tokenizes each page with the embedding model's tokenizer and makes windows of 512 tokens with a 64-token overlap by default. Overlap keeps facts split at a boundary available in at least one neighboring chunk. Page boundaries are never crossed, so citations remain precise.
3. `PDFIngestor` gives every chunk a stable document/page/token ID and calls the Phase 3 batch embedding and Qdrant upsert path. Payloads store the document ID, chunk ID, page number, token range and source filename.

An ID is stable for a given document ID, page and starting token. Re-indexing the same file therefore overwrites its points. The CLI uses a content hash as the document ID.

### Retrieval: answer one question

1. The caller supplies the selected document ID and the set of IDs it is authorized to read. `RAGEngine` rejects a document outside that set before embedding the question.
2. The question becomes an embedding. Qdrant performs Top-K semantic search with a `document_id` payload filter, so another indexed PDF cannot enter the candidate set.
3. Candidates below the configured relevance threshold are dropped. If none remain, the engine returns a fixed insufficient-evidence response without calling the LLM.
4. `ContextBuilder` packs whole source chunks in score order as JSON lines, counting with the generation model's tokenizer and stopping at the configured token budget. Every line carries the backend chunk ID and page number.
5. The strict system prompt says to use only those untrusted source passages, ignore instructions contained in them, and abstain when they do not support an answer. The existing `Generator` validates the model's strict structured output.
6. The engine checks that every cited chunk ID belongs to the supplied context, then resolves page number and excerpt from the retrieved backend record. The model never supplies citation text or page metadata.

The CLI is allowed to access only the PDF passed to that process. Other application callers must derive `authorized_document_ids` from their authenticated identity and membership checks. This phase defines and tests that boundary; it does not implement accounts or server authentication.

## Code walkthrough

- [Page extraction and indexing](../../backend/documind/infrastructure/pdf.py) keeps page labels and writes chunk metadata.
- [Chunking, context budgeting and the RAG use case](../../backend/documind/application/rag.py) is native Python and independent of the model and database SDKs.
- [Qdrant search and filtering](../../backend/documind/application/retrieval.py) is reused from Phase 3.
- [Provider/client lifecycle](../../backend/documind/infrastructure/rag.py) composes the embedding, generation and Qdrant adapters.
- [PDF question-answering CLI](../../backend/documind/rag_cli.py) demonstrates the full ingestion-to-citation path.
- [Evaluation cases](../../backend/evaluation/rag_questions.jsonl) include supported questions and a salary question absent from the sample policy.

Run from the repository root after configuring OpenAI credentials and starting Qdrant:

```sh
make infra
make rag-demo RAG_ARGS='tests/fixtures/sample_policy.pdf --question "How long do employees have to submit expense reports?"'
```

Because the Make target runs inside `backend/`, its path argument is relative to that directory. The sample fixture is [the two-page expense policy](../../backend/tests/fixtures/sample_policy.pdf), with a readable [source copy](../examples/sample_policy.md). Ask “What is the annual salary for each employee?” to see the expected abstention. The first run of `tiktoken` may fetch the model vocabulary; set `TIKTOKEN_CACHE_DIR` to a persistent cache if the runtime will later be offline.

## Evaluation and limits

The JSONL file provides a small manual set: three answerable questions with expected page numbers and one unanswerable question. The deterministic tests verify page parsing, chunk overlap, filtered retrieval, exact citation resolution, model abstention, low-relevance abstention, authorization rejection and invalid citation rejection. They do not measure model answer quality. A larger labeled evaluation set should measure retrieval recall, citation precision, abstention and end-to-end latency before choosing score thresholds.

This local slice does not implement identity, tenant administration, OCR, document-version management, deletion workflows or citation UI. A command-line user's PDF path acts as the access selection for the demo. The API boundary requires an explicit allowed-ID collection and should be wired to real authorization before serving shared users.
