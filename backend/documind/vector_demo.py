"""Run: uv run python -m documind.vector_demo [query]"""

import argparse
import asyncio

from documind.application.embeddings import cosine_similarity
from documind.infrastructure.settings import EmbeddingSettings
from documind.infrastructure.vector_search import open_semantic_search

SENTENCES = [
    ("policy-expense", "Employees must submit expense reports within 30 days of travel.", "policy"),
    (
        "policy-receipt",
        "Keep receipts for business purchases and attach them to your claim.",
        "policy",
    ),
    (
        "travel-booking",
        "Book flights through the company travel portal before departure.",
        "travel",
    ),
    (
        "security-password",
        "Use a unique password and enable multi-factor authentication.",
        "security",
    ),
]


async def run(query: str) -> None:
    settings = EmbeddingSettings()
    documents = [
        (identifier, text, {"topic": topic, "source": "phase3-demo"})
        for identifier, text, topic in SENTENCES
    ]
    try:
        async with open_semantic_search(settings) as search:
            await search.index(documents)
            results = await search.search(query, limit=3)
            print(f"Query: {query}\nTop semantic matches:")
            for result in results:
                print(f"{result.score:.4f}  {result.text}  [topic={result.metadata.get('topic')}]")
            filtered = await search.search(query, limit=3, filters={"topic": "policy"})
            print("\nMatches restricted to topic=policy:")
            for result in filtered:
                print(f"{result.score:.4f}  {result.text}")
    except Exception as exc:
        # The adapters deliberately expose stable codes instead of provider diagnostics.
        code = getattr(exc, "code", "vector_demo_failed")
        raise SystemExit(f"Semantic search failed: {code}") from None


def main() -> None:
    parser = argparse.ArgumentParser(description="Index sample sentences and run semantic search")
    parser.add_argument("query", nargs="?", default="When do I need to file travel expenses?")
    args = parser.parse_args()
    print(f"Cosine similarity example: {cosine_similarity([1.0, 0.0], [0.8, 0.2]):.3f}")
    asyncio.run(run(args.query))


if __name__ == "__main__":
    main()
