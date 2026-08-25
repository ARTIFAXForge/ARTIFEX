"""Provider-neutral Planner adapter over the existing StructuredLLMRuntime."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
import json
import math
import re
import unicodedata
from typing import Any, Protocol

from openai import (
    APIConnectionError,
    APIError,
    APIResponseValidationError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    PermissionDeniedError,
    RateLimitError,
)
from loguru import logger
from pydantic import ValidationError

from artifex.agent.contracts import (
    PlannerRequest,
    PlannerTurn,
    PlannerTurnKind,
    ProposedToolCall,
    RiskLevel,
    ToolCatalogEntry,
)
from artifex.core.reasoning import ReasoningEffort
from artifex.llm import (
    LLMCapacityLimiter,
    LLMToolCall,
    LLMToolDefinition,
    LLMUsage,
    LLMUsageAccumulator,
    StructuredLLMRuntime,
    StructuredOutputError,
    StructuredOutputRetry,
    UnsupportedReasoningEffortError,
)
from artifex.llm.prompts.agent import (
    AGENT_PLANNER_INSTRUCTIONS,
    AGENT_PLANNER_PROMPT_VERSION,
    render_agent_planner_prompt,
)


@dataclass(frozen=True, slots=True)
class PlannedTurn:
    turn: PlannerTurn
    usage: LLMUsage
    model_name: str
    prompt_version: str = AGENT_PLANNER_PROMPT_VERSION


class AgentTurnPlanner(Protocol):
    async def plan(self, request: PlannerRequest) -> PlannedTurn: ...


class PlannerExecutionError(RuntimeError):
    """Expected Planner failure retaining usage already consumed."""

    def __init__(self, error_code: str, usage: LLMUsage) -> None:
        super().__init__(error_code)
        self.error_code = error_code
        self.usage = usage


class StructuredAgentTurnPlanner:
    """Run one bounded planning turn without exposing Provider SDK types."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        capacity_limiter: LLMCapacityLimiter,
        *,
        timeout_seconds: float = 60.0,
        retries: int = 1,
        model_settings: Mapping[str, Any] | None = None,
        reasoning_settings_factory: (
            Callable[[ReasoningEffort], Mapping[str, Any]] | None
        ) = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("planner timeout must be positive")
        if retries < 0:
            raise ValueError("planner retries cannot be negative")
        self._runtime = runtime
        self._capacity_limiter = capacity_limiter
        self._timeout_seconds = timeout_seconds
        self._retries = retries
        self._model_settings = dict(model_settings or {})
        self._reasoning_settings_factory = reasoning_settings_factory

    async def plan(self, request: PlannerRequest) -> PlannedTurn:
        direct_conversation = _is_direct_conversation(request.user_message)
        selected_tools = _select_task_tools(request)
        planning_request = request.model_copy(update={"tools": selected_tools})
        expected_tools = {(tool.name, tool.version) for tool in selected_tools}
        catalog_by_ref = {(tool.name, tool.version): tool for tool in selected_tools}
        native_tools, native_tool_catalog = (
            ((), {}) if direct_conversation else _native_tool_catalog(selected_tools)
        )
        retries = min(self._retries, request.remaining_llm_requests - 1)
        usage = LLMUsageAccumulator()
        model_settings = dict(self._model_settings)
        if request.reasoning_effort is not None:
            if self._reasoning_settings_factory is None:
                raise PlannerExecutionError(
                    "PLANNER_REASONING_EFFORT_UNSUPPORTED",
                    LLMUsage(),
                )
            try:
                model_settings = dict(
                    self._reasoning_settings_factory(request.reasoning_effort)
                )
            except UnsupportedReasoningEffortError as error:
                raise PlannerExecutionError(
                    "PLANNER_REASONING_EFFORT_UNSUPPORTED",
                    LLMUsage(),
                ) from error

        def validate_tools(turn: PlannerTurn) -> PlannerTurn:
            if turn.kind is not PlannerTurnKind.TOOL_CALLS:
                return turn
            if direct_conversation:
                raise StructuredOutputRetry("问候、致谢和能力咨询不得调用 Tool")
            unknown = [
                f"{call.tool_name}@{call.tool_version}"
                for call in turn.tool_calls
                if (call.tool_name, call.tool_version) not in expected_tools
            ]
            if unknown:
                raise StructuredOutputRetry(
                    "Tool 不在当前精确版本目录中: " + ", ".join(unknown)
                )

            used_call_ids = {
                observation.call_id for observation in request.observations
            }
            normalized_calls: list[ProposedToolCall] = []
            for index, call in enumerate(turn.tool_calls, start=1):
                catalog_entry = catalog_by_ref[(call.tool_name, call.tool_version)]
                arguments = _normalize_tool_arguments(
                    call.arguments,
                    catalog_entry.input_schema,
                )
                error = _tool_argument_error(arguments, catalog_entry.input_schema)
                if error is not None:
                    raise StructuredOutputRetry(
                        f"Tool {call.tool_name}@{call.tool_version} 的"
                        f"参数不符合 input_schema: {error}"
                    )
                if arguments != call.arguments:
                    call = call.model_copy(update={"arguments": arguments})
                if call.call_id in used_call_ids:
                    call = call.model_copy(
                        update={
                            "call_id": _generated_call_id(
                                request,
                                index=index,
                                tool_name=call.tool_name,
                            )
                        }
                    )
                used_call_ids.add(call.call_id)
                normalized_calls.append(call)
            return turn.model_copy(update={"tool_calls": tuple(normalized_calls)})

        def adapt_native_calls(
            calls: tuple[LLMToolCall, ...],
        ) -> Mapping[str, Any]:
            proposed: list[dict[str, Any]] = []
            for index, call in enumerate(calls, start=1):
                tool = native_tool_catalog.get(call.name)
                if tool is None:
                    raise StructuredOutputRetry(
                        f"Provider 返回了未声明的原生 Tool: {call.name}"
                    )
                call_id = call.call_id
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", call_id):
                    call_id = _generated_call_id(
                        request,
                        index=index,
                        tool_name=tool.name,
                    )
                proposed.append(
                    {
                        "call_id": call_id,
                        "tool_name": tool.name,
                        "tool_version": tool.version,
                        "arguments": call.arguments,
                    }
                )
            return {"kind": "tool_calls", "tool_calls": proposed}

        try:
            async with self._capacity_limiter.semaphore:
                async with asyncio.timeout(self._timeout_seconds):
                    prompt = render_agent_planner_prompt(
                        planning_request.model_dump(
                            mode="json",
                            exclude={"reasoning_effort"},
                        )
                    )
                    try:
                        result = await self._runtime.run(
                            output_type=PlannerTurn,
                            instructions=AGENT_PLANNER_INSTRUCTIONS,
                            prompt=prompt,
                            output_validator=validate_tools,
                            retries=retries,
                            model_settings=model_settings,
                            usage=usage,
                            tools=native_tools,
                            tool_choice="auto" if native_tools else None,
                            tool_call_adapter=(
                                adapt_native_calls if native_tools else None
                            ),
                        )
                    except APIError as error:
                        if not (
                            native_tools
                            and _native_tool_protocol_rejected(error)
                            and usage.requests < request.remaining_llm_requests
                        ):
                            raise
                        logger.warning(
                            "Agent Planner native Tool protocol rejected; "
                            "retrying bounded prompted Tool selection: "
                            "run_id={} provider={} model={} status_code={} summary={}",
                            request.run_id,
                            _runtime_value(self._runtime, "provider"),
                            _runtime_value(self._runtime, "model_name"),
                            _provider_status_code(error) or "<missing>",
                            _safe_provider_error_summary(error),
                        )
                        fallback_retries = min(
                            self._retries,
                            request.remaining_llm_requests - usage.requests - 1,
                        )
                        result = await self._runtime.run(
                            output_type=PlannerTurn,
                            instructions=AGENT_PLANNER_INSTRUCTIONS,
                            prompt=prompt,
                            output_validator=validate_tools,
                            retries=fallback_retries,
                            model_settings=model_settings,
                            usage=usage,
                        )
        except asyncio.CancelledError:
            raise
        except StructuredOutputError as error:
            raise PlannerExecutionError(
                "PLANNER_OUTPUT_INVALID",
                error.usage,
            ) from error
        except (StructuredOutputRetry, ValidationError) as error:
            raise PlannerExecutionError(
                "PLANNER_OUTPUT_INVALID",
                usage.snapshot(),
            ) from error
        except TimeoutError as error:
            raise PlannerExecutionError(
                "PLANNER_TIMEOUT",
                usage.snapshot(),
            ) from error
        except APIError as error:
            logger.error(
                "Agent Planner provider error: run_id={} request_id={} stage={} "
                "provider={} model={} base_url={} timeout_seconds={} "
                "output_strategy={} request_capabilities={} "
                "tools_requested={} tool_choice={} response_format={} "
                "status_code={} error_type={} provider_code={} provider_type={} "
                "param={} provider_request_id={} summary={}",
                request.run_id,
                request.request_id or "<missing>",
                _provider_failure_stage(error),
                _runtime_value(self._runtime, "provider"),
                _runtime_value(self._runtime, "model_name"),
                _safe_base_url(_runtime_value(self._runtime, "base_url")),
                _runtime_value(self._runtime, "timeout_seconds") or "<unknown>",
                _runtime_value(self._runtime, "output_strategy"),
                _safe_runtime_capabilities(self._runtime),
                len(selected_tools),
                "auto" if native_tools else "none",
                _runtime_response_format(
                    self._runtime,
                    native_tools=bool(native_tools),
                ),
                _provider_status_code(error) or "<missing>",
                type(error).__name__,
                _safe_provider_field(error, "code") or "<missing>",
                _safe_provider_field(error, "type") or "<missing>",
                _safe_provider_field(error, "param") or "<missing>",
                _provider_request_id(error) or "<missing>",
                _safe_provider_error_summary(error),
            )
            raise PlannerExecutionError(
                _provider_error_code(error),
                usage.snapshot(),
            ) from error
        return PlannedTurn(
            turn=result.output,
            usage=result.usage,
            model_name=result.model_name,
        )


