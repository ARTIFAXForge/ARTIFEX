"""Authoritative, version-pinned graph reads projected from PostgreSQL."""

from __future__ import annotations

from typing import Literal

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.agent.contracts import StrictContract
from artifex.agent.tools.jobs import BoundedFieldCode
from artifex.agent.tools.read_support import (
    BoundedIdentifier,
    BoundedLabel,
    WorkspaceReadHandler,
    bind_read_tool,
    build_read_tool,
)
from artifex.agent.tools.spec import RegisteredTool
from artifex.identity.permissions import Permission
from artifex.models.enums import JobLevel, RequirementType, ReviewStatus
from artifex.ontology.field_service import (
    OccupationFieldNotFoundError,
    OccupationFieldService,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.jobs import JobRepository


class GetJobGraphToolInput(StrictContract):
    job_id: BoundedIdentifier = Field(
        description="用户提供或 jobs.search 返回的真实已发布岗位 ID，不得猜测。"
    )
    skill_limit: int = Field(default=12, ge=1, le=20)


class JobGraphSkillEdge(StrictContract):
    skill_id: BoundedIdentifier
    skill_name: BoundedLabel
    category: str = Field(max_length=50)
    requirement_type: RequirementType
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    evidence_count: int = Field(ge=0)


class GetJobGraphToolOutput(StrictContract):
    found: bool
    job_id: BoundedIdentifier | None = None
    job_version_id: BoundedIdentifier | None = None
    job_name: str | None = Field(default=None, max_length=300)
    field_code: BoundedFieldCode | None = None
    level: JobLevel | None = None
    skills: tuple[JobGraphSkillEdge, ...] = Field(default=(), max_length=20)
    total_skills: int = Field(default=0, ge=0)
    skills_truncated: bool = False
    query_backend: Literal["postgres"] = "postgres"


class JobGraphGetHandler(WorkspaceReadHandler[GetJobGraphToolInput, GetJobGraphToolOutput]):
    async def read(
        self,
        value: GetJobGraphToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> GetJobGraphToolOutput:
        detail = await JobRepository(session).get_published_version_detail(value.job_id)
        if (
            detail is None
            or detail.job.workspace_id != workspace_id
            or detail.version.workspace_id != workspace_id
        ):
            return GetJobGraphToolOutput(found=False)
        relations = [
            relation
            for relation in detail.version.skills
            if relation.workspace_id == workspace_id
            and relation.skill.workspace_id == workspace_id
            and relation.skill.status == ReviewStatus.PUBLISHED.value
        ]
        relations.sort(
            key=lambda item: (
                item.requirement_type != RequirementType.REQUIRED.value,
                -float(item.weight),
                -float(item.confidence),
                item.skill.name.casefold(),
            )
        )
        skills = tuple(
            JobGraphSkillEdge(
                skill_id=relation.skill_id,
                skill_name=relation.skill.name[:300],
                category=relation.skill.category[:50],
                requirement_type=relation.requirement_type,
                weight=float(relation.weight),
                confidence=float(relation.confidence),
                evidence_count=len(relation.evidences),
            )
            for relation in relations[: value.skill_limit]
        )
        return GetJobGraphToolOutput(
            found=True,
            job_id=detail.job.job_id,
            job_version_id=detail.version.job_version_id,
            job_name=detail.version.job_name[:300],
            field_code=detail.job.field,
            level=detail.job.level,
            skills=skills,
            total_skills=len(relations),
            skills_truncated=len(relations) > len(skills),
        )


class GetFieldGraphToolInput(StrictContract):
    field_code: BoundedFieldCode = Field(
        description="fields.search 或 jobs.search 返回的真实职业领域编码。"
    )
    job_limit: int = Field(default=8, ge=1, le=10)
    skills_per_job: int = Field(default=5, ge=1, le=8)


class FieldGraphJobSummary(StrictContract):
    job_id: BoundedIdentifier
    job_version_id: BoundedIdentifier
    job_name: BoundedLabel
    level: JobLevel
    skill_names: tuple[BoundedLabel, ...] = Field(max_length=8)
    total_skills: int = Field(ge=0)


class GetFieldGraphToolOutput(StrictContract):
    found: bool
    field_code: BoundedFieldCode | None = None
    field_name: str | None = Field(default=None, max_length=300)
    jobs: tuple[FieldGraphJobSummary, ...] = Field(default=(), max_length=10)
    total_jobs: int = Field(default=0, ge=0)
    jobs_truncated: bool = False
    query_backend: Literal["postgres"] = "postgres"


class FieldGraphGetHandler(
    WorkspaceReadHandler[GetFieldGraphToolInput, GetFieldGraphToolOutput]
):
    async def read(
        self,
        value: GetFieldGraphToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> GetFieldGraphToolOutput:
        fields = OccupationFieldService(OccupationFieldRepository(session), session)
        try:
            field = await fields.get(value.field_code)
        except OccupationFieldNotFoundError:
            return GetFieldGraphToolOutput(found=False)
        if field.status != ReviewStatus.PUBLISHED.value:
            return GetFieldGraphToolOutput(found=False)
        repository = JobRepository(session)
        records, total = await repository.list(
            page=1,
            page_size=value.job_limit,
            field=field.code,
            status=ReviewStatus.PUBLISHED,
        )
        jobs: list[FieldGraphJobSummary] = []
        for record in records:
            detail = await repository.get_published_version_detail(record.job_id)
            if (
                detail is None
                or detail.job.workspace_id != workspace_id
                or detail.version.workspace_id != workspace_id
            ):
                continue
            skills = [
                relation
                for relation in detail.version.skills
                if relation.workspace_id == workspace_id
                and relation.skill.workspace_id == workspace_id
                and relation.skill.status == ReviewStatus.PUBLISHED.value
            ]
            skills.sort(
                key=lambda item: (
                    item.requirement_type != RequirementType.REQUIRED.value,
                    -float(item.weight),
                    item.skill.name.casefold(),
                )
            )
            jobs.append(
                FieldGraphJobSummary(
                    job_id=detail.job.job_id,
                    job_version_id=detail.version.job_version_id,
                    job_name=detail.version.job_name[:300],
                    level=detail.job.level,
                    skill_names=tuple(
                        item.skill.name[:300]
                        for item in skills[: value.skills_per_job]
                    ),
                    total_skills=len(skills),
                )
            )
        return GetFieldGraphToolOutput(
            found=True,
            field_code=field.code,
            field_name=field.display_name[:300],
            jobs=tuple(jobs),
            total_jobs=total,
            jobs_truncated=total > len(jobs),
        )


JOB_GRAPH_GET_TOOL = build_read_tool(
    name="graphs.get_job",
    description=(
        "只读查看已发布岗位及其精确发布版本的技能关系、重要程度、置信度和证据数量。"
        "必须先通过 jobs.search 获取真实岗位 ID；PostgreSQL 是版本、发布状态和"
        "Workspace 的唯一判定来源，不暴露证据原文，也不接受任意图查询。"
    ),
    input_model=GetJobGraphToolInput,
    output_model=GetJobGraphToolOutput,
    permission=Permission.CATALOG_READ,
    impact_class="published_job_graph_read",
)

FIELD_GRAPH_GET_TOOL = build_read_tool(
    name="graphs.get_field",
    description=(
        "只读查看已发布职业领域下的岗位与核心技能关系；使用 fields.search 返回的"
        "真实领域编码。仅返回当前 Workspace 已发布岗位及发布版本，不执行任意 Cypher。"
    ),
    input_model=GetFieldGraphToolInput,
    output_model=GetFieldGraphToolOutput,
    permission=Permission.CATALOG_READ,
    impact_class="published_field_graph_read",
)


def bind_job_graph_get_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[GetJobGraphToolInput, GetJobGraphToolOutput]:
    return bind_read_tool(JOB_GRAPH_GET_TOOL, JobGraphGetHandler(session_factory))


def bind_field_graph_get_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[GetFieldGraphToolInput, GetFieldGraphToolOutput]:
    return bind_read_tool(FIELD_GRAPH_GET_TOOL, FieldGraphGetHandler(session_factory))


__all__ = [
    "FIELD_GRAPH_GET_TOOL",
    "JOB_GRAPH_GET_TOOL",
    "FieldGraphGetHandler",
    "FieldGraphJobSummary",
    "GetFieldGraphToolInput",
    "GetFieldGraphToolOutput",
    "GetJobGraphToolInput",
    "GetJobGraphToolOutput",
    "JobGraphGetHandler",
    "JobGraphSkillEdge",
    "bind_field_graph_get_tool",
    "bind_job_graph_get_tool",
]
