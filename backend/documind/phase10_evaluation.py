"""Reproducible offline evaluation of retrieval metrics on the reviewed Phase 10 fixture.

The fixture intentionally uses a transparent hashed-term dense scorer, not a production
embedding model. This command therefore measures metric plumbing and fixture behavior only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

from documind.application.advanced_retrieval import BM25Scorer, ReciprocalRankFusion
from documind.application.observability import latency_summary
from documind.application.vectors import SearchResult

ROOT = Path(__file__).resolve().parents[1] / "evaluation"
CORPUS_PATH = ROOT / "phase10_corpus.json"
QUESTIONS_PATH = ROOT / "phase10_questions.jsonl"
REPORT_PATH = ROOT / "phase10-report.json"
TOKEN = re.compile(r"[\w]+(?:[-'][\w]+)*", re.UNICODE)
DIMENSIONS = 2048


def _terms(text: str) -> list[str]:
    return [item.casefold() for item in TOKEN.findall(text)]


def _hashed_dense(query: str, documents: list[SearchResult], limit: int) -> list[SearchResult]:
    """Deterministic feature-hash vector baseline for tests; deliberately not a real embedder."""

    def vector(text: str) -> list[float]:
        values = [0.0] * DIMENSIONS
        for word in _terms(text):
            digest = hashlib.blake2b(word.encode(), digest_size=8).digest()
            slot = int.from_bytes(digest[:4], "big") % DIMENSIONS
            sign = 1.0 if digest[4] & 1 else -1.0
            values[slot] += sign
        norm = math.sqrt(sum(value * value for value in values)) or 1.0
        return [value / norm for value in values]

    query_vector = vector(query)
    ranked: list[SearchResult] = []
    for item in documents:
        doc_vector = vector(item.text)
        score = sum(a * b for a, b in zip(query_vector, doc_vector, strict=True))
        if score > 0:
            ranked.append(SearchResult(item.id, item.text, score, dict(item.metadata)))
    return sorted(ranked, key=lambda item: (-item.score, item.id))[:limit]


def reciprocal_rank(relevant_ids: set[str], ranked_ids: list[str], k: int) -> float:
    return next(
        (1 / rank for rank, ident in enumerate(ranked_ids[:k], 1) if ident in relevant_ids), 0.0
    )


def recall_at_k(relevant_ids: set[str], ranked_ids: list[str], k: int) -> float:
    return (
        len(relevant_ids.intersection(ranked_ids[:k])) / len(relevant_ids) if relevant_ids else 0.0
    )


def precision_at_k(relevant_ids: set[str], ranked_ids: list[str], k: int) -> float:
    return len(relevant_ids.intersection(ranked_ids[:k])) / k if relevant_ids else 0.0


def citation_accuracy(relevant_ids: set[str], ranked_ids: list[str]) -> float:
    return float(bool(ranked_ids) and ranked_ids[0] in relevant_ids)


def _threshold_accuracy(
    candidate: float, indices: list[int], scores: list[float], questions: list[dict[str, Any]]
) -> float:
    return sum(
        1
        for index, score in zip(indices, scores, strict=True)
        if bool(score >= candidate) == bool(questions[index]["answerable"])
    ) / len(indices)


def load_dataset() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    corpus = json.loads(CORPUS_PATH.read_text())
    questions = [json.loads(line) for line in QUESTIONS_PATH.read_text().splitlines() if line]
    if len(questions) < 100:
        raise ValueError("phase10_benchmark_must_contain_at_least_100_questions")
    ids = {item["id"] for item in corpus["documents"]}
    if any(not set(item["relevant_ids"]).issubset(ids) for item in questions):
        raise ValueError("benchmark_references_unknown_evidence")
    if any(item["answerable"] != bool(item["relevant_ids"]) for item in questions):
        raise ValueError("benchmark_answerability_labels_invalid")
    return corpus["documents"], questions


def run_evaluation(*, limits: tuple[int, ...] = (5, 10, 20)) -> dict[str, Any]:
    documents, questions = load_dataset()
    items = [
        SearchResult(
            id=str(document["id"]),
            text=str(document["text"]),
            score=0.0,
            metadata={"document_id": document["document_id"], "chunk_id": document["id"]},
        )
        for document in documents
    ]
    chunk_sweep: dict[str, dict[str, int]] = {}
    for chunk_size in (128, 512):
        overlap = min(64, chunk_size - 1)
        # The controlled fixture uses short atomic clauses. Count terms only to detect whether
        # any passage could approach these limits; this is not a tokenizer-accurate chunking run.
        token_lengths = [len(_terms(item.text)) for item in items]
        chunk_count = sum(
            1
            if length <= chunk_size
            else 1 + math.ceil((length - chunk_size) / (chunk_size - overlap))
            for length in token_lengths
        )
        chunk_sweep[str(chunk_size)] = {
            "source_passages": len(items),
            "resulting_chunks": chunk_count,
            "split_passages": sum(length > chunk_size for length in token_lengths),
        }
    strategies = (
        "dense_fixture",
        "structure_dense_fixture",
        "hybrid_rrf_fixture",
        "hybrid_reranked_fixture",
        "hybrid_evidence_gate_fixture",
    )
    records: dict[str, dict[str, Any]] = {
        name: {
            "recall": {str(k): [] for k in limits},
            "precision": {str(k): [] for k in limits},
            "mrr": {str(k): [] for k in limits},
            "citation": [],
            "abstention": [],
            "latency": [],
        }
        for name in strategies
    }
    fusion = ReciprocalRankFusion(60)
    rankings_by_strategy: dict[str, list[list[SearchResult]]] = {name: [] for name in strategies}
    for question in questions:
        query, gold = question["question"], set(question["relevant_ids"])
        started = time.perf_counter()
        dense = _hashed_dense(query, items, max(limits))
        dense_ms = (time.perf_counter() - started) * 1000
        records["dense_fixture"]["latency"].append(dense_ms)
        records["structure_dense_fixture"]["latency"].append(dense_ms)
        started = time.perf_counter()
        lexical = BM25Scorer.rank(query, items, limit=max(limits))
        lexical_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        hybrid = fusion.fuse((dense, lexical), limit=max(limits))
        hybrid_ms = (time.perf_counter() - started) * 1000 + lexical_ms
        records["hybrid_rrf_fixture"]["latency"].append(hybrid_ms)
        started = time.perf_counter()
        reranked = sorted(
            hybrid,
            key=lambda item: (
                -len(set(_terms(query)).intersection(_terms(item.text))),
                -item.score,
                item.id,
            ),
        )
        reranked_ms = (time.perf_counter() - started) * 1000 + hybrid_ms
        records["hybrid_reranked_fixture"]["latency"].append(reranked_ms)
        records["hybrid_evidence_gate_fixture"]["latency"].append(reranked_ms)
        # In this fixture, structure-aware chunks are the hand-authored complete source units.
        strategy_rankings = {
            "dense_fixture": dense,
            "structure_dense_fixture": dense,
            "hybrid_rrf_fixture": hybrid,
            "hybrid_reranked_fixture": reranked,
            "hybrid_evidence_gate_fixture": hybrid,
        }
        for name, ranking in strategy_rankings.items():
            rankings_by_strategy[name].append(ranking)
            ranked_ids = [str(result.metadata["chunk_id"]) for result in ranking]
            if gold:
                records[name]["citation"].append(citation_accuracy(gold, ranked_ids))
                for k in limits:
                    prefix = ranked_ids[:k]
                    records[name]["recall"][str(k)].append(recall_at_k(gold, prefix, k))
                    records[name]["precision"][str(k)].append(precision_at_k(gold, prefix, k))
                    records[name]["mrr"][str(k)].append(reciprocal_rank(gold, prefix, k))

    # Tune the simple evidence score threshold on even rows, then report abstention on odd rows.
    thresholds: dict[str, float] = {}
    heldout_indices = [index for index in range(len(questions)) if index % 2 == 1]
    for name, ranked_by_question in rankings_by_strategy.items():
        train = [index for index in range(len(questions)) if index % 2 == 0]
        scores = [
            ranked_by_question[index][0].score if ranked_by_question[index] else 0.0
            for index in train
        ]
        candidates = sorted({0.0, *scores, *(score + 1e-12 for score in scores)})

        threshold = max(
            candidates,
            key=lambda candidate: (
                _threshold_accuracy(candidate, train, scores, questions),
                -candidate,
            ),
        )
        accuracy = _threshold_accuracy(threshold, train, scores, questions)
        thresholds[name] = threshold
        records[name]["calibration_accuracy"] = accuracy
        for index in heldout_indices:
            ranking = ranked_by_question[index]
            score = ranking[0].score if ranking else 0.0
            records[name]["abstention"].append(
                float((score >= threshold) == questions[index]["answerable"])
            )

    result: dict[str, Any] = {
        "dataset": {
            "path": str(QUESTIONS_PATH.relative_to(ROOT.parent)),
            "question_count": len(questions),
            "corpus_item_count": len(items),
            "review_status": "manually_reviewed_controlled_fixture",
            "category_counts": dict(
                sorted(Counter(question["category"] for question in questions).items())
            ),
        },
        "method": {
            "dense": "2048-dimensional signed feature hashing; no learned model",
            "structure_aware": "hand-authored complete source clauses; no rechunking experiment",
            "hybrid": "dense fixture + local BM25 combined by RRF (k=60)",
            "reranker": "deterministic query-term overlap; not a cross encoder",
            "evidence_gate": (
                "top-score threshold tuned on even-index calibration items; reported on "
                "odd-index holdout; not LLM claim verification"
            ),
            "split": {"calibration": "even dataset indices", "evaluation": "odd dataset indices"},
            "limits": list(limits),
            "chunk_sizes": [128, 512],
            "chunk_size_sweep": chunk_sweep,
            "chunk_size_note": (
                "Fixture passages are atomic source clauses; chunk sweep uses a term-count "
                "proxy and cannot establish token chunk-size sensitivity."
            ),
        },
        "pipelines": {},
    }
    for name, metric_lists in records.items():
        result["pipelines"][name] = {
            "answerable_question_count": len(records[name]["citation"]),
            "recall_at_k": {
                k: round(sum(scores) / len(scores), 4)
                for k, scores in metric_lists["recall"].items()
            },
            "context_precision_at_k": {
                k: round(sum(scores) / len(scores), 4)
                for k, scores in metric_lists["precision"].items()
            },
            "mrr_at_k": {
                k: round(sum(scores) / len(scores), 4) for k, scores in metric_lists["mrr"].items()
            },
            "relevant_citation_accuracy_top1": round(
                sum(metric_lists["citation"]) / len(metric_lists["citation"]), 4
            ),
            "answerability_accuracy_holdout": round(
                sum(metric_lists["abstention"]) / len(heldout_indices), 4
            ),
            "calibration_threshold": thresholds[name],
            "calibration_accuracy": round(metric_lists["calibration_accuracy"], 4),
            "latency_ms": latency_summary(metric_lists["latency"]),
            "latency_note": (
                "Local deterministic retrieval-fixture timing only; excludes API, embeddings, "
                "LLM generation and database network latency."
            ),
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPORT_PATH)
    args = parser.parse_args()
    report = run_evaluation()
    report["measurement"] = "Measured by local deterministic fixture; not production-model results."
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    chart_path = args.output.with_suffix(".svg")
    labels = list(report["pipelines"])
    bars = []
    for index, label in enumerate(labels):
        recall = report["pipelines"][label]["recall_at_k"]["20"]
        x, y, width = 280, 48 + index * 58, int(recall * 480)
        bars.append(
            f'<text x="8" y="{y + 18}" font-size="12">{label}</text>'
            f'<rect x="{x}" y="{y}" width="{width}" height="24" fill="#3478f6" />'
            f'<text x="{x + width + 8}" y="{y + 17}" font-size="12">{recall:.3f}</text>'
        )
    chart_path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="360" '
        'viewBox="0 0 800 360"><rect width="100%" height="100%" fill="white"/>'
        '<text x="8" y="24" font-size="16" font-family="sans-serif">'
        "Fixture Recall@20 (answerable questions)</text>" + "".join(bars) + "</svg>\n"
    )
    print(json.dumps(report, indent=2))
    print(f"Chart: {chart_path}")


if __name__ == "__main__":
    main()
