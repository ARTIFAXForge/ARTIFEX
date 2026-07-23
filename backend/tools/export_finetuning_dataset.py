"""Export reviewed ARTIFEX extraction annotations as messages JSONL."""

from __future__ import annotations

import argparse
from pathlib import Path

from artifex.evaluation import export_finetuning_dataset
from artifex.evaluation.dataset_io import fingerprint_file, read_jsonl


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="导出 JD 小模型微调 messages JSONL。")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dataset-version", required=True)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_path = args.input
    if input_path.is_dir():
        reviewed = input_path / "reviewed_records.jsonl"
        input_path = (
            reviewed
            if reviewed.exists()
            else input_path / "classified_records.jsonl"
        )
    manifest = export_finetuning_dataset(
        read_jsonl(input_path),
        args.output,
        dataset_version=args.dataset_version,
        random_seed=args.seed,
        input_fingerprints={str(input_path): fingerprint_file(input_path)},
    )
    print("finetuning export finished:", manifest["counts"])


if __name__ == "__main__":
    main()
