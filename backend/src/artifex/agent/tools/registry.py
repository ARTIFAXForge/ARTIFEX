"""Immutable exact-version Tool registry."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from artifex.agent.contracts import (
    RiskLevel,
    SupervisionMode,
    ToolCatalogEntry,
)
from artifex.agent.errors import ToolNotFoundError, ToolRegistrationError
from artifex.agent.tools.spec import RegisteredTool, validate_registered_tool
from artifex.identity.permissions import Permission


@dataclass(frozen=True, slots=True)
class _PlannerToolGuidance:
    """Planner-only presentation that cannot change an approved Tool contract."""

    description: str
    field_descriptions: Mapping[str, str]
    field_examples: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)
    definition_field_descriptions: Mapping[str, Mapping[str, str]] = field(
        default_factory=dict
    )


_PLANNER_TOOL_GUIDANCE: Mapping[tuple[str, str], _PlannerToolGuidance] = {
    ("data_sources.create", "1"): _PlannerToolGuidance(
        description=(
            "在当前 Workspace 创建一个新的数据源登记，必须由用户明确要求并经过正式审批。"
            "name、source_type、trust_level 必填；缺少类型或可信度时请求澄清，"
            "不要调用 web.search 猜测。"
        ),
        field_descriptions={
            "name": "用户指定的新数据源名称，不要替用户编造。",
            "source_type": (
                "数据源类型：招聘网站=job_board，企业官网=company_site，"
                "公开数据集=public_dataset，行业报告=industry_report，"
                "技术社区=technical_community，手工导入=manual，简历样本=resume_sample。"
                "仅根据用户已提供的信息判断，无法判断时追问。"
            ),
            "base_url": (
                "用户明确提供的 http/https 地址；不得包含用户名、密码、查询参数或片段。"
                "未提供时省略。"
            ),
            "license": "用户明确提供的授权协议名称；未知时省略，不得猜测。",
            "trust_level": (
                "用户指定的可信度：低=low、中=medium、高=high；未指定时追问，"
                "不要自动选择。"
            ),
            "description": "用户提供的补充描述；未提供时省略。",
        },
        field_examples={
            "name": ("校园招聘", "示例公司官网"),
            "source_type": ("job_board", "company_site", "manual"),
            "trust_level": ("high", "medium", "low"),
        },
    ),
    ("emerging_jobs.generate", "1"): _PlannerToolGuidance(
        description=(
            "用户明确要求生成、创建、发布新岗位或新职业时，基于当前 Workspace "
            "已发布岗位、生态趋势与已验证技能候选定向生成一个新岗位并发布进岗位库；"
            "这会写入数据库，必须经过正式审批。发布成功后可用 jobs.search 或 "
            "jobs.quality 读取该岗位。只想了解趋势或查看已有岗位时不要调用本工具。"
        ),
        field_descriptions={
            "direction": (
                "用户期望的新岗位方向描述，至少 8 个字符的 JSON 字符串，"
                "例如「大模型评测与红队对抗工程」。"
            ),
            "field": (
                "可选的领域编码，小写字母加下划线，例如 software_development；"
                "用户没有明确给出时省略，不要猜测。"
            ),
            "level": (
                "可选的岗位级别，取值 intern、junior、intermediate、senior、expert；"
                "用户未指定时省略。"
            ),
            "allow_web_search": (
                "是否允许检索公开网页补充上下文，JSON 布尔值；用户未表态时省略，"
                "默认允许。"
            ),
        },
        field_examples={"level": ("senior",), "allow_web_search": (True, False)},
    ),
    ("graphs.generate_job", "1"): _PlannerToolGuidance(
        description=(
            "用户明确要求生成、重建或同步某个岗位知识图谱时，为一个已发布岗位创建"
            "图谱投影任务并申请正式审批。只知道岗位名称时先使用 jobs.search 取得真实 "
            "job_id；有精确 ID 时直接调用。返回 queued 只表示任务已入队，不代表图谱已完成。"
        ),
        field_descriptions={
            "job_id": (
                "当前 Workspace 中真实存在的岗位 ID；只能来自用户明确提供的 ID "
                "或 jobs.search 成功返回的 job_id，不能填写岗位名称或编造 ID。"
            )
        },
        field_examples={"job_id": ("job_123",)},
    ),
    ("job_postings.import", "1"): _PlannerToolGuidance(
        description=(
            "用户明确要求导入岗位描述/JD 时，为一个现有 Workspace 数据源创建"
            "有界导入任务并申请正式审批。只知道数据源名称时先使用 data_sources.search "
            "定位真实 source_id；items 必须包含用户提供的 JD 原文，不得编造。"
        ),
        field_descriptions={
            "source_id": (
                "用户提供或 data_sources.search 成功返回的现有数据源 ID，"
                "不能用数据源名称替代或编造。"
            ),
            "items": "1 到 20 条用户提供的岗位描述；每条至少包含 raw_jd 原文。",
        },
        field_examples={"source_id": ("src_123",)},
        definition_field_descriptions={
            "JobPostingImportItemInput": {
                "external_id": "用户提供的外部岗位标识；未提供时省略，由服务端生成。",
                "raw_jd": "用户明确提供的原始岗位描述文本，不得虚构、摘要或从外网抓取。",
                "company": "用户明确提供的公司名称；未知时省略。",
                "url": "用户明确提供的岗位原始 http/https 地址，不得包含用户名或密码。",
                "published_at": "用户明确提供的 ISO 8601 发布时间；未知时省略。",
            }
        },
    ),
    ("matching.create_match", "1"): _PlannerToolGuidance(
        description=(
            "用户明确要求评估简历与岗位的匹配时，创建一条人岗匹配分析记录并申请正式审批。"
            "岗位名称先通过 jobs.search 换取真实 target_job_id；简历文件名先通过 "
            "resumes.search 换取真实 resume_id。有两个精确 ID 时直接调用，不得编造 ID。"
            "本工具不会作出录用决定。"
        ),
        field_descriptions={
            "target_job_id": "用户提供或 jobs.search 返回的真实岗位 ID，不是岗位名称。",
            "resume_id": (
                "用户提供或 resumes.search 返回的真实简历 ID，且简历必须已解析成功；"
                "没有可用简历或没有查询权限时请用户提供 ID。"
            ),
        },
        field_examples={"target_job_id": ("job_123",), "resume_id": ("resume_456",)},
    ),
}


class ToolRegistry:
    """Resolve Tools only by an immutable exact ``(name, version)`` key."""

    def __init__(
        self,
        tools: Iterable[RegisteredTool] = (),
        *,
        maximum_risk: RiskLevel = RiskLevel.R2,
    ) -> None:
        registered: dict[tuple[str, str], RegisteredTool] = {}
        for tool in tools:
            key = (tool.spec.name, tool.spec.version)
            if key in registered:
                existing = registered[key]
                mismatch = existing.spec.digest != tool.spec.digest
                code = "TOOL_SPEC_MISMATCH" if mismatch else "TOOL_DUPLICATE"
                raise ToolRegistrationError(
                    code,
                    f"Duplicate Tool registration: {key[0]}@{key[1]}",
                )
            if tool.spec.contract.risk_level > maximum_risk:
                raise ToolRegistrationError(
                    "TOOL_RISK_NOT_REGISTERABLE",
                    f"Tool risk exceeds Registry boundary: {key[0]}@{key[1]}",
                )
            try:
                validate_registered_tool(tool)
            except (TypeError, ValueError) as error:
                raise ToolRegistrationError(
                    "TOOL_SPEC_MISMATCH",
                    str(error),
                ) from error
            registered[key] = tool
        self._tools = MappingProxyType(registered)
        self.maximum_risk = maximum_risk

    def resolve(self, name: str, version: str) -> RegisteredTool:
        try:
            return self._tools[(name, version)]
        except KeyError as error:
            raise ToolNotFoundError(name, version) from error

    def visible_tools(
        self,
        *,
        mode: SupervisionMode,
        permissions: tuple[Permission, ...],
        maximum_risk: RiskLevel,
    ) -> tuple[ToolCatalogEntry, ...]:
        granted = frozenset(permissions)
        entries: list[ToolCatalogEntry] = []
        for key in sorted(self._tools):
            tool = self._tools[key]
            contract = tool.spec.contract
            if contract.risk_level > maximum_risk:
                continue
            if mode not in contract.allowed_modes:
                continue
            if not frozenset(contract.required_permissions).issubset(granted):
                continue
            guidance = _PLANNER_TOOL_GUIDANCE.get((contract.name, contract.version))
            entries.append(
                ToolCatalogEntry(
                    name=contract.name,
                    version=contract.version,
                    description=(
                        guidance.description
                        if guidance is not None
                        else contract.description
                    ),
                    input_schema=_planner_input_schema(tool, guidance),
                    risk_level=contract.risk_level,
                    impact_class=contract.impact_class,
                    required_permissions=contract.required_permissions,
                    allowed_decision_sources=contract.allowed_decision_sources,
                )
            )
        return tuple(entries)

    def normalize_input_arguments(
        self,
        name: str,
        version: str,
        arguments: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Validate with the registered Pydantic model and return canonical JSON."""

        tool = self.resolve(name, version)
        value = tool.spec.input_model.model_validate(arguments, extra="forbid")
        return value.model_dump(mode="json")

    def __len__(self) -> int:
        return len(self._tools)


def _planner_input_schema(
    tool: RegisteredTool,
    guidance: _PlannerToolGuidance | None,
) -> dict[str, Any]:
    """Decorate a fresh model schema without changing its signed SchemaRef."""

    schema = tool.spec.input_model.model_json_schema()
    if guidance is None:
        return schema

    properties = schema.get("properties", {})
    for name, description in guidance.field_descriptions.items():
        property_schema = properties.get(name)
        if not isinstance(property_schema, dict):
            continue
        property_schema["description"] = description
        examples = guidance.field_examples.get(name)
        if examples:
            property_schema["examples"] = list(examples)

    definitions = schema.get("$defs", {})
    for (
        definition_name,
        field_descriptions,
    ) in guidance.definition_field_descriptions.items():
        definition = definitions.get(definition_name)
        if not isinstance(definition, dict):
            continue
        definition_properties = definition.get("properties", {})
        for name, description in field_descriptions.items():
            property_schema = definition_properties.get(name)
            if isinstance(property_schema, dict):
                property_schema["description"] = description
    return schema


__all__ = ["ToolRegistry"]
