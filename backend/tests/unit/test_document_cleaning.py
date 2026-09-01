import asyncio
from io import BytesIO
import multiprocessing
import os
import struct
from types import SimpleNamespace
import zlib
from unittest.mock import AsyncMock, MagicMock, patch

from PIL import Image, ImageDraw, ImageFont
import pytest

from artifex.cleaning import (
    DocumentCleaningService,
    DocumentConversion,
    DocumentDecodingError,
    DocumentMarkdownConverter,
    JobPostingCleaner,
    MarkItDownConversionError,
    MarkItDownDocumentConverter,
    RapidOcrConversionError,
    RapidOcrDocumentConverter,
    RoutedDocumentConverter,
    UnsupportedDocumentTypeError,
)
from artifex.cleaning.rapidocr_document import (
    _RapidOcrPipeline,
    _ocr_result_to_markdown,
    _run_isolated_process,
)
from artifex.cleaning.resume import _build_segments


def _blocking_process(
    connection: object,
    started: object,
    release: object,
    child_pid: object,
) -> None:
    child_pid.value = os.getpid()
    started.set()
    release.wait()
    connection.send(("ok", "released"))
    connection.close()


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
    document_converter.convert.return_value = DocumentConversion(
        markdown="# 职位描述\n\n- Python\n- SQL",
        warning="markitdown_conversion",
    )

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
    document_converter.convert.return_value = DocumentConversion(
        markdown="岗位职责\nPython",
        warning="markitdown_conversion",
    )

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


def test_document_router_uses_rapidocr_for_pdf_and_images() -> None:
    markitdown = MagicMock()
    office_conversion = DocumentConversion("office", "markitdown_conversion")
    markitdown.convert = AsyncMock(return_value=office_conversion)
    rapidocr = MagicMock()
    ocr_conversion = DocumentConversion("ocr", "rapidocr_conversion")
    rapidocr.convert = AsyncMock(return_value=ocr_conversion)
    router = RoutedDocumentConverter(markitdown, rapidocr)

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

    assert (pdf_result, image_result, office_result) == (
        ocr_conversion,
        ocr_conversion,
        office_conversion,
    )


def test_rapidocr_converter_uses_markitdown_for_digital_pdf() -> None:
    converter = RapidOcrDocumentConverter()

    conversion = asyncio.run(
        converter.convert(
            content=_make_pdf("Senior Backend Engineer Python FastAPI PostgreSQL"),
            media_type="application/pdf",
            filename="resume.pdf",
        )
    )

    assert conversion.markdown == "Senior Backend Engineer Python FastAPI PostgreSQL"
    assert conversion.warning == "markitdown_conversion"


def test_rapidocr_converter_preserves_visual_line_boundaries() -> None:
    markdown = _ocr_result_to_markdown(
        SimpleNamespace(
            txts=("技能", "Python FastAPI"),
            boxes=(
                ((10, 10), (100, 10), (100, 30), (10, 30)),
                ((10, 50), (180, 50), (180, 70), (10, 70)),
            ),
        )
    )

    assert markdown == "技能\n\nPython FastAPI"


def test_rapidocr_layout_keeps_two_columns_in_column_reading_order() -> None:
    markdown = _ocr_result_to_markdown(
        SimpleNamespace(
            txts=("技能", "教育经历", "Python / FastAPI", "吉林大学 计算机科学"),
            boxes=(
                ((10, 10), (90, 10), (90, 30), (10, 30)),
                ((600, 10), (750, 10), (750, 30), (600, 30)),
                ((10, 50), (220, 50), (220, 70), (10, 70)),
                ((600, 50), (850, 50), (850, 70), (600, 70)),
            ),
        )
    )

    assert markdown == ("技能\n\nPython / FastAPI\n\n教育经历\n\n吉林大学 计算机科学")
    assert [segment.section for segment in _build_segments(markdown)] == [
        "skills",
        "skills",
        "education",
        "education",
    ]


def test_numbered_and_bilingual_headings_are_detected_as_sections() -> None:
    markdown = (
        "一、教育背景\n\n"
        "吉林大学 计算机科学\n\n"
        "2. 项目经历 Project Experience\n\n"
        "订单平台：使用 FastAPI 交付接口\n\n"
        "**工作经历**\n\n"
        "ARTIFEX 后端工程师"
    )

    assert [segment.section for segment in _build_segments(markdown)] == [
        "education",
        "education",
        "project_experience",
        "project_experience",
        "work_experience",
        "work_experience",
    ]


def test_colon_suffix_and_pipe_suffix_headings_are_detected() -> None:
    markdown = (
        "项目经历：\n\n订单平台\n\n工作经历 | Work Experience\n\nARTIFEX 后端工程师"
    )

    assert [segment.section for segment in _build_segments(markdown)] == [
        "project_experience",
        "project_experience",
        "work_experience",
        "work_experience",
    ]


