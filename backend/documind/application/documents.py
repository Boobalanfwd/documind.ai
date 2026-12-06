"""Document records, parser contracts, validation, and structure-aware chunking."""

from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import tiktoken


class DocumentError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class DocumentStatus(StrEnum):
    UPLOADED = "UPLOADED"
    QUEUED = "QUEUED"
    EXTRACTING = "EXTRACTING"
    CHUNKING = "CHUNKING"
    EMBEDDING = "EMBEDDING"
    INDEXING = "INDEXING"
    INDEXED = "INDEXED"
    FAILED = "FAILED"
    DELETING = "DELETING"


@dataclass(frozen=True)
class ParsedBlock:
    text: str
    kind: str = "paragraph"
    location: dict[str, Any] = field(default_factory=dict)
    heading_path: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedDocument:
    blocks: tuple[ParsedBlock, ...]
    parser: str
    warnings: tuple[str, ...] = ()


class DocumentParser(ABC):
    extensions: frozenset[str]

    @abstractmethod
    def parse(self, content: bytes, filename: str) -> ParsedDocument: ...


SUPPORTED_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
}

_MEDIA_TYPE_ALIASES = {
    ".csv": {"application/vnd.ms-excel"},
    ".md": {"text/plain"},
    ".markdown": {"text/plain"},
}


def validate_declared_media_type(extension: str, declared: str | None) -> None:
    """Check a client's MIME claim while treating signatures as the source of truth."""
    if not declared or declared.split(";", 1)[0].strip().lower() == "application/octet-stream":
        return
    received = declared.split(";", 1)[0].strip().lower()
    expected = SUPPORTED_MEDIA_TYPES[extension]
    accepted = {expected, *_MEDIA_TYPE_ALIASES.get(extension, set())}
    if received not in accepted:
        raise DocumentError("declared_media_type_mismatch")


@dataclass(frozen=True)
class ValidatedUpload:
    filename: str
    extension: str
    media_type: str
    size_bytes: int
    sha256: str


def validate_upload(content: bytes, filename: str, *, max_bytes: int) -> ValidatedUpload:
    """Validate allowlisted formats using extension, signature/container, and bounded bytes."""
    name = Path(filename.replace("\\", "/")).name
    extension = Path(name).suffix.lower()
    if not name or name in {".", ".."} or extension not in SUPPORTED_MEDIA_TYPES:
        raise DocumentError("unsupported_file_type")
    if not content or len(content) > max_bytes:
        raise DocumentError("file_size_limit")
    valid = False
    if extension == ".pdf":
        valid = content.startswith(b"%PDF-")
    elif extension in {".docx", ".pptx", ".xlsx"}:
        expected = {
            ".docx": "word/document.xml",
            ".pptx": "ppt/presentation.xml",
            ".xlsx": "xl/workbook.xml",
        }[extension]
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                names = set(archive.namelist())
                entries = archive.infolist()
                expanded_size = sum(item.file_size for item in entries)
                valid = (
                    expected in names
                    and len(names) <= 20_000
                    and expanded_size <= 200 * 1024 * 1024
                    and all(item.file_size <= 64 * 1024 * 1024 for item in entries)
                    and all(
                        item.file_size == 0
                        or (item.compress_size > 0 and item.file_size <= item.compress_size * 200)
                        for item in entries
                    )
                )
        except (zipfile.BadZipFile, OSError):
            valid = False
    elif extension == ".png":
        valid = content.startswith(b"\x89PNG\r\n\x1a\n")
    elif extension in {".jpg", ".jpeg"}:
        valid = content.startswith(b"\xff\xd8\xff")
    elif extension in {".tif", ".tiff"}:
        valid = content.startswith((b"II*\x00", b"MM\x00*"))
    elif extension == ".bmp":
        valid = content.startswith(b"BM")
    elif extension == ".webp":
        valid = len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    else:
        try:
            text = content.decode("utf-8-sig")
            valid = "\x00" not in text
        except UnicodeDecodeError:
            valid = False
    if not valid:
        raise DocumentError("file_signature_mismatch")
    return ValidatedUpload(
        name,
        extension,
        SUPPORTED_MEDIA_TYPES[extension],
        len(content),
        hashlib.sha256(content).hexdigest(),
    )


