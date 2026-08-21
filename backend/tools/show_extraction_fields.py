"""以可读形式查看 JD 抽取结果中的字段。

只读读取 ``records.jsonl`` 或单独的 JSONL 文件，不调用模型、不连接数据库。

示例：
    uv run python tools/show_extraction_fields.py \
        --input evaluation/gsm_job_extraction/records.jsonl --limit 3

    uv run python tools/show_extraction_fields.py \
        --input evaluation/gsm_job_extraction --record-id job_xxx --json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Iterator


def _records_path(value: Path) -> Path:
    if value.is_dir():
        value = value / "records.jsonl"
    if not value.exists():
        raise FileNotFoundError(f"找不到抽取结果文件：{value}")
    return value


def _read_records(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"第 {line_number} 行不是合法 JSON：{exc}") from exc
            if not isinstance(record, dict):
                raise ValueError(f"第 {line_number} 行不是 JSON 对象")
            yield record


def _print_list(title: str, values: Any, *, fields: tuple[str, ...] = ()) -> None:
    if not isinstance(values, list):
        return
    print(f"{title}（{len(values)}）")
    for index, value in enumerate(values, start=1):
        if isinstance(value, dict):
            text = str(value.get("text") or value.get("name") or value)
            confidence = value.get("confidence")
            suffix = f"；置信度={confidence}" if confidence is not None else ""
            details = []
            for field in fields:
                if value.get(field) is not None:
                    details.append(f"{field}={value[field]}")
            if details:
                suffix += "；" + "；".join(details)
            evidence = value.get("evidence_segment_ids")
            if evidence:
                suffix += f"；证据={','.join(map(str, evidence))}"
            print(f"  {index}. {text}{suffix}")
        else:
            print(f"  {index}. {value}")


def _print_record(record: dict[str, Any]) -> None:
    annotation = record.get("annotation")
    if not isinstance(annotation, dict):
        annotation = {}

    print("=" * 80)
    print(f"record_id：{record.get('record_id')}")
    print(f"标题：{record.get('title') or annotation.get('normalized_title')}")
    print(f"抽取状态：{record.get('extraction_status')}")
    print(f"模型：{record.get('model_name')}；schema：{record.get('schema_version')}；prompt：{record.get('prompt_version')}")
    print(f"领域 field：{annotation.get('field')}（置信度={annotation.get('field_confidence')}）")
    print(f"级别 level：{annotation.get('level')}（置信度={annotation.get('level_confidence')}）")
    print(f"总体置信度：{annotation.get('overall_confidence')}")
    if annotation.get("definition"):
        definition = annotation["definition"]
        if isinstance(definition, dict):
            print(f"定义：{definition.get('text')}（置信度={definition.get('confidence')}）")
        else:
            print(f"定义：{definition}")
    _print_list("职责", annotation.get("responsibilities"), fields=("requirement_type",))
    _print_list("技能", annotation.get("skills"), fields=("category", "requirement_type", "weight"))
    _print_list("应用场景", annotation.get("application_scenarios"))
    warnings = annotation.get("warnings")
    if warnings:
        print(f"警告：{warnings}")


def main() -> int:
    parser = argparse.ArgumentParser(description="查看 JD LLM 抽取出的结构化字段。")
    parser.add_argument("--input", type=Path, required=True, help="records.jsonl 文件或包含它的目录")
    parser.add_argument("--limit", type=int, help="最多显示多少条记录")
    parser.add_argument("--record-id", help="只显示指定 record_id")
    parser.add_argument("--json", action="store_true", help="输出 annotation JSON，而不是可读摘要")
    parser.add_argument("--raw-model-output", action="store_true", help="同时输出 raw_model_output（可能很长）")
    parser.add_argument(
        "--report",
        type=Path,
        help="Markdown 报告路径；默认写到输入文件同目录的 extraction_fields_report.md",
    )
    args = parser.parse_args()

    path = _records_path(args.input)
    selected: list[dict[str, Any]] = []
    for record in _read_records(path):
        if args.record_id and record.get("record_id") != args.record_id:
            continue
        selected.append(record)
        if args.limit is not None and len(selected) >= args.limit:
            break

    for record in selected:
        if args.json:
            print(json.dumps(record.get("annotation"), ensure_ascii=False, indent=2))
        else:
            _print_record(record)
        if args.raw_model_output:
            print(json.dumps(record.get("raw_model_output"), ensure_ascii=False, indent=2))
    report_path = args.report or path.parent / "extraction_fields_report.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(_render_report(selected, path), encoding="utf-8")
    print(f"\n共显示 {len(selected)} 条；来源：{path}")
    print(f"报告已生成：{report_path}")
    return 0


def _render_report(records: list[dict[str, Any]], source: Path) -> str:
    status_counts: dict[str, int] = {}
    field_counts: dict[str, int] = {}
    level_counts: dict[str, int] = {}
    for record in records:
        status = str(record.get("extraction_status") or "unknown")
        status_counts[status] = status_counts.get(status, 0) + 1
        annotation = record.get("annotation")
        if not isinstance(annotation, dict):
            continue
        for counts, key in ((field_counts, "field"), (level_counts, "level")):
            value = str(annotation.get(key) or "unknown")
            counts[value] = counts.get(value, 0) + 1

    lines = [
        "# 大模型 JD 抽取字段报告",
        "",
        f"- 来源：`{source}`",
        f"- 记录数：{len(records)}",
        "",
        "## 汇总",
        "",
        "### 抽取状态",
        "",
        "| 状态 | 数量 |",
        "|---|---:|",
    ]
    lines.extend(f"| `{key}` | {value} |" for key, value in sorted(status_counts.items()))
    lines.extend(["", "### 领域分布", "", "| field | 数量 |", "|---|---:|"])
    lines.extend(f"| `{key}` | {value} |" for key, value in sorted(field_counts.items()))
    lines.extend(["", "### 级别分布", "", "| level | 数量 |", "|---|---:|"])
    lines.extend(f"| `{key}` | {value} |" for key, value in sorted(level_counts.items()))
    lines.extend(["", "## 逐条结果", ""])

    for record in records:
        annotation = record.get("annotation")
        if not isinstance(annotation, dict):
            annotation = {}
        record_id = record.get("record_id") or "unknown"
        lines.extend(
            [
                f"### {record_id}｜{record.get('title') or annotation.get('normalized_title') or '无标题'}",
                "",
                f"- 抽取状态：`{record.get('extraction_status') or 'unknown'}`",
                f"- 模型：`{record.get('model_name') or 'unknown'}`",
                f"- 领域：`{annotation.get('field') or 'unknown'}`（置信度：{annotation.get('field_confidence')}）",
                f"- 级别：`{annotation.get('level') or 'unknown'}`（置信度：{annotation.get('level_confidence')}）",
                f"- 总体置信度：{annotation.get('overall_confidence')}",
            ]
        )
        definition = annotation.get("definition")
        if isinstance(definition, dict) and definition.get("text"):
            lines.append(f"- 定义：{definition['text']}")
        for title, key in (("职责", "responsibilities"), ("技能", "skills"), ("应用场景", "application_scenarios")):
            values = annotation.get(key)
            if not isinstance(values, list):
                continue
            lines.extend(["", f"**{title}（{len(values)}）**", ""])
            for value in values:
                if isinstance(value, dict):
                    text = value.get("text") or value.get("name") or str(value)
                    confidence = value.get("confidence")
                    evidence = value.get("evidence_segment_ids") or []
                    suffix = f"（置信度：{confidence}" if confidence is not None else "（置信度：未提供"
                    if evidence:
                        suffix += f"；证据：{', '.join(map(str, evidence))}"
                    suffix += "）"
                    lines.append(f"- {text}{suffix}")
                else:
                    lines.append(f"- {value}")
        warnings = annotation.get("warnings")
        if warnings:
            lines.extend(["", f"- 警告：{warnings}"])
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