_MAX_ROUTED_TOOLS = 10
_TOOL_ROUTE_GROUPS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("数据源", "data_source", "采集", "抓取", "探测"),
        (
            "data_sources.search",
            "source_discovery.runs",
            "imports.status",
            "data_sources.create",
        ),
    ),
    (
        ("导入", "import"),
        (
            "imports.status",
            "data_sources.search",
            "job_postings.import",
            "source_discovery.runs",
        ),
    ),
    (
        ("匹配", "适合", "胜任", "人岗", "matching"),
        (
            "matching.search",
            "matching.create_match",
            "jobs.search",
            "resumes.search",
            "resumes.profile",
            "recommendations.get",
            "learning_paths.get",
        ),
    ),
    (
        ("简历", "resume", "候选人"),
        (
            "resumes.search",
            "resumes.profile",
            "matching.search",
            "matching.create_match",
            "jobs.search",
        ),
    ),
    (
        ("推荐", "建议", "提升", "recommendation"),
        (
            "recommendations.get",
            "matching.search",
            "learning_paths.get",
            "skills.search",
        ),
    ),
    (
        ("学习", "路径", "成长", "每周", "learning"),
        (
            "learning_paths.get",
            "recommendations.get",
            "matching.search",
            "skills.search",
        ),
    ),
    (
        ("图谱", "graph", "知识关系"),
        (
            "graphs.get_job",
            "graphs.get_field",
            "jobs.search",
            "fields.search",
            "skills.search",
            "graphs.generate_job",
        ),
    ),
    (
        ("质量", "评分", "rubric", "quality"),
        ("jobs.quality", "jobs.search", "jobs.status", "evaluations.get"),
    ),
    (
        ("在招", "下线", "关闭", "是否有效", "招聘状态"),
        ("jobs.status", "jobs.search", "jobs.quality"),
    ),
    (
        ("演化", "变化", "变动", "市场趋势", "evolution"),
        (
            "jobs.evolution.get",
            "jobs.search",
            "ecosystem.trends",
            "emerging_jobs.candidates",
        ),
    ),
    (
        ("生态", "技术趋势", "新技术", "ecosystem"),
        (
            "ecosystem.trends",
            "skills.search",
            "jobs.evolution.get",
            "emerging_jobs.candidates",
        ),
    ),
    (
        ("新兴", "新职业", "emerging"),
        (
            "emerging_jobs.candidates",
            "emerging_jobs.analyze",
            "ecosystem.trends",
            "jobs.search",
        ),
    ),
    (
        ("评测", "测评", "benchmark", "evaluation"),
        ("evaluations.get", "jobs.quality", "jobs.search"),
    ),
    (
        ("领域", "方向", "field", "行业"),
        ("fields.search", "jobs.search", "graphs.get_field", "skills.search"),
    ),
    (
        ("技能", "能力", "技术栈", "别名", "同义词", "skill"),
        (
            "skills.search",
            "jobs.search",
            "graphs.get_job",
            "resumes.profile",
            "fields.search",
        ),
    ),
    (
        ("岗位", "职位", "招聘", "职业", "jd", "job"),
        ("jobs.search", "fields.search", "skills.search"),
    ),
    (
        ("联网", "网页", "外网", "公开", "新闻", "最新", "web"),
        ("web.search",),
    ),
)


