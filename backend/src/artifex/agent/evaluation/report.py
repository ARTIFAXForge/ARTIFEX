"""Markdown report rendering for Agent evaluation runs."""

from __future__ import annotations

from datetime import UTC, datetime

from artifex.agent.evaluation.schema import EvalRunSummary
from artifex.llm import RUNTIME_VERSION


def render_eval_report(
    summary: EvalRunSummary,
    *,
    judge_model: str,
    runtime_version: str = RUNTIME_VERSION,
) -> str:
    """Render the versioned evaluation markdown report.

    The header pins ``eval_set_version``, ``runtime_version`` and the judge
    model so cross-version comparisons are never mixed silently.
    """
    now = datetime.now(UTC).isoformat(timespec="seconds")
    lines = [
        "# Agent 评测报告",
        "",
        f"- 生成时间：{now}",
        f"- 评测集：`{summary.eval_set_name}` @ v{summary.eval_set_version}",
        f"- 运行时：`{runtime_version}`",
        f"- 评测官模型：`{judge_model}`",
        f"- 通过阈值：{summary.threshold}/5",
        "",
        "## 摘要",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 用例数 | {summary.total_cases} |",
        f"| 通过数 / 通过率 | {summary.passed_count} / "
        f"{summary.pass_rate * 100:.2f}% |",
        f"| 平均分 | {summary.average_score:.2f} |",
        f"| 总 tokens（输入/输出） | {summary.total_input_tokens} / "
        f"{summary.total_output_tokens} |",
        f"| 总成本 (RMB) | {summary.total_cost_rmb if summary.total_cost_rmb is not None else '-'} |",
        "",
    ]
    if summary.deltas:
        lines += ["## 与基线对比（回归）", "", _delta_table(summary), ""]
    lines += ["## 逐用例结果", "", _case_table(summary), ""]
    failures = [item for item in summary.results if not item.passed]
    if failures:
        lines += [
            "## 失败样本（应回流进评测集）",
            "",
            "| 用例 | 分数 | 失败标签 | 理由 |",
            "|---|---|---|---|",
        ]
        for item in failures:
            tag = item.failure_tag or "-"
            reason = item.reason.replace("\n", " ")[:120]
            lines.append(
                f"| {item.case_id} | {item.score} | {tag} | {reason} |"
            )
        lines.append("")
    return "\n".join(lines)


def _delta_table(summary: EvalRunSummary) -> str:
    header = "| 用例 | 基线 | 候选 | 差值 |\n|---|---|---|---|\n"
    rows = [
        f"| {delta.case_id} | {delta.baseline_score:.1f} | "
        f"{delta.candidate_score:.1f} | {delta.delta:+.1f} |"
        for delta in summary.deltas
    ]
    return header + "\n".join(rows)


def _case_table(summary: EvalRunSummary) -> str:
    header = (
        "| 用例 | 通过 | 分数 | 回答长度 | tokens(入/出) | 延迟(ms) |\n"
        "|---|---|---|---|---|---|\n"
    )
    rows = [
        "| {item.case_id} | {ok} | {item.score} | {item.response_length} | "
        "{item.input_tokens}/{item.output_tokens} | {latency} |".format(
            item=item,
            ok="✓" if item.passed else "✗",
            latency=item.latency_ms if item.latency_ms is not None else "-",
        )
        for item in summary.results
    ]
    return header + "\n".join(rows)


__all__ = ["render_eval_report"]
