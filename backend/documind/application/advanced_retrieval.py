"""Composable dense, BM25 lexical, hybrid, and parent-child retrieval strategies."""

from __future__ import annotations

import json
import math
import re
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from documind.application.observability import BoundedTTLCache, stable_hash
from documind.application.retrieval import SemanticSearch
from documind.application.vectors import SearchResult


class RetrievalError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class RetrievalScope:
    """Scope values must come from the trusted authorization layer, never request filters."""

    workspace_id: str
    authorized_document_ids: frozenset[str]
    document_versions: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.workspace_id.strip() or not self.authorized_document_ids:
            raise RetrievalError("empty_retrieval_scope")

    def filters(self) -> dict[str, Any]:
        return {
            "workspace_id": self.workspace_id,
            "document_id": {"$in": sorted(self.authorized_document_ids)},
        }


class RetrievalStrategy(ABC):
    @abstractmethod
    async def retrieve(
        self, query: str, *, scope: RetrievalScope, limit: int
    ) -> list[SearchResult]: ...


class CachedRetrievalStrategy(RetrievalStrategy):
    """Cache authorized results only when version fingerprints are supplied by the backend."""

    def __init__(
        self,
        strategy: RetrievalStrategy,
        *,
        cache: BoundedTTLCache[list[SearchResult]],
        namespace: str = "v1",
    ):
        self.strategy, self.cache, self.namespace = strategy, cache, namespace

    async def retrieve(
        self, query: str, *, scope: RetrievalScope, limit: int
    ) -> list[SearchResult]:
        if not scope.document_versions or set(scope.document_versions) != set(
            scope.authorized_document_ids
        ):
            return await self.strategy.retrieve(query, scope=scope, limit=limit)
        identity = {
            "strategy": f"{type(self.strategy).__module__}.{type(self.strategy).__qualname__}",
            "namespace": self.namespace,
            "workspace": scope.workspace_id,
            "documents": sorted(scope.authorized_document_ids),
            "versions": sorted(scope.document_versions.items()),
            "query": stable_hash(query),
            "limit": limit,
        }
        key = stable_hash(json.dumps(identity, sort_keys=True))
        cached = self.cache.get(key)
        if cached is not None:
            return [
                SearchResult(item.id, item.text, item.score, dict(item.metadata)) for item in cached
            ]
        results = await self.strategy.retrieve(query, scope=scope, limit=limit)
        self.cache.put(
            key,
            [SearchResult(item.id, item.text, item.score, dict(item.metadata)) for item in results],
        )
        return results


class DenseRetrievalStrategy(RetrievalStrategy):
    """The Phase 4 dense-vector baseline, with multi-document workspace filters."""

    def __init__(self, search: SemanticSearch):
        self.search = search

    async def retrieve(
        self, query: str, *, scope: RetrievalScope, limit: int
    ) -> list[SearchResult]:
        return await self.search.search(query, limit=limit, filters=scope.filters())


class LexicalCorpus(Protocol):
    async def scroll(
        self, *, filters: Mapping[str, Any], max_points: int
    ) -> list[SearchResult]: ...


class BM25Scorer:
    """Small, transparent BM25 implementation used over authorized Qdrant payloads."""

    _token = re.compile(r"[\w]+(?:[-'][\w]+)*", re.UNICODE)

    @classmethod
    def terms(cls, text: str) -> list[str]:
        return [term.casefold() for term in cls._token.findall(text)]

    @classmethod
    def rank(
        cls,
        query: str,
        documents: Sequence[SearchResult],
        *,
        limit: int,
        k1: float = 1.2,
        b: float = 0.75,
    ) -> list[SearchResult]:
        if limit < 1:
            raise RetrievalError("invalid_search_limit")
        query_terms = cls.terms(query)
        if not query_terms or not documents:
            return []
        tokenized = [cls.terms(document.text) for document in documents]
        lengths = [len(tokens) for tokens in tokenized]
        average_length = sum(lengths) / len(lengths) if lengths else 0.0
        document_frequencies: Counter[str] = Counter()
        for tokens in tokenized:
            document_frequencies.update(set(tokens))
        query_frequency = Counter(query_terms)
        ranked: list[SearchResult] = []
        for document, tokens, length in zip(documents, tokenized, lengths, strict=True):
            term_frequency = Counter(tokens)
            score = 0.0
            for term, query_count in query_frequency.items():
                frequency = term_frequency[term]
                if not frequency:
                    continue
                df = document_frequencies[term]
                inverse_frequency = math.log1p((len(documents) - df + 0.5) / (df + 0.5))
                denominator = frequency + k1 * (
                    1 - b + b * length / average_length if average_length else 1
                )
                score += (
                    inverse_frequency * frequency * (k1 + 1) / denominator * min(query_count, 2)
                )
            if score > 0:
                ranked.append(
                    SearchResult(document.id, document.text, score, dict(document.metadata))
                )
        ranked.sort(key=lambda result: (-result.score, result.id))
        return ranked[:limit]


