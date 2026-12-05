import asyncio
from hashlib import sha256
from typing import Any
from uuid import uuid4

import pytest

from documind.application.documents import DocumentError, DocumentStatus
from documind.application.embeddings import Embedding, EmbeddingProvider
from documind.application.retrieval import SemanticSearch
from documind.application.vectors import SearchResult, VectorDocument, VectorStore
from documind.infrastructure.ingestion import IngestionPipeline


class CharacterEncoding:
    def encode(self, text: str, disallowed_special: tuple[str, ...] = ()) -> list[int]:
        del disallowed_special
        return list(text.encode())

    def decode(self, tokens: list[int]) -> str:
        return bytes(tokens).decode()


class FakeEmbeddings(EmbeddingProvider):
    model = "fake"
    version = "fake:v1"
    dimensions = 2

    async def embed(self, texts: list[str]) -> list[Embedding]:
        return [Embedding([1.0, 0.0], self.model, self.version) for _ in texts]


class MemoryVectorStore(VectorStore):
    def __init__(self, fail_upsert: bool = False):
        self.documents: dict[str, VectorDocument] = {}
        self.fail_upsert = fail_upsert
        self.filters_deleted: list[dict[str, Any]] = []

    async def ensure_collection(self) -> None:
        return

    async def upsert(self, documents: list[VectorDocument]) -> None:
        if self.fail_upsert:
            self.fail_upsert = False
            raise RuntimeError("temporary vector failure")
        self.documents.update({document.id: document for document in documents})

    async def search(
        self, vector: list[float], *, limit: int, filters: Any = None
    ) -> list[SearchResult]:
        return []

    async def delete(self, ids: list[str]) -> None:
        for identifier in ids:
            self.documents.pop(identifier, None)

    async def delete_by_filter(self, filters: Any) -> None:
        self.filters_deleted.append(dict(filters))
        for identifier, document in list(self.documents.items()):
            if all(document.metadata.get(key) == value for key, value in filters.items()):
                del self.documents[identifier]


class MemoryRepository:
    def __init__(self, content: bytes):
        self.document_id = uuid4()
        self.content = content
        self.row: dict[str, Any] = {
            "id": self.document_id,
            "owner_id": "test-owner",
            "workspace_id": "test-workspace",
            "filename": "notes.txt",
            "object_key": "test-workspace/doc/notes.txt",
            "byte_size": len(content),
            "sha256": sha256(content).hexdigest(),
            "generation": 1,
            "status": DocumentStatus.QUEUED.value,
        }
        self.updates: list[tuple[DocumentStatus, int]] = []
        self.indexed_chunks: dict[str, str] = {}

    async def get_any(self, document_id: Any) -> dict[str, Any] | None:
        return self.row if document_id == self.document_id else None

    async def claim_processing(self, document_id: Any, generation: int) -> dict[str, Any] | None:
        if document_id != self.document_id or generation != self.row["generation"]:
            return None
        if self.row["status"] == DocumentStatus.INDEXED.value:
            return dict(self.row)
        if self.row["status"] not in {DocumentStatus.QUEUED.value, DocumentStatus.FAILED.value}:
            return None
        self.row["status"] = DocumentStatus.EXTRACTING.value
        return dict(self.row)

    async def progress(
        self, document_id: Any, generation: int, status: DocumentStatus, progress: int, **extra: Any
    ) -> bool:
        self.updates.append((status, progress))
        self.row["status"] = status.value
        return True

    async def store_indexed_chunks(self, row, parser_name, chunks) -> None:
        del parser_name
        self.indexed_chunks = {chunk_id: content for chunk_id, _, content, _, _ in chunks}

    async def delete_generation_metadata(self, document_id, generation) -> None:
        del document_id, generation
        self.indexed_chunks.clear()


class MemoryStorage:
    def __init__(self, content: bytes):
        self.content = content

    async def get(self, key: str) -> bytes:
        assert key == "test-workspace/doc/notes.txt"
        return self.content


