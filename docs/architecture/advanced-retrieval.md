# Phase 6 · Advanced RAG and retrieval optimization

Phase 4's `RAGEngine` remains the dense-only baseline and `make rag-demo` still runs it. Phase 6 adds `AdvancedRAGEngine` and retrieval strategies alongside it. The baseline collection stores the original 512-token chunks. New ingestion also writes smaller child vectors, with parent text and source metadata, to a separate advanced collection so the dense baseline does not change. Use the same authorized questions to compare strategies.

## Why dense retrieval can miss

An embedding maps a passage into a dense vector: most dimensions have a numeric value, and semantic neighbors tend to point in similar directions. That is good for paraphrases. A query like “when are costs due?” can find a passage that says “submit expense reports within 30 days.”

Dense search can blur exact strings. Product codes, policy numbers, names, uncommon acronyms and quoted phrases may contribute little to overall vector similarity. A keyword search can find those exact terms even when their embedding is not a close neighbor.

A sparse vector stores only nonzero term weights at term-index positions. BM25 is a sparse lexical-ranking function: it rewards query terms that occur in a document, weights rare terms more than common ones, and normalizes for document length and term frequency. Its common parameters are `k1` (term-frequency saturation) and `b` (length normalization). This implementation uses a small transparent BM25 scorer over authorized Qdrant payloads, with `k1=1.2` and `b=0.75`; it does not persist sparse embeddings. A future Qdrant sparse-vector index can replace this lexical strategy behind the same interface.

The current lexical strategy scrolls the selected Qdrant corpus and scores it in Python. It is exact for that bounded corpus and simple to inspect, but it is not the right plan for an unbounded collection. The configurable default cap is 10,000 chunks; larger scopes fail clearly instead of silently scoring only the first page.

## Hybrid search and reranking

Dense cosine scores and BM25 scores have different scales, so adding them directly is not meaningful. Reciprocal Rank Fusion (RRF) combines ranks instead:

```text
RRF(document) = Σ 1 / (constant + rank_in_list)
```

The default constant is 60 and is tunable. A document that appears high in both lists is promoted without score calibration. Hybrid retrieval runs the dense Qdrant query and authorized BM25 scan concurrently, then fuses the candidate lists.

A cross-encoder sees the query and one passage together and assigns a relevance score. It is more expensive than vector search, so it runs only on the shortlist. The optional BGE adapter uses `BAAI/bge-reranker-v2-m3`; install it with `cd backend && uv sync --locked --extra reranking`, enable `RAG_RERANKER_ENABLED=true`, and allow the first model download. It is disabled by default. Reranker values order candidates; they are not calibrated probabilities or proof that an answer is supported.

## Query expansion and conversation

For a follow-up such as “what about that one?”, `GeneratorQueryRewriter` receives up to six earlier user/assistant turns and produces at most three standalone search formulations. The first resolves the reference; optional alternatives improve recall. Each formulation is retrieved under the same scope and combined with RRF. The original question and retrieved evidence still go to the grounded-answer path; the first rewritten query supplies the standalone retrieval context.

This is bounded query rewriting and multi-query retrieval, not an agent. It does not choose tools or take actions. If rewriting is disabled or there is no history, the latest question is searched as-is.

## Parent-child retrieval and context

Ingestion keeps the baseline parent chunks at 512 tokens / 64-token overlap. It also splits each parent into 128-token child vectors with 32-token overlap in the advanced collection. A child carries `parent_chunk_id`, the parent passage, and the same document/workspace/page/slide/sheet/row metadata. Retrieval ranks precise child text, then `ParentChildStrategy` collapses duplicate child hits and supplies the larger parent passage for answer context and citations.

The advanced selector removes duplicate chunk IDs and identical normalized text, limits context to the configured token budget, and keeps at most five passages by default. Optional extractive compression keeps sentences that overlap the query and preserves the original source text for citation. This can remove a qualifier or a sentence that supplies context, so it is configurable and should be evaluated on the domain's questions before enabling it broadly.

## Authorization and query path

