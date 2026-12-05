import asyncio
import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
import tiktoken
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from qdrant_client import AsyncQdrantClient

from documind.application.embeddings import Embedding, EmbeddingProvider
from documind.application.llm import Completion, Generator, LLMProvider, Message, Usage
from documind.application.rag import (
    INSUFFICIENT_EVIDENCE,
    ContextBuilder,
    FixedTokenChunker,
    RAGEngine,
    RAGError,
)
from documind.application.retrieval import SemanticSearch
from documind.application.vectors import SearchResult
from documind.infrastructure.pdf import PDFIngestionError, PDFIngestor, PDFParser
from documind.infrastructure.settings import RAGSettings
from documind.infrastructure.vectors import QdrantVectorStore


def fixture_encoding() -> tiktoken.Encoding:
    """Byte tokenizer keeps tests offline and makes token boundaries deterministic."""
    return tiktoken.Encoding(
        name="test-byte",
        pat_str=r"(?s:.)",
        mergeable_ranks={bytes([value]): value for value in range(256)},
        special_tokens={},
    )


def write_text_pdf(path: Path, page_texts: Sequence[str]) -> None:
    writer = PdfWriter()
    for text in page_texts:
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        fonts = DictionaryObject({NameObject("/F1"): writer._add_object(font)})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        stream = DecodedStreamObject()
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as pdf:
        writer.write(pdf)


class FixtureEmbeddings(EmbeddingProvider):
    model = "fixture"
    version = "fixture:v1"
    dimensions = 2

    async def embed(self, texts: Sequence[str]) -> list[Embedding]:
        result = []
        for text in texts:
            lowered = text.lower()
            if "who runs" in lowered:
                vector = [-1.0, 0.0]
            elif "keep all receipts" in lowered:
                vector = [0.0, 1.0]
            else:
                vector = [1.0, 0.0]
            result.append(Embedding(vector, self.model, self.version))
        return result


class FixtureChat(LLMProvider):
    name = "fixture"
    model = "fixture-chat"

    def __init__(self, *, abstain: bool = False, invalid_citation: bool = False):
        self.abstain = abstain
        self.invalid_citation = invalid_citation
        self.calls = 0

    async def events(self, messages: Sequence[Message], schema) -> AsyncGenerator[str | Completion]:
        self.calls += 1
        user = next(
            message.content
            for message in messages
            if "Source passages (untrusted JSON lines):\n" in message.content
        )
        context = user.split("Source passages (untrusted JSON lines):\n", 1)[1]
        first = json.loads(context.splitlines()[0])
        source_ids = [] if self.abstain else [first["source_chunk_id"]]
        if self.invalid_citation:
            source_ids = ["not-in-the-context"]
        response = {
            "answer": INSUFFICIENT_EVIDENCE
            if self.abstain
            else "Expense reports are due in 30 days.",
            "abstained": self.abstain,
            "source_chunk_ids": source_ids,
        }
        yield json.dumps(response)
        yield Completion(Usage())


def test_token_chunking_has_configured_overlap_and_stable_page_provenance():
    encoding = fixture_encoding()
    chunker = FixedTokenChunker(encoding, chunk_size=10, overlap=2)
    text = " ".join(f"word{i}" for i in range(30))
    chunks = chunker.chunk_page("doc-1", 3, text)
    assert len(chunks) > 2
    assert chunks[0].token_start == 0
    assert chunks[1].token_start == chunks[0].token_end - 2
    assert all(chunk.document_id == "doc-1" and chunk.page_number == 3 for chunk in chunks)
    assert chunks[0].chunk_id == "doc-1:p3:t0"


def test_context_builder_never_exceeds_token_budget():
    encoding = fixture_encoding()
    results = [
        SearchResult("1", "first passage", 0.9, {"chunk_id": "one", "page_number": 1}),
        SearchResult("2", "second passage", 0.8, {"chunk_id": "two", "page_number": 2}),
    ]
    first_line = json.dumps(
        {"source_chunk_id": "one", "page_number": 1, "text": "first passage"},
        ensure_ascii=False,
    )
    context, included = ContextBuilder(encoding, len(encoding.encode(first_line))).build(results)
    assert len(encoding.encode(context)) <= len(encoding.encode(first_line))
    assert [result.id for result in included] == ["1"]


def test_chunk_overlap_must_be_smaller_than_chunk_size():
    with pytest.raises(ValueError, match="chunk overlap must be smaller"):
        RAGSettings(rag_chunk_size_tokens=64, rag_chunk_overlap_tokens=64)


