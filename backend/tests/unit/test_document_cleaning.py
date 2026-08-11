import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.cleaning import (
    DocumentCleaningService,
    DocumentDecodingError,
    DocumentMarkdownConverter,
    JobPostingCleaner,
    MarkItDownConversionError,
    MarkItDownDocumentConverter,
    RoutedDocumentConverter,
    UnsupportedDocumentTypeError,
)


def make_service() -> tuple[DocumentCleaningService, MagicMock]:
    document_converter = MagicMock(spec=DocumentMarkdownConverter)
    document_converter.convert = AsyncMock()
    return DocumentCleaningService(
        JobPostingCleaner(), document_converter
    ), document_converter


def test_plain_text_document_is_cleaned_without_document_conversion() -> None:
    service, document_converter = make_service()

    result = asyncio.run(
        service.clean(
            title="AI Engineer",
            content="职责\nPython   开发".encode(),
            filename="job.txt",
        )
    )

    assert result.normalized_text == "职责\nPython 开发"
    assert result.warnings == ()
    document_converter.convert.assert_not_awaited()


def test_html_document_is_converted_locally() -> None:
    service, document_converter = make_service()

    result = asyncio.run(
        service.clean(
            title="AI Engineer",
            content=b"<ul><li>Python</li><li>SQL</li></ul>",
            content_type="text/html; charset=utf-8",
        )
    )

    assert result.normalized_text == "- Python\n- SQL"
    assert result.warnings == ("html_markup_removed",)
    document_converter.convert.assert_not_awaited()


def test_pdf_document_uses_markitdown_converter() -> None:
    service, document_converter = make_service()
    document_converter.convert.return_value = "# 职位描述\n\n- Python\n- SQL"

    result = asyncio.run(
        service.clean(
            title="AI Engineer",
            content=b"%PDF-test",
            filename="job.pdf",
        )
    )

    document_converter.convert.assert_awaited_once_with(
        content=b"%PDF-test",
        media_type="application/pdf",
        filename="job.pdf",
    )
    assert result.normalized_text == "# 职位描述\n- Python\n- SQL"
    assert result.warnings == ("markitdown_conversion",)


def test_docx_media_type_can_be_inferred_from_filename() -> None:
    service, document_converter = make_service()
    document_converter.convert.return_value = "岗位职责\nPython"

    asyncio.run(
        service.clean(
            title="Backend Engineer",
            content=b"docx-content",
            filename="job.docx",
        )
    )

    document_converter.convert.assert_awaited_once_with(
        content=b"docx-content",
        media_type=(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
        filename="job.docx",
    )


def test_unknown_document_type_is_rejected() -> None:
    service, document_converter = make_service()

    with pytest.raises(UnsupportedDocumentTypeError):
        asyncio.run(
            service.clean(
                title="AI Engineer",
                content=b"archive",
                filename="job.zip",
            )
        )

    document_converter.convert.assert_not_awaited()


def test_image_converter_errors_are_propagated() -> None:
    service, document_converter = make_service()
    document_converter.convert.side_effect = UnsupportedDocumentTypeError

    with pytest.raises(UnsupportedDocumentTypeError):
        asyncio.run(
            service.clean(
                title="视觉设计师",
                content=b"png-content",
                filename="resume.png",
            )
        )

    document_converter.convert.assert_awaited_once()


def test_invalid_utf8_text_is_rejected() -> None:
    service, document_converter = make_service()

    with pytest.raises(DocumentDecodingError):
        asyncio.run(
            service.clean(
                title="AI Engineer",
                content=b"\xff\xfe",
                content_type="text/plain",
            )
        )

    document_converter.convert.assert_not_awaited()


def test_document_router_uses_docling_for_pdf_and_images() -> None:
    markitdown = MagicMock()
    markitdown.conversion_warning = "markitdown_conversion"
    markitdown.convert = AsyncMock(return_value="office")
    docling = MagicMock()
    docling.conversion_warning = "docling_conversion"
    docling.convert = AsyncMock(return_value="ocr")
    router = RoutedDocumentConverter(markitdown, docling)

    pdf_result = asyncio.run(
        router.convert(
            content=b"pdf",
            media_type="application/pdf",
            filename="scan.pdf",
        )
    )
    image_result = asyncio.run(
        router.convert(
            content=b"image",
            media_type="image/png",
            filename="resume.png",
        )
    )
    office_result = asyncio.run(
        router.convert(
            content=b"docx",
            media_type=(
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            ),
            filename="resume.docx",
        )
    )

    assert (pdf_result, image_result, office_result) == ("ocr", "ocr", "office")
    assert router.warning_for("application/pdf") == "docling_conversion"
    assert router.warning_for("image/png") == "docling_conversion"
    assert (
        router.warning_for(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        == "markitdown_conversion"
    )


def test_markitdown_extracts_text_from_real_pdf_bytes() -> None:
    converter = MarkItDownDocumentConverter()

    markdown = asyncio.run(
        converter.convert(
            content=_make_pdf("Senior Backend Engineer Python FastAPI PostgreSQL"),
            media_type="application/pdf",
            filename="resume.pdf",
        )
    )

    assert markdown == "Senior Backend Engineer Python FastAPI PostgreSQL"


def test_markitdown_rejects_empty_document() -> None:
    converter = MarkItDownDocumentConverter()

    with pytest.raises(MarkItDownConversionError):
        asyncio.run(
            converter.convert(
                content=b"",
                media_type="application/pdf",
                filename="resume.pdf",
            )
        )


def _make_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode()
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        (
            b"<< /Length "
            + str(len(stream)).encode()
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        ),
    )
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode())
        output.extend(obj)
        output.extend(b"\nendobj\n")

    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode()
    )
    return bytes(output)