`POST /api/v1/rag/answer` accepts one to twenty document IDs. The API resolves each ID from PostgreSQL under the authenticated owner, verifies that every document is indexed and belongs to the configured workspace, then creates a `RetrievalScope`. The query is filtered in Qdrant and in the lexical scan by both workspace and the exact authorized document IDs. Results are checked against the same scope after every strategy. IDs supplied by a caller are never treated as authorization by themselves.

The query path is:

1. Resolve the caller's selected document IDs to indexed records in the caller's workspace.
2. If this is a conversational follow-up, rewrite it into bounded standalone search formulations.
3. Embed each formulation and run dense search; run BM25 over the same scoped Qdrant payloads when hybrid mode is selected.
4. Fuse ranks with RRF, optionally cross-encode the shortlist, and collapse child hits into parent passages.
5. Deduplicate and fit evidence into the token budget. Optionally compress sentences while retaining full citation text.
6. Give only those evidence passages to the existing strict document-grounded answer generator. Validate the model's source chunk IDs against the supplied results, then resolve citations from backend metadata.

Workspace IDs and document authorization come from backend records and authenticated membership, not arbitrary search filters in the request. Phase 8 replaces the original Phase 5 shared key with signed access tokens and per-workspace membership.

## Tunable starting values

| Setting | Default | What it controls |
|---|---:|---|
| `RAG_CANDIDATE_LIMIT` | 20 | Candidates requested from each retrieval strategy before fusion/reranking |
| `RAG_CONTEXT_TOP_K` | 5 | Maximum passages sent into context selection |
| `RAG_CHUNK_SIZE_TOKENS` | 512 | Baseline parent chunk size |
| `RAG_CHUNK_OVERLAP_TOKENS` | 64 | Baseline parent overlap |
| `RAG_CHILD_CHUNK_SIZE_TOKENS` | 128 | Advanced child retrieval size |
| `RAG_CHILD_CHUNK_OVERLAP_TOKENS` | 32 | Child overlap |
| `RAG_STRATEGY` | `hybrid` | `dense` or `hybrid`; Phase 4 baseline remains separately available |
| `RAG_RRF_CONSTANT` | 60 | RRF rank smoothing constant |
| `RAG_CONTEXT_BUDGET_TOKENS` | 3000 | Maximum evidence context size |

These are initial experimental settings, not optimal values. Tune against a representative labeled dataset and include latency, cost, citation support and abstention in the decision.

## Compare strategies

Run the deterministic, offline benchmark:

```sh
make retrieval-benchmark
```

It uses the exact same three questions and authorized corpus for dense and hybrid retrieval, with Recall@5 and MRR@5. The checked-in fixture deliberately makes dense vectors miss three exact lexical targets. The current run scores dense `Recall@5=0.00, MRR@5=0.00` and hybrid `Recall@5=1.00, MRR@5=1.00`. This verifies the fusion path and provides a reproducible example; the vectors are adversarial fixtures, not a production relevance claim. Evaluate with real labeled questions and embeddings before drawing quality conclusions.

## Run and migration notes

Start `make infra`, `make api`, `make worker` and `make scheduler`. Uploads are indexed into both the existing `RAG_COLLECTION` baseline and `RAG_ADVANCED_COLLECTION`. Existing indexed Phase 5 documents need one reindex pass to backfill the workspace payload and child vectors: call `POST /api/v1/documents/{id}/retry` for each indexed document. The response includes parent citations with original page/slide/sheet metadata.

After registering and selecting a workspace, ask across its selected documents. The API resolves the access token and workspace membership before touching Qdrant:

```sh
curl -sS http://127.0.0.1:8000/api/v1/rag/answer \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H "X-Workspace-ID: $WORKSPACE_ID" \
  -H 'Content-Type: application/json' \
  -d '{"question":"When are travel expenses due?","document_ids":["<indexed-document-uuid>"]}'
```

Use `RAG_STRATEGY=dense` for dense-only advanced retrieval. Use `RAG_RERANKER_ENABLED=true` only after installing the optional extra. The Phase 4 `make rag-demo` remains the comparison baseline.
