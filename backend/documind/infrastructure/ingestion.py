"""Idempotent document extraction, chunking, embedding, indexing, and deletion pipeline."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from io import BytesIO
from typing import Any
from uuid import UUID

import tiktoken

from documind.application.documents import (
    DocumentChunk,
    DocumentError,
    DocumentStatus,
    ParserRegistry,
    StructureAwareChunker,
)
from documind.application.embeddings import EmbeddingError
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
        max_image_pixels: int = 40_000_000,
        chunk_size: int = 512,
        overlap: int = 64,
        tokenizer_model: str = "text-embedding-3-small",
        advanced_search: SemanticSearch | None = None,
        child_chunk_size: int = 128,
        child_chunk_overlap: int = 32,
        encoding: tiktoken.Encoding | None = None,
    ):
        self.repository, self.storage, self.search = repository, storage, search
        self.advanced_search = advanced_search
        self.vectors: VectorStore = search.vectors
        self.parsers = ParserRegistry(
            max_pdf_pages=max_pdf_pages, max_image_pixels=max_image_pixels
        )
        self.max_pdf_pages = max_pdf_pages
        if encoding is None:
            try:
                encoding = tiktoken.encoding_for_model(tokenizer_model)
            except Exception:
                raise DocumentError("tokenizer_unavailable") from None
        self.chunker = StructureAwareChunker(encoding, chunk_size=chunk_size, overlap=overlap)
        if child_chunk_size < 1 or not 0 <= child_chunk_overlap < child_chunk_size:
            raise ValueError("invalid child chunk size or overlap")
        self.child_chunk_size, self.child_chunk_overlap = child_chunk_size, child_chunk_overlap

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
            if self.advanced_search:
                await self.advanced_search.vectors.delete_by_filter(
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
                    "workspace_id": str(row["workspace_id"]),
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
            if self.advanced_search is None:
                await self.search.index(documents)
            else:
                child_documents = self._child_documents(chunks, documents)
                # Let both writes finish before failure handling deletes this generation.
                results = await asyncio.gather(
                    self.search.index(documents),
                    self.advanced_search.index(child_documents),
                    return_exceptions=True,
                )
                for result in results:
                    if isinstance(result, BaseException):
                        raise result
            metadata_by_chunk = {identifier: metadata for identifier, _, metadata in documents}
            await self.repository.store_indexed_chunks(
                row,
                parsed.parser,
                [
                    (
                        chunk.chunk_id,
                        chunk.ordinal,
                        chunk.text,
                        metadata_by_chunk[chunk.chunk_id],
                        chunk.chunk_id,
                    )
                    for chunk in chunks
                ],
            )
            for old_generation in range(1, generation):
                await self.vectors.delete_by_filter(
                    {"document_id": str(document_id), "generation": old_generation}
                )
                if self.advanced_search:
                    await self.advanced_search.vectors.delete_by_filter(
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
        except (DocumentError, EmbeddingError) as exc:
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
        if self.advanced_search:
            await self.advanced_search.vectors.delete_by_filter({"document_id": str(document_id)})
        await self.storage.delete(str(row["object_key"]))
        await self.repository.delete_record(document_id, str(row["owner_id"]))

    async def _cleanup_generation(self, document_id: UUID, generation: int) -> None:
        await self.vectors.delete_by_filter(
            {"document_id": str(document_id), "generation": generation}
        )
        if self.advanced_search:
            await self.advanced_search.vectors.delete_by_filter(
                {"document_id": str(document_id), "generation": generation}
            )
        await self.repository.delete_generation_metadata(document_id, generation)

    def _child_documents(
        self,
        chunks: Sequence[DocumentChunk],
        parent_documents: Sequence[tuple[str, str, Mapping[str, Any]]],
    ) -> list[tuple[str, str, Mapping[str, Any]]]:
        parents = {identifier: (text, metadata) for identifier, text, metadata in parent_documents}
        encoding = self.chunker.encoding
        stride = self.child_chunk_size - self.child_chunk_overlap
        children: list[tuple[str, str, Mapping[str, Any]]] = []
        for chunk in chunks:
            parent_text, metadata = parents[chunk.chunk_id]
            tokens = encoding.encode(parent_text, disallowed_special=())
            for start in range(0, len(tokens), stride):
                end = min(start + self.child_chunk_size, len(tokens))
                text = encoding.decode(tokens[start:end]).strip()
                if text:
                    children.append(
                        (
                            f"{chunk.chunk_id}:child:{start}",
                            text,
                            {
                                **dict(metadata),
                                "chunk_id": f"{chunk.chunk_id}:child:{start}",
                                "parent_chunk_id": chunk.chunk_id,
                                "parent_text": parent_text,
                                "retrieval_level": "child",
                                "child_token_start": start,
                                "child_token_end": end,
                            },
                        )
                    )
                if end == len(tokens):
                    break
        return children


def run(coro: Any) -> Any:
    return asyncio.run(coro)
