"""Convert a directory of PDF resumes into an acceptance JSONL input set.

The converter reuses ARTIFEX's production resume document conversion and
cleaning path. It performs digital-text extraction or RapidOCR as selected by
the existing routed converter, then writes stable cleaned segments that can be
consumed by ``tools/run_xh202621_acceptance.py``.

This tool deliberately does not call an LLM and does not create
``expected/resume_expected.jsonl``. Gold annotations must be authored
independently after the input set is frozen.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
import json
from pathlib import Path
import sys
import time
from typing import Any

from artifex.cleaning import (
    MarkItDownDocumentConverter,
    RapidOcrDocumentConverter,
    ResumeCleaningService,
    RoutedDocumentConverter,
)


PDF_MEDIA_TYPE = "application/pdf"
DEFAULT_MAX_PAGES = 50
DEFAULT_MAX_PIXELS_PER_PAGE = 25_000_000
DEFAULT_TIMEOUT_SECONDS = 180.0
DEFAULT_PDF_RENDER_SCALE = 2.0


class ResumeCasePreparationError(RuntimeError):
    """Raised when the PDF directory cannot become a valid input set."""


@dataclass(frozen=True, slots=True)
class PreparedResumeCase:
    case: dict[str, Any]
    elapsed_seconds: float
    warning_count: int


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="将 PDF 简历批量转换为 resume_cases.jsonl 输入集。"
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        required=True,
        help="包含 PDF 简历的目录。默认只读取该目录的直接子文件。",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="输出 resume_cases.jsonl 路径；目标已存在时拒绝覆盖。",
    )
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="递归读取 input-dir 下的 PDF。",
    )
    parser.add_argument(
        "--privacy",
        default="authorized_real_data",
        help="写入每条记录的隐私标记，默认 authorized_real_data。",
    )
    parser.add_argument(
        "--dataset-split",
        default="acceptance",
        help="写入每条记录的数据集分组，默认 acceptance。",
    )
    parser.add_argument(
        "--max-pages", type=int, default=DEFAULT_MAX_PAGES,
        help=f"单份 PDF 最大页数，默认 {DEFAULT_MAX_PAGES}。",
    )
    parser.add_argument(
        "--max-pixels-per-page",
        type=int,
        default=DEFAULT_MAX_PIXELS_PER_PAGE,
        help=f"OCR 单页最大像素数，默认 {DEFAULT_MAX_PIXELS_PER_PAGE}。",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"单份 PDF 转换超时时间，默认 {DEFAULT_TIMEOUT_SECONDS:g} 秒。",
    )
    parser.add_argument(
        "--pdf-render-scale",
        type=float,
        default=DEFAULT_PDF_RENDER_SCALE,
        help=f"OCR PDF 渲染比例，默认 {DEFAULT_PDF_RENDER_SCALE:g}。",
    )
    return parser


def _pdf_files(input_dir: Path, recursive: bool) -> list[Path]:
    directory = input_dir.expanduser().resolve()
    if not directory.is_dir():
        raise ResumeCasePreparationError(f"输入目录不存在或不是目录: {directory}")
    iterator = directory.rglob("*") if recursive else directory.glob("*")
    files = sorted(
        path.resolve()
        for path in iterator
        if path.is_file() and path.suffix.casefold() == ".pdf"
    )
    if not files:
        raise ResumeCasePreparationError(f"输入目录中没有 PDF 文件: {directory}")
    return files


def _case_id(index: int) -> str:
    return f"resume_{index:03d}"


def _json_line(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n"


def _build_case(
    *,
    case_id: str,
    path: Path,
    cleaning: Any,
    privacy: str,
    dataset_split: str,
) -> dict[str, Any]:
    raw_text = "\n\n".join(segment.text for segment in cleaning.segments)
    segments = [
        {
            "segment_id": segment.segment_id,
            "text": segment.text,
            "section": segment.section,
            "position": segment.position,
            **({"box": segment.box.model_dump(mode="json")} if segment.box else {}),
        }
        for segment in cleaning.segments
    ]
    return {
        "as_of_date": time.strftime("%Y-%m-%d"),
        "case_id": case_id,
        "dataset_split": dataset_split,
        "file_name": path.name,
        "mime_type": PDF_MEDIA_TYPE,
        "privacy": privacy,
        "raw_text": raw_text,
        "raw_text_baseline": raw_text,
        "segments": segments,
        "cleaning": {
            "schema_version": cleaning.schema_version,
            "parser_version": cleaning.parser_version,
            "content_hash": cleaning.content_hash,
            "warnings": list(cleaning.warnings),
            "pages": [page.model_dump(mode="json") for page in cleaning.pages],
            "layout_source": cleaning.layout_source,
        },
    }


async def _prepare_one(
    *,
    index: int,
    path: Path,
    cleaner: ResumeCleaningService,
    privacy: str,
    dataset_split: str,
) -> PreparedResumeCase:
    started = time.perf_counter()
    try:
        cleaning = await cleaner.clean(
            content=path.read_bytes(),
            media_type=PDF_MEDIA_TYPE,
            filename=path.name,
        )
    except Exception as error:
        raise ResumeCasePreparationError(
            f"{path.name}: PDF 转换或简历清洗失败: {type(error).__name__}: {error}"
        ) from error
    case = _build_case(
        case_id=_case_id(index),
        path=path,
        cleaning=cleaning,
        privacy=privacy,
        dataset_split=dataset_split,
    )
    return PreparedResumeCase(
        case=case,
        elapsed_seconds=round(time.perf_counter() - started, 3),
        warning_count=len(cleaning.warnings),
    )


async def prepare_cases(args: argparse.Namespace) -> list[PreparedResumeCase]:
    files = _pdf_files(args.input_dir, args.recursive)
    output = args.output.expanduser().resolve()
    if output.exists():
        raise ResumeCasePreparationError(f"拒绝覆盖已有输出文件: {output}")
    if args.max_pages < 1:
        raise ResumeCasePreparationError("--max-pages 必须至少为 1")
    if args.max_pixels_per_page < 1:
        raise ResumeCasePreparationError("--max-pixels-per-page 必须至少为 1")
    if args.timeout_seconds <= 0:
        raise ResumeCasePreparationError("--timeout-seconds 必须大于 0")
    if args.pdf_render_scale <= 0:
        raise ResumeCasePreparationError("--pdf-render-scale 必须大于 0")

    converter = RoutedDocumentConverter(
        MarkItDownDocumentConverter(),
        RapidOcrDocumentConverter(
            max_num_pages=args.max_pages,
            max_pixels_per_page=args.max_pixels_per_page,
            document_timeout_seconds=args.timeout_seconds,
            pdf_render_scale=args.pdf_render_scale,
        ),
    )
    cleaner = ResumeCleaningService(converter)
    results: list[PreparedResumeCase] = []
    for index, path in enumerate(files, 1):
        result = await _prepare_one(
            index=index,
            path=path,
            cleaner=cleaner,
            privacy=args.privacy,
            dataset_split=args.dataset_split,
        )
        results.append(result)
        print(
            f"[{index}/{len(files)}] {path.name}: "
            f"{len(result.case['segments'])} segments, "
            f"{result.elapsed_seconds:g}s"
        )

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(_json_line(item.case) for item in results), encoding="utf-8")
    return results


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        results = asyncio.run(prepare_cases(args))
    except ResumeCasePreparationError as error:
        print(f"错误: {error}", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "output": str(args.output.expanduser().resolve()),
                "case_count": len(results),
                "warning_case_count": sum(item.warning_count > 0 for item in results),
                "total_elapsed_seconds": round(
                    sum(item.elapsed_seconds for item in results), 3
                ),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
