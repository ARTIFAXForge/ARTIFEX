"""Fail-closed Tool admission independent of HTTP and persistence."""

from __future__ import annotations

import asyncio
import re
import unicodedata

from pydantic import BaseModel

from artifex.agent.contracts import (
    AdmissionRoute,
    DecisionSource,
    Identifier,
    RiskAssessment,
    RiskClassificationStatus,
    RiskLevel,
    StrictContract,
    SupervisionMode,
    ToolExecutionContext,
)
from artifex.agent.tools.spec import RegisteredTool
from artifex.identity.permissions import Permission


class AdmissionDecision(StrictContract):
    route: AdmissionRoute
    risk: RiskAssessment | None = None
    error_code: Identifier | None = None
    reason: str | None = None


class ToolIntentDecision(StrictContract):
    allowed: bool
    error_code: Identifier | None = None
    reason: str | None = None


class AutomaticToolDecisionService:
    """Check explicit user intent after planning and before any Tool effect."""

    def decide(
        self,
        tool: RegisteredTool,
        *,
        user_message: str,
    ) -> ToolIntentDecision:
        decision = explicit_tool_intent(
            tool.spec.name,
            tool.spec.version,
            user_message,
        )
        if decision is None:
            return ToolIntentDecision(allowed=True)
        allowed, object_name = decision
        if allowed:
            return ToolIntentDecision(allowed=True)
        return ToolIntentDecision(
            allowed=False,
            error_code="TOOL_INTENT_NOT_EXPLICIT",
            reason=(
                f"The current user message does not explicitly request {object_name}"
            ),
        )


class ToolAdmissionService:
    async def decide(
        self,
        tool: RegisteredTool,
        value: BaseModel,
        *,
        context: ToolExecutionContext,
    ) -> AdmissionDecision:
        contract = tool.spec.contract
        granted = frozenset(context.permissions)
        if Permission.AGENT_RUN not in granted:
            return _deny("AGENT_PERMISSION_MISSING", "agent.run permission is required")
        missing = frozenset(contract.required_permissions) - granted
        if missing:
            return _deny(
                "TOOL_PERMISSION_MISSING",
                "required business permission is missing",
            )
        if context.mode not in contract.allowed_modes:
            return _deny("TOOL_MODE_NOT_ALLOWED", "Tool is not allowed in this mode")

        try:
            risk = await tool.risk_classifier.classify(
                tool.spec,
                value,
                context=context,
            )
            risk = RiskAssessment.model_validate(risk.model_dump(mode="python"))
        except asyncio.CancelledError:
            raise
        except (AttributeError, TypeError, ValueError):
            return _deny(
                "RISK_CLASSIFICATION_ERROR",
                "risk classifier failed closed",
            )
        except Exception:
            return _deny(
                "RISK_CLASSIFICATION_ERROR",
                "risk classifier failed closed",
            )
        if risk.declared_risk != contract.risk_level:
            return _deny(
                "RISK_SPEC_MISMATCH",
                "risk classifier changed the declared Tool risk",
            )
        if risk.status is not RiskClassificationStatus.CLASSIFIED:
            return _deny(
                "RISK_UNCLASSIFIED", "risk classification is not authoritative"
            )
        if risk.effective_risk > context.maximum_tool_risk:
            return AdmissionDecision(
                route=AdmissionRoute.DENY,
                risk=risk,
                error_code="RISK_CAPABILITY_EXCEEDED",
                reason="Tool risk exceeds the runtime capability boundary",
            )
        if risk.effective_risk >= RiskLevel.R3:
            return AdmissionDecision(
                route=AdmissionRoute.DENY,
                risk=risk,
                error_code="RISK_NOT_ALLOWED",
                reason="R3 actions are outside the Agent Tool boundary",
            )
        if risk.effective_risk <= RiskLevel.R1:
            return AdmissionDecision(route=AdmissionRoute.EXECUTE_NOW, risk=risk)

        allowed_sources = frozenset(contract.allowed_decision_sources)
        enabled_sources = frozenset(context.enabled_decision_sources)
        if context.mode is SupervisionMode.ASK_ME:
            if DecisionSource.HUMAN not in allowed_sources:
                return _deny(
                    "DECISION_SOURCE_NOT_ALLOWED",
                    "Tool does not allow Human decisions",
                )
            return AdmissionDecision(route=AdmissionRoute.REQUIRE_HUMAN, risk=risk)
        if context.mode is SupervisionMode.REVIEW_FOR_ME:
            if (
                DecisionSource.AI in allowed_sources
                and DecisionSource.AI in enabled_sources
            ):
                return AdmissionDecision(route=AdmissionRoute.REQUIRE_AI, risk=risk)
            if DecisionSource.HUMAN in allowed_sources:
                return AdmissionDecision(route=AdmissionRoute.REQUIRE_HUMAN, risk=risk)
            return _deny(
                "DECISION_SOURCE_DISABLED",
                "AI decision source is not enabled",
            )
        return _deny(
            "FULL_ACCESS_DISABLED",
            "full_access requires a separately implemented execution grant",
        )


