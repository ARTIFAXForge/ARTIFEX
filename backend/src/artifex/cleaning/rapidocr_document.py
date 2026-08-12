from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
import math
import multiprocessing
from multiprocessing.connection import Connection, wait
from statistics import median
from typing import Protocol

from PIL import Image, ImageSequence
import pypdfium2 as pdfium

from artifex.cleaning.conversion import DocumentConversion
from artifex.cleaning.markitdown_document import MarkItDownDocumentConverter
from artifex.cleaning.ocr_text import compact_ocr_markdown


_PDF_MEDIA_TYPE = "application/pdf"
_IMAGE_MEDIA_TYPES = {
    "image/jpeg",
    "image/png",
    "image/tiff",
    "image/webp",
}
_OCR_MEDIA_TYPES = {_PDF_MEDIA_TYPE, *_IMAGE_MEDIA_TYPES}
_MIN_DIGITAL_PDF_CHARACTERS = 20
_PROCESS_STOP_TIMEOUT_SECONDS = 1.0


class RapidOcrConversionError(RuntimeError):
    """Raised when the local OCR pipeline cannot produce usable text."""


class _OcrResult(Protocol):
    txts: tuple[str, ...] | None
    boxes: object


class _OcrEngine(Protocol):
    def __call__(self, image: object) -> _OcrResult: ...


@dataclass(frozen=True, slots=True)
class _ConversionRequest:
    content: bytes
    media_type: str
    filename: str | None
    max_num_pages: int
    max_pixels_per_page: int
    pdf_render_scale: float


@dataclass(frozen=True, slots=True)
class _TextBox:
    text: str
    left: float
    top: float
    right: float
    bottom: float

    @property
    def center_y(self) -> float:
        return (self.top + self.bottom) / 2

    @property
    def height(self) -> float:
        return self.bottom - self.top


@dataclass(frozen=True, slots=True)
class _ColumnLayout:
    before: tuple[_TextBox, ...]
    left: tuple[_TextBox, ...]
    right: tuple[_TextBox, ...]
    after: tuple[_TextBox, ...]


class RapidOcrDocumentConverter:
    """Convert PDFs and images in a killable local OCR subprocess."""

    conversion_warning = "rapidocr_conversion"

    def __init__(
        self,
        *,
        max_num_pages: int = 50,
        max_pixels_per_page: int = 25_000_000,
        document_timeout_seconds: float = 180.0,
        pdf_render_scale: float = 2.0,
    ) -> None:
        if max_num_pages < 1:
            raise ValueError("max_num_pages must be at least 1")
        if max_pixels_per_page < 1:
            raise ValueError("max_pixels_per_page must be at least 1")
        if document_timeout_seconds <= 0:
            raise ValueError("document_timeout_seconds must be greater than 0")
        if pdf_render_scale <= 0:
            raise ValueError("pdf_render_scale must be greater than 0")

        self._max_num_pages = max_num_pages
        self._max_pixels_per_page = max_pixels_per_page
        self._document_timeout_seconds = document_timeout_seconds
        self._pdf_render_scale = pdf_render_scale

    async def convert(
        self,
        *,
        content: bytes,
        media_type: str,
        filename: str | None,
    ) -> DocumentConversion:
        if not content:
            raise RapidOcrConversionError("Document content is empty")
        if media_type not in _OCR_MEDIA_TYPES:
            raise RapidOcrConversionError(
                f"RapidOCR does not support {media_type} documents"
            )

        request = _ConversionRequest(
            content=content,
            media_type=media_type,
            filename=filename,
            max_num_pages=self._max_num_pages,
            max_pixels_per_page=self._max_pixels_per_page,
            pdf_render_scale=self._pdf_render_scale,
        )
        try:
            response = await _run_isolated_process(
                _conversion_process_main,
                (request,),
                timeout_seconds=self._document_timeout_seconds,
            )
        except TimeoutError as error:
            raise RapidOcrConversionError(
                "OCR document conversion exceeded its configured timeout"
            ) from error
        except asyncio.CancelledError:
            raise
        except Exception as error:
            raise RapidOcrConversionError(
                f"RapidOCR failed to convert {media_type} document"
            ) from error

        if not isinstance(response, tuple) or len(response) != 2:
            raise RapidOcrConversionError("OCR subprocess returned an invalid response")
        status, payload = response
        if status == "error":
            raise RapidOcrConversionError(str(payload))
        if status != "ok" or not isinstance(payload, DocumentConversion):
            raise RapidOcrConversionError("OCR subprocess returned an invalid response")
        if not payload.markdown:
            raise RapidOcrConversionError("RapidOCR returned an empty document")
        return payload


