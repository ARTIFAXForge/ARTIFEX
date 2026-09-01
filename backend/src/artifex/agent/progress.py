"""Safe, durable progress updates for the remote Agent timeline.

The Agent never sends hidden model reasoning to the client.  It emits short
user-facing summaries and redacted Tool metadata through the same append-only
Workspace event stream used for Run recovery and WebSocket downlink.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import re
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from artifex.agent.contracts import (
    AgentInputQuestion,
    ObservationStatus,
    ProposedToolCall,
    ToolObservation,
)
from artifex.agent.security.capability import DataEgressPolicy
from artifex.agent.security.data_egress import validate_query
from artifex.models.agent import AgentRunEventType
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.agent import AgentRunLeaseRepository, RunLeaseClaim
from artifex.storage.postgres.workspace_scope import set_workspace_scope


ProgressPhase = Literal["planning", "tool", "waiting", "finalizing", "error"]
ProgressStatus = Literal[
    "started",
    "succeeded",
    "failed",
    "denied",
    "invalid",
    "waiting_human",
    "waiting_ai",
]
SafeSummary = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=240),
]
SafeIdentifier = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
SafeErrorCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z][A-Za-z0-9_.:-]*$",
    ),
]


class AgentProgressPayload(BaseModel):
    """Bounded event payload; raw prompts, arguments, and Tool outputs are absent."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    phase: ProgressPhase
    summary: SafeSummary
    call_id: SafeIdentifier | None = None
    tool_name: SafeIdentifier | None = None
    tool_version: SafeIdentifier | None = None
    status: ProgressStatus | None = None
    risk_level: int | None = Field(default=None, ge=0, le=3)
    input_digest: Digest | None = None
    output_digest: Digest | None = None
    error_code: SafeErrorCode | None = None
    action_id: SafeIdentifier | None = None
    action_version: int | None = Field(default=None, ge=1)
    approval_required: bool | None = None
    result_keys: list[SafeIdentifier] | None = Field(default=None, max_length=50)


