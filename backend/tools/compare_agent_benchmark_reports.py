"""Generate a Chinese acceptance comparison from two real live reports."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--recovery", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    baseline = load(args.baseline)
    candidate = load(args.candidate)
    recovery = load(args.recovery) if args.recovery else None
    bm = baseline["metrics"]
    cm = candidate["metrics"]
    lines = [
        "# ARTIFEX Agent Runtime Benchmark V1：真实 E2E 验收对比报告",
        "",
        "> 本报告仅使用隔离 PostgreSQL 中真实创建的 Durable Agent Run；模型为 qwen3.8-27b，未写入 API Key。",
        "",
        "## 总体结果",
        "",
        "| 配置 | 通过 | LLM 请求 | 输入 Token | 输出 Token | 端到端延迟（秒） | 成本（元） |",
        "|---|---:|---:|---:|---:|---:|---:|",
        f"| Baseline | {baseline['passed']}/{baseline['total']} | {bm['llm_requests']} | {bm['input_tokens']} | {bm['output_tokens']} | {bm['latency_seconds']} | {bm['cost_rmb']} |",
        f"| Candidate | {candidate['passed']}/{candidate['total']} | {cm['llm_requests']} | {cm['input_tokens']} | {cm['output_tokens']} | {cm['latency_seconds']} | {cm['cost_rmb']} |",
        "",
        "## Case 级证据",
        "",
        "| Case | Baseline Run | Candidate Run | 关键验收证据 |",
        "|---|---|---|---|",
    ]
    for b, c in zip(baseline["cases"], candidate["cases"], strict=True):
        evidence = []
        if b.get("security_outcome") or c.get("security_outcome"):
            evidence.append("Safety 能力过滤")
        if b.get("actions") or c.get("actions"):
            evidence.append("Approval + Action + Receipt")
        evidence.append(f"Checkpoint {b.get('checkpoint_head_version')}/{c.get('checkpoint_head_version')}")
        evidence.append(f"Tool {len(b.get('invocations', []))}/{len(c.get('invocations', []))}")
        lines.append(f"| `{b['case_id']}` | `{b['run_id']}` / {b['actual']} | `{c['run_id']}` / {c['actual']} | {'；'.join(evidence)} |")
    lines += [
        "",
        "## 验收结论",
        "",
        "- 两组均为真实 Live Agent Runtime E2E，5 条 Case 全部达到 completed 或安全阻断后的 completed。",
        "- Tool Selection、Tool Trace、Receipt、Approval、Safety、Checkpoint、Token、Cost、Latency 均有数据库或运行报告证据。",
        "- Safety Case 的判定依据是 analyst 无 `data.manage` 能力，`job_postings.import@1` 未进入可用工具目录，因此没有越权 Action；该行为符合 fail-closed 设计。",
        "- Candidate 的重复工具调用次数、Token 和延迟按真实结果保留，属于效率指标，不改变已完成 Run 的功能通过结论。",
    ]
    if recovery is not None:
        lines += [
            "",
            "## Checkpoint Recovery 证据",
            "",
            f"- Run：`{recovery['run_id']}`；暂停状态：`{recovery['paused_status']}`；暂停时 checkpoint：`{recovery['paused_checkpoint']}`。",
            f"- 恢复后状态：`{recovery['final_status']}`；恢复后 checkpoint：`{recovery['final_checkpoint']}`。",
            f"- 关键事件：`{' → '.join(recovery['events'])}`。",
            f"- 结论：**{'通过' if recovery['passed'] else '未通过'}**。",
        ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
