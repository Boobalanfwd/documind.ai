from io import BytesIO
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from openpyxl import Workbook

from documind.application.documents import (
    CSVParser,
    DocumentError,
    DocumentStatus,
    ParsedBlock,
    ParserRegistry,
    PlainTextParser,
    RecursiveTextChunker,
    StructureAwareChunker,
    XLSXParser,
    validate_declared_media_type,
    validate_upload,
)


class CharacterEncoding:
    def encode(self, text: str, disallowed_special: tuple[str, ...] = ()) -> list[int]:
        del disallowed_special
        return list(text.encode("utf-8"))

    def decode(self, tokens: list[int]) -> str:
        return bytes(tokens).decode("utf-8")


def test_upload_validation_checks_extension_signature_size_and_checksum() -> None:
    content = b"Hello, DocuMind\n"
    upload = validate_upload(content, "notes.txt", max_bytes=100)
    assert upload.extension == ".txt"
    assert upload.media_type == "text/plain"
    assert len(upload.sha256) == 64
    with pytest.raises(DocumentError, match="unsupported_file_type"):
        validate_upload(content, "notes.exe", max_bytes=100)
    with pytest.raises(DocumentError, match="file_signature_mismatch"):
        validate_upload(b"\xff\x00", "notes.txt", max_bytes=100)
    with pytest.raises(DocumentError, match="file_size_limit"):
        validate_upload(content, "notes.txt", max_bytes=2)
    validate_declared_media_type(".txt", "text/plain; charset=utf-8")
    with pytest.raises(DocumentError, match="declared_media_type_mismatch"):
        validate_declared_media_type(".txt", "application/pdf")


def test_plain_text_and_markdown_preserve_line_and_heading_metadata() -> None:
    parsed = PlainTextParser().parse(
        b"# Policy\n\nSubmit an expense report within 30 days.\n", "guide.md"
    )
    assert parsed.parser == "plain_text"
    assert parsed.blocks[0].kind == "heading"
    assert parsed.blocks[1].heading_path == ("Policy",)
    assert parsed.blocks[1].location["line"] == 3


def test_csv_parser_preserves_rows_and_enforces_bounds() -> None:
    parser = CSVParser(max_rows=2, max_columns=2)
    document = parser.parse(b"name,days\nExpenses,30\n", "table.csv")
    assert document.blocks[1].location == {"row": 2}
    with pytest.raises(DocumentError, match="parser_resource_limit"):
        parser.parse(b"a,b,c\n1,2,3", "large.csv")


def test_xlsx_signature_requires_workbook_part() -> None:
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("xl/workbook.xml", "<workbook/>")
    upload = validate_upload(buffer.getvalue(), "book.xlsx", max_bytes=1000)
    assert upload.extension == ".xlsx"
    with pytest.raises(DocumentError, match="file_signature_mismatch"):
        validate_upload(b"not-a-zip", "book.xlsx", max_bytes=1000)


def test_office_zip_expansion_ratio_is_bounded() -> None:
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("xl/workbook.xml", "A" * 100_000)
    with pytest.raises(DocumentError, match="file_signature_mismatch"):
        validate_upload(buffer.getvalue(), "book.xlsx", max_bytes=200_000)


def test_xlsx_parser_keeps_sheet_and_row_locations() -> None:
    buffer = BytesIO()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Expenses"
    sheet.append(["Category", "Days"])
    sheet.append(["Travel", 30])
    workbook.save(buffer)
    workbook.close()

    parsed = XLSXParser().parse(buffer.getvalue(), "expenses.xlsx")
    assert parsed.blocks[1].text == "Travel | 30"
    assert parsed.blocks[1].location == {"sheet": "Expenses", "row": 2}


def test_registry_rejects_unconfigured_and_binary_formats() -> None:
    registry = ParserRegistry(parsers=(PlainTextParser(),))
    with pytest.raises(DocumentError, match="unsupported_file_type"):
        registry.parse(b"x", "file.pdf")


def test_structure_chunking_is_deterministic_and_keeps_locations_and_overlap() -> None:
    encoding = CharacterEncoding()
    chunker = StructureAwareChunker(encoding, chunk_size=16, overlap=3)
    blocks = (
        ParsedBlock(
            "The policy allows reimbursement for travel meals. " * 8,
            "paragraph",
            {"page_number": 7},
            ("Travel", "Meals"),
        ),
    )
    first = chunker.chunk(blocks, document_id="doc-1", generation=2)
    second = chunker.chunk(blocks, document_id="doc-1", generation=2)
    assert first == second
    assert len(first) > 1
    assert first[0].location == {"page_number": 7}
    assert first[0].heading_path == ("Travel", "Meals")
    assert first[0].chunk_id == "doc-1:g2:c1"
    assert len(encoding.encode(first[0].text, disallowed_special=())) <= 16


def test_recursive_chunker_prefers_natural_boundaries_with_token_limit() -> None:
    encoding = CharacterEncoding()
    chunker = RecursiveTextChunker(encoding, chunk_size=24, overlap=4)
    chunks = chunker.chunk("First paragraph ends here.\n\nSecond paragraph ends here.")
    assert len(chunks) >= 2
    assert all(len(encoding.encode(chunk)) <= 24 for chunk in chunks)


def test_status_values_are_stable_for_persistence() -> None:
    assert [status.value for status in DocumentStatus] == [
        "UPLOADED",
        "QUEUED",
        "EXTRACTING",
        "CHUNKING",
        "EMBEDDING",
        "INDEXING",
        "INDEXED",
        "FAILED",
        "DELETING",
    ]
    assert uuid4()


def test_text_pdf_works_without_optional_docling() -> None:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 200 Td (Upload regression test) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    parsed = ParserRegistry().parse(output.getvalue(), "test.pdf")
    assert parsed.parser == "pypdf"
    assert parsed.blocks[0].text == "Upload regression test"
    assert parsed.blocks[0].location == {"page_number": 1}