class PlainTextParser(DocumentParser):
    extensions = frozenset({".txt", ".md", ".markdown"})

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise DocumentError("text_encoding_unsupported") from None
        blocks: list[ParsedBlock] = []
        headings: list[str] = []
        paragraph: list[str] = []
        for line_number, line in enumerate(text.splitlines(), 1):
            if Path(filename).suffix.lower() in {".md", ".markdown"} and line.lstrip().startswith(
                "#"
            ):
                if paragraph:
                    blocks.append(
                        ParsedBlock(
                            "\n".join(paragraph), location={"line": line_number - len(paragraph)}
                        )
                    )
                    paragraph = []
                title = line.lstrip(" #").strip()
                level = len(line) - len(line.lstrip("#"))
                headings[:] = headings[: max(0, level - 1)]
                headings.append(title)
                blocks.append(ParsedBlock(title, "heading", {"line": line_number}, tuple(headings)))
            elif not line.strip():
                if paragraph:
                    blocks.append(
                        ParsedBlock(
                            "\n".join(paragraph),
                            location={"line": line_number - len(paragraph)},
                            heading_path=tuple(headings),
                        )
                    )
                    paragraph = []
            else:
                paragraph.append(line)
        if paragraph:
            blocks.append(
                ParsedBlock(
                    "\n".join(paragraph),
                    location={"line": max(1, len(text.splitlines()) - len(paragraph) + 1)},
                    heading_path=tuple(headings),
                )
            )
        return ParsedDocument(tuple(blocks), "plain_text")


class CSVParser(DocumentParser):
    extensions = frozenset({".csv"})

    def __init__(self, *, max_rows: int = 100_000, max_columns: int = 256):
        self.max_rows, self.max_columns = max_rows, max_columns

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        try:
            reader = csv.reader(io.StringIO(content.decode("utf-8-sig", errors="strict")))
            blocks = []
            for row_number, row in enumerate(reader, 1):
                if row_number > self.max_rows or len(row) > self.max_columns:
                    raise DocumentError("parser_resource_limit")
                if row:
                    blocks.append(ParsedBlock(" | ".join(row), "table_row", {"row": row_number}))
            return ParsedDocument(tuple(blocks), "csv")
        except UnicodeDecodeError:
            raise DocumentError("text_encoding_unsupported") from None


class XLSXParser(DocumentParser):
    extensions = frozenset({".xlsx"})

    def __init__(self, *, max_cells: int = 1_000_000):
        self.max_cells = max_cells

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        try:
            from openpyxl import load_workbook  # type: ignore[import-untyped]

            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            blocks: list[ParsedBlock] = []
            cell_count = 0
            try:
                for sheet in workbook.worksheets:
                    for row_number, row in enumerate(sheet.iter_rows(values_only=True), 1):
                        values = ["" if value is None else str(value) for value in row]
                        while values and not values[-1]:
                            values.pop()
                        cell_count += len(values)
                        if cell_count > self.max_cells:
                            raise DocumentError("parser_resource_limit")
                        if any(values):
                            blocks.append(
                                ParsedBlock(
                                    " | ".join(values),
                                    "table_row",
                                    {"sheet": sheet.title, "row": row_number},
                                )
                            )
            finally:
                workbook.close()
            return ParsedDocument(tuple(blocks), "openpyxl")
        except DocumentError:
            raise
        except Exception:
            raise DocumentError("xlsx_parse_failed") from None


class PDFTextParser(DocumentParser):
    """Extract embedded PDF text without requiring the optional OCR stack."""

    extensions = frozenset({".pdf"})

    def __init__(self, *, max_pages: int = 1000):
        self.max_pages = max_pages

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(content))
            if len(reader.pages) > self.max_pages:
                raise DocumentError("parser_resource_limit")
            blocks = tuple(
                ParsedBlock(text, location={"page_number": number})
                for number, page in enumerate(reader.pages, 1)
                if (text := (page.extract_text() or "").strip())
            )
            if blocks:
                return ParsedDocument(blocks, "pypdf")
        except DocumentError:
            raise
        except Exception:
            raise DocumentError("document_parse_failed") from None
        return DoclingParser(max_pages=self.max_pages).parse(content, filename)