def test_ingestion_indexes_deterministic_chunks_and_is_idempotent() -> None:
    async def run() -> None:
        content = b"The travel policy reimburses meals up to 50 dollars per day.\n"
        repository = MemoryRepository(content)
        vectors = MemoryVectorStore()
        pipeline = IngestionPipeline(
            repository,
            MemoryStorage(content),
            SemanticSearch(FakeEmbeddings(), vectors),
            chunk_size=28,
            overlap=4,
            encoding=CharacterEncoding(),
        )  # type: ignore[arg-type]

        await pipeline.process(repository.document_id, 1)
        first_ids = set(vectors.documents)
        await pipeline.process(repository.document_id, 1)

        assert first_ids
        assert set(vectors.documents) == first_ids
        assert all(
            point.metadata["document_id"] == str(repository.document_id)
            for point in vectors.documents.values()
        )
        assert all(
            point.metadata["sha256"] == sha256(content).hexdigest()
            for point in vectors.documents.values()
        )
        assert repository.row["status"] == DocumentStatus.INDEXED.value
        assert repository.updates[-1] == (DocumentStatus.INDEXED, 100)
        assert repository.indexed_chunks

    asyncio.run(run())


def test_partial_vector_failure_cleans_current_generation_and_marks_failed() -> None:
    async def run() -> None:
        content = b"Data retention is 90 days.\n"
        repository = MemoryRepository(content)
        vectors = MemoryVectorStore(fail_upsert=True)
        pipeline = IngestionPipeline(
            repository,
            MemoryStorage(content),
            SemanticSearch(FakeEmbeddings(), vectors),
            chunk_size=28,
            overlap=4,
            encoding=CharacterEncoding(),
        )  # type: ignore[arg-type]

        with pytest.raises(RuntimeError, match="temporary vector failure"):
            await pipeline.process(repository.document_id, 1)

        assert vectors.filters_deleted[-1] == {
            "document_id": str(repository.document_id),
            "generation": 1,
        }
        assert repository.row["status"] == DocumentStatus.FAILED.value

    asyncio.run(run())


def test_stored_object_checksum_mismatch_never_indexes() -> None:
    async def run() -> None:
        content = b"Expected bytes"
        repository = MemoryRepository(content)
        pipeline = IngestionPipeline(
            repository,
            MemoryStorage(b"tampered bytes"),
            SemanticSearch(FakeEmbeddings(), MemoryVectorStore()),
            encoding=CharacterEncoding(),
        )  # type: ignore[arg-type]

        with pytest.raises(DocumentError, match="stored_object_checksum_mismatch"):
            await pipeline.process(repository.document_id, 1)
        assert repository.row["status"] == DocumentStatus.FAILED.value

    asyncio.run(run())


def test_ingestion_indexes_child_vectors_with_parent_payload_for_advanced_rag() -> None:
    async def run() -> None:
        content = (
            b"Travel reimbursement allows meals up to 50 dollars per day. "
            b"Employees must attach itemized receipts to each expense claim."
        )
        repository = MemoryRepository(content)
        dense_vectors, child_vectors = MemoryVectorStore(), MemoryVectorStore()
        pipeline = IngestionPipeline(
            repository,
            MemoryStorage(content),
            SemanticSearch(FakeEmbeddings(), dense_vectors),
            advanced_search=SemanticSearch(FakeEmbeddings(), child_vectors),
            chunk_size=64,
            overlap=8,
            child_chunk_size=20,
            child_chunk_overlap=4,
            encoding=CharacterEncoding(),
        )  # type: ignore[arg-type]

        await pipeline.process(repository.document_id, 1)

        assert dense_vectors.documents
        assert child_vectors.documents
        assert all(
            document.metadata["retrieval_level"] == "child"
            and document.metadata["parent_chunk_id"]
            and document.metadata["parent_text"]
            for document in child_vectors.documents.values()
        )
        assert all(
            len(CharacterEncoding().encode(document.text)) <= 20
            for document in child_vectors.documents.values()
        )

    asyncio.run(run())