def _select_task_tools(request: PlannerRequest) -> tuple[ToolCatalogEntry, ...]:
    """Keep the model's exact-version catalog focused on the current user goal."""

    message = request.user_message.casefold()
    if len(request.tools) <= _MAX_ROUTED_TOOLS:
        return tuple(
            tool
            for tool in request.tools
            if tool.risk_level <= RiskLevel.R1
            or _requested_write_tool(tool.name, message)
        )

    scores: dict[str, int] = {}
    for keywords, names in _TOOL_ROUTE_GROUPS:
        if not any(keyword in message for keyword in keywords):
            continue
        for position, name in enumerate(names):
            scores[name] = scores.get(name, 0) + 100 - position * 7

    for tool in request.tools:
        if tool.name.casefold() in message:
            scores[tool.name] = scores.get(tool.name, 0) + 250

    for observation in request.observations[-3:]:
        scores[observation.tool_name] = scores.get(observation.tool_name, 0) + 90

    ranked = [
        tool
        for tool in request.tools
        if scores.get(tool.name, 0) > 0
        and (
            tool.risk_level <= RiskLevel.R1
            or _requested_write_tool(tool.name, message)
        )
    ]
    if not ranked:
        ranked = [tool for tool in request.tools if tool.risk_level <= RiskLevel.R1]
    ranked.sort(key=lambda tool: (-scores.get(tool.name, 0), tool.name, tool.version))
    return tuple(ranked[:_MAX_ROUTED_TOOLS])


