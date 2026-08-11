from __future__ import annotations

import asyncio
from io import BytesIO
import mimetypes
from pathlib import PurePath

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
from docling.document_converter import (
    DocumentConverter,
    ImageFormatOption,
    PdfFormatOption,
)
from docling_core.types.io import DocumentStream

from artifex.cleaning.ocr_text import compact_ocr_markdown


class DoclingConversionError(RuntimeError):
    """Raised when Docling cannot produce usable OCR/document Markdown."""


class DoclingDocumentConverter:
    """Convert PDFs and images with Docling's local RapidOCR pipeline."""

    conversion_warning = "docling_conversion"

    def __init__(self) -> None:
        pipeline_options = PdfPipelineOptions(
            do_ocr=True,
            ocr_options=RapidOcrOptions(
                lang=["chinese", "english"],
                backend="onnxruntime",
            ),
        )
        format_options = {
            InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options),
            InputFormat.IMAGE: ImageFormatOption(pipeline_options=pipeline_options),
        }
        self._converter = DocumentConverter(
            allowed_formats=[InputFormat.PDF, InputFormat.IMAGE],
            format_options=format_options,
        )

    async def convert(
        self,
        *,
        content: bytes,
        media_type: str,
        filename: str | None,
    ) -> str:
        if not content:
            raise DoclingConversionError("Document content is empty")

        try:
            markdown = await asyncio.to_thread(
                self._convert_sync,
                content=content,
                media_type=media_type,
                filename=filename,
            )
        except DoclingConversionError:
            raise
        except Exception as error:
            raise DoclingConversionError(
                f"Docling failed to convert {media_type} document"
            ) from error

        if not markdown:
            raise DoclingConversionError("Docling returned an empty document")
        return markdown

    def _convert_sync(
        self,
        *,
        content: bytes,
        media_type: str,
        filename: str | None,
    ) -> str:
        extension = (
            PurePath(filename).suffix
            if filename is not None
            else mimetypes.guess_extension(media_type, strict=False)
        )
        result = self._converter.convert(
            DocumentStream(
                name=filename or f"document{extension or ''}",
                stream=BytesIO(content),
            )
        )
        return compact_ocr_markdown(result.document.export_to_markdown())


class RoutedDocumentConverter:
    """Keep MarkItDown for office files and route PDF/images to Docling."""

    def __init__(
        self,
        markitdown: object,
        docling: DoclingDocumentConverter,
    ) -> None:
        self._markitdown = markitdown
        self._docling = docling

    def warning_for(self, media_type: str) -> str:
        if media_type in {
            "application/pdf",
            "image/jpeg",
            "image/png",
            "image/tiff",
            "image/webp",
        }:
            return self._docling.conversion_warning
        return getattr(self._markitdown, "conversion_warning", "markitdown_conversion")

    async def convert(self, *, content: bytes, media_type: str, filename: str | None) -> str:
        converter = (
            self._docling
            if media_type in {
                "application/pdf",
                "image/jpeg",
                "image/png",
                "image/tiff",
                "image/webp",
            }
            else self._markitdown
        )
        return await converter.convert(
            content=content,
            media_type=media_type,
            filename=filename,
        )


__all__ = [
    "DoclingConversionError",
    "DoclingDocumentConverter",
    "RoutedDocumentConverter",
]
