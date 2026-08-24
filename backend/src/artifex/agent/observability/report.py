"""Markdown report rendering for Agent observability summaries."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from artifex.agent.observability.aggregate import ObservationSummary


def render_observability_report(
    summary: ObservationSummary,
    *,
    price_table_version: str | None,
    source: str,
) -> str:
    """Render the observability markdown report used by rollout gates."""
    now = datetime.now(UTC).isoformat(timespec="seconds")
    lines = [
        "# Agent 观测与成本报告",
        "",
        f"- 生成时间：{now}",
        f"- 数据来源：`{source}`",
        f"- 价格表版本：{price_table_version or '未指定'}",
        f"- 记录数：{summary.total_records}；请求数：{summary.total_requests}",
        "",
        "## 摘要",
        "",
        _summary_table(summary),
        "",
    ]
    if summary.unpriced_models:
        lines += [
            "> 警告：以下模型没有价格条目，成本按 0 计入："
            + "、".join(summary.unpriced_models),
            "",
        ]
    lines += ["## 分模型明细", "", _per_model_table(summary), ""]
    lines += ["## 按 Workspace 成本", "", _workspace_table(summary), ""]
    return "\n".join(lines)


def _summary_table(summary: ObservationSummary) -> str:
    p50, p95, p99 = summary.latency_ms
    return (
        "| 指标 | 数值 |\n"
        "|---|---|\n"
        f"| 延迟 p50 / p95 / p99 (ms) | {p50 or '-'} / {p95 or '-'} / {p99 or '-'} |\n"
        f"| 总输入 / 输出 / 缓存读 / 缓存写 tokens | "
        f"{summary.total_input_tokens} / {summary.total_output_tokens} / "
        f"{summary.total_cache_read_tokens} / {summary.total_cache_write_tokens} |\n"
        f"| 缓存命中率 | {_ratio(summary.cache_hit_rate)} |\n"
        f"| 空结果率 | {_ratio(summary.empty_result_rate)} |\n"
        f"| 成功率 | {_ratio(summary.success_rate)} |\n"
        f"| 人工介入率 | {_ratio(summary.expert_intervention_rate)} |\n"
        f"| 被采纳结果数 | {summary.accepted_count} |\n"
        f"| 总成本 (RMB) | {_money(summary.total_cost_rmb)} |\n"
        "| **每个被采纳结果的平均总成本 (RMB)** | "
        f"**{_money(summary.cost_per_accepted_rmb)}** |\n"
    )


def _per_model_table(summary: ObservationSummary) -> str:
    header = (
        "| 模型 | Provider | 记录数 | p95 延迟(ms) | 总成本(RMB) | "
        "被采纳 | 每采纳成本(RMB) |\n"
        "|---|---|---|---|---|---|---|\n"
    )
    rows = [
        "| {m.model} | {m.provider} | {m.records} | {p95} | {cost} | "
        "{m.accepted} | {per} |".format(
            m=item,
            p95=item.latency_ms[1] if item.latency_ms[1] is not None else "-",
            cost=_money(item.cost_rmb),
            per=_money(item.cost_per_accepted_rmb),
        )
        for item in summary.per_model
    ]
    return header + ("\n".join(rows) if rows else "（无记录）")


def _workspace_table(summary: ObservationSummary) -> str:
    rows = [
        f"| {workspace} | {_money(cost)} |"
        for workspace, cost in sorted(summary.per_workspace_cost_rmb.items())
    ]
    return (
        "| Workspace | 成本 (RMB) |\n|---|---|\n"
        + ("\n".join(rows) if rows else "（无记录）")
    )


def _ratio(value: float | None) -> str:
    return f"{value * 100:.2f}%" if value is not None else "-"


def _money(value: Decimal | None) -> str:
    return f"{float(value):.6f}" if value is not None else "-"


__all__ = ["render_observability_report"]