class BM25LexicalStrategy(RetrievalStrategy):
    def __init__(self, corpus: LexicalCorpus, *, max_corpus_points: int = 10_000):
        self.corpus = corpus
        self.max_corpus_points = max_corpus_points

    async def retrieve(
        self, query: str, *, scope: RetrievalScope, limit: int
    ) -> list[SearchResult]:
        documents = await self.corpus.scroll(
            filters=scope.filters(), max_points=self.max_corpus_points
        )
        return BM25Scorer.rank(query, documents, limit=limit)


class ReciprocalRankFusion:
    def __init__(self, constant: int = 60):
        if constant < 1:
            raise ValueError("RRF constant must be positive")
        self.constant = constant

    def fuse(self, rankings: Sequence[Sequence[SearchResult]], *, limit: int) -> list[SearchResult]:
        if limit < 1:
            raise RetrievalError("invalid_search_limit")
        scores: dict[str, float] = {}
        best: dict[str, SearchResult] = {}
        for ranking in rankings:
            seen: set[str] = set()
            for rank, result in enumerate(ranking, 1):
                identity = str(result.metadata.get("chunk_id", result.id))
                if identity in seen:
                    continue
                seen.add(identity)
                scores[identity] = scores.get(identity, 0.0) + 1.0 / (self.constant + rank)
                if identity not in best or result.score > best[identity].score:
                    best[identity] = result
        ordered = sorted(scores, key=lambda identity: (-scores[identity], identity))[:limit]
        return [
            SearchResult(
                best[identity].id,
                best[identity].text,
                scores[identity],
                dict(best[identity].metadata),
            )
            for identity in ordered
        ]


class HybridRetrievalStrategy(RetrievalStrategy):
    def __init__(
        self,
        dense: RetrievalStrategy,
        lexical: RetrievalStrategy,
        *,
        rrf_constant: int = 60,
    ):
        self.dense, self.lexical = dense, lexical
        self.fusion = ReciprocalRankFusion(rrf_constant)

    async def retrieve(
        self, query: str, *, scope: RetrievalScope, limit: int
    ) -> list[SearchResult]:
        import asyncio

        dense, lexical = await asyncio.gather(
            self.dense.retrieve(query, scope=scope, limit=limit),
            self.lexical.retrieve(query, scope=scope, limit=limit),
        )
        return self.fusion.fuse((dense, lexical), limit=limit)


class ParentChildStrategy(RetrievalStrategy):
    """Collapse child hits to their parent passage while retaining child evidence IDs."""

    def __init__(self, children: RetrievalStrategy):
        self.children = children

    async def retrieve(
        self, query: str, *, scope: RetrievalScope, limit: int
    ) -> list[SearchResult]:
        children = await self.children.retrieve(query, scope=scope, limit=limit)
        parents: dict[str, SearchResult] = {}
        for child in children:
            parent_id = child.metadata.get("parent_chunk_id")
            parent_text = child.metadata.get("parent_text")
            if not isinstance(parent_id, str) or not isinstance(parent_text, str):
                parent_id, parent_text = str(child.metadata.get("chunk_id", child.id)), child.text
            existing = parents.get(parent_id)
            if existing is None or child.score > existing.score:
                metadata = dict(child.metadata)
                metadata["chunk_id"] = parent_id
                metadata["retrieved_child_chunk_id"] = child.metadata.get("chunk_id", child.id)
                parents[parent_id] = SearchResult(parent_id, parent_text, child.score, metadata)
        return sorted(parents.values(), key=lambda result: (-result.score, result.id))[:limit]


class MultiQueryStrategy(RetrievalStrategy):
    """Retrieve several rewritten formulations and combine ranks with RRF."""

    def __init__(self, base: RetrievalStrategy, *, rrf_constant: int = 60):
        self.base = base
        self.fusion = ReciprocalRankFusion(rrf_constant)

    async def retrieve_queries(
        self,
        queries: Sequence[str],
        *,
        scope: RetrievalScope,
        limit: int,
    ) -> list[SearchResult]:
        import asyncio

        normalized = list(dict.fromkeys(query.strip() for query in queries if query.strip()))
        if not normalized:
            raise RetrievalError("empty_retrieval_query")
        rankings = await asyncio.gather(
            *(self.base.retrieve(query, scope=scope, limit=limit) for query in normalized[:3])
        )
        for ranking in rankings:
            ensure_scope(ranking, scope)
        return rankings[0] if len(rankings) == 1 else self.fusion.fuse(rankings, limit=limit)

    async def retrieve(
        self, query: str, *, scope: RetrievalScope, limit: int
    ) -> list[SearchResult]:
        return await self.retrieve_queries([query], scope=scope, limit=limit)


def ensure_scope(results: Sequence[SearchResult], scope: RetrievalScope) -> None:
    """Fail closed if an adapter returns an out-of-scope item despite its filter."""
    for result in results:
        if result.metadata.get("document_id") not in scope.authorized_document_ids:
            raise RetrievalError("retrieval_document_scope_violation")
        if result.metadata.get("workspace_id") != scope.workspace_id:
            raise RetrievalError("retrieval_workspace_scope_violation")
