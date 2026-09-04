"""Agent Tool 包装"新岗位定向生成并发布"能力（审批写，链路 B）。

写工具 ``emerging_jobs.generate`` 复用 ``artifex.discovery.job_generator`` 的
定向生成服务：提案阶段只产出审批摘要（方向、参数与目标说明，不做任何读取
或推理）；批准后由 Action 执行端口调用 ``DirectedJobGenerationService``
生成并发布正式岗位，幂等键由 action id 派生，保证重放安全。查询生成结果
复用既有 ``jobs.search`` / ``jobs.quality`` 只读工具。

业务执行的全部证据门控、fail-closed 校验与原子发布都在生成服务内；本模块
只负责 agent 契约与安全的投影 DTO。
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator

from artifex.agent.contracts import (
    DecisionSource,
    IdempotencyStrategy,
    RedactionPolicy,
    ReconciliationStrategy,
    RiskLevel,
    SideEffectKind,
    StrictContract,
    SupervisionMode,
    ToolConcurrency,
)
from artifex.agent.tools.spec import (
    DeclaredRiskClassifier,
    RegisteredTool,
    build_tool_spec,
)
from artifex.discovery.job_generator import DirectedJobPublishResult
from artifex.identity.permissions import Permission
from artifex.models.enums import JobLevel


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
BoundedDirection = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=8, max_length=1_000),
]
BoundedField = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]
BoundedDefinition = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000),
]


class EmergingGenerateToolInput(StrictContract):
    """定向生成请求；语义与 REST ``POST /emerging-jobs/generate`` 对齐。"""

    direction: BoundedDirection
    field: BoundedField | None = None
    level: JobLevel | None = None
    allow_web_search: bool = True

    @field_validator("direction")
    @classmethod
    def _normalize_direction(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if len(normalized) < 8:
            raise ValueError("岗位方向至少需要 8 个有效字符")
        return normalized


class EmergingGenerateReviewSummary(StrictContract):
    """审批摘要：只描述请求本身，不包含任何生成结果预览。"""

    direction: BoundedDirection
    field: BoundedField | None = None
    level: JobLevel | None = None
    allow_web_search: bool
    target: Literal["workspace_job_catalog"] = "workspace_job_catalog"
    effect: Literal["publish_generated_role"] = "publish_generated_role"


class EmergingGenerateToolOutput(StrictContract):
    """已发布生成岗位的有界投影；完整岗位需再调用 jobs 系只读工具。"""

    job_id: BoundedIdentifier
    job_number: BoundedName
    job_name: BoundedName
    field: BoundedName
    level: BoundedName
    status: Literal["published"] = "published"
    source_name: BoundedName
    job_version_id: BoundedIdentifier
    version: int = Field(ge=1)
    extraction_revision_id: BoundedIdentifier
    extraction_revision_no: int = Field(ge=1)
    skill_count: int = Field(ge=0)
    definition: BoundedDefinition
    direction: BoundedDirection
    overall_quality_score: float | None = Field(default=None, ge=0, le=100)
    idempotent_replay: bool = False
    effect: Literal["publish_generated_role"] = "publish_generated_role"


def emerging_generate_safe_summary(
    value: EmergingGenerateToolInput,
) -> dict[str, object]:
    """从用户输入构建有界审批摘要，供决策 actor 复核。"""

    return EmergingGenerateReviewSummary(
        direction=value.direction,
        field=value.field,
        level=value.level,
        allow_web_search=value.allow_web_search,
    ).model_dump(mode="json")


def emerging_generate_output(
    result: DirectedJobPublishResult,
) -> EmergingGenerateToolOutput:
    """把生成服务的发布结果裁剪为有界、脱敏的工具输出。"""

    quality = result.generated_quality
    return EmergingGenerateToolOutput(
        job_id=result.job_id,
        job_number=result.job_number,
        job_name=result.job_name[:300],
        field=result.field[:300],
        level=str(result.level)[:300],
        source_name=result.source_name[:300],
        job_version_id=result.job_version_id,
        version=result.version,
        extraction_revision_id=result.extraction_revision_id,
        extraction_revision_no=result.extraction_revision_no,
        skill_count=len(result.skills),
        definition=result.definition[:2_000],
        direction=result.direction[:1_000],
        overall_quality_score=(
            float(quality.overall_score) if quality is not None else None
        ),
        idempotent_replay=result.idempotent_replay,
    )


class _ApprovalOnlyEmergingGenerateHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - safety tripwire
        del value, context
        raise RuntimeError(
            "emerging_jobs.generate@1 must execute through the approved Action port"
        )


EMERGING_GENERATE_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="emerging_jobs.generate",
        version="1",
        description=(
            "Generate and publish one new emerging role into the current "
            "Workspace's job catalog after a formal approval decision, grounded "
            "in published reference jobs, ecosystem trend topics and verified "
            "skill candidates. The published Job becomes part of the catalog "
            "immediately; read it back with jobs.search or jobs.quality."
        ),
        input_model=EmergingGenerateToolInput,
        output_model=EmergingGenerateToolOutput,
        required_permissions=(Permission.CATALOG_EDIT,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=(DecisionSource.HUMAN, DecisionSource.AI),
        risk_level=RiskLevel.R2,
        impact_class="publish_generated_role",
        side_effect_kind=SideEffectKind.LOCAL_TRANSACTION,
        idempotency=IdempotencyStrategy.INVOCATION_KEY,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY,
        concurrency=ToolConcurrency.SERIAL,
        timeout_seconds=300,
        max_calls_per_run=3,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_ApprovalOnlyEmergingGenerateHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


__all__ = [
    "EMERGING_GENERATE_TOOL",
    "EmergingGenerateReviewSummary",
    "EmergingGenerateToolInput",
    "EmergingGenerateToolOutput",
    "emerging_generate_output",
    "emerging_generate_safe_summary",
]
