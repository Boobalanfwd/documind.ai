# Embeddings and vector search

## From words to coordinates

An embedding model turns text into a numeric vector. It learned during training to put texts used in similar contexts near one another. The coordinates do not have labels such as “travel” or “deadline”; meaning is spread across the vector. Two paraphrases can therefore be close even when they share few words. The model's `model` and `version` must be recorded because vectors from different models (or incompatible revisions) do not share a meaningful coordinate system.

A vector dimension is the number of coordinates. A 1,536-dimensional model emits 1,536 numbers for each input. The collection must use the exact same size; Qdrant rejects vectors with a different length. Higher dimensions use more storage and compute and do not automatically mean better retrieval. This phase uses dense vectors (most coordinates are non-zero). Sparse vectors store only non-zero coordinate/value pairs and are useful for lexical signals such as rare terms. Hybrid dense+sparse retrieval is a later quality phase.

## Similarity measures

`cosine_similarity(a, b) = (a · b) / (||a|| ||b||)`. The dot product multiplies matching coordinates and sums them; cosine divides by both vector lengths and compares direction. Cosine ranges from -1 to 1. With normalized vectors, cosine and dot product give the same ranking. Euclidean distance is `sqrt(sum((aᵢ-bᵢ)²))`, where smaller means closer. A metric must be chosen for the collection and used consistently with the embedding model. Qdrant normalizes vectors for cosine collections.

The implementation includes Python-only cosine, dot-product and Euclidean functions in `application/embeddings.py`. For an intuition exercise, the vectors `[1, 0]` and `[0.8, 0.2]` have cosine similarity about `0.970`; `[1, 0]` and `[0, 1]` have similarity `0`.

## Search and indexing

An exact nearest-neighbor search compares a query vector with every stored vector. That is useful for small data but becomes expensive as the collection grows. Approximate nearest neighbor (ANN) indexes inspect a much smaller candidate set and trade a small chance of missing the exact best item for lower latency. Qdrant's default dense index uses HNSW: a hierarchy of proximity graphs with long links at upper levels and local links near the bottom. Search descends the graph to find likely neighbors. HNSW parameters balance recall, memory, indexing time and query speed.

A Qdrant collection is a named set of points with a vector configuration (dimension and distance metric) and optional named vectors. Each point has an ID, vector and payload. DocuMind stores the source sentence and metadata such as topic, source and embedding model/version in the payload. Payload filters are applied in Qdrant before results are returned, for example `topic=policy`; this prevents irrelevant categories from competing in the nearest-neighbor results. Authorization filters will be required when tenant data is introduced.

Point IDs are UUIDv5 values derived from stable caller-supplied document IDs, so retrying an upsert replaces the same point instead of creating duplicates. A collection is checked before use and fails clearly on dimension or metric mismatch. Model identity is stored per point; use a separate collection when changing embedding model/version rather than mixing coordinate spaces.

## Internal journey of a search query

1. The user query is sent to the configured embedding provider. The OpenAI adapter uses the native OpenAI SDK; the optional Model2Vec adapter runs locally and is installed with `uv sync --extra local-embeddings`.
2. The provider returns a dense vector and model/version identity. The application checks that one vector came back for the query.
3. The Qdrant adapter checks the collection's vector size and distance configuration. It sends the query vector, result limit and metadata filter using the native Qdrant Python client.
4. Qdrant traverses its HNSW graph, scores nearby vectors with the collection's metric, and applies payload filters to candidate points.
5. The adapter maps each point into a result with its score, text and metadata. The caller can now show the best passages or pass them to a later answer-generation phase.

Run the hands-on example from the project root after `make infra`:

```sh
make vector-demo
```

By default it uses `text-embedding-3-small` (1,536 dimensions), indexes a few sample sentences, searches for “When do I need to file travel expenses?”, and repeats with a `topic=policy` filter. Supply `EMBEDDING_PROVIDER=model2vec` to use the optional local model. No LangChain is used. Deletion is available on the `VectorStore` interface and can be exercised by passing the original IDs to `delete`.

## Limits in this phase

The sample path demonstrates dense semantic retrieval only. It does not yet provide authentication, tenant isolation, document ingestion, hybrid search, reranking, citations or answer generation. Do not place tenant documents in the shared demo collection. Embedding provider calls send input text to the selected provider; Model2Vec keeps inference local after its model is available.
