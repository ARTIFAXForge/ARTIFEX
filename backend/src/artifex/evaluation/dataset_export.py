from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
import json
from pathlib import Path
import subprocess
from typing import Any

from artifex.llm.prompts import (
    JOB_POSTING_EXTRACTION_INSTRUCTIONS,
    JOB_POSTING_EXTRACTION_PROMPT_VERSION,
    render_job_posting_extraction_prompt,
)

from .dataset_classification import assert_split_isolation
from .dataset_io import write_json
from .dataset_models import (
    DatasetExtractionStatus,
    DatasetRecord,
    DatasetReviewStatus,
    DatasetType,
)
from .dataset_quality import validate_annotation
from .label_studio.config import LABEL_STUDIO_VERSION


_OUTPUT_NAMES = {
    DatasetType.GOLD: "train_gold.jsonl",
    DatasetType.SILVER_A: "train_silver_a.jsonl",
    DatasetType.SILVER_B: "train_silver_b.jsonl",
    DatasetType.DEV: "dev.jsonl",
    DatasetType.TEST: "test.jsonl",
}


def export_finetuning_dataset(
    records: list[DatasetRecord],
    output_dir: Path,
    *,
    dataset_version: str,
    random_seed: int,
    input_fingerprints: dict[str, str] | None = None,
    label_studio_project_ids: dict[str, int] | None = None,
) -> dict[str, Any]:
    assert_split_isolation(records)
    output_dir.mkdir(parents=True, exist_ok=True)
    lines_by_name: dict[str, list[str]] = {
        file_name: [] for file_name in _OUTPUT_NAMES.values()
    }
    exported_ids: dict[str, set[str]] = {
        "train": set(), "dev": set(), "test": set()
    }
    exported_clusters: dict[str, set[str]] = {
        "train": set(), "dev": set(), "test": set()
    }

    source_models: set[str] = set()
    schema_versions: set[str] = set()
    prompt_versions: set[str] = set()
    for record in sorted(records, key=lambda item: item.record_id):
        file_name = _OUTPUT_NAMES.get(record.dataset_type)
        if file_name is None:
            continue
        if record.prompt_version != JOB_POSTING_EXTRACTION_PROMPT_VERSION:
            raise ValueError(
                "记录 Prompt 版本与当前导出模板不一致: "
                f"{record.record_id} ({record.prompt_version!r} != "
                f"{JOB_POSTING_EXTRACTION_PROMPT_VERSION!r})"
            )
        annotation = _export_annotation(record)
        field_codes = {
            str(field["code"])
            for field in record.field_catalog
            if field.get("code")
        }
        result, validation, _ = validate_annotation(
            annotation,
            cleaning_result=record.cleaning_result,
            published_field_codes=field_codes,
        )
        if result is None or not validation.schema_valid or not validation.evidence_valid:
            raise ValueError(f"导出记录未通过生产契约校验: {record.record_id}")

        split = _split(record.dataset_type)
        if record.record_id in exported_ids[split]:
            raise ValueError(f"导出集合中 record_id 重复: {record.record_id}")
        exported_ids[split].add(record.record_id)
        if record.near_duplicate_cluster:
            exported_clusters[split].add(record.near_duplicate_cluster)

        prompt_payload = _prompt_payload(
            record,
            schema_version=result.schema_version,
        )
        value = {
            "messages": [
                {
                    "role": "system",
                    "content": JOB_POSTING_EXTRACTION_INSTRUCTIONS,
                },
                {
                    "role": "user",
                    "content": render_job_posting_extraction_prompt(prompt_payload),
                },
                {
                    "role": "assistant",
                    "content": result.model_dump_json(),
                },
            ],
            "metadata": {
                "record_id": record.record_id,
                "dataset_type": str(record.dataset_type),
                "schema_version": result.schema_version,
                "prompt_version": JOB_POSTING_EXTRACTION_PROMPT_VERSION,
                "source_model": record.model_name,
                "raw_job_id": record.raw_job_id,
                "near_duplicate_cluster": record.near_duplicate_cluster,
            },
        }
        lines_by_name[file_name].append(
            json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        )
        if record.model_name:
            source_models.add(record.model_name)
        schema_versions.add(result.schema_version)
        prompt_versions.add(JOB_POSTING_EXTRACTION_PROMPT_VERSION)

    _assert_disjoint(exported_ids, "record_id")
    _assert_disjoint(exported_clusters, "near_duplicate_cluster")
    for file_name, lines in lines_by_name.items():
        _atomic_text(
            output_dir / file_name,
            "\n".join(lines) + ("\n" if lines else ""),
        )

    review_records = [
        record
        for record in records
        if record.dataset_type in {
            DatasetType.TEST_CANDIDATE,
            DatasetType.DEV_CANDIDATE,
            DatasetType.GOLD_CANDIDATE,
            DatasetType.SILVER_C,
            DatasetType.SILVER_B,
        }
        and record.review.review_status == DatasetReviewStatus.UNREVIEWED
    ]
    review_records.sort(key=_review_priority)
    _atomic_text(
        output_dir / "review_queue.jsonl",
        "\n".join(record.model_dump_json() for record in review_records)
        + ("\n" if review_records else ""),
    )
    invalid_records = [
        record
        for record in records
        if record.dataset_type == DatasetType.REJECTED
        or record.extraction_status
        in {
            DatasetExtractionStatus.FAILED,
            DatasetExtractionStatus.VALIDATION_FAILED,
        }
    ]
    _atomic_text(
        output_dir / "invalid_records.jsonl",
        "\n".join(record.model_dump_json() for record in invalid_records)
        + ("\n" if invalid_records else ""),
    )

    counts = {
        file_name.removesuffix(".jsonl"): len(lines)
        for file_name, lines in lines_by_name.items()
    }
    code_commit = _git_commit()
    manifest = {
        "dataset_version": dataset_version,
        "created_at": datetime.now(UTC).isoformat(),
        "schema_version": _single_or_multiple(schema_versions),
        "prompt_version": _single_or_multiple(prompt_versions),
        "source_models": sorted(source_models),
        "random_seed": random_seed,
        "counts": counts,
        "dataset_counts": {
            "gold": counts["train_gold"],
            "silver_a": counts["train_silver_a"],
            "silver_b": counts["train_silver_b"],
            "dev": counts["dev"],
            "test": counts["test"],
            "invalid": len(invalid_records),
        },
        "label_studio_version": LABEL_STUDIO_VERSION,
        "label_studio_project_ids": label_studio_project_ids or {},
        "reviewers": dict(
            sorted(
                Counter(
                    record.review.reviewer
                    for record in records
                    if record.review.reviewer
                ).items()
            )
        ),
        "validation_summary": {
            "schema_valid": sum(record.validation.schema_valid for record in records),
            "evidence_valid": sum(
                record.validation.evidence_valid for record in records
            ),
        },
        "historical_results_reused": sum(record.reused_history for record in records),
        "remote_llm_calls": sum(
            record.attempts + len(record.consistency_runs)
            for record in records
            if not record.reused_history
        ),
        "input_fingerprints": input_fingerprints or {},
        "git_commit": code_commit,
        "code_commit": code_commit,
    }
    write_json(output_dir / "dataset_manifest.json", manifest)
    _atomic_text(
        output_dir / "dataset_report.md",
        _report(manifest, records, len(review_records)),
    )
    return manifest


