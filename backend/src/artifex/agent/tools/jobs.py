"""Bounded read-only Job Tool backed by the existing Job application service."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from artifex.agent.contracts import (
    IdempotencyStrategy,
    RedactionPolicy,
    ReconciliationStrategy,
    RiskLevel,
    SideEffectKind,
    StrictContract,
    SupervisionMode,
    ToolConcurrency,
    ToolExecutionContext,
)
from artifex.agent.tools.spec import (
    DeclaredRiskClassifier,
    RegisteredTool,
    build_tool_spec,
)
from artifex.identity.permissions import Permission
from artifex.models.enums import JobLevel, ReviewStatus
from artifex.ontology.job_service import JobDetailResult, JobNotFoundError, JobService
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.jobs import JobRepository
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
BoundedText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=4_000),
]
BoundedListText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
]


class GetJobToolInput(StrictContract):
    job_id: BoundedIdentifier


class JobInfoSkill(StrictContract):
    skill_id: BoundedIdentifier
    skill_name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)


class JobInfoProjection(StrictContract):
    """Safe, bounded projection; evidence bodies and manual notes are excluded."""

    job_id: BoundedIdentifier
    job_version_id: BoundedIdentifier
    job_number: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    job_name: BoundedName
    normalized_name: BoundedName
    field: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    level: JobLevel
    status: ReviewStatus
    version: int = Field(ge=1)
    definition: BoundedText
    definition_truncated: bool
    confidence: float = Field(ge=0, le=1)
    review_status: ReviewStatus
    core_responsibilities: tuple[BoundedListText, ...] = Field(max_length=20)
    core_responsibility_count: int = Field(ge=0)
    responsibilities_truncated: bool
    application_scenarios: tuple[BoundedListText, ...] = Field(max_length=20)
    application_scenario_count: int = Field(ge=0)
    scenarios_truncated: bool
    required_skills: tuple[JobInfoSkill, ...] = Field(max_length=100)
    required_skill_count: int = Field(ge=0)
    preferred_skills: tuple[JobInfoSkill, ...] = Field(max_length=100)
    preferred_skill_count: int = Field(ge=0)
    skills_truncated: bool
    created_at: datetime
    updated_at: datetime


class GetJobToolOutput(StrictContract):
    found: bool
    job: JobInfoProjection | None = None
    error_code: Literal["JOB_NOT_FOUND"] | None = None

    @model_validator(mode="after")
    def validate_result_shape(self) -> GetJobToolOutput:
        if self.found != (self.job is not None):
            raise ValueError("found must match the Job projection presence")
        if self.found == (self.error_code is not None):
            raise ValueError("missing Job results require exactly one error code")
        return self


class _UnboundJobGetHandler:
    async def invoke(self, value, *, context):  # pragma: no cover - safety tripwire
        del value, context
        raise RuntimeError("jobs.get@1 requires its server-owned PostgreSQL binding")


JOB_GET_TOOL = RegisteredTool(
    spec=build_tool_spec(
        name="jobs.get",
        version="1",
        description=(
            "Read one Workspace Job and its current version as a bounded safe "
            "projection. The result excludes raw JD text, evidence bodies, "
            "evidence IDs, and internal manual notes."
        ),
        input_model=GetJobToolInput,
        output_model=GetJobToolOutput,
        required_permissions=(Permission.CATALOG_READ,),
        allowed_modes=(SupervisionMode.ASK_ME,),
        allowed_decision_sources=(),
        risk_level=RiskLevel.R1,
        impact_class="job_catalog_read",
        side_effect_kind=SideEffectKind.NONE,
        idempotency=IdempotencyStrategy.NONE,
        provider_idempotency_required=False,
        reconciliation=ReconciliationStrategy.NONE,
        concurrency=ToolConcurrency.PARALLEL_READ,
        timeout_seconds=10,
        max_calls_per_run=10,
        redaction_policy=RedactionPolicy.SAFE_PROJECTION_V1,
    ),
    handler=_UnboundJobGetHandler(),
    risk_classifier=DeclaredRiskClassifier(),
)


class PostgresJobGetHandler:
    """APP-safe handler that opens one short Workspace-scoped read transaction."""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    async def invoke(
        self,
        value: GetJobToolInput,
        *,
        context: ToolExecutionContext,
    ) -> GetJobToolOutput:
        async with self._session_factory() as session:
            set_workspace_scope(session, context.workspace_id)
            try:
                service = JobService(JobRepository(session), session)
                try:
                    detail = await service.get_detail(value.job_id)
                except JobNotFoundError:
                    await session.rollback()
                    return GetJobToolOutput(
                        found=False,
                        error_code="JOB_NOT_FOUND",
                    )
                output = job_get_output(detail)
                await session.rollback()
                return output
            except BaseException:
                await session.rollback()
                raise


def bind_job_get_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[GetJobToolInput, GetJobToolOutput]:
    """Bind the frozen ToolSpec to an APP-scoped, server-owned read handler."""

    return RegisteredTool(
        spec=JOB_GET_TOOL.spec,
        handler=PostgresJobGetHandler(session_factory),
        risk_classifier=DeclaredRiskClassifier(),
    )


def job_get_output(detail: JobDetailResult) -> GetJobToolOutput:
    definition = detail.definition.strip()
    if not definition:
        definition = "未提供岗位定义"
    responsibilities = tuple(
        _bounded_list_text(item)
        for item in detail.core_responsibilities
        if item.strip()
    )
    scenarios = tuple(
        _bounded_list_text(item)
        for item in detail.application_scenarios
        if item.strip()
    )
    required = tuple(
        JobInfoSkill(
            skill_id=item.skill_id,
            skill_name=_bounded_skill_name(item.skill_name, fallback=item.skill_id),
            weight=item.weight,
            confidence=item.confidence,
        )
        for item in detail.required_skills
    )
    preferred = tuple(
        JobInfoSkill(
            skill_id=item.skill_id,
            skill_name=_bounded_skill_name(item.skill_name, fallback=item.skill_id),
            weight=item.weight,
            confidence=item.confidence,
        )
        for item in detail.preferred_skills
    )
    return GetJobToolOutput(
        found=True,
        job=JobInfoProjection(
            job_id=detail.job_id,
            job_version_id=detail.job_version_id,
            job_number=detail.job_number,
            job_name=detail.job_name,
            normalized_name=detail.normalized_name,
            field=detail.field,
            level=detail.level,
            status=detail.status,
            version=detail.version,
            definition=definition[:4_000],
            definition_truncated=len(definition) > 4_000,
            confidence=detail.confidence,
            review_status=detail.review_status,
            core_responsibilities=responsibilities[:20],
            core_responsibility_count=len(responsibilities),
            responsibilities_truncated=len(responsibilities) > 20,
            application_scenarios=scenarios[:20],
            application_scenario_count=len(scenarios),
            scenarios_truncated=len(scenarios) > 20,
            required_skills=required[:100],
            required_skill_count=len(required),
            preferred_skills=preferred[:100],
            preferred_skill_count=len(preferred),
            skills_truncated=len(required) > 100 or len(preferred) > 100,
            created_at=detail.created_at,
            updated_at=detail.updated_at,
        ),
    )


def _bounded_list_text(value: str) -> str:
    return value.strip()[:500]


def _bounded_skill_name(value: str, *, fallback: str) -> str:
    candidate = value.strip() or fallback
    return candidate[:200]


__all__ = [
    "GetJobToolInput",
    "GetJobToolOutput",
    "JOB_GET_TOOL",
    "JobInfoProjection",
    "JobInfoSkill",
    "PostgresJobGetHandler",
    "bind_job_get_tool",
    "job_get_output",
]
