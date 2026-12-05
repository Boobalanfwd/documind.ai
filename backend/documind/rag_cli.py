"""Index a PDF and ask grounded questions: python -m documind.rag_cli FILE.pdf"""

import argparse
import asyncio
import hashlib
import sys
from pathlib import Path

from documind.application.embeddings import EmbeddingError
from documind.application.llm import GenerationError
from documind.application.rag import RAGError
from documind.application.vectors import VectorStoreError
from documind.infrastructure.pdf import PDFIngestionError
from documind.infrastructure.rag import open_rag
from documind.infrastructure.settings import EmbeddingSettings, LLMSettings, RAGSettings


def document_id_for(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return f"pdf-{digest.hexdigest()}"


async def run(pdf_path: Path, initial_question: str | None) -> None:
    try:
        if not await asyncio.to_thread(pdf_path.is_file):
            raise PDFIngestionError("pdf_not_found")
        document_id = await asyncio.to_thread(document_id_for, pdf_path)
        async with open_rag(RAGSettings(), EmbeddingSettings(), LLMSettings()) as (
            engine,
            ingestor,
        ):
            chunks = await ingestor.index(document_id, pdf_path)
            print(f"Indexed {len(chunks)} chunks from {pdf_path.name} ({document_id[:20]}…).")
            question = initial_question
            while True:
                if question is None:
                    try:
                        question = input("question> ").strip()  # noqa: ASYNC250 - CLI interaction.
                    except EOFError:
                        return
                if question in {"/exit", "/quit"}:
                    return
                if not question:
                    question = None
                    continue
                result = await engine.answer(
                    question,
                    document_id=document_id,
                    authorized_document_ids={document_id},
                )
                print(f"answer> {result.answer}")
                for citation in result.citations:
                    print(
                        f"  source {citation.chunk_id} · page {citation.page_number}: "
                        f"{citation.text}"
                    )
                if result.abstained:
                    print("  no supporting passage was found")
                if initial_question is not None:
                    return
                question = None
    except (PDFIngestionError, RAGError, GenerationError, EmbeddingError, VectorStoreError) as exc:
        print(f"RAG failed ({exc.code}).", file=sys.stderr)
        raise SystemExit(1) from None
    except OSError:
        print("RAG failed (pdf_not_readable).", file=sys.stderr)
        raise SystemExit(1) from None


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Index one PDF and answer questions using only that document"
    )
    parser.add_argument("pdf", type=Path, help="PDF file to index and query")
    parser.add_argument("--question", help="ask one question, then exit")
    args = parser.parse_args()
    if args.pdf.suffix.lower() != ".pdf":
        parser.error("the input file must have a .pdf extension")
    try:
        asyncio.run(run(args.pdf, args.question))
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
