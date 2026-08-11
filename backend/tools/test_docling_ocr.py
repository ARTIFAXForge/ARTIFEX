"""Run a local Docling OCR smoke test for image and PDF inputs.

Examples:
    uv run python tools/test_docling_ocr.py \
        --input D:/samples/resume.png D:/samples/scanned-resume.pdf

The converted Markdown text is written as UTF-8 ``.txt`` files under
``runtime/docling-ocr-tests`` by default.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
import mimetypes
from pathlib import Path
import sys
import time

from artifex.cleaning import DoclingDocumentConverter


SUPPORTED_MEDIA_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/tiff",
    "image/webp",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert image/PDF files through the ARTIFEX Docling OCR adapter."
    )
    parser.add_argument(
        "--input",
        nargs="+",
        required=True,
        type=Path,
        help="One or more PDF/image files to process.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("runtime/docling-ocr-tests"),
        help="Directory for UTF-8 text outputs.",
    )
    return parser.parse_args()


def resolve_media_type(path: Path) -> str:
    media_type, _ = mimetypes.guess_type(path.name, strict=False)
    if media_type not in SUPPORTED_MEDIA_TYPES:
        supported = ", ".join(sorted(SUPPORTED_MEDIA_TYPES))
        raise ValueError(
            f"Unsupported input type for {path.name!r}: {media_type!r}. "
            f"Supported types: {supported}"
        )
    return media_type


def output_path(input_path: Path, output_dir: Path) -> Path:
    safe_stem = input_path.stem.replace(" ", "_")
    return output_dir / f"{safe_stem}.docling.txt"


async def convert_one(
    converter: DoclingDocumentConverter,
    input_path: Path,
    output_dir: Path,
) -> tuple[Path, int, float]:
    if not input_path.is_file():
        raise FileNotFoundError(input_path)

    media_type = resolve_media_type(input_path)
    started = time.perf_counter()
    markdown = await converter.convert(
        content=input_path.read_bytes(),
        media_type=media_type,
        filename=input_path.name,
    )
    elapsed = time.perf_counter() - started

    target = output_path(input_path, output_dir)
    target.write_text(markdown + "\n", encoding="utf-8")
    return target, len(markdown), elapsed


async def run(inputs: Sequence[Path], output_dir: Path) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)
    converter = DoclingDocumentConverter()
    failures = 0

    print(f"Output directory: {output_dir.resolve()}")
    print("Note: the first run may download Docling layout/OCR models.")

    for input_path in inputs:
        print(f"\n[START] {input_path}")
        try:
            target, character_count, elapsed = await convert_one(
                converter,
                input_path,
                output_dir,
            )
        except Exception as error:
            failures += 1
            print(f"[FAIL] {type(error).__name__}: {error}")
            continue

        print(f"[OK]   output={target}")
        print(f"       characters={character_count}, elapsed={elapsed:.2f}s")
        print("       preview:")
        preview = target.read_text(encoding="utf-8").strip().splitlines()[:5]
        for line in preview:
            print(f"         {line}")

    print(
        f"\nFinished at {datetime.now(UTC).isoformat()} | "
        f"total={len(inputs)}, failures={failures}"
    )
    return 1 if failures else 0


def main() -> int:
    args = parse_args()
    return asyncio.run(run(args.input, args.output_dir))


if __name__ == "__main__":
    sys.exit(main())
