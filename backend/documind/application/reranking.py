"""Optional second-stage reranking contracts and local BGE cross-encoder adapter."""

from abc import ABC, abstractmethod
from collections.abc import Sequence

from documind.application.vectors import SearchResult


class Reranker(ABC):
    @abstractmethod
    async def rerank(
        self, query: str, candidates: Sequence[SearchResult], *, limit: int
    ) -> list[SearchResult]: ...


class BGEReranker(Reranker):
    """Cross-encoder scores each (query, passage) pair; model assets load only when enabled."""

    def __init__(self, model_name: str = "BAAI/bge-reranker-v2-m3"):
        try:
            from sentence_transformers import CrossEncoder  # type: ignore[import-not-found]

            self.model = CrossEncoder(model_name, device="cpu")
        except Exception:
            raise RuntimeError("bge_reranker_unavailable") from None

    async def rerank(
        self, query: str, candidates: Sequence[SearchResult], *, limit: int
    ) -> list[SearchResult]:
        import asyncio

        if limit < 1:
            raise ValueError("reranker limit must be positive")
        if not candidates:
            return []

        def score() -> list[float]:
            values = self.model.predict(
                [(query, candidate.text) for candidate in candidates],
                show_progress_bar=False,
                convert_to_numpy=True,
            )
            return [float(value) for value in values]

        try:
            scores = await asyncio.to_thread(score)
        except Exception:
            raise RuntimeError("bge_reranker_failed") from None
        ranked = [
            SearchResult(item.id, item.text, score, dict(item.metadata))
            for item, score in zip(candidates, scores, strict=True)
        ]
        ranked.sort(key=lambda item: (-item.score, item.id))
        return ranked[:limit]