def _export_annotation(record: DatasetRecord) -> dict[str, Any] | None:
    if record.dataset_type in {DatasetType.GOLD, DatasetType.DEV, DatasetType.TEST}:
        if record.review.review_status not in {
            DatasetReviewStatus.APPROVED,
            DatasetReviewStatus.MODIFIED,
        }:
            raise ValueError(f"正式 Gold/Dev/Test 未完成人工审核: {record.record_id}")
        if record.review.reviewed_annotation is not None:
            return record.review.reviewed_annotation
        return record.annotation
    return record.annotation


def _prompt_payload(
    record: DatasetRecord,
    *,
    schema_version: str,
) -> dict[str, Any]:
    document = record.cleaning_result
    segments = document.get("segments", [])
    return {
        "schema_version": schema_version,
        "available_fields": record.field_catalog,
        "job_posting": {
            "cleaning_schema_version": document.get("schema_version"),
            "normalized_title": document.get("normalized_title"),
            "segments": [
                {
                    "segment_id": segment["segment_id"],
                    "kind": segment["kind"],
                    "text": segment["text"],
                }
                for segment in segments
            ],
        },
    }


def _split(dataset_type: DatasetType) -> str:
    if dataset_type in {DatasetType.GOLD, DatasetType.SILVER_A, DatasetType.SILVER_B}:
        return "train"
    if dataset_type == DatasetType.DEV:
        return "dev"
    return "test"


def _assert_disjoint(values: dict[str, set[str]], label: str) -> None:
    names = tuple(values)
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            overlap = values[left] & values[right]
            if overlap:
                example = sorted(overlap)[0]
                raise ValueError(f"{label} 跨 {left}/{right}: {example}")


def _review_priority(record: DatasetRecord) -> tuple[int, float, str]:
    priorities = {
        DatasetType.TEST_CANDIDATE: 0,
        DatasetType.DEV_CANDIDATE: 1,
        DatasetType.GOLD_CANDIDATE: 2,
        DatasetType.SILVER_C: 3,
        DatasetType.SILVER_B: 4,
    }
    return priorities[record.dataset_type], record.quality.score, record.record_id


def _single_or_multiple(values: set[str]) -> str | list[str] | None:
    if not values:
        return None
    if len(values) == 1:
        return next(iter(values))
    return sorted(values)


def _git_commit() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip() or None


def _atomic_text(path: Path, content: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def _report(
    manifest: dict[str, Any],
    records: list[DatasetRecord],
    review_queue_count: int,
) -> str:
    types = Counter(str(record.dataset_type) for record in records)
    succeeded_records = [
        record
        for record in records
        if record.extraction_status == DatasetExtractionStatus.SUCCEEDED
    ]
    schema_valid = sum(
        record.validation.schema_valid for record in succeeded_records
    )
    evidence_valid = sum(
        record.validation.evidence_valid for record in succeeded_records
    )
    succeeded = len(succeeded_records)
    denominator = succeeded or 1
    rows = [
        "# JD 信息抽取微调数据集报告",
        "",
        f"- 数据集版本：`{manifest['dataset_version']}`",
        f"- 构建记录：{len(records)}",
        f"- 成功抽取：{succeeded}",
        f"- Schema 通过率：{schema_valid / denominator:.2%}",
        f"- Evidence 通过率：{evidence_valid / denominator:.2%}",
        f"- 待审核：{review_queue_count}",
        "",
        "## 分类统计",
        "",
    ]
    rows.extend(f"- `{name}`：{count}" for name, count in sorted(types.items()))
    rows.extend(
        [
            "",
            "自动标注的 `gold_candidate`、`dev_candidate`、`test_candidate` "
            "只有在审核合并后才会导出为正式集合；Silver C 不进入第一轮训练。",
            "",
        ]
    )
    return "\n".join(rows)


__all__ = ["export_finetuning_dataset"]
