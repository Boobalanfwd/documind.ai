"""Idempotent document extraction, chunking, embedding, indexing, and deletion pipeline."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from io import BytesIO
from typing import Any
from uuid import UUID

import tiktoken

from documind.application.documents import (
    DocumentError,
    DocumentStatus,
    ParserRegistry,
    StructureAwareChunker,
)
from documind.application.retrieval import SemanticSearch
from documind.application.storage import ObjectStorage
from documind.application.vectors import VectorStore
from documind.infrastructure.document_repository import DocumentRepository


class IngestionPipeline:
    def __init__(
        self,
        repository: DocumentRepository,
        storage: ObjectStorage,
        search: SemanticSearch,
        *,
        max_pdf_pages: int = 1000,
        chunk_size: int = 512,
        overlap: int = 64,
        tokenizer_model: str = "text-embedding-3-small",
        encoding: tiktoken.Encoding | None = None,
    ):
        self.repository, self.storage, self.search = repository, storage, search
        self.vectors: VectorStore = search.vectors
        self.parsers = ParserRegistry()
        self.max_pdf_pages = max_pdf_pages
        if encoding is None:
            try:
                encoding = tiktoken.encoding_for_model(tokenizer_model)
            except Exception:
                raise DocumentError("tokenizer_unavailable") from None
        self.chunker = StructureAwareChunker(encoding, chunk_size=chunk_size, overlap=overlap)

    async def process(self, document_id: UUID, generation: int) -> None:
        row = await self.repository.claim_processing(document_id, generation)
        if row is None or int(row["generation"]) != generation:
            return
        if row["status"] == DocumentStatus.INDEXED.value:
            return
        try:
            content = await self.storage.get(str(row["object_key"]))
            if len(content) != int(row["byte_size"]):
                raise DocumentError("stored_object_size_mismatch")
            import hashlib

            if hashlib.sha256(content).hexdigest() != str(row["sha256"]).strip():
                raise DocumentError("stored_object_checksum_mismatch")
            await self.repository.progress(document_id, generation, DocumentStatus.EXTRACTING, 10)
            await self.vectors.delete_by_filter(
                {"document_id": str(document_id), "generation": generation}
            )
            if str(row["filename"]).lower().endswith(".pdf"):
                from pypdf import PdfReader

                if len(PdfReader(BytesIO(content)).pages) > self.max_pdf_pages:
                    raise DocumentError("parser_resource_limit")
            parsed = self.parsers.parse(content, str(row["filename"]))
            await self.repository.progress(
                document_id, generation, DocumentStatus.CHUNKING, 30, parser_name=parsed.parser
            )
            chunks = self.chunker.chunk(
                parsed.blocks, document_id=str(document_id), generation=generation
            )
            if not chunks:
                raise DocumentError("document_contains_no_extractable_text")
            await self.repository.progress(
                document_id, generation, DocumentStatus.EMBEDDING, 55, chunk_count=len(chunks)
            )
            documents = []
            for chunk in chunks:
                metadata: dict[str, Any] = {
                    "document_id": str(document_id),
                    "owner_id": str(row["owner_id"]),
                    "generation": generation,
                    "chunk_id": chunk.chunk_id,
                    "ordinal": chunk.ordinal,
                    "sha256": str(row["sha256"]).strip(),
                    "source_filename": str(row["filename"]),
                    "parser": parsed.parser,
                    "block_kind": chunk.block_kind,
                    "heading_path": list(chunk.heading_path),
                    **chunk.location,
                }
                # Keep legacy page_number available for Phase 4 citation resolution.
                if "page_number" not in metadata and "page" in metadata:
                    metadata["page_number"] = metadata["page"]
                documents.append((chunk.chunk_id, chunk.text, metadata))
            indexed = await self.repository.progress(
                document_id,
                generation,
                DocumentStatus.INDEXING,
                80,
                parser_name=parsed.parser,
                chunk_count=len(chunks),
            )
            if not indexed:
                await self._cleanup_generation(document_id, generation)
                return
            await self.search.index(documents)
            for old_generation in range(1, generation):
                await self.vectors.delete_by_filter(
                    {"document_id": str(document_id), "generation": old_generation}
                )
            indexed = await self.repository.progress(
                document_id,
                generation,
                DocumentStatus.INDEXED,
                100,
                parser_name=parsed.parser,
                chunk_count=len(chunks),
            )
            if not indexed:
                await self._cleanup_generation(document_id, generation)
        except DocumentError as exc:
            await self._cleanup_generation(document_id, generation)
            await self.repository.progress(
                document_id, generation, DocumentStatus.FAILED, 100, error_code=exc.code
            )
            raise
        except Exception:
            await self._cleanup_generation(document_id, generation)
            await self.repository.progress(
                document_id, generation, DocumentStatus.FAILED, 100, error_code="ingestion_failed"
            )
            raise

    async def delete(self, document_id: UUID, row: Mapping[str, Any]) -> None:
        await self.vectors.delete_by_filter({"document_id": str(document_id)})
        await self.storage.delete(str(row["object_key"]))
        await self.repository.delete_record(document_id, str(row["owner_id"]))

    async def _cleanup_generation(self, document_id: UUID, generation: int) -> None:
        await self.vectors.delete_by_filter(
            {"document_id": str(document_id), "generation": generation}
        )


def run(coro: Any) -> Any:
    return asyncio.run(coro)