class _RapidOcrPipeline:
    """Synchronous conversion core executed inside the isolated process."""

    def __init__(
        self,
        *,
        max_num_pages: int,
        max_pixels_per_page: int,
        pdf_render_scale: float,
        ocr_engine: _OcrEngine | None = None,
    ) -> None:
        self._max_num_pages = max_num_pages
        self._max_pixels_per_page = max_pixels_per_page
        self._pdf_render_scale = pdf_render_scale
        self._ocr_engine = ocr_engine

    def convert(
        self,
        *,
        content: bytes,
        media_type: str,
        filename: str | None,
    ) -> DocumentConversion:
        if media_type == _PDF_MEDIA_TYPE:
            if self._pdf_has_text_on_every_page(content):
                digital_markdown = self._extract_digital_pdf(
                    content=content,
                    filename=filename,
                )
                if _has_usable_digital_text(digital_markdown):
                    return DocumentConversion(
                        markdown=digital_markdown,
                        warning="markitdown_conversion",
                    )
            markdown, _ = self._convert_pdf(content)
        else:
            markdown = self._convert_image(content)

        if not markdown:
            raise RapidOcrConversionError("RapidOCR returned an empty document")
        return DocumentConversion(
            markdown=markdown,
            warning="rapidocr_conversion",
        )

    @staticmethod
    def _extract_digital_pdf(*, content: bytes, filename: str | None) -> str:
        try:
            return MarkItDownDocumentConverter._convert_sync(
                content=content,
                media_type=_PDF_MEDIA_TYPE,
                filename=filename,
            )
        except Exception:
            return ""

    def _convert_pdf(self, content: bytes) -> tuple[str, bool]:
        document = pdfium.PdfDocument(content)
        used_ocr = False
        try:
            page_count = len(document)
            self._validate_page_count(page_count)
            pages: list[str] = []
            for page_number in range(page_count):
                page = document[page_number]
                try:
                    page_text = self._extract_pdf_page_text(page)
                    if not _has_usable_digital_text(page_text):
                        width, height = page.get_size()
                        self._validate_pixel_count(
                            width * self._pdf_render_scale,
                            height * self._pdf_render_scale,
                            source=f"PDF page {page_number + 1}",
                        )
                        bitmap = page.render(scale=self._pdf_render_scale)
                        try:
                            page_text = self._ocr_image(bitmap.to_pil())
                            used_ocr = True
                        finally:
                            bitmap.close()
                finally:
                    page.close()
                if page_text:
                    pages.append(page_text)
            return compact_ocr_markdown("\n\n".join(pages)), used_ocr
        finally:
            document.close()

    def _pdf_has_text_on_every_page(self, content: bytes) -> bool:
        document = pdfium.PdfDocument(content)
        try:
            page_count = len(document)
            self._validate_page_count(page_count)
            for page_number in range(page_count):
                page = document[page_number]
                try:
                    if not _has_usable_digital_text(self._extract_pdf_page_text(page)):
                        return False
                finally:
                    page.close()
            return True
        finally:
            document.close()

    @staticmethod
    def _extract_pdf_page_text(page: object) -> str:
        text_page = page.get_textpage()
        try:
            return compact_ocr_markdown(text_page.get_text_bounded())
        finally:
            text_page.close()

    def _convert_image(self, content: bytes) -> str:
        with Image.open(BytesIO(content)) as image:
            frame_count = getattr(image, "n_frames", 1)
            self._validate_page_count(frame_count)
            pages: list[str] = []
            for frame_number, frame in enumerate(
                ImageSequence.Iterator(image), start=1
            ):
                self._validate_pixel_count(
                    frame.width,
                    frame.height,
                    source=f"image frame {frame_number}",
                )
                with frame.convert("RGB") as rgb_image:
                    page_text = self._ocr_image(rgb_image)
                if page_text:
                    pages.append(page_text)
        return compact_ocr_markdown("\n\n".join(pages))

    def _ocr_image(self, image: Image.Image) -> str:
        result = self._get_ocr_engine()(image)
        return _ocr_result_to_markdown(result)

    def _get_ocr_engine(self) -> _OcrEngine:
        if self._ocr_engine is None:
            from rapidocr import RapidOCR

            self._ocr_engine = RapidOCR()
        return self._ocr_engine

    def _validate_page_count(self, page_count: int) -> None:
        if page_count > self._max_num_pages:
            raise RapidOcrConversionError(
                f"Document has {page_count} pages; maximum is {self._max_num_pages}"
            )

    def _validate_pixel_count(
        self,
        width: float,
        height: float,
        *,
        source: str,
    ) -> None:
        if not math.isfinite(width) or not math.isfinite(height):
            raise RapidOcrConversionError(f"{source} has invalid dimensions")
        if width <= 0 or height <= 0:
            raise RapidOcrConversionError(f"{source} has invalid dimensions")
        pixels = math.ceil(width) * math.ceil(height)
        if pixels > self._max_pixels_per_page:
            raise RapidOcrConversionError(
                f"{source} has {pixels} pixels; maximum is {self._max_pixels_per_page}"
            )


