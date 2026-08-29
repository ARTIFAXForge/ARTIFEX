"""Bounded career-analysis read Tools without candidate evidence disclosure."""

from __future__ import annotations

from datetime import datetime
from typing import Self

from pydantic import Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.agent.contracts import StrictContract
from artifex.agent.tools.read_support import (
    BoundedIdentifier,
    BoundedLabel,
    WorkspaceReadHandler,
    bind_read_tool,
    build_read_tool,
)
from artifex.agent.tools.spec import RegisteredTool
from artifex.identity.permissions import Permission
from artifex.models.matching import (
    LearningPathStepStatus,
    MatchStatus,
    RecommendationPriority,
)
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.matching import MatchingRepository
from artifex.storage.postgres.resumes import ResumeRepository


class MatchSearchToolInput(StrictContract):
    match_id: BoundedIdentifier | None = Field(
        default=None,
        description="已有匹配分析 ID；用户未提供真实 ID 时不得猜测。",
    )
    target_job_id: BoundedIdentifier | None = Field(
        default=None,
        description="jobs.search 返回或用户提供的目标岗位 ID。",
    )
    resume_id: BoundedIdentifier | None = Field(
        default=None,
        description="resumes.search 返回或用户提供的简历 ID。",
    )
    status: MatchStatus | None = Field(
        default=None,
        description="可选匹配状态：pending、running、succeeded、failed。",
    )
    limit: int = Field(default=10, ge=1, le=20)


class MatchSearchItem(StrictContract):
    match_id: BoundedIdentifier
    target_job_id: BoundedIdentifier
    resume_id: BoundedIdentifier | None = None
    job_title: str | None = Field(default=None, max_length=300)
    status: MatchStatus
    overall_score: float | None = Field(default=None, ge=0, le=1)
    matched_skill_count: int = Field(ge=0)
    missing_skill_count: int = Field(ge=0)
    created_at: datetime


class MatchSearchToolOutput(StrictContract):
    items: tuple[MatchSearchItem, ...] = Field(max_length=20)
    total: int = Field(ge=0)
    has_more: bool


