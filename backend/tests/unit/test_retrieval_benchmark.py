import asyncio

from documind.retrieval_benchmark import run_benchmark


def test_hybrid_beats_dense_on_controlled_exact_identifier_benchmark() -> None:
    result = asyncio.run(run_benchmark(k=5))
    assert result["dense"]["recall@5"] == 0.0
    assert result["hybrid"]["recall@5"] == 1.0
    assert result["hybrid"]["mrr@5"] > result["dense"]["mrr@5"]
