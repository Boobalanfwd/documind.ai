"""Construction helpers for optional local cross-encoder reranking."""

from documind.application.reranking import BGEReranker


def open_bge_reranker(model_name: str) -> BGEReranker:
    try:
        return BGEReranker(model_name)
    except RuntimeError as exc:
        raise RuntimeError(str(exc)) from None
