"""在完全相同的清洗输入上比较两个 JD 抽取 Prompt。

这是围绕生产抽取器的离线报告工具，不会写入 PostgreSQL，也不会修改生产
Prompt。它会输出一个 JSONL 对比文件和一份 Markdown 摘要。

在 ``backend/`` 目录下运行：

    uv run python tools/compare_jd_extraction_prompts.py \
      --input evaluation/gsm_job_extraction/records.jsonl \
      --output evaluation/prompt_ab
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import json
from pathlib import Path
import selectors
import sys
import time
from typing import Any

from artifex.core.settings import Settings
from artifex.evaluation.dataset_io import read_jsonl
from artifex.evaluation.dataset_models import DatasetRecord
from artifex.extraction import JobPostingExtractor
from artifex.llm import create_llm_runtime
from artifex.llm.prompts import (
    JOB_POSTING_EXTRACTION_INSTRUCTIONS,
    JOB_POSTING_EXTRACTION_PROMPT_VERSION,
)
from artifex.llm.prompts.job_posting_extraction_experiment import (
    JOB_POSTING_EXTRACTION_EXPERIMENT_INSTRUCTIONS,
    JOB_POSTING_EXTRACTION_EXPERIMENT_PROMPT_VERSION,
)
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.ontology import FieldCatalogEntry
from artifex.storage.postgres import (
    create_postgres_engine,
    create_postgres_session_factory,
)
from artifex.storage.postgres.fields import OccupationFieldRepository


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "evaluation" / "gsm_job_extraction" / "records.jsonl"
DEFAULT_OUTPUT = ROOT / "evaluation" / "prompt_ab"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare old and experimental JD extraction Prompts")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--workspace-id", default=DEFAULT_WORKSPACE_ID)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--retries", type=int, default=2)
    args = parser.parse_args()
    args.input = args.input.expanduser().resolve()
    args.output = args.output.expanduser().resolve()
    if not args.input.is_file():
        parser.error(f"input 不存在: {args.input}")
    if args.limit is not None and args.limit < 1:
        parser.error("limit 必须为正数")
    if args.concurrency < 1 or args.retries < 0:
        parser.error("concurrency 必须为正数，retries 不能为负数")
    return args


def _annotation(outcome: Any) -> dict[str, Any]:
    return outcome.result.model_dump(mode="json")


def _skills(annotation: dict[str, Any]) -> list[dict[str, Any]]:
    values = annotation.get("skills", [])
    return [value for value in values if isinstance(value, dict)]


def _skill_names(annotation: dict[str, Any]) -> set[str]:
    return {str(value.get("name", "")).strip() for value in _skills(annotation) if value.get("name")}


def _summary(annotations: list[dict[str, Any]]) -> dict[str, Any]:
    skills = [skill for annotation in annotations for skill in _skills(annotation)]
    names = [str(skill["name"]).strip() for skill in skills if skill.get("name")]
    categories = Counter(str(skill.get("category")) for skill in skills)
    requirement_types = Counter(str(skill.get("requirement_type")) for skill in skills)
    confidence_buckets = Counter(str(skill.get("confidence")) for skill in skills)
    return {
        "job_count": len(annotations),
        "succeeded": len(annotations),
        "skill_mentions": len(names),
        "unique_skills": len(set(names)),
        "average_skills_per_job": round(len(names) / len(annotations), 3) if annotations else 0,
        "categories": dict(sorted(categories.items())),
        "requirement_types": dict(sorted(requirement_types.items())),
        "confidence": dict(sorted(confidence_buckets.items())),
    }


def _compare_pair(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    old_names = _skill_names(old)
    new_names = _skill_names(new)
    old_by_name = {str(skill.get("name")): skill for skill in _skills(old)}
    new_by_name = {str(skill.get("name")): skill for skill in _skills(new)}
    return {
        "old_skill_count": len(old_names),
        "new_skill_count": len(new_names),
        "skill_count_delta": len(new_names) - len(old_names),
        "skills_removed": sorted(old_names - new_names),
        "skills_added": sorted(new_names - old_names),
        "skills_preserved": sorted(old_names & new_names),
        "requirement_type_changes": {
            name: {
                "old": old_by_name[name].get("requirement_type"),
                "new": new_by_name[name].get("requirement_type"),
            }
            for name in sorted(old_names & new_names)
            if old_by_name[name].get("requirement_type")
            != new_by_name[name].get("requirement_type")
        },
        "field_changed": old.get("field") != new.get("field"),
        "level_changed": old.get("level") != new.get("level"),
        "responsibility_count_delta": len(new.get("responsibilities", [])) - len(old.get("responsibilities", [])),
        "scenario_count_delta": len(new.get("application_scenarios", [])) - len(old.get("application_scenarios", [])),
    }


async def _extract_one(
    extractor: JobPostingExtractor,
    record: DatasetRecord,
    fields: tuple[FieldCatalogEntry, ...],
    semaphore: asyncio.Semaphore,
) -> dict[str, Any]:
    async with semaphore:
        started = time.perf_counter()
        try:
            outcome = await extractor.extract(record.cleaning_result, fields=fields)
            return {
                "status": "succeeded",
                "annotation": _annotation(outcome),
                "latency_ms": outcome.latency_ms,
                "input_tokens": outcome.input_tokens,
                "output_tokens": outcome.output_tokens,
                "raw_response": outcome.raw_response,
            }
        except Exception as error:
            return {
                "status": "failed",
                "error_type": type(error).__name__,
                "error_message": str(error),
                "latency_ms": round((time.perf_counter() - started) * 1000),
            }


def _render_report(
    *,
    input_path: Path,
    old_version: str,
    new_version: str,
    old_summary: dict[str, Any],
    new_summary: dict[str, Any],
    comparisons: list[dict[str, Any]],
) -> str:
    changed_fields = sum(item["field_changed"] for item in comparisons)
    changed_levels = sum(item["level_changed"] for item in comparisons)
    requirement_changes = sum(bool(item["requirement_type_changes"]) for item in comparisons)
    lines = [
        "# JD 抽取 Prompt A/B 对比实验",
        "",
        f"- 输入：`{input_path}`",
        f"- Old Prompt：`{old_version}`",
        f"- New Prompt：`{new_version}`",
        "- 说明：两组使用相同清洗结果、模型、Schema 和抽取校验，仅替换 instructions。",
        "",
        "## 汇总",
        "",
        "| 指标 | Old | New | Delta |",
        "|---|---:|---:|---:|",
    ]
    for label, key in (
        ("JD 数量", "job_count"),
        ("技能引用数", "skill_mentions"),
        ("唯一技能数", "unique_skills"),
        ("平均每条技能数", "average_skills_per_job"),
    ):
        old_value = old_summary[key]
        new_value = new_summary[key]
        lines.append(f"| {label} | {old_value} | {new_value} | {round(new_value - old_value, 3)} |")
    lines.extend([
        "",
        "| 变化项 | 数量 |",
        "|---|---:|",
        f"| 领域变化 | {changed_fields} |",
        f"| 级别变化 | {changed_levels} |",
        f"| required/preferred 变化 | {requirement_changes} |",
        "",
        "## 分类分布",
        "",
        "### Old",
        "",
        "```json",
        json.dumps(old_summary["categories"], ensure_ascii=False, indent=2),
        "```",
        "",
        "### New",
        "",
        "```json",
        json.dumps(new_summary["categories"], ensure_ascii=False, indent=2),
        "```",
        "",
        "## 逐条变化",
        "",
    ])
    for item in comparisons:
        lines.extend([
            f"### {item['record_id']}｜{item['title']}",
            "",
            f"- 技能数量：{item['old_skill_count']} → {item['new_skill_count']}（{item['skill_count_delta']:+d}）",
            f"- 新增：{', '.join(item['skills_added']) or '无'}",
            f"- 移除：{', '.join(item['skills_removed']) or '无'}",
            f"- requirement_type 变化：{json.dumps(item['requirement_type_changes'], ensure_ascii=False) if item['requirement_type_changes'] else '无'}",
            f"- field/level 变化：{item['field_changed']}/{item['level_changed']}",
            f"- 职责数量变化：{item['responsibility_count_delta']:+d}；应用场景数量变化：{item['scenario_count_delta']:+d}",
            "",
        ])
    return "\n".join(lines).rstrip() + "\n"


async def run(args: argparse.Namespace) -> int:
    records = read_jsonl(args.input)
    if args.limit is not None:
        records = records[: args.limit]
    if not records:
        raise RuntimeError("输入中没有 JD 记录")

    settings = Settings()
    engine = create_postgres_engine(settings)
    session_factory = create_postgres_session_factory(engine, workspace_id=args.workspace_id)
    runtime = create_llm_runtime(settings, scenario="job_extraction")
    try:
        async with session_factory() as session:
            field_rows = await OccupationFieldRepository(session).list_published()
        fields = tuple(
            FieldCatalogEntry(code=row.code, display_name=row.display_name, description=row.description)
            for row in field_rows
        )
        if not fields:
            raise RuntimeError("数据库中没有已发布岗位领域")

        old_extractor = JobPostingExtractor(
            runtime,
            settings,
            prompt_instructions=JOB_POSTING_EXTRACTION_INSTRUCTIONS,
            prompt_version=JOB_POSTING_EXTRACTION_PROMPT_VERSION,
        )
        new_extractor = JobPostingExtractor(
            runtime,
            settings,
            prompt_instructions=JOB_POSTING_EXTRACTION_EXPERIMENT_INSTRUCTIONS,
            prompt_version=JOB_POSTING_EXTRACTION_EXPERIMENT_PROMPT_VERSION,
        )
        semaphore = asyncio.Semaphore(args.concurrency)
        old_tasks = [asyncio.create_task(_extract_one(old_extractor, record, fields, semaphore)) for record in records]
        old_results = await asyncio.gather(*old_tasks)
        new_tasks = [asyncio.create_task(_extract_one(new_extractor, record, fields, semaphore)) for record in records]
        new_results = await asyncio.gather(*new_tasks)

        comparisons: list[dict[str, Any]] = []
        output_rows: list[dict[str, Any]] = []
        old_annotations: list[dict[str, Any]] = []
        new_annotations: list[dict[str, Any]] = []
        for record, old_result, new_result in zip(records, old_results, new_results):
            old_annotation = old_result.get("annotation", {})
            new_annotation = new_result.get("annotation", {})
            if old_result["status"] == "succeeded":
                old_annotations.append(old_annotation)
            if new_result["status"] == "succeeded":
                new_annotations.append(new_annotation)
            comparison = {
                "record_id": record.record_id,
                "title": record.title,
                **(
                    _compare_pair(old_annotation, new_annotation)
                    if old_result["status"] == "succeeded"
                    and new_result["status"] == "succeeded"
                    else {"error": "one_or_both_runs_failed"}
                ),
            }
            comparisons.append(comparison)
            output_rows.append({
                "record_id": record.record_id,
                "title": record.title,
                "old": old_result,
                "new": new_result,
                "comparison": comparison,
            })

        result = {
            "format": "artifex-jd-extraction-prompt-ab-v1",
            "input": str(args.input),
            "old_prompt_version": JOB_POSTING_EXTRACTION_PROMPT_VERSION,
            "new_prompt_version": JOB_POSTING_EXTRACTION_EXPERIMENT_PROMPT_VERSION,
            "model": runtime.model_name,
            "schema_version": "1.3.0",
            "old": _summary(old_annotations),
            "new": _summary(new_annotations),
            "comparisons": comparisons,
        }
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "comparisons.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        with (args.output / "comparisons.jsonl").open("w", encoding="utf-8") as stream:
            for row in output_rows:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        (args.output / "report.md").write_text(
            _render_report(
                input_path=args.input,
                old_version=JOB_POSTING_EXTRACTION_PROMPT_VERSION,
                new_version=JOB_POSTING_EXTRACTION_EXPERIMENT_PROMPT_VERSION,
                old_summary=result["old"],
                new_summary=result["new"],
                comparisons=comparisons,
            ),
            encoding="utf-8",
        )
        print(f"A/B 对比完成: jobs={len(records)} model={runtime.model_name}")
        print(f"结果目录: {args.output}")
        return 0
    finally:
        await runtime.close()
        await engine.dispose()


def main() -> int:
    args = parse_args()
    if sys.platform == "win32":
        return asyncio.run(run(args), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