class AgentMessageDeltaPayload(BaseModel):
    """One incremental slice of the streaming final response.

    ``delta_index`` restarts at zero whenever the provider stream restarts
    (structured-output retry or repair), and consumers replace their buffer on
    index zero instead of appending. The final durable ASSISTANT_MESSAGE always
    supersedes whatever the deltas accumulated.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    text: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    delta_index: int = Field(ge=0, le=100_000)


_PRIVATE_REFERENCE = re.compile(
    r"https?://|"
    r"(?<![A-Za-z0-9])(?:job|resume|candidate|source|src|workspace|ws|"
    r"actor|user|usr|action|run)[_-][A-Za-z0-9_.:-]+|"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-"
    r"[89ab][0-9a-f]{3}-[0-9a-f]{12}",
    re.IGNORECASE,
)
_SENSITIVE_TOPIC = re.compile(
    r"密钥|口令|密码|凭据|令牌|手机号|电话|身份证|邮箱|简历正文|"
    r"岗位职责|任职要求|职位描述|岗位描述|联系方式|"
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
    r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)|"
    r"(?i:bearer\s+\S+|sk-[A-Za-z0-9_-]{8,})"
)
_PUBLIC_PROGRESS_POLICY = DataEgressPolicy()
_TOOL_ACTIONS = {
    "data_sources.create": "数据源创建",
    "data_sources.search": "数据源检索",
    "ecosystem.trends": "技术生态趋势查询",
    "emerging_jobs.analyze": "新兴岗位发现分析",
    "emerging_jobs.candidates": "新兴岗位候选查询",
    "evaluations.get": "评测运行结果查询",
    "fields.search": "职业领域检索",
    "graphs.generate_job": "岗位知识图谱生成",
    "graphs.get_field": "职业领域图谱查询",
    "graphs.get_job": "岗位技能图谱查询",
    "imports.status": "岗位导入进度查询",
    "job_postings.import": "岗位描述导入",
    "jobs.evolution.get": "岗位能力演化查询",
    "jobs.quality": "岗位质量评分查询",
    "jobs.search": "岗位检索",
    "jobs.status": "岗位在招状态查询",
    "learning_paths.get": "学习路径与进度查询",
    "matching.create_match": "人岗匹配分析",
    "matching.search": "已有匹配结果查询",
    "recommendations.get": "能力提升建议查询",
    "resumes.profile": "简历技能画像查询",
    "resumes.search": "已解析简历检索",
    "skills.search": "技能词典与别名检索",
    "source_discovery.runs": "数据源发现任务查询",
    "web.search": "公开网页搜索",
}


class AgentProgressNarrator:
    """Describe observable work without copying prompts or business materials."""

    def planning(
        self,
        *,
        user_message: str,
        observations: Sequence[ToolObservation] = (),
        resumed_input: bool = False,
    ) -> str:
        if observations:
            observation = observations[-1]
            outcome = self.tool_result(observation)
            if observation.status is not ObservationStatus.SUCCEEDED:
                return _bounded_summary(f"{outcome}，正在调整后续处理方式")

            count = _output_count(observation.output)
            if count == 0:
                return _bounded_summary(
                    f"{outcome}，正在判断是否调整查询条件或补充信息"
                )

            follow_up = self._follow_up(
                user_message=user_message,
                tool_name=observation.tool_name,
                result_count=count,
            )
            return _bounded_summary(f"{outcome}，{follow_up}")

        task = _task_kind(user_message)
        if resumed_input:
            resumed = {
                "source_create": "正在根据补充信息继续准备数据源创建",
                "job_import": "正在根据补充信息继续准备岗位描述导入",
                "matching": "正在根据补充信息继续核对岗位和简历",
                "graph": "正在根据补充信息继续定位岗位图谱目标",
                "emerging_analysis": "正在根据补充信息继续准备新兴岗位分析",
            }
            return resumed.get(task, "正在根据你补充的信息继续处理任务")

        initial = {
            "source_create": "正在梳理数据源创建需求，并核对必要配置",
            "source_search": "正在确认需要查找的数据源及筛选条件",
            "source_discovery": "正在梳理数据源探测与岗位发现任务的查询条件",
            "job_import": "正在梳理岗位描述导入需求，并确认目标数据源",
            "import_status": "正在确认需要查看的岗位导入任务与执行进度",
            "matching": "正在分析人岗匹配需求，并核对岗位与简历",
            "matching_search": "正在确认已有匹配分析的查询条件",
            "recommendation": "正在定位匹配分析及现有能力提升建议",
            "learning_path": "正在定位已有学习路径与步骤完成状态",
            "graph": "正在确认岗位知识图谱的生成目标",
            "graph_search": "正在确认需要查看的岗位或职业领域技能关系",
            "job_quality": "正在定位已发布岗位及最新质量评分",
            "job_status": "正在定位已发布岗位及最近一次在招状态观察",
            "job_evolution": "正在定位岗位能力演化分析与样本诊断",
            "ecosystem_trends": "正在梳理技术生态主题和趋势筛选条件",
            "evaluation": "正在确认需要查看的评测任务与真实指标",
            "skill_search": "正在梳理技能名称、登记别名与分类筛选条件",
            "field_search": "正在确认需要查找的已发布职业领域",
            "emerging_analysis": "正在梳理新兴岗位发现需求和分析条件",
            "emerging_candidates": "正在梳理新兴岗位候选的查询条件",
            "resume_search": "正在确认可用简历的查找条件",
            "web_search": "正在梳理需要查询的公开网页资料",
            "job_search": "正在梳理岗位名称、领域和技能查询条件",
        }
        return initial.get(task, "正在理解你的问题并准备回复")

    def tool_call(self, call: ProposedToolCall) -> str:
        arguments = call.arguments
        name = call.tool_name
        if name == "jobs.search":
            return self._job_search_call(arguments)
        if name in {"skills.search", "fields.search", "ecosystem.trends"}:
            topic = _safe_public_topic(arguments.get("name_query"))
            subjects = {
                "skills.search": "技能名称及已登记别名",
                "fields.search": "已发布职业领域",
                "ecosystem.trends": "技术生态趋势主题",
            }
            subject = subjects[name]
            return (
                f"正在查找与「{topic}」相关的{subject}"
                if topic
                else f"正在查询当前可用的{subject}"
            )
        if name == "data_sources.search":
            topic = _safe_public_topic(arguments.get("name_query"))
            return (
                f"正在查找名称包含「{topic}」的现有数据源"
                if topic
                else "正在查询当前工作区的现有数据源"
            )
        if name == "data_sources.create":
            topic = _safe_public_topic(arguments.get("name"))
            return (
                f"正在准备创建数据源「{topic}」，并核对审批要求"
                if topic
                else "正在准备创建数据源，并核对审批要求"
            )
        if name == "resumes.search":
            return "正在查找解析完成、可以参与匹配的简历"
        if name == "resumes.profile":
            return "正在读取已解析简历的技能、等级和可信度"
        if name == "matching.search":
            return "正在查询已有的人岗匹配记录与真实匹配得分"
        if name == "recommendations.get":
            return "正在读取已有匹配分析对应的能力提升建议"
        if name == "learning_paths.get":
            return "正在读取学习路径、目标技能及真实完成进度"
        if name == "matching.create_match":
            return "正在核对目标岗位和已解析简历，准备人岗匹配分析"
        if name == "graphs.get_job":
            return "正在读取已发布岗位的技能关系、重要程度和证据数量"
        if name == "graphs.get_field":
            return "正在读取职业领域内已发布岗位及其核心技能关系"
        if name == "graphs.generate_job":
            return "正在为已发布岗位准备知识图谱生成任务"
        if name == "imports.status":
            return "正在查询岗位导入任务的真实执行状态、进度和失败数量"
        if name == "source_discovery.runs":
            return "正在查询数据源探测与岗位发现任务的真实执行状态"
        if name == "evaluations.get":
            return "正在读取指定评测任务的状态、样本量与实际指标"
        if name == "jobs.quality":
            return "正在读取已发布岗位的五维质量评分与图谱准入状态"
        if name == "jobs.status":
            return "正在核对已发布岗位最近一次有依据的在招状态观察"
        if name == "jobs.evolution.get":
            return "正在读取岗位能力演化分析、样本诊断和候选技能"
        if name == "job_postings.import":
            items = arguments.get("items")
            count = len(items) if isinstance(items, (list, tuple)) else None
            return (
                f"正在核对目标数据源，并准备导入 {count} 条岗位描述"
                if count is not None
                else "正在核对目标数据源，并准备导入岗位描述"
            )
        if name == "emerging_jobs.candidates":
            topic = _safe_public_topic(arguments.get("name_query"))
            if topic:
                return f"正在查找与「{topic}」相关的新兴岗位候选"
            if arguments.get("candidate_id"):
                return "正在读取指定新兴岗位候选的详细信息"
            return "正在查询当前工作区已有的新兴岗位候选"
        if name == "emerging_jobs.analyze":
            threshold = arguments.get("novelty_threshold")
            if isinstance(threshold, (int, float)) and not isinstance(threshold, bool):
                return f"正在按新颖度阈值 {threshold:g} 准备新兴岗位发现分析"
            return "正在准备新兴岗位发现分析，并核对分析条件"
        if name == "web.search":
            topic = _safe_public_topic(arguments.get("query"))
            return (
                f"正在搜索与「{topic}」相关的公开网页资料"
                if topic
                else "正在搜索与当前任务相关的公开网页资料"
            )
        return f"正在执行 {name}@{call.tool_version} 对应的操作"

    def tool_result(self, observation: ToolObservation) -> str:
        name = observation.tool_name
        action = _TOOL_ACTIONS.get(name, f"{name}@{observation.tool_version}")
        if observation.status is ObservationStatus.SUCCEEDED:
            return self._successful_result(name, observation.output)
        if observation.status is ObservationStatus.WAITING_HUMAN:
            if name == "job_postings.import" and observation.pending_action:
                count = _safe_count(
                    observation.pending_action.summary.get("submitted_count")
                )
                if count is not None:
                    return f"导入 {count} 条岗位描述前需要你的确认"
            return f"{action}已准备好，等待你的确认"
        if observation.status is ObservationStatus.WAITING_AI:
            return f"{action}已准备好，正在等待授权决策"
        if observation.status is ObservationStatus.DENIED:
            return f"{action}被权限或安全策略拒绝"
        if observation.status is ObservationStatus.INVALID:
            return f"{action}的参数未通过校验"
        return f"{action}未能完成"

    def finalizing(
        self,
        *,
        user_message: str,
        observations: Sequence[ToolObservation] = (),
    ) -> str:
        if not observations:
            return "正在组织对当前问题的回复"

        observation = observations[-1]
        if observation.status is not ObservationStatus.SUCCEEDED:
            return "正在整理已确认的情况和无法继续的原因"

        name = observation.tool_name
        count = _output_count(observation.output)
        if name == "jobs.search" and count is not None:
            return f"正在整理 {count} 个相关岗位的职责与技能信息"
        if name == "data_sources.search" and count is not None:
            return f"正在整理 {count} 个匹配数据源的信息"
        if name == "resumes.search" and count is not None:
            return f"正在整理 {count} 份可用简历的信息"
        if name == "emerging_jobs.candidates" and count is not None:
            return f"正在整理 {count} 个新兴岗位候选的信息"
        if name == "skills.search" and count is not None:
            return f"正在整理 {count} 项技能及其登记别名"
        if name == "fields.search" and count is not None:
            return f"正在整理 {count} 个职业领域的信息"
        if name == "imports.status" and count is not None:
            return f"正在整理 {count} 个导入任务的真实执行进度"
        if name == "source_discovery.runs" and count is not None:
            return f"正在整理 {count} 个数据源发现任务的执行情况"
        if name == "matching.search" and count is not None:
            return f"正在整理 {count} 条已有的人岗匹配记录"
        if name == "ecosystem.trends" and count is not None:
            return f"正在整理 {count} 个技术生态趋势及其样本依据"
        if name == "web.search" and count is not None:
            return f"正在整理 {count} 条公开网页搜索结果"
        final = {
            "data_sources.create": "正在整理数据源创建结果",
            "job_postings.import": "正在整理岗位描述导入任务的受理结果",
            "graphs.generate_job": "正在整理岗位知识图谱任务的入队结果",
            "matching.create_match": "正在整理人岗匹配评分和技能差异",
            "emerging_jobs.analyze": "正在整理新兴岗位发现分析结果",
            "recommendations.get": "正在整理已有能力提升建议及可执行事项",
            "learning_paths.get": "正在整理成长步骤及完成情况",
            "resumes.profile": "正在整理已解析简历的结构化技能画像",
            "graphs.get_job": "正在整理岗位与核心技能之间的关系",
            "graphs.get_field": "正在整理职业领域、岗位及核心技能之间的关系",
            "jobs.quality": "正在整理岗位五维质量评分与正式图谱准入状态",
            "jobs.status": "正在整理岗位最近一次有依据的在招状态观察",
            "jobs.evolution.get": "正在整理岗位能力演化、样本门槛与候选技能",
            "evaluations.get": "正在整理评测任务的样本量、指标与通过情况",
        }
        if name in final:
            return final[name]
        del user_message
        return "正在整理已获得的信息并生成回复"

    def waiting_input(
        self,
        questions: Sequence[AgentInputQuestion],
        *,
        requested: bool,
    ) -> str:
        fields: list[str] = []
        for question in questions:
            field = _question_topic(question)
            if field is not None and field not in fields:
                fields.append(field)
        details = "、".join(fields) if fields else f"{len(questions)} 项必要信息"
        if requested:
            return f"需要你补充{details}后才能继续"
        return f"正在等待你补充{details}"

    @staticmethod
    def _job_search_call(arguments: Mapping[str, object]) -> str:
        topic = _safe_public_topic(arguments.get("name_query"))
        if topic:
            return f"正在搜索与「{topic}」相关的已发布岗位"
        field = _safe_public_topic(arguments.get("field_query"))
        if field:
            return f"正在搜索「{field}」领域的已发布岗位"
        skills = arguments.get("skill_names")
        if isinstance(skills, (list, tuple)) and skills:
            topics = [
                topic
                for value in skills[:2]
                if (topic := _safe_public_topic(value)) is not None
            ]
            if topics:
                suffix = f"等 {len(skills)} 项技能" if len(skills) > 2 else "技能"
                return f"正在按「{'、'.join(topics)}」{suffix}筛选已发布岗位"
            return f"正在按 {len(skills)} 项技能筛选已发布岗位"
        return "正在根据已知条件定位当前工作区的已发布岗位"

    @staticmethod
    def _follow_up(
        *,
        user_message: str,
        tool_name: str,
        result_count: int | None,
    ) -> str:
        task = _task_kind(user_message)
        if (
            result_count is not None
            and result_count > 1
            and (task, tool_name)
            in {
                ("job_import", "data_sources.search"),
                ("graph", "jobs.search"),
                ("matching", "jobs.search"),
                ("matching", "resumes.search"),
            }
        ):
            return "正在确认是否能够唯一定位任务目标"
        transitions = {
            ("job_import", "data_sources.search"): "正在准备岗位描述导入",
            ("graph", "jobs.search"): "正在准备生成岗位知识图谱",
            ("matching", "jobs.search"): "正在继续核对人岗匹配所需的简历",
            ("matching", "resumes.search"): "正在准备人岗匹配分析",
            ("source_search", "data_sources.search"): "正在整理数据源信息",
            ("resume_search", "resumes.search"): "正在整理可用简历信息",
            ("job_search", "jobs.search"): "正在整理岗位职责和技能信息",
            ("skill_search", "skills.search"): "正在整理技能名称与登记别名",
            ("field_search", "fields.search"): "正在整理已发布职业领域信息",
            ("import_status", "imports.status"): "正在整理导入任务的真实执行进度",
            ("source_discovery", "source_discovery.runs"): "正在整理数据源发现任务状态",
            ("matching_search", "matching.search"): "正在整理已有匹配分析结果",
            ("recommendation", "matching.search"): "正在定位匹配结果对应的提升建议",
            ("recommendation", "recommendations.get"): "正在整理能力提升建议",
            ("learning_path", "matching.search"): "正在定位匹配结果对应的学习路径",
            ("learning_path", "learning_paths.get"): "正在整理学习路径与完成进度",
            ("job_quality", "jobs.search"): "正在继续读取目标岗位的质量评分",
            ("job_status", "jobs.search"): "正在继续读取目标岗位的在招观察",
            ("job_evolution", "jobs.search"): "正在继续读取目标岗位的能力演化分析",
            ("graph_search", "jobs.search"): "正在继续读取岗位技能图谱",
            ("graph_search", "fields.search"): "正在继续读取职业领域技能图谱",
            ("ecosystem_trends", "ecosystem.trends"): "正在整理技术趋势及跨来源依据",
            ("emerging_candidates", "emerging_jobs.candidates"): (
                "正在整理新兴岗位候选信息"
            ),
            ("web_search", "web.search"): "正在整理公开网页资料",
        }
        return transitions.get((task, tool_name), "正在确认下一步处理方式")

    @staticmethod
    def _successful_result(name: str, raw_output: object) -> str:
        output = raw_output if isinstance(raw_output, Mapping) else {}
        count = _output_count(output)
        if name == "jobs.search" and count is not None:
            return f"已找到 {count} 个相关的已发布岗位"
        if name == "data_sources.search" and count is not None:
            return f"已找到 {count} 个匹配的数据源"
        if name == "resumes.search" and count is not None:
            return f"已找到 {count} 份可用于匹配的简历"
        if name == "emerging_jobs.candidates" and count is not None:
            return f"已找到 {count} 个符合条件的新兴岗位候选"
        counted_actions = {
            "skills.search": ("项匹配技能及登记别名", "已找到"),
            "fields.search": ("个匹配的职业领域", "已找到"),
            "imports.status": ("个岗位导入任务", "已查到"),
            "source_discovery.runs": ("个数据源发现任务", "已查到"),
            "matching.search": ("条已有的人岗匹配记录", "已查到"),
            "ecosystem.trends": ("个有扫描依据的技术趋势", "已查到"),
        }
        if name in counted_actions and count is not None:
            noun, verb = counted_actions[name]
            return f"{verb} {count} {noun}"
        if name == "web.search" and count is not None:
            return f"已获得 {count} 条公开网页搜索结果"
        if name == "data_sources.create":
            topic = _safe_public_topic(output.get("name"))
            return f"已创建数据源「{topic}」" if topic else "已创建数据源"
        if name == "job_postings.import":
            submitted = _safe_count(output.get("submitted_count"))
            return (
                f"已创建 {submitted} 条岗位描述的导入任务"
                if submitted is not None
                else "已创建岗位描述导入任务"
            )
        if name == "graphs.generate_job":
            return "岗位知识图谱生成任务已入队"
        if name == "matching.create_match":
            score = output.get("overall_score")
            if (
                isinstance(score, (int, float))
                and not isinstance(score, bool)
                and 0 <= score <= 1
            ):
                return f"已完成人岗匹配分析，综合匹配度为 {score:.0%}"
            return "已完成人岗匹配分析"
        if name == "emerging_jobs.analyze":
            candidates = _safe_count(output.get("candidate_count"))
            return (
                f"已完成新兴岗位发现分析，识别出 {candidates} 个候选"
                if candidates is not None
                else "已完成新兴岗位发现分析"
            )
        if output.get("found") is False:
            return f"未找到对应的{_TOOL_ACTIONS.get(name, name)}记录"
        details = {
            "recommendations.get": "已读取匹配分析对应的能力提升建议",
            "learning_paths.get": "已读取学习路径及步骤完成情况",
            "resumes.profile": "已读取已解析简历的结构化技能画像",
            "graphs.get_job": "已读取已发布岗位与核心技能的关系",
            "graphs.get_field": "已读取职业领域、岗位与核心技能的关系",
            "jobs.quality": "已读取岗位五维质量评分及图谱准入状态",
            "jobs.status": "已读取岗位最近一次有依据的在招状态观察",
            "jobs.evolution.get": "已读取岗位能力演化分析与样本诊断",
            "evaluations.get": "已读取评测任务状态、样本量及实际指标",
        }
        if name in details:
            return details[name]
        action = _TOOL_ACTIONS.get(name, name)
        return f"{action}已完成"


def _task_kind(user_message: str) -> str:
    from artifex.agent.permissions import explicit_tool_intent

    for exact_ref, task_kind in (
        (("data_sources.create", "1"), "source_create"),
        (("job_postings.import", "1"), "job_import"),
        (("matching.create_match", "1"), "matching"),
        (("graphs.generate_job", "1"), "graph"),
        (("emerging_jobs.analyze", "1"), "emerging_analysis"),
    ):
        decision = explicit_tool_intent(*exact_ref, user_message)
        if decision is not None and decision[0]:
            return task_kind

    text = user_message.casefold()
    is_source = "数据源" in text or "data_source" in text
    is_job = any(token in text for token in ("岗位", "职位", "职业", "招聘", "jd"))
    is_resume = any(token in text for token in ("简历", "resume", "候选人"))
    if "导入" in text and any(
        word in text for word in ("状态", "进度", "完成", "失败", "任务")
    ):
        return "import_status"
    if "导入" in text and (is_job or is_source):
        return "job_import"
    if any(word in text for word in ("学习路径", "学习计划", "成长路径")):
        return "learning_path"
    if any(word in text for word in ("提升建议", "匹配建议", "能力建议", "推荐")):
        return "recommendation"
    if "匹配" in text and any(
        word in text for word in ("已有", "结果", "记录", "历史")
    ):
        return "matching_search"
    if "匹配" in text and (is_job or is_resume):
        return "matching"
    if "图谱" in text and not any(
        word in text for word in ("生成", "重建", "同步", "构建")
    ):
        return "graph_search"
    if "图谱" in text:
        return "graph"
    if any(word in text for word in ("质量评分", "质量分", "jd 质量", "岗位质量")):
        return "job_quality"
    if any(word in text for word in ("在招", "招聘状态", "岗位状态")):
        return "job_status"
    if any(word in text for word in ("能力演化", "岗位演化", "技能变化")):
        return "job_evolution"
    if any(word in text for word in ("生态趋势", "技术趋势", "生态主题")):
        return "ecosystem_trends"
    if any(word in text for word in ("评测结果", "评测任务", "评测指标")):
        return "evaluation"
    if any(token in text for token in ("新兴", "新职业", "emerging")):
        discovers = any(token in text for token in ("发现", "识别", "挖掘", "运行"))
        analyzes_new = "分析" in text and "候选" not in text
        if discovers or analyzes_new:
            return "emerging_analysis"
        return "emerging_candidates"
    if is_source:
        if any(token in text for token in ("创建", "新建", "新增", "添加")):
            return "source_create"
        if any(token in text for token in ("发现任务", "探测任务", "采集进度")):
            return "source_discovery"
        return "source_search"
    if is_resume:
        return "resume_search"
    if any(token in text for token in ("网页", "外部", "公开", "联网", "新闻")):
        return "web_search"
    if "领域" in text and not is_job:
        return "field_search"
    if any(
        token in text for token in ("技能别名", "技能词典", "技能分类", "查技能")
    ) or ("技能" in text and not is_job):
        return "skill_search"
    if is_job:
        return "job_search"
    return "conversation"


def _safe_public_topic(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    topic = value.strip()
    if (
        not topic
        or len(topic) > 60
        or not topic.isprintable()
        or _PRIVATE_REFERENCE.search(topic)
        or _SENSITIVE_TOPIC.search(topic)
    ):
        return None
    safe, _ = validate_query(topic, _PUBLIC_PROGRESS_POLICY)
    if not safe:
        return None
    return topic


def _safe_count(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _output_count(value: object) -> int | None:
    if not isinstance(value, Mapping):
        return None
    for key in ("total", "result_count"):
        count = _safe_count(value.get(key))
        if count is not None:
            return count
    items = value.get("items")
    if isinstance(items, (list, tuple)):
        return len(items)
    results = value.get("results")
    if isinstance(results, (list, tuple)):
        return len(results)
    found = value.get("found")
    if isinstance(found, bool):
        return int(found)
    return None


def _question_topic(question: AgentInputQuestion) -> str | None:
    text = f"{question.question_id} {question.prompt}".casefold()
    if "trust" in text or "可信" in text:
        return "数据源可信度"
    if "source_type" in text or ("数据源" in text and "类型" in text):
        return "数据源类型"
    if "source" in text or "数据源" in text:
        return "目标数据源"
    if "raw_jd" in text or "岗位描述" in text or "职位描述" in text:
        return "岗位描述"
    if "resume" in text or "简历" in text:
        return "目标简历"
    if any(token in text for token in ("target_role", "target_job", "岗位", "职位")):
        return "目标岗位"
    if "threshold" in text or "阈值" in text:
        return "分析阈值"
    return None


def _bounded_summary(value: str) -> str:
    return value if len(value) <= 240 else f"{value[:239]}…"


class AgentProgressSink(Protocol):
    """One bounded progress event emitted during a fenced Run attempt."""

    async def emit(
        self,
        *,
        event_type: AgentRunEventType,
        payload: Mapping[str, object],
        node: str | None = None,
    ) -> None: ...


class NullAgentProgressSink:
    """Default sink for in-memory graphs and unit tests."""

    async def emit(
        self,
        *,
        event_type: AgentRunEventType,
        payload: Mapping[str, object],
        node: str | None = None,
    ) -> None:
        del event_type, payload, node


class AgentProgressLeaseLostError(RuntimeError):
    """The attempt lost its exact Run fence while publishing progress."""


class PostgresAgentProgressSink:
    """Persist progress in short transactions and the current Run fence."""

    _EVENT_TYPES = frozenset(
        {
            AgentRunEventType.RUN_PROGRESS,
            AgentRunEventType.RUN_TOOL_CALLED,
            AgentRunEventType.RUN_TOOL_RESULT,
            AgentRunEventType.RUN_MESSAGE_DELTA,
        }
    )

    def __init__(
        self,
        session_factory: AsyncSessionFactory,
        claim: RunLeaseClaim,
    ) -> None:
        self._session_factory = session_factory
        self._claim = claim

    async def emit(
        self,
        *,
        event_type: AgentRunEventType,
        payload: Mapping[str, object],
        node: str | None = None,
    ) -> None:
        try:
            event_type = AgentRunEventType(event_type)
        except ValueError as exc:
            raise ValueError(
                "Agent progress sink only accepts progress/tool events"
            ) from exc
        if event_type not in self._EVENT_TYPES:
            raise ValueError("Agent progress sink only accepts progress/tool events")
        if event_type is AgentRunEventType.RUN_MESSAGE_DELTA:
            normalized = AgentMessageDeltaPayload.model_validate(
                dict(payload)
            ).model_dump(
                mode="json",
                exclude_none=True,
            )
        else:
            normalized = AgentProgressPayload.model_validate(dict(payload)).model_dump(
                mode="json",
                exclude_none=True,
            )
        async with self._session_factory() as session:
            set_workspace_scope(session, self._claim.workspace_id)
            try:
                repository = AgentRunLeaseRepository(session)
                accepted = await repository.append_runtime_event(
                    workspace_id=self._claim.workspace_id,
                    run_id=self._claim.run_id,
                    worker_id=self._claim.worker_id,
                    attempt_count=self._claim.attempt_count,
                    event_type=event_type,
                    node=node,
                    payload=normalized,
                )
                if not accepted:
                    raise AgentProgressLeaseLostError(
                        "Agent progress publish lost its Run fence"
                    )
                await session.commit()
            except BaseException:
                await session.rollback()
                raise


__all__ = [
    "AgentMessageDeltaPayload",
    "AgentProgressLeaseLostError",
    "AgentProgressNarrator",
    "AgentProgressPayload",
    "AgentProgressSink",
    "NullAgentProgressSink",
    "PostgresAgentProgressSink",
]
