"""Page-preserving PDF text extraction and deterministic token chunking."""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

from documind.application.rag import FixedTokenChunker, TextChunk
from documind.application.retrieval import SemanticSearch


class PDFIngestionError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ParsedPage:
    page_number: int
    text: str


class PDFParser:
    def __init__(self, *, max_bytes: int = 50 * 1024 * 1024, max_pages: int = 1000):
        self.max_bytes = max_bytes
        self.max_pages = max_pages

    def parse(self, path: Path) -> list[ParsedPage]:
        if not path.is_file():
            raise PDFIngestionError("pdf_not_found")
        try:
            if path.stat().st_size > self.max_bytes:
                raise PDFIngestionError("pdf_too_large")
            with path.open("rb") as stream:
                reader = PdfReader(stream, strict=False)
                if reader.is_encrypted:
                    raise PDFIngestionError("encrypted_pdf")
                if len(reader.pages) > self.max_pages:
                    raise PDFIngestionError("pdf_too_many_pages")
                pages = [
                    ParsedPage(index + 1, (page.extract_text() or "").strip())
                    for index, page in enumerate(reader.pages)
                ]
        except PDFIngestionError:
            raise
        except Exception:
            raise PDFIngestionError("invalid_or_unreadable_pdf") from None
        if not any(page.text for page in pages):
            raise PDFIngestionError("pdf_contains_no_extractable_text")
        return pages


class PDFIngestor:
    def __init__(
        self,
        search: SemanticSearch,
        chunker: FixedTokenChunker,
        parser: PDFParser | None = None,
    ):
        self.search = search
        self.chunker = chunker
        self.parser = parser or PDFParser()

    async def index(self, document_id: str, path: Path) -> list[TextChunk]:
        pages = await asyncio.to_thread(self.parser.parse, path)
        chunks = [
            chunk
            for page in pages
            for chunk in self.chunker.chunk_page(document_id, page.page_number, page.text)
        ]
        if not chunks:
            raise PDFIngestionError("pdf_contains_no_extractable_text")
        try:
            await self.search.index(
                [
                    (
                        chunk.chunk_id,
                        chunk.text,
                        {
                            "chunk_id": chunk.chunk_id,
                            "document_id": document_id,
                            "page_number": chunk.page_number,
                            "token_start": chunk.token_start,
                            "token_end": chunk.token_end,
                            "source_file": path.name,
                        },
                    )
                    for chunk in chunks
                ]
            )
        except Exception as exc:
            code = getattr(exc, "code", None)
            if code:
                raise PDFIngestionError(str(code)) from None
            raise PDFIngestionError("pdf_indexing_failed") from None
        return chunks