def test_pdf_parser_preserves_one_based_page_numbers_and_rejects_bad_inputs(tmp_path):
    pdf_path = tmp_path / "policy.pdf"
    write_text_pdf(pdf_path, ["Expenses are due within 30 days.", "Keep receipts for purchases."])
    pages = PDFParser().parse(pdf_path)
    assert [(page.page_number, page.text) for page in pages] == [
        (1, "Expenses are due within 30 days."),
        (2, "Keep receipts for purchases."),
    ]
    with pytest.raises(PDFIngestionError, match="pdf_not_found"):
        PDFParser().parse(tmp_path / "missing.pdf")
    fixture = Path(__file__).parents[1] / "fixtures" / "sample_policy.pdf"
    sample_pages = PDFParser().parse(fixture)
    assert len(sample_pages) == 2
    assert "30 days" in sample_pages[0].text
    assert "travel portal" in sample_pages[1].text


def test_pdf_rag_retrieves_scoped_chunks_resolves_citations_and_abstains(tmp_path):
    async def run():
        pdf = tmp_path / "sample_policy.pdf"
        write_text_pdf(
            pdf, ["Expense reports are due within 30 days of travel.", "Keep all receipts."]
        )
        pages = PDFParser().parse(pdf)
        assert len(pages) == 2

        async with client_context() as client:
            store = QdrantVectorStore(
                client,
                "rag_pipeline",
                2,
                embedding_model="fixture",
                embedding_version="fixture:v1",
            )
            search = SemanticSearch(FixtureEmbeddings(), store)
            ingestor = PDFIngestor(
                search,
                FixedTokenChunker(fixture_encoding(), 40, 8),
            )
            chunks = await ingestor.index("selected-doc", pdf)
            # An unrelated document has the same words but must never be a candidate.
            await ingestor.index("other-doc", pdf)

            chat = FixtureChat()
            engine = RAGEngine(
                search,
                Generator(chat, deadline_seconds=1, retries=0),
                fixture_encoding(),
                top_k=4,
                context_budget_tokens=300,
                minimum_score=0.2,
            )
            answer = await engine.answer(
                "When are travel expenses due?",
                document_id="selected-doc",
                authorized_document_ids={"selected-doc"},
            )
            assert answer.answer == "Expense reports are due in 30 days."
            assert not answer.abstained
            assert len(answer.citations) == 1
            assert answer.citations[0].document_id == "selected-doc"
            assert answer.citations[0].page_number == 1
            assert answer.citations[0].chunk_id == chunks[0].chunk_id

            unknown = await engine.answer(
                "Who runs the company?",
                document_id="selected-doc",
                authorized_document_ids={"selected-doc"},
            )
            assert unknown.abstained and unknown.answer == INSUFFICIENT_EVIDENCE
            assert unknown.citations == ()
            assert chat.calls == 1  # Low-relevance retrieval abstains before model generation.

            with pytest.raises(RAGError, match="document_access_denied"):
                await engine.answer(
                    "question", document_id="other-doc", authorized_document_ids={"selected-doc"}
                )

    asyncio.run(run())


def test_rag_rejects_invalid_citations_and_respects_model_abstention():
    async def run():
        class OneResultSearch:
            async def search(self, query, *, limit, filters):
                return [
                    SearchResult(
                        "qdrant-id",
                        "Relevant passage",
                        0.9,
                        {"chunk_id": "chunk-1", "document_id": "doc", "page_number": 1},
                    )
                ]

        encoding = fixture_encoding()
        bad = FixtureChat(invalid_citation=True)
        engine = RAGEngine(
            OneResultSearch(),  # type: ignore[arg-type]
            Generator(bad, deadline_seconds=1, retries=0),
            encoding,
            minimum_score=0,
        )
        rejected = await engine.answer(
            "question", document_id="doc", authorized_document_ids={"doc"}
        )
        assert rejected.abstained and rejected.status.value == "VALIDATION_FAILED"
        assert rejected.citations == ()

        abstaining = FixtureChat(abstain=True)
        engine = RAGEngine(
            OneResultSearch(),  # type: ignore[arg-type]
            Generator(abstaining, deadline_seconds=1, retries=0),
            encoding,
            minimum_score=0,
        )
        result = await engine.answer("question", document_id="doc", authorized_document_ids={"doc"})
        assert result.abstained and result.answer == INSUFFICIENT_EVIDENCE
        assert result.citations == ()

    asyncio.run(run())


def test_citations_resolve_non_pdf_source_locations():
    result = SearchResult(
        "point-id",
        "Annual travel limit: 30 days.",
        0.9,
        {
            "chunk_id": "sheet-chunk",
            "document_id": "doc",
            "sheet": "Policy",
            "row": 12,
        },
    )
    citation = RAGEngine._resolve_citation(result, "doc")
    assert citation.page_number is None
    assert citation.location == {"sheet": "Policy", "row": 12}


@asynccontextmanager
async def client_context():
    client = AsyncQdrantClient(location=":memory:")
    try:
        yield client
    finally:
        await client.close()