class RoutedDocumentConverter:
    """Keep MarkItDown for office files and route PDF/images to local OCR."""

    def __init__(
        self,
        markitdown: object,
        rapidocr: RapidOcrDocumentConverter,
    ) -> None:
        self._markitdown = markitdown
        self._rapidocr = rapidocr

    async def convert(
        self,
        *,
        content: bytes,
        media_type: str,
        filename: str | None,
    ) -> DocumentConversion:
        converter = (
            self._rapidocr if media_type in _OCR_MEDIA_TYPES else self._markitdown
        )
        return await converter.convert(
            content=content,
            media_type=media_type,
            filename=filename,
        )


async def _run_isolated_process(
    target: Callable[..., None],
    args: tuple[object, ...],
    *,
    timeout_seconds: float,
) -> object:
    context = multiprocessing.get_context("spawn")
    receive_connection, send_connection = context.Pipe(duplex=False)
    process = context.Process(
        target=target,
        args=(send_connection, *args),
        daemon=True,
    )
    try:
        process.start()
    except Exception:
        receive_connection.close()
        send_connection.close()
        raise
    send_connection.close()

    try:
        async with asyncio.timeout(timeout_seconds):
            ready = await asyncio.to_thread(
                wait,
                (receive_connection, process.sentinel),
            )
            if receive_connection not in ready:
                raise RuntimeError(
                    f"OCR subprocess exited with code {process.exitcode}"
                )
            response = await asyncio.to_thread(receive_connection.recv)
            await asyncio.to_thread(process.join)
            return response
    finally:
        _stop_process(process)
        receive_connection.close()


def _stop_process(process: multiprocessing.Process) -> None:
    if process.is_alive():
        process.terminate()
    process.join(_PROCESS_STOP_TIMEOUT_SECONDS)
    if process.is_alive():
        process.kill()
        process.join(_PROCESS_STOP_TIMEOUT_SECONDS)
    if not process.is_alive():
        process.close()


def _conversion_process_main(
    connection: Connection,
    request: _ConversionRequest,
) -> None:
    try:
        pipeline = _RapidOcrPipeline(
            max_num_pages=request.max_num_pages,
            max_pixels_per_page=request.max_pixels_per_page,
            pdf_render_scale=request.pdf_render_scale,
        )
        conversion = pipeline.convert(
            content=request.content,
            media_type=request.media_type,
            filename=request.filename,
        )
        connection.send(("ok", conversion))
    except Exception as error:
        connection.send(("error", str(error) or type(error).__name__))
    finally:
        connection.close()


def _has_usable_digital_text(value: str) -> bool:
    return (
        sum(character.isalnum() for character in value) >= _MIN_DIGITAL_PDF_CHARACTERS
    )


def _ocr_result_to_markdown(result: _OcrResult) -> str:
    texts = tuple(text.strip() for text in (result.txts or ()) if text.strip())
    if not texts:
        return ""

    boxes = getattr(result, "boxes", None)
    if boxes is None or len(boxes) != len(texts):
        return "\n\n".join(texts)

    text_boxes: list[_TextBox] = []
    for text, box in zip(texts, boxes, strict=True):
        points = tuple(box)
        if not points:
            return "\n\n".join(texts)
        x_values = tuple(float(point[0]) for point in points)
        y_values = tuple(float(point[1]) for point in points)
        text_boxes.append(
            _TextBox(
                text=text,
                left=min(x_values),
                top=min(y_values),
                right=max(x_values),
                bottom=max(y_values),
            )
        )

    column_layout = _detect_two_column_layout(text_boxes)
    if column_layout is None:
        ordered_groups = (tuple(text_boxes),)
    else:
        ordered_groups = (
            column_layout.before,
            column_layout.left,
            column_layout.right,
            column_layout.after,
        )

    lines = [line for group in ordered_groups for line in _boxes_to_lines(group)]
    return "\n\n".join(lines)