def _requested_write_tool(tool_name: str, message: str) -> bool:
    if tool_name == "data_sources.create":
        if _historical_read_request(
            message,
            "创建的数据源",
            "新建的数据源",
            "新增的数据源",
            "添加的数据源",
            "登记的数据源",
            "数据源记录",
            "数据源历史",
            "创建记录",
            "创建结果",
        ):
            return False
        return "数据源" in message and any(
            word in message for word in ("创建", "新建", "新增", "添加", "登记")
        )
    if tool_name == "job_postings.import":
        if "导入" not in message:
            return False
        if any(
            phrase in message
            for phrase in (
                "进度",
                "状态",
                "导入结果",
                "完成情况",
                "是否完成",
                "有没有完成",
                "失败数量",
                "成功数量",
                "处理数量",
                "任务详情",
                "任务记录",
            )
        ):
            return False
        return "导入任务" not in message or not any(
            word in message for word in ("查看", "查询", "检查", "列出", "获取")
        )
    if tool_name == "matching.create_match":
        if _historical_read_request(
            message,
            "匹配记录",
            "匹配结果",
            "匹配历史",
            "已有匹配",
            "现有匹配",
            "之前的匹配",
        ) and not any(
            phrase in message
            for phrase in ("创建匹配", "新建匹配", "开始匹配", "重新匹配", "并创建")
        ):
            return False
        return any(
            word in message for word in ("匹配", "适合", "胜任", "评估")
        ) and any(
            word in message for word in ("简历", "候选人", "人岗", "resume")
        ) and not any(
            phrase in message for phrase in ("已有匹配", "查看匹配", "匹配结果")
        )
    if tool_name == "graphs.generate_job":
        if _historical_read_request(
            message,
            "已有",
            "现有",
            "之前",
            "历史",
            "生成的",
            "重建的",
            "同步的",
            "构建的",
        ) and not any(
            phrase in message for phrase in ("并生成", "后生成", "重新生成")
        ):
            return False
        return "图谱" in message and any(
            word in message for word in ("生成", "重建", "同步", "构建")
        )
    if tool_name == "emerging_jobs.analyze":
        if _historical_read_request(
            message,
            "已有",
            "现有",
            "之前",
            "历史",
            "记录",
            "结果",
        ) and not any(
            phrase in message for phrase in ("并运行", "重新运行", "开始分析")
        ):
            return False
        return any(
            word in message for word in ("新兴", "新职业", "emerging")
        ) and any(
            word in message for word in ("运行", "发现", "识别", "挖掘", "分析")
        ) and "已有" not in message
    return False