def test_non_heading_paragraphs_do_not_switch_section() -> None:
    markdown = "技能\n\nPython\n\n熟悉各类工程实践与团队协作方法\n\n证书\n\nPMP"

    assert [segment.section for segment in _build_segments(markdown)] == [
        "skills",
        "skills",
        "skills",
        "certificate",
        "certificate",
    ]


def test_rapidocr_layout_keeps_right_aligned_dates_in_single_column_rows() -> None:
    markdown = _ocr_result_to_markdown(
        SimpleNamespace(
            txts=("工作经历", "ARTIFEX 后端工程师", "2024-2026", "FastAPI", "2023"),
            boxes=(
                ((10, 10), (110, 10), (110, 30), (10, 30)),
                ((10, 50), (500, 50), (500, 70), (10, 70)),
                ((700, 50), (800, 50), (800, 70), (700, 70)),
                ((10, 90), (500, 90), (500, 110), (10, 110)),
                ((700, 90), (800, 90), (800, 110), (700, 110)),
            ),
        )
    )

    assert markdown == ("工作经历\n\nARTIFEX 后端工程师 2024-2026\n\nFastAPI 2023")


def test_rapidocr_converter_rejects_pdf_over_page_limit() -> None:
    ocr_engine = MagicMock()
    pipeline = _RapidOcrPipeline(
        max_num_pages=2,
        max_pixels_per_page=25_000_000,
        pdf_render_scale=2.0,
        ocr_engine=ocr_engine,
    )
    document = MagicMock()
    document.__len__.return_value = 3

    with (
        patch(
            "artifex.cleaning.rapidocr_document.pdfium.PdfDocument",
            return_value=document,
        ),
        pytest.raises(RapidOcrConversionError, match="maximum is 2"),
    ):
        pipeline.convert(
            content=b"%PDF-three-pages",
            media_type="application/pdf",
            filename="resume.pdf",
        )

    document.close.assert_called_once_with()
    ocr_engine.assert_not_called()


def test_rapidocr_converter_only_ocrs_scanned_pages_in_hybrid_pdf() -> None:
    ocr_engine = MagicMock(
        return_value=SimpleNamespace(txts=("SCANNED PAGE",), boxes=None)
    )
    pipeline = _RapidOcrPipeline(
        max_num_pages=50,
        max_pixels_per_page=25_000_000,
        pdf_render_scale=2.0,
        ocr_engine=ocr_engine,
    )
    digital_text_page = MagicMock()
    digital_text_page.get_text_bounded.return_value = (
        "Digital resume page with sufficient embedded text"
    )
    # The digital branch now also reads the page box and its text rects so it can
    # report where each line sits; no rects means no geometry, which is allowed.
    digital_text_page.count_rects.return_value = 0
    digital_page = MagicMock()
    digital_page.get_textpage.return_value = digital_text_page
    digital_page.get_size.return_value = (100, 100)
    scanned_text_page = MagicMock()
    scanned_text_page.get_text_bounded.return_value = ""
    scanned_page = MagicMock()
    scanned_page.get_textpage.return_value = scanned_text_page
    scanned_page.get_size.return_value = (100, 100)
    scanned_page.render.return_value.to_pil.return_value = Image.new(
        "RGB", (100, 100), "white"
    )
    document = MagicMock()
    document.__len__.return_value = 2
    document.__getitem__.side_effect = (digital_page, scanned_page)

    with patch(
        "artifex.cleaning.rapidocr_document.pdfium.PdfDocument",
        return_value=document,
    ):
        markdown, used_ocr, layout_pages = pipeline._convert_pdf(b"%PDF-hybrid")

    assert markdown == (
        "Digital resume page with sufficient embedded text\n\nSCANNED PAGE"
    )
    assert used_ocr is True
    # This engine returns no boxes, so there is nothing to place on the page and
    # the converter reports no geometry rather than guessing one.
    assert layout_pages == []
    ocr_engine.assert_called_once()
    digital_page.render.assert_not_called()
    scanned_page.render.assert_called_once()


def test_isolated_process_timeout_terminates_running_child() -> None:
    context = multiprocessing.get_context("spawn")
    started = context.Event()
    release = context.Event()
    child_pid = context.Value("i", 0)

    async def run_timeout() -> None:
        with pytest.raises(TimeoutError):
            await _run_isolated_process(
                _blocking_process,
                (started, release, child_pid),
                timeout_seconds=2.0,
            )

    asyncio.run(run_timeout())

    assert started.is_set()
    assert child_pid.value > 0
    assert child_pid.value not in {
        child.pid for child in multiprocessing.active_children()
    }


