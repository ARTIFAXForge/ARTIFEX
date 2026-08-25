"""Agent Tools 包装"新兴岗位发现"能力：查询候选（只读）+ 触发分析（审批写）。

写工具 ``emerging_jobs.analyze`` 复用 ``artifex.discovery`` 的确定性算法：
提案阶段对当前工作区已发布岗位跑一次无副作用预览并生成审批摘要，把"已发布岗位
输入快照"绑定进 Action；批准后执行阶段重新读取输入、校验快照未变后才落库分析运行
与候选（runs/candidates/members/skills 四表）。读工具 ``emerging_jobs.candidates``
以 R1 直接执行方式查询已有候选列表或单个候选详情。

业务算法本身无 I/O、可离线复现；本模块只负责 agent 契约与安全的投影 DTO。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from artifex.agent.contracts import (
    DecisionSource,
    IdempotencyStrategy,
    RedactionPolicy,
    ReconciliationStrategy,
    ResourceBinding,
    RiskLevel,
    SideEffectKind,
    StrictContract,
    SupervisionMode,
    ToolConcurrency,
)
from artifex.agent.digest import canonical_digest
from artifex.agent.tools.spec import (
    DeclaredRiskClassifier,
    RegisteredTool,
    build_tool_spec,
)
from artifex.discovery.schema import DiscoveryAnalysisResult, JobListing
from artifex.discovery.service_types import DiscoveryRunRecord
from artifex.identity.permissions import Permission
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.discovery import EmergingRoleDiscoveryRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


BoundedIdentifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",
    ),
]
BoundedName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]
BoundedStatus = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=32),
]
BoundedVersion = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=50),
]
BoundedSummary = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000),
]

_EMERGING_INPUT_DIGEST_DOMAIN = "artifex.emerging-jobs.listed-input.v1"


def _clamp(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)


class EmergingAnalyzeToolInput(StrictContract):
    """均由服务端在提案时应用默认值，可空表示采用算法默认参数。"""

    novelty_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    min_cluster_members: int | None = Field(default=None, ge=1, le=10_000)


class EmergingAnalyzeToolOutput(StrictContract):
    """分析运行摘要；完整候选需再调用 ``emerging_jobs.candidates`` 读取。"""

    discovery_run_id: BoundedIdentifier
    analysis_version: BoundedVersion
    novelty_threshold: float = Field(ge=0, le=1)
    min_cluster_members: int = Field(ge=1)
    listed_count: int = Field(ge=0)
    novel_count: int = Field(ge=0)
    cluster_count: int = Field(ge=0)
    candidate_count: int = Field(ge=0)
    status: Literal["succeeded"] = "succeeded"
    effect: Literal["create_emerging_role_analysis_run"] = (
        "create_emerging_role_analysis_run"
    )


class EmergingCandidatePreview(StrictContract):
    """审批摘要中单条候选的有界预览（脱敏，不包含内部字段）。"""

    name: BoundedName
    field_hint: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None
    novelty: float = Field(ge=0, le=1)
    coherence: float = Field(ge=0, le=1)
    member_count: int = Field(ge=0)
    summary: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=600),
    ]


class EmergingAnalyzeReviewSummary(StrictContract):
    """审批摘要：运行参数 + 计数 + 前若干候选预览，供 Human/AI 决策复核。"""

    analysis_version: BoundedVersion
    novelty_threshold: float = Field(ge=0, le=1)
    min_cluster_members: int = Field(ge=1)
    listed_count: int = Field(ge=0)
    novel_count: int = Field(ge=0)
    cluster_count: int = Field(ge=0)
    candidate_count: int = Field(ge=0)
    candidates: tuple[EmergingCandidatePreview, ...] = Field(max_length=10)
    effect: Literal["create_emerging_role_analysis_run"] = (
        "create_emerging_role_analysis_run"
    )


@dataclass(frozen=True, slots=True)
class EmergingAnalyzeActionResources:
    """从 Action 资源绑定与审批摘要还原的、执行期复核所需参数。

    携带审批摘要中的计数，供执行期在重跑算法后与"批准所见的预览"做一致性
    复核；任何偏离都 fail-closed，保证"批准输入 + 批准结果"与实际落库一致。
    """

    analysis_version: str
    listed_content_hash: str
    novelty_threshold: float
    min_cluster_members: int
    listed_count: int
    novel_count: int
    cluster_count: int
    candidate_count: int


class _ApprovalOnlyEmergingAnalyzeHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - safety tripwire
        del value, context
        raise RuntimeError(
            "emerging_jobs.analyze@1 must execute through the approved Action port"
        )


EMERGING_ANALYZE_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="emerging_jobs.analyze",
        version="1",
        description=(
            "Run one deterministic emerging-role discovery analysis over the "
            "current Workspace's published JDs after a formal approval decision, "
            "persisting needs-review candidate role definitions. It never reads "
            "private or unrelated Workspace content."
        ),
        input_model=EmergingAnalyzeToolInput,
        output_model=EmergingAnalyzeToolOutput,
        required_permissions=(Permission.CATALOG_EDIT,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=(DecisionSource.HUMAN, DecisionSource.AI),
        risk_level=RiskLevel.R2,
        impact_class="emerging_role_analysis_run",
        side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
        idempotency=IdempotencyStrategy.INVOCATION_KEY,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY,
        concurrency=ToolConcurrency.SERIAL,
        timeout_seconds=30,
        max_calls_per_run=3,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_ApprovalOnlyEmergingAnalyzeHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


def emerging_listed_snapshot(
    listings: tuple[JobListing, ...],
) -> tuple[tuple[str, str], ...]:
    """按 (job_id, job_version_id) 去重并排序，作为确定性的输入快照。"""
    return tuple(sorted({(item.job_id, item.job_version_id) for item in listings}))


def emerging_listed_snapshot_digest(
    listings: tuple[JobListing, ...],
) -> str:
    return canonical_digest(
        _EMERGING_INPUT_DIGEST_DOMAIN,
        emerging_listed_snapshot(listings),
    )


def emerging_analyze_safe_summary(
    result: DiscoveryAnalysisResult,
) -> dict[str, object]:
    """从无 I/O 的分析结果构建有界审批摘要，供决策 actor 复核。"""
    previews = tuple(
        EmergingCandidatePreview(
            name=candidate.name[:300],
            field_hint=(
                candidate.field_hint[:100] if candidate.field_hint is not None else None
            ),
            novelty=_clamp(candidate.novelty, 0.0, 1.0),
            coherence=_clamp(candidate.coherence, 0.0, 1.0),
            member_count=len(candidate.members),
            summary=candidate.summary[:600],
        )
        for candidate in result.candidates[:10]
    )
    return EmergingAnalyzeReviewSummary(
        analysis_version=result.analysis_version,
        novelty_threshold=_clamp(result.novelty_threshold, 0.0, 1.0),
        min_cluster_members=result.min_cluster_members,
        listed_count=result.listed_count,
        novel_count=result.novel_count,
        cluster_count=result.cluster_count,
        candidate_count=result.candidate_count,
        candidates=previews,
    ).model_dump(mode="json")


def emerging_analyze_resource_bindings(
    result: DiscoveryAnalysisResult,
    listings: tuple[JobListing, ...],
) -> tuple[ResourceBinding, ...]:
    """把审批绑定到"批准时刻的已发布岗位输入快照"。

    执行期会重读输入并复算该摘要，任何新增/撤销发布都会触发输入变更失败，
    从而保证"批准所见的分析输入"与"实际落库的分析输入"一致。
    """
    return (
        ResourceBinding(
            resource_type="emerging_input_snapshot",
            resource_id="current_listed",
            version=result.analysis_version,
            content_hash=emerging_listed_snapshot_digest(listings),
            precondition="exact_listed_input_at_proposal",
        ),
    )


def validate_emerging_analyze_action_resources(
    summary: object,
    bindings: tuple[ResourceBinding, ...],
) -> EmergingAnalyzeActionResources:
    """离线校验单个输入快照绑定与审批摘要的一致性，无法跨 DB 复算。"""
    validated = EmergingAnalyzeReviewSummary.model_validate(summary)
    by_type = {item.resource_type: item for item in bindings}
    if len(bindings) != 1 or set(by_type) != {"emerging_input_snapshot"}:
        raise ValueError("emerging_analyze Action requires one input snapshot binding")
    binding = by_type["emerging_input_snapshot"]
    if (
        binding.resource_id != "current_listed"
        or binding.version != validated.analysis_version
        or binding.precondition != "exact_listed_input_at_proposal"
    ):
        raise ValueError("emerging_analyze Action does not bind its review view")
    return EmergingAnalyzeActionResources(
        analysis_version=validated.analysis_version,
        listed_content_hash=binding.content_hash,
        novelty_threshold=validated.novelty_threshold,
        min_cluster_members=validated.min_cluster_members,
        listed_count=validated.listed_count,
        novel_count=validated.novel_count,
        cluster_count=validated.cluster_count,
        candidate_count=validated.candidate_count,
    )


def emerging_analyze_output(
    record: DiscoveryRunRecord,
) -> EmergingAnalyzeToolOutput:
    return EmergingAnalyzeToolOutput(
        discovery_run_id=record.discovery_run_id,
        analysis_version=record.analysis_version,
        novelty_threshold=_clamp(float(record.novelty_threshold), 0.0, 1.0),
        min_cluster_members=record.min_cluster_members,
        listed_count=record.listed_count,
        novel_count=record.novel_count,
        cluster_count=record.cluster_count,
        candidate_count=record.candidate_count,
    )


class EmergingCandidatesToolInput(StrictContract):
    """提供 ``candidate_id`` 时返回单个候选详情，否则分页查询候选列表。"""

    candidate_id: BoundedIdentifier | None = None
    name_query: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = Field(
        default=None,
        description="新兴岗位名称、职业方向或候选摘要中的模糊关键词。",
        examples=["AI Agent", "机器人", "人工智能"],
    )
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=10, ge=1, le=100)


class EmergingCandidateSummary(StrictContract):
    candidate_id: BoundedIdentifier
    discovery_run_id: BoundedIdentifier
    name: BoundedName
    field_hint: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None
    summary: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=600),
    ]
    novelty: float = Field(ge=0, le=1)
    coherence: float = Field(ge=0, le=1)
    member_count: int = Field(ge=0)
    status: BoundedStatus


class EmergingCandidateMember(StrictContract):
    job_id: BoundedIdentifier
    name: BoundedName
    field: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ]
    novelty: float = Field(ge=0, le=1)
    weight: float = Field(ge=0, le=1)


class EmergingCandidateSkill(StrictContract):
    skill_id: BoundedIdentifier
    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]
    requirement_type: Literal["required", "preferred"]
    weight: float = Field(ge=0, le=1)
    member_count: int = Field(ge=0)


class EmergingCandidateDetail(StrictContract):
    candidate_id: BoundedIdentifier
    discovery_run_id: BoundedIdentifier
    name: BoundedName
    field_hint: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = None
    summary: BoundedSummary
    novelty: float = Field(ge=0, le=1)
    coherence: float = Field(ge=0, le=1)
    member_count: int = Field(ge=0)
    status: BoundedStatus
    members: tuple[EmergingCandidateMember, ...] = Field(max_length=50)
    skills: tuple[EmergingCandidateSkill, ...] = Field(max_length=50)


class EmergingCandidatesToolOutput(StrictContract):
    """只读安全投影；原始证据、内部备注不属于候选模型，不在此返回。"""

    items: tuple[EmergingCandidateSummary, ...] = Field(max_length=100)
    detail: EmergingCandidateDetail | None = None
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    has_next: bool


class EmergingCandidatesHandler:
    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def invoke(
        self,
        value: EmergingCandidatesToolInput,
        *,
        context,
    ) -> EmergingCandidatesToolOutput:
        async with self._session_factory() as session:
            set_workspace_scope(session, context.workspace_id)
            try:
                repository = EmergingRoleDiscoveryRepository(session)
                if value.candidate_id is not None:
                    record = await repository.get_candidate(value.candidate_id)
                    if record is None:
                        await session.rollback()
                        return EmergingCandidatesToolOutput(
                            items=(),
                            detail=None,
                            page=1,
                            page_size=value.page_size,
                            total=0,
                            has_next=False,
                        )
                    summary = _candidate_summary(record)
                    detail = _candidate_detail(record)
                    await session.rollback()
                    return EmergingCandidatesToolOutput(
                        items=(summary,),
                        detail=detail,
                        page=1,
                        page_size=value.page_size,
                        total=1,
                        has_next=False,
                    )
                records, total = await repository.list_candidates(
                    page=value.page,
                    page_size=value.page_size,
                    name_query=value.name_query,
                )
                items = tuple(_candidate_summary(record) for record in records)
                await session.rollback()
                return EmergingCandidatesToolOutput(
                    items=items,
                    detail=None,
                    page=value.page,
                    page_size=value.page_size,
                    total=total,
                    has_next=value.page * value.page_size < total,
                )
            except BaseException:
                await session.rollback()
                raise


class _UnboundEmergingCandidatesHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - tripwire
        del value, context
        raise RuntimeError(
            "emerging_jobs.candidates@1 requires its server-owned database bindings"
        )


EMERGING_CANDIDATES_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="emerging_jobs.candidates",
        version="1",
        description=(
            "List or fetch emerging-role discovery candidates in the current "
            "Workspace. Pass candidate_id for one detail view; otherwise returns "
            "a paged list of candidate role definitions derived from published JDs."
        ),
        input_model=EmergingCandidatesToolInput,
        output_model=EmergingCandidatesToolOutput,
        required_permissions=(Permission.CATALOG_READ,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=(),
        risk_level=RiskLevel.R1,
        impact_class="emerging_role_catalog_read",
        side_effect_kind=SideEffectKind.NONE,
        idempotency=IdempotencyStrategy.NONE,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.NONE,
        concurrency=ToolConcurrency.PARALLEL_READ,
        timeout_seconds=10,
        max_calls_per_run=20,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_UnboundEmergingCandidatesHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


def bind_emerging_candidates_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[EmergingCandidatesToolInput, EmergingCandidatesToolOutput]:
    return RegisteredTool(
        spec=EMERGING_CANDIDATES_TOOL.spec,
        handler=EmergingCandidatesHandler(session_factory),
        risk_classifier=DeclaredRiskClassifier(),
    )


def _candidate_summary(record) -> EmergingCandidateSummary:
    return EmergingCandidateSummary(
        candidate_id=record.candidate_id,
        discovery_run_id=record.discovery_run_id,
        name=_bounded(record.name, 300, fallback=record.candidate_id),
        field_hint=(
            _bounded(record.field_hint, 100, fallback=None)
            if record.field_hint is not None
            else None
        ),
        summary=_bounded(record.summary, 600, fallback="暂无候选摘要"),
        novelty=_clamp(record.novelty, 0.0, 1.0),
        coherence=_clamp(record.coherence, 0.0, 1.0),
        member_count=record.member_count,
        status=_bounded(record.status, 32, fallback="needs_review"),
    )


def _candidate_detail(record) -> EmergingCandidateDetail:
    return EmergingCandidateDetail(
        candidate_id=record.candidate_id,
        discovery_run_id=record.discovery_run_id,
        name=_bounded(record.name, 300, fallback=record.candidate_id),
        field_hint=(
            _bounded(record.field_hint, 100, fallback=None)
            if record.field_hint is not None
            else None
        ),
        summary=_bounded(record.summary, 2_000, fallback="暂无候选摘要"),
        novelty=_clamp(record.novelty, 0.0, 1.0),
        coherence=_clamp(record.coherence, 0.0, 1.0),
        member_count=record.member_count,
        status=_bounded(record.status, 32, fallback="needs_review"),
        members=tuple(
            EmergingCandidateMember(
                job_id=member.job_id,
                name=_bounded(member.name, 300, fallback=member.job_id),
                field=_bounded(member.field, 100, fallback="unknown"),
                novelty=_clamp(member.novelty, 0.0, 1.0),
                weight=_clamp(member.weight, 0.0, 1.0),
            )
            for member in record.members
        ),
        skills=tuple(
            EmergingCandidateSkill(
                skill_id=skill.skill_id,
                name=_bounded(skill.name, 200, fallback=skill.skill_id),
                requirement_type=(
                    skill.requirement_type
                    if skill.requirement_type in ("required", "preferred")
                    else "required"
                ),
                weight=_clamp(skill.weight, 0.0, 1.0),
                member_count=skill.member_count,
            )
            for skill in record.skills
        ),
    )


def _bounded(value: str, limit: int, *, fallback: str | None) -> str:
    trimmed = (value or "").strip()
    if not trimmed:
        return fallback if fallback is not None else ""
    return trimmed[:limit]


__all__ = [
    "EMERGING_ANALYZE_TOOL",
    "EMERGING_CANDIDATES_TOOL",
    "EmergingAnalyzeActionResources",
    "EmergingAnalyzeReviewSummary",
    "EmergingAnalyzeToolInput",
    "EmergingAnalyzeToolOutput",
    "EmergingCandidateDetail",
    "EmergingCandidateMember",
    "EmergingCandidatePreview",
    "EmergingCandidateSkill",
    "EmergingCandidateSummary",
    "EmergingCandidatesHandler",
    "EmergingCandidatesToolInput",
    "EmergingCandidatesToolOutput",
    "bind_emerging_candidates_tool",
    "emerging_analyze_output",
    "emerging_analyze_resource_bindings",
    "emerging_analyze_safe_summary",
    "emerging_listed_snapshot",
    "emerging_listed_snapshot_digest",
    "validate_emerging_analyze_action_resources",
]