def _historical_read_request(message: str, *history_markers: str) -> bool:
    return any(
        word in message for word in ("查看", "查询", "检查", "列出", "获取", "显示")
    ) and any(marker in message for marker in history_markers)


def _provider_error_code(error: Exception) -> str:
    if isinstance(error, (TimeoutError, APITimeoutError)):
        return "PLANNER_TIMEOUT"
    if isinstance(error, RateLimitError):
        return "PLANNER_RATE_LIMITED"
    if isinstance(error, (APIConnectionError, InternalServerError)):
        return "PLANNER_PROVIDER_UNAVAILABLE"
    if isinstance(error, APIResponseValidationError):
        return "PLANNER_PROVIDER_RESPONSE_INVALID"
    if isinstance(error, AuthenticationError):
        return "PLANNER_PROVIDER_AUTHENTICATION_FAILED"
    if isinstance(error, PermissionDeniedError):
        return "PLANNER_PROVIDER_PERMISSION_DENIED"
    if isinstance(error, BadRequestError):
        return "PLANNER_PROVIDER_REQUEST_INVALID"
    return "PLANNER_PROVIDER_ERROR"


def _is_direct_conversation(message: str) -> bool:
    """Keep native Tool choice unavailable for clearly non-actionable messages."""

    normalized = unicodedata.normalize("NFKC", message).casefold().strip()
    normalized = re.sub(r"[\s,，。.!！?？~～:：;；、]+", "", normalized)
    if not normalized:
        return False
    if re.fullmatch(
        r"(?:你好|您好|嗨|哈喽|在吗|早上好|上午好|下午好|晚上好|"
        r"谢谢|感谢|再见|拜拜|hello|hi|hey|goodmorning|goodafternoon|"
        r"goodevening|thanks|thankyou|bye)",
        normalized,
    ):
        return True
    if re.fullmatch(
        r"(?:你|您)?(?:能|会|可以|能够|可不可以|能不能)?(?:帮我)?"
        r"(?:做|干|提供|处理)(?:点)?(?:什么|啥|哪些|那些)"
        r"(?:事|事情|工作|功能|服务|任务)?",
        normalized,
    ):
        return True
    return normalized in {
        "介绍一下你的功能",
        "介绍一下你的能力",
        "你有什么功能",
        "你有哪些功能",
        "你有什么能力",
        "你有哪些能力",
        "whatcanyoudo",
        "whatareyourcapabilities",
    }


def _native_tool_protocol_rejected(error: APIError) -> bool:
    if isinstance(error, (RateLimitError, AuthenticationError, PermissionDeniedError)):
        return False
    status_code = _provider_status_code(error)
    if status_code not in {None, 400, 404, 422} and not isinstance(
        error,
        APIResponseValidationError,
    ):
        return False
    diagnostic = _safe_provider_error_summary(error).casefold()
    return any(
        marker in diagnostic
        for marker in (
            "tool",
            "function",
            "response_format",
            "function_call",
            "not support",
            "unsupported",
        )
    )