def _detect_two_column_layout(
    text_boxes: list[_TextBox],
) -> _ColumnLayout | None:
    if len(text_boxes) < 4:
        return None

    typical_height = _typical_box_height(text_boxes)
    page_left = min(box.left for box in text_boxes)
    page_right = max(box.right for box in text_boxes)
    page_width = page_right - page_left
    minimum_gutter = max(typical_height * 4, page_width * 0.1)
    minimum_column_width = max(typical_height * 3, page_width * 0.15)
    left_positions = sorted({box.left for box in text_boxes})
    candidates = sorted(
        zip(left_positions, left_positions[1:], strict=False),
        key=lambda pair: pair[1] - pair[0],
        reverse=True,
    )

    for left_anchor, right_anchor in candidates:
        if right_anchor - left_anchor < minimum_gutter:
            break
        right_column = tuple(box for box in text_boxes if box.left >= right_anchor)
        possible_left = tuple(box for box in text_boxes if box.left <= left_anchor)
        if len(right_column) < 2 or len(possible_left) < 2:
            continue

        left_column = tuple(
            box
            for box in possible_left
            if box.right <= right_anchor - minimum_gutter * 0.25
        )
        column_boxes = {*left_column, *right_column}
        spanning = tuple(box for box in text_boxes if box not in column_boxes)
        if len(left_column) < 2:
            continue

        actual_gutter = min(box.left for box in right_column) - max(
            box.right for box in left_column
        )
        if actual_gutter < minimum_gutter:
            continue
        if _box_span_width(left_column) < minimum_column_width:
            continue
        if _box_span_width(right_column) < minimum_column_width:
            continue
        if len(_group_rows(left_column)) < 2 or len(_group_rows(right_column)) < 2:
            continue
        if _vertical_overlap_ratio(left_column, right_column) < 0.25:
            continue

        columns_top = min(
            min(box.top for box in left_column),
            min(box.top for box in right_column),
        )
        columns_bottom = max(
            max(box.bottom for box in left_column),
            max(box.bottom for box in right_column),
        )
        if any(columns_top <= box.center_y <= columns_bottom for box in spanning):
            continue
        before = tuple(box for box in spanning if box.center_y < columns_top)
        after = tuple(box for box in spanning if box.center_y > columns_bottom)
        return _ColumnLayout(
            before=before,
            left=left_column,
            right=right_column,
            after=after,
        )
    return None


def _boxes_to_lines(text_boxes: tuple[_TextBox, ...]) -> list[str]:
    return [
        " ".join(item.text for item in sorted(row, key=lambda item: item.left))
        for row in _group_rows(text_boxes)
    ]


def _group_rows(
    text_boxes: tuple[_TextBox, ...] | list[_TextBox],
) -> list[list[_TextBox]]:
    if not text_boxes:
        return []
    row_tolerance = max(2.0, _typical_box_height(text_boxes) * 0.5)
    rows: list[list[_TextBox]] = []
    for text_box in sorted(text_boxes, key=lambda item: (item.center_y, item.left)):
        if not rows:
            rows.append([text_box])
            continue
        row_center = median(item.center_y for item in rows[-1])
        if abs(text_box.center_y - row_center) <= row_tolerance:
            rows[-1].append(text_box)
        else:
            rows.append([text_box])
    return rows


def _typical_box_height(text_boxes: tuple[_TextBox, ...] | list[_TextBox]) -> float:
    positive_heights = [box.height for box in text_boxes if box.height > 0]
    return median(positive_heights) if positive_heights else 1.0


def _box_span_width(text_boxes: tuple[_TextBox, ...]) -> float:
    return max(box.right for box in text_boxes) - min(box.left for box in text_boxes)


def _vertical_overlap_ratio(
    left_column: tuple[_TextBox, ...],
    right_column: tuple[_TextBox, ...],
) -> float:
    left_top = min(box.top for box in left_column)
    left_bottom = max(box.bottom for box in left_column)
    right_top = min(box.top for box in right_column)
    right_bottom = max(box.bottom for box in right_column)
    overlap = max(0.0, min(left_bottom, right_bottom) - max(left_top, right_top))
    shorter_height = min(left_bottom - left_top, right_bottom - right_top)
    return overlap / shorter_height if shorter_height > 0 else 0.0


__all__ = [
    "RapidOcrConversionError",
    "RapidOcrDocumentConverter",
    "RoutedDocumentConverter",
]
