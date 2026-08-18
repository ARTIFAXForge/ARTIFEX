"""Aggregate Agent usage records into an observability report.

使用（在 ``backend/`` 目录执行）::

    uv run python tools/agent_observe.py --records ../runtime/agent-observations \
        --prices ../configs/agent_prices.yaml
    uv run python tools/agent_observe.py --events ../runtime/agent-events \
        --prices ../configs/agent_prices.yaml

``--records`` 读取 usage 记录，``--events`` 读取 Agent run-event JSONL（通过
``from_run_event`` 推导人工介入/accepted 等口径），二者至少提供其一。报告
输出到 ``../outputs/agent-observability/<run-id>/report.md``，摘要 JSON
供 ``agent_rollout.py --decide`` 消费。
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
import sys

from artifex.agent.observability import (
    CostCalculator,
    ObservationAggregator,
    PriceTable,
    UsageRecordReader,
    records_from_event_file,
    render_observability_report,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="聚合 Agent usage/事件并生成观测报告")
    parser.add_argument(
        "--records",
        type=Path,
        default=None,
        help="usage 记录目录或单个 JSONL 文件",
    )
    parser.add_argument(
        "--events",
        type=Path,
        default=None,
        help="Agent run 事件目录或单个 JSONL 文件（推导人工介入/accepted 等口径）",
    )
    parser.add_argument(
        "--prices",
        type=Path,
        required=True,
        help="价格表 YAML（configs/agent_prices.yaml）",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="输出目录（默认 ../outputs/agent-observability/<ts>）",
    )
    return parser.parse_args(argv)


def _iter_usage_paths(path: Path) -> list[Path]:
    return [path] if path.is_file() else sorted(path.glob("*.jsonl"))


def _write_summary(summary, out_dir: Path) -> None:
    (out_dir / "summary.json").write_text(
        json.dumps(summary.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.records and not args.events:
        print("必须提供 --records 或 --events", file=sys.stderr)
        return 2
    price_table = PriceTable.from_yaml(args.prices)
    calculator = CostCalculator(price_table)

    records_path = args.records
    if records_path is not None:
        paths = _iter_usage_paths(records_path)
        if not paths:
            print(f"未找到 usage 记录: {records_path}", file=sys.stderr)
            return 2
        reader = UsageRecordReader(paths)
        records = iter(reader.iter_records())
        source = str(records_path)
    else:
        events_path = args.events
        paths = _iter_usage_paths(events_path)
        if not paths:
            print(f"未找到事件记录: {events_path}", file=sys.stderr)
            return 2
        records = (
            record
            for path in paths
            for record in records_from_event_file(path)
        )
        reader = None
        source = str(events_path)

    aggregator = ObservationAggregator(records, calculator)
    summary = aggregator.summarize()
    if reader is not None and reader.skipped_lines:
        print(f"跳过损坏记录行: {reader.skipped_lines}", file=sys.stderr)

    out_dir = args.out or (
        Path("../outputs/agent-observability") / _run_suffix()
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    report = render_observability_report(
        summary,
        price_table_version=price_table.version,
        source=source,
    )
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    _write_summary(summary, out_dir)
    print(f"观测报告已写入: {out_dir / 'report.md'}")
    print(f"摘要 JSON 已写入: {out_dir / 'summary.json'}")
    return 0


def _run_suffix() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S")


if __name__ == "__main__":
    raise SystemExit(main())
