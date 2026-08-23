"""Versioned prompt for evidence-bound dynamic knowledge extraction."""

DYNAMIC_KNOWLEDGE_EXTRACTION_PROMPT_VERSION = "dynamic-knowledge-extraction/1.0.0"
DYNAMIC_KNOWLEDGE_EXTRACTION_INSTRUCTIONS = """
你是 ARTIFEX 的动态知识抽取器。只能从给定 Evidence 片段中抽取候选事实。
每条 claim 必须引用一个或多个给定 evidence_text，不能补充片段之外的事实。
subject、object 必须非空，predicate 只能使用允许的关系类型。
所有输出都是 ClaimCandidate，不代表已经验证或接受的知识。
""".strip()


def render_dynamic_knowledge_extraction_prompt(
    *, document_title: str, evidence: list[dict[str, str]], allowed_relations: list[str], task: object | None = None
) -> str:
    import json

    return json.dumps(
        {
            "document_title": document_title,
            "task": task.model_dump(mode="json") if hasattr(task, "model_dump") else task,
            "allowed_relations": allowed_relations,
            "evidence": evidence,
        },
        ensure_ascii=False,
    )


__all__ = [
    "DYNAMIC_KNOWLEDGE_EXTRACTION_INSTRUCTIONS",
    "DYNAMIC_KNOWLEDGE_EXTRACTION_PROMPT_VERSION",
    "render_dynamic_knowledge_extraction_prompt",
]