class DoclingParser(DocumentParser):
    """Optional structure-aware parser; the document-parsers extra supplies Docling/OCR."""

    extensions = frozenset(
        {".pdf", ".docx", ".pptx", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
    )

    def __init__(self, *, max_pages: int = 1000, max_image_pixels: int = 100_000_000):
        self.max_pages = max_pages
        self.max_image_pixels = max_image_pixels

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        try:
            from docling.datamodel.base_models import InputFormat  # type: ignore[import-not-found]
            from docling.datamodel.pipeline_options import (  # type: ignore[import-not-found]
                PdfPipelineOptions,
            )
            from docling.document_converter import (  # type: ignore[import-not-found]
                DocumentConverter,
                PdfFormatOption,
            )
            from PIL import Image  # type: ignore[import-not-found]

            path = Path(filename)
            import tempfile

            if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}:
                with Image.open(io.BytesIO(content)) as image:
                    if image.width * image.height > self.max_image_pixels:
                        raise DocumentError("parser_resource_limit")

            with tempfile.NamedTemporaryFile(suffix=path.suffix) as stream:
                stream.write(content)
                stream.flush()
                options = PdfPipelineOptions(do_ocr=True)
                converter = DocumentConverter(
                    format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
                )
                result = converter.convert(stream.name)
            blocks = []
            heading_path: list[str] = []
            source_pages: set[int] = set()
            for item, _level in result.document.iterate_items():
                text = getattr(item, "text", None)
                if not text and hasattr(item, "export_to_markdown"):
                    text = item.export_to_markdown()
                if not text or not str(text).strip():
                    continue
                kind = (
                    "table"
                    if type(item).__name__ == "TableItem"
                    else "heading"
                    if type(item).__name__ == "SectionHeaderItem"
                    else "paragraph"
                )
                if kind == "heading":
                    level = int(getattr(item, "level", 1))
                    heading_path[:] = heading_path[: max(0, level - 1)]
                    heading_path.append(str(text).strip())
                location: dict[str, Any] = {}
                for provenance in getattr(item, "prov", []):
                    page = getattr(provenance, "page_no", None)
                    if page is not None:
                        source_pages.add(int(page))
                        if len(source_pages) > self.max_pages:
                            raise DocumentError("parser_resource_limit")
                        location[
                            "slide_number" if path.suffix.lower() == ".pptx" else "page_number"
                        ] = int(page)
                        break
                blocks.append(ParsedBlock(str(text), kind, location, tuple(heading_path)))
            return ParsedDocument(tuple(blocks), "docling")
        except ImportError:
            raise DocumentError("docling_extra_required") from None
        except DocumentError:
            raise
        except Exception:
            raise DocumentError("document_parse_failed") from None


class ParserRegistry:
    def __init__(
        self,
        parsers: tuple[DocumentParser, ...] | None = None,
        *,
        max_pdf_pages: int = 1000,
        max_image_pixels: int = 40_000_000,
    ):
        self.parsers = parsers or (
            PlainTextParser(),
            CSVParser(),
            XLSXParser(),
            PDFTextParser(max_pages=max_pdf_pages),
            DoclingParser(max_pages=max_pdf_pages, max_image_pixels=max_image_pixels),
        )

    def parse(self, content: bytes, filename: str) -> ParsedDocument:
        extension = Path(filename).suffix.lower()
        for parser in self.parsers:
            if extension in parser.extensions:
                return parser.parse(content, filename)
        raise DocumentError("unsupported_file_type")


@dataclass(frozen=True)
class DocumentChunk:
    chunk_id: str
    ordinal: int
    text: str
    location: dict[str, Any]
    heading_path: tuple[str, ...]
    block_kind: str
    token_start: int
    token_end: int