def _deny(code: str, reason: str) -> AdmissionDecision:
    return AdmissionDecision(
        route=AdmissionRoute.DENY,
        error_code=code,
        reason=reason,
    )


_DATA_SOURCE_OBJECT = re.compile(r"数据\s*源|\bdata[\s_-]*sources?\b|\bdatasources?\b")
_DATA_SOURCE_CREATE_ACTION = re.compile(
    r"创建|新建|新增|添加|登记|注册|接入|"
    r"\bcreate\b|\badd\b|\bregister\b|\bset\s*up\b"
)
_DIRECT_REQUEST = re.compile(
    r"帮我|替我|给我|请(?!问|告诉|说明|介绍)(?:你)?|麻烦(?:你)?|"
    r"我(?:想|要|需要)|需要你|"
    r"\bplease\b|\bi\s+(?:want|need)(?:\s+you)?\s+to\b|"
    r"\b(?:can|could|would)\s+you\b|\bgo\s+ahead\s+and\b"
)
_NEGATION = re.compile(
    r"不要|别|无需|不需要|不必|禁止|取消|"
    r"\bdo\s+not\b|\bdon['’]?t\b|\bnever\b|\bno\s+need\s+to\b"
)
_HOW_TO = re.compile(
    r"怎么|如何|怎样|需要什么|要什么|流程|步骤|教程|方法|"
    r"\bhow\s+to\b|\bwhat\s+(?:is|required|do i need)\b"
)
_MATCH_RESUME_OBJECT = re.compile(
    r"简历|候选人|候选者|人才|\bresume\b|\bcandidate\b|\bapplicant\b"
)
_MATCH_JOB_OBJECT = re.compile(r"岗位|职位|职务|\bjob\b|\brole\b|\bposition\b")
_MATCH_ACTION = re.compile(
    r"匹配(?:度)?|适配(?:度)?|契合(?:度)?|能力差距|差距分析|人岗|"
    r"分析|评估|计算|对比|比较|"
    r"\bmatch(?:ing)?\b|\bfit\b|\bgap\s*analysis\b|\bcompare\b|\bassess\b"
)
_LEADING_MATCH_ACTION = re.compile(
    r"匹配|分析|评估|计算|对比|比较|创建|生成|"
    r"\bmatch\b|\banaly[sz]e\b|\bassess\b|\bcompare\b|\bcreate\b|\bgenerate\b"
)
_JOB_POSTING_OBJECT = re.compile(
    r"\bjd\b|职位描述|岗位描述|招聘信息|招聘职位|岗位|职位|"
    r"\bjob\s+descriptions?\b|\bjob\s+postings?\b|\bjobs?\b",
    re.IGNORECASE,
)
_JOB_POSTING_IMPORT_ACTION = re.compile(
    r"导入|录入|上传|提交|入库|"
    r"\bimport\b|\bingest\b|\bupload\b|\bsubmit\b",
    re.IGNORECASE,
)

_GRAPH_OBJECT = re.compile(
    r"知识图谱|岗位图谱|职位图谱|图谱|"
    r"\bknowledge\s+graphs?\b|\bjob\s+graphs?\b|\bgraphs?\b"
)
_GRAPH_GENERATE_ACTION = re.compile(
    r"生成|构建|重建|同步|投影|刷新|"
    r"\bgenerate\b|\bbuild\b|\brebuild\b|\bsync\b|\bproject\b|\brefresh\b"
)
_EMERGING_OBJECT = re.compile(
    r"新兴岗位|新兴职位|新兴角色|萌芽岗位|新岗位|岗位发现|"
    r"\bemerging\s*roles?\b|\bnovel\s*roles?\b|\bnew\s*roles?\b|\bnewly\s+emerging\b"
)
_EMERGING_ANALYZE_ACTION = re.compile(
    r"发现|识别|挖掘|分析|扫描|排查|"
    r"\bdiscover\b|\bidentify\b|\bdetect\b|\banaly[sz]e\b|\bscan\b|\bfind\s+new\b"
)


def _explicit_data_source_create_intent(user_message: str) -> bool:
    normalized = " ".join(unicodedata.normalize("NFKC", user_message).lower().split())
    object_match = _DATA_SOURCE_OBJECT.search(normalized)
    action_match = _DATA_SOURCE_CREATE_ACTION.search(normalized)
    if object_match is None or action_match is None:
        return False

    left, right = sorted((object_match, action_match), key=lambda match: match.start())
    between = normalized[left.end() : right.start()]
    if len(between) > 32 or re.search(r"[,，。.!！?？;；]", between):
        return False

    prefix = normalized[: left.start()]
    nearby_prefix = prefix[-24:]
    negation = _NEGATION.search(nearby_prefix)
    if negation is not None:
        return False

    direct_request = _DIRECT_REQUEST.search(prefix)
    if _HOW_TO.search(normalized) is not None and direct_request is None:
        return False
    if direct_request is not None:
        return True

    leading = normalized.lstrip(" ,.!?，。！？:：;；")
    leading = re.sub(r"^(?:请(?:你)?|麻烦(?:你)?|现在|直接|立即|马上)\s*", "", leading)
    leading_action = _DATA_SOURCE_CREATE_ACTION.match(leading)
    return leading_action is not None


