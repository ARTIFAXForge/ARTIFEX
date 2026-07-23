"""Classify validated extraction records into review and Silver candidates."""

from __future__ import annotations

import argparse
from pathlib import Path

from artifex.evaluation import classification_counts, classify_records
from artifex.evaluation.dataset_io import read_jsonl, write_json, write_jsonl


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="分类 JD 抽取数据集候选集合。")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--gold-candidates", type=int, default=1000)
    parser.add_argument("--dev-candidates", type=int, default=400)
    parser.add_argument("--test-candidates", type=int, default=600)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--near-duplicate-threshold", type=float, default=0.82)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_path = (
        args.input / "records.jsonl" if args.input.is_dir() else args.input
    )
    output_dir = args.output or input_path.parent
    records = classify_records(
        read_jsonl(input_path),
        gold_candidates=args.gold_candidates,
        dev_candidates=args.dev_candidates,
        test_candidates=args.test_candidates,
        seed=args.seed,
        near_duplicate_threshold=args.near_duplicate_threshold,
    )
    write_jsonl(output_dir / "classified_records.jsonl", records)
    counts = classification_counts(records)
    write_json(output_dir / "classification_counts.json", counts)
    print("classification finished:", counts)


if __name__ == "__main__":
    main()