class RecursiveTextChunker:
    """Alternative splitter that prefers paragraph/sentence/word boundaries."""

    def __init__(self, encoding: tiktoken.Encoding, *, chunk_size: int = 512, overlap: int = 64):
        if chunk_size < 1 or overlap < 0 or overlap >= chunk_size:
            raise ValueError("invalid chunk size or overlap")
        self.encoding, self.chunk_size, self.overlap = encoding, chunk_size, overlap

    def chunk(self, text: str) -> list[str]:
        segments = self._split(text, ("\n\n", "\n", ". ", " "))
        chunks: list[str] = []
        tail: list[int] = []
        for segment in segments:
            tokens = self.encoding.encode(segment, disallowed_special=())
            combined = tail + tokens
            while len(combined) > self.chunk_size:
                chunks.append(self.encoding.decode(combined[: self.chunk_size]).strip())
                combined = combined[self.chunk_size - self.overlap :]
            if combined:
                chunks.append(self.encoding.decode(combined).strip())
            tail = combined[-self.overlap :] if self.overlap else []
        return [chunk for chunk in chunks if chunk]

    def _split(self, text: str, separators: tuple[str, ...]) -> list[str]:
        tokens = self.encoding.encode(text, disallowed_special=())
        if len(tokens) <= self.chunk_size:
            return [text] if text else []
        if not separators:
            stride = self.chunk_size - self.overlap
            return [
                self.encoding.decode(tokens[start : start + self.chunk_size])
                for start in range(0, len(tokens), stride)
            ]
        separator, *remaining = separators
        parts = text.split(separator)
        if len(parts) == 1:
            return self._split(text, tuple(remaining))
        result: list[str] = []
        for index, part in enumerate(parts):
            piece = part + (separator if index < len(parts) - 1 else "")
            result.extend(self._split(piece, tuple(remaining)))
        return result


class StructureAwareChunker:
    """Pack adjacent parsed blocks into token-bounded chunks while retaining source metadata."""

    def __init__(self, encoding: tiktoken.Encoding, *, chunk_size: int = 512, overlap: int = 64):
        if chunk_size < 1 or overlap < 0 or overlap >= chunk_size:
            raise ValueError("invalid chunk size or overlap")
        self.encoding, self.chunk_size, self.overlap = encoding, chunk_size, overlap

    def chunk(
        self, blocks: tuple[ParsedBlock, ...], *, document_id: str, generation: int
    ) -> list[DocumentChunk]:
        chunks: list[DocumentChunk] = []
        carry = ""
        carry_block: ParsedBlock | None = None
        ordinal = 0
        for block in blocks:
            if not block.text.strip():
                continue
            encoded = self.encoding.encode(block.text, disallowed_special=())
            offset = 0
            while offset < len(encoded):
                carry_tokens = len(self.encoding.encode(carry, disallowed_special=()))
                available = self.chunk_size - carry_tokens - (1 if carry else 0)
                if available < 1:
                    carry = ""
                    carry_block = None
                    available = self.chunk_size
                part = encoded[offset : offset + available]
                part_text = self.encoding.decode(part)
                combined = f"{carry}\n{part_text}".strip()
                if carry_block is None:
                    carry_block = block
                offset += len(part)
                if (
                    offset < len(encoded)
                    or len(self.encoding.encode(combined, disallowed_special=())) >= self.chunk_size
                ):
                    ordinal += 1
                    chunks.append(
                        self._make_chunk(
                            combined,
                            carry_block,
                            document_id,
                            generation,
                            ordinal,
                            0,
                            self.chunk_size,
                        )
                    )
                    tail = (
                        self.encoding.encode(combined, disallowed_special=())[-self.overlap :]
                        if self.overlap
                        else []
                    )
                    carry = self.encoding.decode(tail)
                    carry_block = block
                else:
                    carry = combined
        if carry.strip() and carry_block is not None:
            ordinal += 1
            count = len(self.encoding.encode(carry, disallowed_special=()))
            chunks.append(
                self._make_chunk(carry, carry_block, document_id, generation, ordinal, 0, count)
            )
        return chunks

    @staticmethod
    def _make_chunk(
        text: str,
        block: ParsedBlock,
        document_id: str,
        generation: int,
        ordinal: int,
        start: int,
        end: int,
    ) -> DocumentChunk:
        return DocumentChunk(
            f"{document_id}:g{generation}:c{ordinal}",
            ordinal,
            text,
            dict(block.location),
            block.heading_path,
            block.kind,
            start,
            end,
        )