def _explicit_matching_create_intent(user_message: str) -> bool:
    normalized = " ".join(unicodedata.normalize("NFKC", user_message).lower().split())
    resume_match = _MATCH_RESUME_OBJECT.search(normalized)
    job_match = _MATCH_JOB_OBJECT.search(normalized)
    action_match = _MATCH_ACTION.search(normalized)
    if resume_match is None or job_match is None or action_match is None:
        return False

    first_boundary = min(
        resume_match.start(),
        job_match.start(),
        action_match.start(),
    )
    if _NEGATION.search(normalized[: action_match.end()]) is not None:
        return False
    direct_request = _DIRECT_REQUEST.search(normalized[: first_boundary + 1])
    if _HOW_TO.search(normalized) is not None and direct_request is None:
        return False
    if direct_request is not None:
        return True

    leading = normalized.lstrip(" ,.!?，。！？:：;；")
    leading = re.sub(r"^(?:请(?:你)?|麻烦(?:你)?|现在|直接|立即|马上)\s*", "", leading)
    return _LEADING_MATCH_ACTION.match(leading) is not None


def _explicit_job_postings_import_intent(user_message: str) -> bool:
    return _explicit_object_action_intent(
        user_message,
        object_pattern=_JOB_POSTING_OBJECT,
        action_pattern=_JOB_POSTING_IMPORT_ACTION,
    )


def _explicit_job_graph_generate_intent(user_message: str) -> bool:
    return _explicit_object_action_intent(
        user_message,
        object_pattern=_GRAPH_OBJECT,
        action_pattern=_GRAPH_GENERATE_ACTION,
    )


def _explicit_emerging_analyze_intent(user_message: str) -> bool:
    return _explicit_object_action_intent(
        user_message,
        object_pattern=_EMERGING_OBJECT,
        action_pattern=_EMERGING_ANALYZE_ACTION,
    )


def _explicit_object_action_intent(
    user_message: str,
    *,
    object_pattern: re.Pattern[str],
    action_pattern: re.Pattern[str],
) -> bool:
    normalized = " ".join(unicodedata.normalize("NFKC", user_message).lower().split())
    object_match = object_pattern.search(normalized)
    action_match = action_pattern.search(normalized)
    if object_match is None or action_match is None:
        return False
    if _NEGATION.search(normalized[: action_match.end()]) is not None:
        return False
    first_boundary = min(object_match.start(), action_match.start())
    direct_request = _DIRECT_REQUEST.search(normalized[: first_boundary + 1])
    if _HOW_TO.search(normalized) is not None and direct_request is None:
        return False
    if direct_request is not None:
        return True
    leading = normalized.lstrip(" ,.!?，。！？:：;；")
    leading = re.sub(r"^以.{1,32}?身份\s*", "", leading)
    leading = re.sub(r"^(?:请(?:你)?|麻烦(?:你)?|现在|直接|立即|马上)\s*", "", leading)
    if action_pattern.match(leading) is not None:
        return True
    return bool(re.match(r"^(?:向|为|把|将)", leading) and action_match.start() <= 64)


_EXPLICIT_TOOL_INTENT_RULES = {
    ("data_sources.create", "1"): (
        _explicit_data_source_create_intent,
        "creating a data source",
    ),
    ("matching.create_match", "1"): (
        _explicit_matching_create_intent,
        "creating a person-to-job matching analysis",
    ),
    ("job_postings.import", "1"): (
        _explicit_job_postings_import_intent,
        "creating a JD import task",
    ),
    ("graphs.generate_job", "1"): (
        _explicit_job_graph_generate_intent,
        "queueing a Job graph projection",
    ),
    ("emerging_jobs.analyze", "1"): (
        _explicit_emerging_analyze_intent,
        "running an emerging-role discovery analysis",
    ),
}


def explicit_tool_intent(
    tool_name: str,
    tool_version: str,
    user_message: str,
) -> tuple[bool, str] | None:
    """Return the canonical explicit-intent decision for one governed Tool.

    ``None`` means the exact Tool version has no additional intent rule. Both
    Planner routing and post-planning admission consume this function so a
    write cannot be visible to the model yet rejected by a different regex.
    """

    rule = _EXPLICIT_TOOL_INTENT_RULES.get((tool_name, tool_version))
    if rule is None:
        return None
    predicate, object_name = rule
    return predicate(user_message), object_name


def requested_governed_tools(user_message: str) -> tuple[tuple[str, str], ...]:
    """Return governed writes that the current message explicitly requests."""

    return tuple(
        exact_ref
        for exact_ref, (predicate, _object_name) in _EXPLICIT_TOOL_INTENT_RULES.items()
        if predicate(user_message)
    )


__all__ = [
    "AdmissionDecision",
    "AutomaticToolDecisionService",
    "explicit_tool_intent",
    "requested_governed_tools",
    "ToolAdmissionService",
    "ToolIntentDecision",
]
