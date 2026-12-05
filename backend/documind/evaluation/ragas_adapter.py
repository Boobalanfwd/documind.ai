"""Optional Ragas bridge for persisted RAG runs; deterministic core metrics remain primary."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def to_ragas_dataset(rows: Sequence[Mapping[str, Any]]) -> Any:
    """Build a Ragas EvaluationDataset from sanitized user_input/response/context/reference rows."""
    try:
        from ragas import EvaluationDataset  # type: ignore[import-not-found]
    except ImportError:
        raise RuntimeError("install the backend evaluation extra to use Ragas") from None
    required = {"user_input", "response", "retrieved_contexts", "reference"}
    normalized: list[dict[str, Any]] = []
    for row in rows:
        if not required.issubset(row):
            raise ValueError("ragas_sample_fields_missing")
        normalized.append({key: row[key] for key in required})
    return EvaluationDataset.from_list(normalized)


def evaluate_with_ragas(dataset: Any, metrics: Sequence[Any], *, llm: Any = None) -> Any:
    """Run explicitly chosen model-based metrics; the caller controls judge and data egress."""
    try:
        from ragas import evaluate
    except ImportError:
        raise RuntimeError("install the backend evaluation extra to use Ragas") from None
    return evaluate(
        dataset=dataset,
        metrics=list(metrics),
        llm=llm,
        show_progress=False,
        allow_nest_asyncio=False,
    )
