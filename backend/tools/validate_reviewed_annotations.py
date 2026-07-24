"""Revalidate a saved Label Studio export against production contracts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from artifex.evaluation.dataset_io import read_jsonl
from artifex.evaluation.dataset_quality import validate_annotation
from artifex.evaluation.label_studio import annotation_to_review


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="离线复验 Label Studio Annotation。")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    export_path = (
        args.input / "label_studio_export.json" if args.input.is_dir() else args.input
    )
    tasks = json.loads(export_path.read_text(encoding="utf-8"))
    records = {record.record_id: record for record in read_jsonl(args.dataset)}
    valid: list[str] = []
    invalid: list[str] = []
    for task in tasks:
        for annotation in task.get("annotations", []):
            try:
                submission, _ = annotation_to_review(task, annotation)
                record = records[submission.record_id]
                if submission.reviewed_annotation is not None:
                    field_codes = {
                        str(field["code"])
                        for field in record.field_catalog
                        if field.get("code")
                    }
                    _, report, _ = validate_annotation(
                        submission.reviewed_annotation,
                        cleaning_result=record.cleaning_result,
                        published_field_codes=field_codes,
                    )
                    if not report.schema_valid or not report.evidence_valid:
                        raise ValueError("; ".join(report.schema_errors))
                valid.append(submission.model_dump_json())
            except Exception as error:
                invalid.append(
                    json.dumps(
                        {
                            "task_id": task.get("id"),
                            "annotation_id": annotation.get("id"),
                            "error": str(error),
                        },
                        ensure_ascii=False,
                    )
                )
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "validated_reviews.jsonl").write_text(
        "\n".join(valid) + ("\n" if valid else ""), encoding="utf-8"
    )
    (args.output / "rework_queue.jsonl").write_text(
        "\n".join(invalid) + ("\n" if invalid else ""), encoding="utf-8"
    )
    print(f"review validation finished: valid={len(valid)} rework={len(invalid)}")


if __name__ == "__main__":
    main()
