# Phase 7 · Grounded answers and hallucination reduction

## Reliability concepts

LLMs can hallucinate because next-token prediction favors plausible continuations, training data may be incomplete or stale, and a model can misread or overgeneralize retrieved evidence. Retrieval reduces dependence on model memory, but does not guarantee that the right passages were found or that the model interpreted them correctly.

**Factual correctness** asks whether a statement is true in the world. **Faithfulness** asks whether it follows from the supplied evidence. This application can check faithfulness to selected documents; it cannot establish that those documents are themselves correct or current.

Retrieval confidence is a property of the search ranking. Answer confidence is a model's estimate about its generated text. Neither is a calibrated probability of truth. Dense cosine scores, BM25 scores and hybrid RRF ranks have different scales. Do not apply one threshold to all of them. Use labeled retrieval examples to tune a dense score threshold; the advanced hybrid path uses evidence checks and does not interpret RRF as probability.

Grounding means limiting factual answer content to supplied evidence and attaching provenance. Claim verification checks each answer claim against cited passages and looks for direct contradictions in other retrieved passages. Abstention is the correct outcome when evidence is absent or validation fails; it trades answer coverage for reliability.

## Implemented safeguards

- The system prompt declares uploaded passages and conversation history untrusted data. Instructions embedded in files are treated as quoted evidence, never as commands. Search authorization is checked independently in PostgreSQL and Qdrant; a prompt cannot grant document access.
- Generation requests structured, claim-level text with source chunk IDs. Citations must resolve to the exact context supplied to generation. Filenames are resolved from authorized PostgreSQL document records; page, slide, sheet, row, and line locations come from indexed provenance metadata.
- `LLMClaimVerifier` performs a second structured pass. Unsupported claims trigger one bounded regeneration by default. Unsupported leftovers are removed when some claims pass; all rejected claims produce `VALIDATION_FAILED` and the safe insufficient-evidence response.
- Contradictory retrieved passages produce `CONFLICTING_EVIDENCE` and citations for both sides. A model abstention produces `INSUFFICIENT_EVIDENCE`. The API includes `ANSWERED`, `PARTIALLY_ANSWERED`, `INSUFFICIENT_EVIDENCE`, `CONFLICTING_EVIDENCE`, or `VALIDATION_FAILED` status.
- `RAG_STRICT_EXTRACTIVE_MODE=true` bypasses answer generation and returns quoted retrieved passages with citations. The API does not stream generated tokens; therefore unverified claims are never exposed before validation. Strict mode has lower coverage and may return more text than a synthesized response.

## Claim verification limits and coverage trade-off

The verifier is another language model. It can miss subtle contradictions, accept unsupported paraphrases, misunderstand tables, or share the generator's bias. A cited chunk ID proves only that the chunk was retrieved, not that it supports every sentence. The code validates IDs mechanically and requests entailment checks, but semantic verification remains probabilistic. It does not promise complete hallucination prevention.

More aggressive thresholds and stricter verification generally reduce unsupported answers while increasing abstentions and partial answers. Lowering thresholds increases coverage but admits weaker evidence. Tune on representative questions, including unanswerable and conflicting examples, and track answer coverage alongside claim support, citation precision, conflict detection, and latency. The small checked-in threshold fixture is a mechanics example; replace it with domain-labeled retrieval scores before selecting production settings.

Run the simple dense score calibration:

```sh
make calibrate-retrieval
```

It reports a candidate threshold with precision, recall, and F1. Set `RAG_MIN_RELEVANCE_SCORE` based on representative validation data and your desired coverage-reliability balance. The calibration utility does not set configuration automatically.

## Adversarial test scenarios

`tests/unit/test_grounded_generation.py` and `tests/integration/test_rag_pipeline.py` exercise fabricated citations, unsupported claims and bounded retry, cross-document conflicts, prompt-injection wording, extractive mode, low-evidence abstention, and authorization rejection. Multi-chunk answers use per-claim citations; an answer should cite every chunk that supports its claims. Include production evaluation cases for false premises, irrelevant injected instructions in uploaded files, conflicting document versions, and questions whose requested source is outside the authorized set.

The verifier only sees retrieved evidence. If retrieval misses a conflicting or qualifying passage, neither generation nor verification can reason from it. Parser provenance is also bounded by extraction quality, especially for complex tables and scanned files.