def _native_tool_catalog(
    entries: tuple[ToolCatalogEntry, ...],
) -> tuple[tuple[LLMToolDefinition, ...], dict[str, ToolCatalogEntry]]:
    definitions: list[LLMToolDefinition] = []
    catalog: dict[str, ToolCatalogEntry] = {}
    for entry in entries:
        name = entry.name.replace(".", "__")
        version = entry.version.replace(".", "_")
        provider_name = f"{name}__v{version}"
        if len(provider_name) > 64:
            digest = sha256(provider_name.encode()).hexdigest()[:12]
            provider_name = f"{provider_name[:51]}_{digest}"
        if provider_name in catalog:
            raise ValueError("不同精确版本 Tool 映射到了相同 provider 函数名称")
        catalog[provider_name] = entry
        definitions.append(
            LLMToolDefinition(
                name=provider_name,
                description=(
                    f"Exact ARTIFEX tool {entry.name}@{entry.version}. "
                    f"{entry.description}"
                ),
                input_schema=entry.input_schema,
            )
        )
    return tuple(definitions), catalog


def _generated_call_id(
    request: PlannerRequest,
    *,
    index: int,
    tool_name: str,
) -> str:
    payload = json.dumps(
        (request.run_id, request.turn_number, index, tool_name),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    digest = sha256(payload.encode()).hexdigest()[:16]
    return f"call_{request.turn_number}_{index}_{digest}"


def _tool_argument_error(
    arguments: Mapping[str, Any],
    schema: Mapping[str, Any],
) -> str | None:
    """Catch common model mistakes; typed Tool execution owns full validation."""

    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        return None
    if schema.get("additionalProperties") is False:
        unexpected = sorted(set(arguments) - set(properties))
        if unexpected:
            return "未声明字段 " + ", ".join(unexpected)
    required = schema.get("required")
    if isinstance(required, list):
        missing = [name for name in required if name not in arguments]
        if missing:
            return "缺少必填字段 " + ", ".join(str(name) for name in missing)
    alternatives = schema.get("anyOf")
    if isinstance(alternatives, list):
        required_options = [
            option.get("required")
            for option in alternatives
            if isinstance(option, Mapping) and isinstance(option.get("required"), list)
        ]
        if required_options and not any(
            all(arguments.get(name) not in (None, "", [], (), {}) for name in names)
            for names in required_options
        ):
            return "至少需要填写一个有效搜索条件"
    return _schema_value_error(arguments, schema, root_schema=schema, path="")


def _normalize_tool_arguments(
    arguments: Mapping[str, Any],
    schema: Mapping[str, Any],
) -> dict[str, Any]:
    """Repair unambiguous provider stringified scalars before Tool admission."""

    normalized = _normalize_schema_value(arguments, schema, root_schema=schema)
    return dict(normalized) if isinstance(normalized, Mapping) else dict(arguments)


def _normalize_schema_value(
    value: Any,
    schema: Mapping[str, Any],
    *,
    root_schema: Mapping[str, Any],
) -> Any:
    resolved = _resolve_schema_reference(schema, root_schema)
    alternatives = resolved.get("anyOf")
    if isinstance(alternatives, list):
        typed_alternatives = [
            _resolve_schema_reference(candidate, root_schema)
            for candidate in alternatives
            if isinstance(candidate, Mapping)
            and ("type" in candidate or "$ref" in candidate or "enum" in candidate)
        ]
        for candidate in typed_alternatives:
            if _schema_matches_json_type(value, candidate):
                return _normalize_schema_value(
                    value,
                    candidate,
                    root_schema=root_schema,
                )
        for candidate in typed_alternatives:
            normalized = _normalize_schema_value(
                value,
                candidate,
                root_schema=root_schema,
            )
            if _schema_matches_json_type(normalized, candidate):
                return normalized

    expected_type = resolved.get("type")
    if expected_type == "integer":
        if isinstance(value, str) and re.fullmatch(r"[+-]?[0-9]+", value.strip()):
            return int(value.strip())
        if isinstance(value, float) and math.isfinite(value) and value.is_integer():
            return int(value)
    elif expected_type == "number" and isinstance(value, str):
        try:
            normalized_number = float(value.strip())
        except ValueError:
            return value
        if math.isfinite(normalized_number):
            return normalized_number
    elif expected_type == "boolean" and isinstance(value, str):
        lowered = value.strip().casefold()
        if lowered in {"true", "false"}:
            return lowered == "true"
    elif expected_type == "array" and isinstance(value, list):
        item_schema = resolved.get("items")
        if isinstance(item_schema, Mapping):
            return [
                _normalize_schema_value(item, item_schema, root_schema=root_schema)
                for item in value
            ]
    elif isinstance(value, Mapping):
        properties = resolved.get("properties")
        if isinstance(properties, Mapping):
            return {
                name: (
                    _normalize_schema_value(
                        item,
                        properties[name],
                        root_schema=root_schema,
                    )
                    if isinstance(properties.get(name), Mapping)
                    else item
                )
                for name, item in value.items()
            }
    return value


def _schema_value_error(
    value: Any,
    schema: Mapping[str, Any],
    *,
    root_schema: Mapping[str, Any],
    path: str,
) -> str | None:
    resolved = _resolve_schema_reference(schema, root_schema)
    label = path or "参数"
    alternatives = resolved.get("anyOf")
    if isinstance(alternatives, list) and any(
        isinstance(candidate, Mapping)
        and ("type" in candidate or "$ref" in candidate or "enum" in candidate)
        for candidate in alternatives
    ):
        candidate_errors = [
            _schema_value_error(
                value,
                candidate,
                root_schema=root_schema,
                path=path,
            )
            for candidate in alternatives
            if isinstance(candidate, Mapping)
        ]
        if candidate_errors and all(error is not None for error in candidate_errors):
            non_null_errors = [
                error
                for candidate, error in zip(
                    alternatives, candidate_errors, strict=False
                )
                if isinstance(candidate, Mapping)
                and candidate.get("type") != "null"
                and error is not None
            ]
            return non_null_errors[0] if non_null_errors else f"{label} 类型不正确"
        return None

    expected_type = resolved.get("type")
    if isinstance(expected_type, str) and not _schema_matches_json_type(
        value, resolved
    ):
        return f"{label} 应为 {expected_type}"

    allowed_values = resolved.get("enum")
    if isinstance(allowed_values, list) and value not in allowed_values:
        return f"{label} 不在允许的枚举值中"
    if "const" in resolved and value != resolved["const"]:
        return f"{label} 不符合固定值"

    if isinstance(value, Mapping):
        properties = resolved.get("properties")
        if not isinstance(properties, Mapping):
            return None
        if resolved.get("additionalProperties") is False:
            unexpected = sorted(set(value) - set(properties))
            if unexpected:
                return f"{label} 包含未声明字段 " + ", ".join(unexpected)
        required = resolved.get("required")
        if isinstance(required, list):
            missing = [name for name in required if name not in value]
            if missing:
                return f"{label} 缺少必填字段 " + ", ".join(
                    str(name) for name in missing
                )
        for name, property_value in value.items():
            property_schema = properties.get(name)
            if not isinstance(property_schema, Mapping):
                continue
            property_path = f"{path}.{name}" if path else str(name)
            error = _schema_value_error(
                property_value,
                property_schema,
                root_schema=root_schema,
                path=property_path,
            )
            if error is not None:
                return error
    elif isinstance(value, list):
        minimum = resolved.get("minItems")
        maximum = resolved.get("maxItems")
        if isinstance(minimum, int) and len(value) < minimum:
            return f"{label} 至少需要 {minimum} 项"
        if isinstance(maximum, int) and len(value) > maximum:
            return f"{label} 最多允许 {maximum} 项"
        item_schema = resolved.get("items")
        if isinstance(item_schema, Mapping):
            for index, item in enumerate(value):
                error = _schema_value_error(
                    item,
                    item_schema,
                    root_schema=root_schema,
                    path=f"{label}[{index}]",
                )
                if error is not None:
                    return error
    elif isinstance(value, str):
        minimum = resolved.get("minLength")
        maximum = resolved.get("maxLength")
        if isinstance(minimum, int) and len(value) < minimum:
            return f"{label} 长度不能少于 {minimum}"
        if isinstance(maximum, int) and len(value) > maximum:
            return f"{label} 长度不能超过 {maximum}"
        pattern = resolved.get("pattern")
        if isinstance(pattern, str) and re.search(pattern, value) is None:
            return f"{label} 格式不正确"
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = resolved.get("minimum")
        maximum = resolved.get("maximum")
        if isinstance(minimum, (int, float)) and value < minimum:
            return f"{label} 不能小于 {minimum}"
        if isinstance(maximum, (int, float)) and value > maximum:
            return f"{label} 不能大于 {maximum}"
    return None


def _resolve_schema_reference(
    schema: Mapping[str, Any],
    root_schema: Mapping[str, Any],
) -> Mapping[str, Any]:
    reference = schema.get("$ref")
    if not isinstance(reference, str) or not reference.startswith("#/$defs/"):
        return schema
    definitions = root_schema.get("$defs")
    if not isinstance(definitions, Mapping):
        return schema
    target = definitions.get(reference.removeprefix("#/$defs/"))
    return target if isinstance(target, Mapping) else schema


def _schema_matches_json_type(value: Any, schema: Mapping[str, Any]) -> bool:
    expected_type = schema.get("type")
    if expected_type == "null":
        return value is None
    if expected_type == "object":
        return isinstance(value, Mapping)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return True


def _provider_failure_stage(error: Exception) -> str:
    if isinstance(error, APIResponseValidationError):
        return "provider_response_validation"
    return "provider_request"


def _runtime_value(runtime: object, name: str) -> object:
    return getattr(runtime, name, "<unknown>")


def _safe_base_url(value: object) -> str:
    if not isinstance(value, str) or not value:
        return "<unknown>"
    # The configured URL is not expected to contain credentials, but keep the
    # diagnostic safe if a deployment accidentally includes userinfo/query data.
    value = re.sub(r"(?i)(https?://)([^/@]+):([^/@]+)@", r"\1<redacted>@", value)
    value = value.split("?", 1)[0].split("#", 1)[0]
    return value[:240]


def _safe_runtime_capabilities(runtime: object) -> str:
    capabilities = getattr(runtime, "request_capabilities", None)
    if capabilities is None:
        return "<unknown>"
    values = {
        name: getattr(capabilities, name)
        for name in (
            "max_tokens_parameter",
            "reasoning_enabled_by_default",
            "reasoning_can_be_disabled",
            "reasoning_effort_parameter",
            "system_prompt_role",
        )
        if hasattr(capabilities, name)
    }
    return str(values)[:500]


def _runtime_response_format(runtime: object, *, native_tools: bool = False) -> str:
    if native_tools:
        return "native_tools"
    return (
        '{"type":"json_object"}'
        if getattr(runtime, "output_strategy", None) == "json_object"
        else "prompted_json"
    )


def _provider_request_id(error: Exception) -> str | None:
    request_id = getattr(error, "request_id", None)
    if isinstance(request_id, str) and request_id.strip():
        return request_id.strip()[:160]
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is not None:
        for name in ("x-request-id", "request-id"):
            value = headers.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip()[:160]
    return None


def _provider_status_code(error: Exception) -> int | None:
    value = getattr(error, "status_code", None)
    return value if isinstance(value, int) else None


def _safe_provider_field(error: Exception, name: str) -> str | None:
    value = getattr(error, name, None)
    if not isinstance(value, str) or not value.strip():
        return None
    return _redact_provider_text(value.strip())[:120]


def _safe_provider_error_summary(error: Exception) -> str:
    body = getattr(error, "body", None)
    if isinstance(body, Mapping):
        selected = {
            key: body[key]
            for key in ("message", "error", "code", "type", "param")
            if key in body
        }
        message = str(selected or body)
    elif isinstance(body, str) and body.strip():
        message = body
    else:
        message = str(error).strip()
    message = _redact_provider_text(message)
    message = re.sub(r"\s+", " ", message)
    return message[:500] or "<empty>"


def _redact_provider_text(value: str) -> str:
    value = re.sub(r"(?i)(bearer\s+)[^\s,;]+", r"\1<redacted>", value)
    value = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}\b", "sk-<redacted>", value)
    return value


__all__ = [
    "AgentTurnPlanner",
    "PlannedTurn",
    "PlannerExecutionError",
    "StructuredAgentTurnPlanner",
]
