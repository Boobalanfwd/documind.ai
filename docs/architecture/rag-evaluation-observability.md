# Phase 10: RAG evaluation and observability

## Evaluation methodology

RAG quality is multi-dimensional. Faithfulness asks whether answer claims follow from retrieved context; answer relevance asks whether the answer addresses the question. Context precision measures whether retrieved passages are useful, while context recall asks whether the labeled evidence was found. These are separate from factual correctness in the wider world. LLM judges can miss subtle errors, reflect their own biases, and disagree between runs, so the deterministic ranking, citation, scope, and abstention checks remain the regression gate. Optional Ragas scores complement manual review; they are not ground truth.

`backend/evaluation/phase10_questions.jsonl` contains 100 curated and label-validated examples: 48 numerical, 12 ordinary answerable, 10 multi-document, 10 conflicting, 10 unanswerable, and 10 adversarial. Its evidence is a small controlled corpus in `phase10_corpus.json`, not a representative customer corpus. Correct document/chunk IDs are labeled per question. Review the labels when changing the corpus.

Run `make phase10-eval`. The command compares dense fixture retrieval, structure-preserving source units, hybrid reciprocal-rank fusion, deterministic reranking, and a calibrated evidence score gate. It reports Recall@5/10/20, MRR@5/10/20, relevant top-result accuracy, held-out answerability accuracy, and latency percentiles. Thresholds are fitted using even-index items and measured on odd-index items. The generated JSON and SVG chart are checked in beside the dataset. You can choose a report path with `cd backend && uv run --locked python -m documind.phase10_evaluation --output evaluation/custom-report.json`.

### Reading the current report

The report is generated from a 13-passage, in-memory fixture. Its dense scorer uses signed feature hashing, not a learned embedding model; its reranker uses deterministic token overlap, not BGE; it does not call an LLM. Consequently these are measured fixture results, not claims about production answer quality. Chunk size 128 versus 512 cannot be compared on atomic, short source passages. The report states this limitation rather than implying a chunk-size win. The evidence gate is a simple retrieval score threshold; the Phase 7 claim verifier remains the real answer-validation pipeline.

The benchmark has **80 labeled answerable questions** (including multi-document and conflict cases). In the current run, hybrid RRF increased MRR@20 from **0.8890** to **0.9281**, and deterministic reranking increased it to **0.9448**. Relevant top-result accuracy moved from **0.8125** to **0.8750** and **0.9125** respectively. Recall@20 was **0.9938** for all three because this compact corpus nearly fits in the candidate list. The simple threshold gate scored **0.8400** on held-out answerability; this remains well below the 95% target and does not verify generated claims. These values only describe this fixture and may vary slightly in latency between runs.

## Request observability and privacy

The API records per-answer input, output, and embedding tokens; estimated cost when operator-supplied price rates are configured; total latency; and retrieval, reranking, generation, and claim-validation durations. Workspace members can read aggregates at `GET /api/v1/usage`; per-request usage remains in PostgreSQL `usage_logs`. Cost stays `null` unless all provider rates used for that request are configured; workspace totals stay `null` if any included request has unknown cost. Configure USD per million-token rates in the private `.env`; prices are not hard-coded because provider/model pricing changes.

Logs intentionally omit the user query, prompt, answer, filenames, source text, and raw document metadata. A capped process-local embedding cache keys on model/version and SHA-256 text digest. Retrieval cache keys include workspace ID, the complete authorized document set, document generation and checksum, query digest, strategy namespace, and candidate limit. Both caches are bounded and expire; they do not share results across tenants or document versions. Conversation history is limited by `RAG_HISTORY_TOKEN_BUDGET` after the existing turn-count bound. Context remains bounded by `RAG_CONTEXT_BUDGET_TOKENS`.

Set `LANGFUSE_ENABLED=true` and provide Langfuse credentials to export stage spans. Exported spans contain only stage names, model-independent scalar settings, counts, and durations; content is not included. The SDK is optional via `uv sync --extra observability`. Optional model-based Ragas scoring is available through `documind.evaluation.ragas_adapter` after `uv sync --extra evaluation`. Running LLM-as-a-judge requires selecting an evaluator model and deciding whether the dataset may be sent to that provider.

## Metrics and costs

- **Recall@K**: fraction of known relevant chunks retrieved in the first K.
- **MRR@K**: reciprocal rank of the first relevant chunk, averaged over questions.
- **Citation accuracy**: whether the returned top evidence reference is labeled relevant.
- **Abstention accuracy**: correct answer/abstain decision, reported on a held-out split.
- **Faithfulness and answer relevance**: judge-assisted checks over answers and contexts; interpret with human review and deterministic citation checks.
- **p50/p95/p99**: measured request latency distributions; percentiles are more informative than averages when model calls have long tails.

Model usage is reported from provider token counts. Estimated spend is computed only with configured rates and represents an estimate, not an invoice. Latency stage values are summed across calls in that stage. Embedding cache hits avoid provider calls and therefore incur no provider-reported embedding tokens.

## Limitations and next evaluation step

The local fixture intentionally makes failures visible and keeps test results reproducible. It does not establish the engineering targets of 95% faithfulness/citation correctness, 90% Recall@20, or 95% unanswerable rejection. Before using a release gate, replace or extend it with reviewed, permission-safe examples from the target corpus; run the same held-out questions against real embedding, Qdrant, reranker, and answer-validation configurations; include repeated judge runs and human adjudication; and record model/version/configuration alongside each report. Never tune and report a threshold on the same examples.