def test_rapidocr_converter_maps_process_timeout_to_domain_error() -> None:
    converter = RapidOcrDocumentConverter(document_timeout_seconds=0.01)

    with pytest.raises(RapidOcrConversionError, match="configured timeout"):
        asyncio.run(
            converter.convert(
                content=_make_png("Python"),
                media_type="image/png",
                filename="resume.png",
            )
        )


def test_isolated_process_cancellation_terminates_running_child() -> None:
    context = multiprocessing.get_context("spawn")
    started = context.Event()
    release = context.Event()
    child_pid = context.Value("i", 0)

    async def run_cancellation() -> None:
        task = asyncio.create_task(
            _run_isolated_process(
                _blocking_process,
                (started, release, child_pid),
                timeout_seconds=30.0,
            )
        )
        assert await asyncio.to_thread(started.wait, 5.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run_cancellation())

    assert child_pid.value > 0
    assert child_pid.value not in {
        child.pid for child in multiprocessing.active_children()
    }


def test_rapidocr_converter_rejects_decompressed_image_over_pixel_limit() -> None:
    converter = RapidOcrDocumentConverter(max_pixels_per_page=25_000_000)

    with pytest.raises(RapidOcrConversionError, match="maximum is 25000000"):
        asyncio.run(
            converter.convert(
                content=_make_blank_grayscale_png(6000, 6000),
                media_type="image/png",
                filename="oversized.png",
            )
        )


def test_rapidocr_converter_rejects_pdf_render_over_pixel_limit() -> None:
    pipeline = _RapidOcrPipeline(
        max_num_pages=50,
        max_pixels_per_page=25_000_000,
        pdf_render_scale=2.0,
        ocr_engine=MagicMock(),
    )
    text_page = MagicMock()
    text_page.get_text_bounded.return_value = ""
    page = MagicMock()
    page.get_textpage.return_value = text_page
    page.get_size.return_value = (10_000, 10_000)
    document = MagicMock()
    document.__len__.return_value = 1
    document.__getitem__.return_value = page

    with (
        patch(
            "artifex.cleaning.rapidocr_document.pdfium.PdfDocument",
            return_value=document,
        ),
        pytest.raises(RapidOcrConversionError, match="maximum is 25000000"),
    ):
        pipeline._convert_pdf(b"%PDF-oversized-page")

    page.render.assert_not_called()


def test_rapidocr_extracts_text_from_real_png_without_network_models() -> None:
    with patch(
        "rapidocr.utils.download_file.requests.get",
        side_effect=AssertionError("RapidOCR attempted a model download"),
    ):
        pipeline = _RapidOcrPipeline(
            max_num_pages=50,
            max_pixels_per_page=25_000_000,
            pdf_render_scale=2.0,
        )
        conversion = pipeline.convert(
            content=_make_png("ARTIFEX BACKEND ENGINEER"),
            media_type="image/png",
            filename="resume.png",
        )

    assert "ARTIFEX" in conversion.markdown
    assert conversion.warning == "rapidocr_conversion"


def test_rapidocr_extracts_text_from_real_scanned_pdf() -> None:
    converter = RapidOcrDocumentConverter()

    conversion = asyncio.run(
        converter.convert(
            content=_make_scanned_pdf("ARTIFEX BACKEND ENGINEER"),
            media_type="application/pdf",
            filename="resume.pdf",
        )
    )

    assert "ARTIFEX" in conversion.markdown
    assert conversion.warning == "rapidocr_conversion"


def test_markitdown_extracts_text_from_real_pdf_bytes() -> None:
    converter = MarkItDownDocumentConverter()

    conversion = asyncio.run(
        converter.convert(
            content=_make_pdf("Senior Backend Engineer Python FastAPI PostgreSQL"),
            media_type="application/pdf",
            filename="resume.pdf",
        )
    )

    assert conversion == DocumentConversion(
        markdown="Senior Backend Engineer Python FastAPI PostgreSQL",
        warning="markitdown_conversion",
    )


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


def _make_png(text: str) -> bytes:
    image = Image.new("RGB", (1200, 240), "white")
    font = ImageFont.load_default(size=48)
    ImageDraw.Draw(image).text(
        (40, 70),
        text,
        fill="black",
        font=font,
        stroke_width=1,
    )
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _make_blank_grayscale_png(width: int, height: int) -> bytes:
    compressor = zlib.compressobj(level=9)
    compressed_rows: list[bytes] = []
    row = b"\x00" + b"\x00" * width
    for _ in range(height):
        chunk = compressor.compress(row)
        if chunk:
            compressed_rows.append(chunk)
    compressed_rows.append(compressor.flush())
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", b"".join(compressed_rows))
        + _png_chunk(b"IEND", b"")
    )


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    checksum = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return (
        struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", checksum)
    )


def _make_scanned_pdf(text: str) -> bytes:
    output = BytesIO()
    with Image.open(BytesIO(_make_png(text))) as image:
        image.convert("RGB").save(output, format="PDF")
    return output.getvalue()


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