class MatchSearchHandler(
    WorkspaceReadHandler[MatchSearchToolInput, MatchSearchToolOutput]
):
    async def read(
        self,
        value: MatchSearchToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> MatchSearchToolOutput:
        repository = MatchingRepository(session)
        if value.match_id is not None:
            match = await repository.get_match_by_id(
                value.match_id,
                workspace_id=workspace_id,
            )
            matches = (
                match is not None
                and match.workspace_id == workspace_id
                and match.archived_at is None
            )
            if matches and value.target_job_id is not None:
                matches = match.target_job_id == value.target_job_id
            if matches and value.resume_id is not None:
                matches = match.resume_id == value.resume_id
            if matches and value.status is not None:
                matches = match.status == value.status.value
            rows = ((match, None),) if matches else ()
            total = len(rows)
        else:
            page = await repository.list_matches(
                workspace_id=workspace_id,
                page=1,
                page_size=value.limit,
                job_id=value.target_job_id,
                resume_id=value.resume_id,
                status_filter=(
                    value.status.value if value.status is not None else None
                ),
                archived=False,
            )
            rows = tuple((item.match, item.job_title) for item in page.items)
            total = page.total
        return MatchSearchToolOutput(
            items=tuple(
                MatchSearchItem(
                    match_id=match.match_id,
                    target_job_id=match.target_job_id,
                    resume_id=match.resume_id,
                    job_title=(job_title[:300] if job_title else None),
                    status=match.status,
                    overall_score=(
                        float(match.overall_score)
                        if match.overall_score is not None
                        else None
                    ),
                    matched_skill_count=len(match.matched_skills or ()),
                    missing_skill_count=len(match.missing_skills or ()),
                    created_at=match.created_at,
                )
                for match, job_title in rows
            ),
            total=total,
            has_more=total > len(rows),
        )


class GetRecommendationToolInput(StrictContract):
    recommendation_id: BoundedIdentifier | None = Field(
        default=None,
        description="用户提供的真实建议记录 ID；与 match_id 二选一。",
    )
    match_id: BoundedIdentifier | None = Field(
        default=None,
        description="matching.search 返回的真实匹配 ID；与 recommendation_id 二选一。",
    )

    @model_validator(mode="after")
    def validate_identifier(self) -> Self:
        if (self.recommendation_id is None) == (self.match_id is None):
            raise ValueError("exactly one recommendation_id or match_id is required")
        return self


class RecommendationSummaryItem(StrictContract):
    title: BoundedLabel
    priority: RecommendationPriority
    score: float = Field(ge=0, le=1)
    suggested_actions: tuple[BoundedLabel, ...] = Field(max_length=4)


class GetRecommendationToolOutput(StrictContract):
    found: bool
    recommendation_id: BoundedIdentifier | None = None
    match_id: BoundedIdentifier | None = None
    items: tuple[RecommendationSummaryItem, ...] = Field(default=(), max_length=12)
    total_items: int = Field(default=0, ge=0)
    items_truncated: bool = False
    created_at: datetime | None = None


class RecommendationGetHandler(
    WorkspaceReadHandler[GetRecommendationToolInput, GetRecommendationToolOutput]
):
    async def read(
        self,
        value: GetRecommendationToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> GetRecommendationToolOutput:
        repository = MatchingRepository(session)
        if value.recommendation_id is not None:
            recommendation = await repository.get_recommendation_by_id(
                value.recommendation_id,
                workspace_id=workspace_id,
            )
        else:
            assert value.match_id is not None
            recommendation = await repository.get_latest_recommendation_by_match(
                value.match_id,
                workspace_id=workspace_id,
            )
        if recommendation is None:
            return GetRecommendationToolOutput(found=False)
        items = tuple(
            RecommendationSummaryItem(
                title=item.title[:300],
                priority=item.priority,
                score=float(item.score),
                suggested_actions=tuple(
                    str(action)[:300]
                    for action in (item.suggested_actions or ())[:4]
                    if str(action).strip()
                ),
            )
            for item in recommendation.items[:12]
        )
        return GetRecommendationToolOutput(
            found=True,
            recommendation_id=recommendation.recommendation_id,
            match_id=recommendation.match_id,
            items=items,
            total_items=len(recommendation.items),
            items_truncated=len(recommendation.items) > len(items),
            created_at=recommendation.created_at,
        )


class GetLearningPathToolInput(StrictContract):
    learning_path_id: BoundedIdentifier | None = Field(
        default=None,
        description="已有学习路径 ID；与 match_id 二选一，不得编造。",
    )
    match_id: BoundedIdentifier | None = Field(
        default=None,
        description="matching.search 返回的匹配 ID；与 learning_path_id 二选一。",
    )

    @model_validator(mode="after")
    def validate_identifier(self) -> Self:
        if (self.learning_path_id is None) == (self.match_id is None):
            raise ValueError("exactly one learning_path_id or match_id is required")
        return self


class LearningPathSummaryStep(StrictContract):
    step_order: int = Field(ge=1)
    title: BoundedLabel
    target_skills: tuple[BoundedLabel, ...] = Field(max_length=8)
    status: LearningPathStepStatus


class GetLearningPathToolOutput(StrictContract):
    found: bool
    learning_path_id: BoundedIdentifier | None = None
    match_id: BoundedIdentifier | None = None
    steps: tuple[LearningPathSummaryStep, ...] = Field(default=(), max_length=15)
    total_steps: int = Field(default=0, ge=0)
    steps_truncated: bool = False
    completed_steps: int = Field(default=0, ge=0)
    created_at: datetime | None = None


class LearningPathGetHandler(
    WorkspaceReadHandler[GetLearningPathToolInput, GetLearningPathToolOutput]
):
    async def read(
        self,
        value: GetLearningPathToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> GetLearningPathToolOutput:
        repository = MatchingRepository(session)
        if value.learning_path_id is not None:
            path = await repository.get_learning_path_by_id(
                value.learning_path_id,
                workspace_id=workspace_id,
            )
        else:
            assert value.match_id is not None
            path = await repository.get_latest_learning_path_by_match(
                value.match_id,
                workspace_id=workspace_id,
            )
        if path is None:
            return GetLearningPathToolOutput(found=False)
        events = await repository.list_learning_path_progress_events(
            workspace_id=workspace_id,
            learning_path_id=path.learning_path_id,
        )
        statuses = {
            item.event.step_order: LearningPathStepStatus(item.event.status)
            for item in events
        }
        steps = tuple(
            LearningPathSummaryStep(
                step_order=step.step_order,
                title=step.title[:300],
                target_skills=tuple(
                    str(skill)[:300]
                    for skill in (step.target_skills or ())[:8]
                    if str(skill).strip()
                ),
                status=statuses.get(
                    step.step_order,
                    LearningPathStepStatus.NOT_STARTED,
                ),
            )
            for step in path.steps[:15]
        )
        return GetLearningPathToolOutput(
            found=True,
            learning_path_id=path.learning_path_id,
            match_id=path.match_id,
            steps=steps,
            total_steps=len(path.steps),
            steps_truncated=len(path.steps) > len(steps),
            completed_steps=sum(
                status is LearningPathStepStatus.COMPLETED
                for status in statuses.values()
            ),
            created_at=path.created_at,
        )


class GetResumeProfileToolInput(StrictContract):
    resume_id: BoundedIdentifier = Field(
        description="用户提供或 resumes.search 返回的真实简历 ID，不得编造。"
    )


class ResumeProfileSkill(StrictContract):
    skill_name: BoundedLabel
    category: str | None = Field(default=None, max_length=100)
    level: str | None = Field(default=None, max_length=30)
    confidence: float = Field(ge=0, le=1)


class GetResumeProfileToolOutput(StrictContract):
    found: bool
    resume_id: BoundedIdentifier | None = None
    file_name: str | None = Field(default=None, max_length=500)
    parse_run_id: BoundedIdentifier | None = None
    overall_confidence: float | None = Field(default=None, ge=0, le=1)
    skills: tuple[ResumeProfileSkill, ...] = Field(default=(), max_length=20)
    total_skills: int = Field(default=0, ge=0)
    skills_truncated: bool = False


class ResumeProfileGetHandler(
    WorkspaceReadHandler[GetResumeProfileToolInput, GetResumeProfileToolOutput]
):
    async def read(
        self,
        value: GetResumeProfileToolInput,
        *,
        session: AsyncSession,
        workspace_id: str,
    ) -> GetResumeProfileToolOutput:
        repository = ResumeRepository(session)
        resume = await repository.get_active(value.resume_id)
        if resume is None or resume.workspace_id != workspace_id:
            return GetResumeProfileToolOutput(found=False)
        run = await repository.get_latest_succeeded_run(value.resume_id)
        if run is None or run.workspace_id != workspace_id:
            return GetResumeProfileToolOutput(
                found=True,
                resume_id=resume.resume_id,
                file_name=resume.original_file_name,
            )
        rows = await repository.list_run_skills(run.parse_run_id)
        rows = [
            item
            for item in rows
            if (getattr(item, "review_status", None) or "unreviewed") != "removed"
        ]
        skills = tuple(
            ResumeProfileSkill(
                skill_name=(
                    getattr(item, "name_override", None) or item.extracted_name
                )[:300],
                category=(
                    item.extracted_category[:100] if item.extracted_category else None
                ),
                level=(
                    (getattr(item, "level_override", None) or item.level)[:30]
                    if (getattr(item, "level_override", None) or item.level)
                    else None
                ),
                confidence=float(item.confidence),
            )
            for item in rows[:20]
        )
        return GetResumeProfileToolOutput(
            found=True,
            resume_id=resume.resume_id,
            file_name=resume.original_file_name,
            parse_run_id=run.parse_run_id,
            overall_confidence=(
                float(run.overall_confidence)
                if run.overall_confidence is not None
                else None
            ),
            skills=skills,
            total_skills=len(rows),
            skills_truncated=len(rows) > len(skills),
        )


MATCH_SEARCH_TOOL = build_read_tool(
    name="matching.search",
    description=(
        "只读搜索已有岗位与简历匹配分析，可按匹配 ID、岗位、简历和执行状态筛选。"
        "仅返回匹配得分及技能数量，不返回候选人姓名、简历内容、项目经历或证据。"
    ),
    input_model=MatchSearchToolInput,
    output_model=MatchSearchToolOutput,
    permission=Permission.ANALYSIS_RUN,
    impact_class="matching_analysis_read",
)

RECOMMENDATION_GET_TOOL = build_read_tool(
    name="recommendations.get",
    description=(
        "只读查看已有匹配分析的提升建议和建议动作；必须使用真实 recommendation_id"
        "或 matching.search 返回的 match_id，不会创建新建议或返回候选人证据。"
    ),
    input_model=GetRecommendationToolInput,
    output_model=GetRecommendationToolOutput,
    permission=Permission.ANALYSIS_RUN,
    impact_class="matching_recommendation_read",
)

LEARNING_PATH_GET_TOOL = build_read_tool(
    name="learning_paths.get",
    description=(
        "只读查看已有成长步骤、目标技能和真实步骤完成状态。"
        "通过真实 learning_path_id 或 matching.search 返回的 match_id 查询；"
        "不会生成路径、修改进度或返回候选人私密笔记。"
    ),
    input_model=GetLearningPathToolInput,
    output_model=GetLearningPathToolOutput,
    permission=Permission.ANALYSIS_RUN,
    impact_class="learning_path_read",
)

RESUME_PROFILE_GET_TOOL = build_read_tool(
    name="resumes.profile",
    description=(
        "只读查看真实简历 ID 最近一次成功解析的结构化技能、等级和置信度。"
        "不返回姓名、联系方式、原始简历、技能证据、项目经历或文件下载地址；"
        "仅具备简历管理权限的用户可以使用。"
    ),
    input_model=GetResumeProfileToolInput,
    output_model=GetResumeProfileToolOutput,
    permission=Permission.DATA_MANAGE,
    impact_class="resume_skill_profile_read",
)


def bind_match_search_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[MatchSearchToolInput, MatchSearchToolOutput]:
    return bind_read_tool(MATCH_SEARCH_TOOL, MatchSearchHandler(session_factory))


def bind_recommendation_get_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[GetRecommendationToolInput, GetRecommendationToolOutput]:
    return bind_read_tool(
        RECOMMENDATION_GET_TOOL,
        RecommendationGetHandler(session_factory),
    )


def bind_learning_path_get_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[GetLearningPathToolInput, GetLearningPathToolOutput]:
    return bind_read_tool(
        LEARNING_PATH_GET_TOOL,
        LearningPathGetHandler(session_factory),
    )


def bind_resume_profile_get_tool(
    session_factory: AsyncSessionFactory,
) -> RegisteredTool[GetResumeProfileToolInput, GetResumeProfileToolOutput]:
    return bind_read_tool(
        RESUME_PROFILE_GET_TOOL,
        ResumeProfileGetHandler(session_factory),
    )


__all__ = [
    "LEARNING_PATH_GET_TOOL",
    "MATCH_SEARCH_TOOL",
    "RECOMMENDATION_GET_TOOL",
    "RESUME_PROFILE_GET_TOOL",
    "GetLearningPathToolInput",
    "GetLearningPathToolOutput",
    "GetRecommendationToolInput",
    "GetRecommendationToolOutput",
    "GetResumeProfileToolInput",
    "GetResumeProfileToolOutput",
    "LearningPathGetHandler",
    "LearningPathSummaryStep",
    "MatchSearchHandler",
    "MatchSearchItem",
    "MatchSearchToolInput",
    "MatchSearchToolOutput",
    "RecommendationGetHandler",
    "RecommendationSummaryItem",
    "ResumeProfileGetHandler",
    "ResumeProfileSkill",
    "bind_learning_path_get_tool",
    "bind_match_search_tool",
    "bind_recommendation_get_tool",
    "bind_resume_profile_get_tool",
]
