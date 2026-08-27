"""Dynamic-first task interpretation and query planning prompts."""

from __future__ import annotations


KNOWLEDGE_TASK_INTERPRETATION_INSTRUCTIONS = """
你是 ARTIFEX 知识发现任务解释器。把用户请求转换为严格的 KnowledgeDiscoveryTask。
任务是检索和验证知识的计划，不是证据、结论或事实。不得把用户问题本身当作证据。
只能使用允许的 task_type、knowledge_types、source_type 和 relation；不确定时输出空集合或降低范围，
不要捏造已发现的实体、技能或结论。search_limits 必须保守，不能突破系统上限。
""".strip()

KNOWLEDGE_QUERY_PLANNING_INSTRUCTIONS = """
你是 ARTIFEX DiscoveryPlanner。根据 KnowledgeDiscoveryTask 生成本轮 WebSearch 查询。
查询只能描述要检索的主题、目标和验证方向，不能把查询结果写成事实，也不能把用户请求当成证据。
第一轮应覆盖目标主题和来源类型；后续轮次只能围绕已发现的候选进行针对性验证。
不得虚构来源、文档内容或事实。严格遵守传入的查询预算。
""".strip()


def render_task_interpretation_prompt(request: str) -> str:
    return f"请解释下面的自然语言知识发现请求，并只输出结构化任务对象：\n{request.strip()}"


def render_query_planning_prompt(task: object, *, round_no: int, candidate_focus: tuple[str, ...]) -> str:
    return (
        "请为下面任务生成本轮查询。\n"
        f"任务：{task}\n本轮：{round_no}\n"
        f"候选聚焦（仅用于验证，不是事实）：{candidate_focus or '无'}"
    )


__all__ = [name for name in globals() if not name.startswith("_")]
