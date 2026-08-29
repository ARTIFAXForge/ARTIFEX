from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Annotated, Any

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse
from pydantic import Field

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.common import StrictRequestModel
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.resume_workbench import (
    ResumeWorkbenchJobListResponse,
    ResumeWorkbenchLearningPathResponse,
    ResumeWorkbenchMatchCreatedResponse,
    ResumeWorkbenchMatchReportResponse,
)
from artifex.identity.permissions import Permission
from artifex.ingestion.resume_service import (
    ResumeNotFoundError as WorkbenchResumeNotFoundError,
)
from artifex.ingestion.resume_service import ResumeService
from artifex.matching import (
    CandidateSkillNotFoundError,
    CreateMatchCommand,
    DuplicateCandidateSkillError,
    GetMatchDetailQuery,
    InvalidCandidateInputError,
    InvalidCandidateSourceError,
    JobNotFoundError as MatchJobNotFoundError,
    MatchAnalysisUnavailableError,
    MatchDetailResult,
    MatchInputChangedError,
    MatchNotFoundError,
    MatchingService,
    ResumeNotFoundError as MatchResumeNotFoundError,
)
from artifex.matching.limits import (
    MAX_MATCH_IDENTIFIER_CHARS,
    MAX_RESUME_IDENTIFIER_CHARS,
)
from artifex.models.enums import RequirementType, ReviewStatus
from artifex.models.matching import MatchStatus
from artifex.ontology.job_service import (
    JobNotFoundError as CatalogJobNotFoundError,
)
from artifex.ontology.job_service import JobService
from artifex.recommendation import (
    CreateLearningPathCommand,
    GetLatestLearningPathQuery,
    LearningPathResult,
    RecommendationService,
    RecommendationValidationError,
    TargetJobMismatchError,
)


router = APIRouter(
    prefix="/resume-workbench",
    tags=["resume-workbench"],
    route_class=AccessControlledRoute,
)


class WorkbenchMatchRequest(StrictRequestModel):
    talent_id: str = Field(min_length=1, max_length=MAX_RESUME_IDENTIFIER_CHARS)
    job_id: str = Field(min_length=1, max_length=MAX_MATCH_IDENTIFIER_CHARS)


class WorkbenchLearningPathRequest(StrictRequestModel):
    report_id: str = Field(min_length=1, max_length=MAX_MATCH_IDENTIFIER_CHARS)


_VALIDATION_RESPONSE = {
    "model": ErrorResponse,
    "description": "请求参数不合法",
}
_NOT_FOUND_RESPONSE = {
    "model": ErrorResponse,
    "description": "请求引用的真实领域记录不存在",
}
_CONFLICT_RESPONSE = {
    "model": ErrorResponse,
    "description": "记录当前状态不允许执行该操作",
}
_UPSTREAM_RESPONSE = {
    "model": ErrorResponse,
    "description": "分析服务未能生成有效结果",
}

_MATCH_LEVEL_VERDICTS = {
    "excellent": "高度匹配 · 建议优先推进",
    "good": "匹配良好 · 可安排面试",
    "fair": "基本匹配 · 待提升",
    "poor": "匹配偏低 · 建议补强后复测",
}
# 岗位版本上的 required/preferred 是「必备/加分」的唯一依据。匹配类型
# （exact/equivalent/...）只描述候选人技能怎么对上的，跟岗位要不要无关；
# 用它推断必备要求就是在无依据地给技能贴标签。旧匹配记录没有存这个字段，
# 回读时是 None，契约里 required 因此可空，前端按未知降级。
_REQUIREMENT_LABELS = {
    RequirementType.REQUIRED.value: "must",
    RequirementType.PREFERRED.value: "bonus",
}
_MATCH_TYPE_LABELS = {
    "exact": "直接匹配",
    "equivalent": "等价匹配",
    "narrower": "子集匹配",
    "broader": "泛化匹配",
    "related": "相关匹配",
}
_DIMENSIONS = (
    ("required_skills", "必备技能"),
    ("preferred_skills", "加分技能"),
    ("project_experience", "项目经验"),
    ("domain_experience", "领域经验"),
)
_PHASE_LABELS = {
    "foundation": "基础夯实",
    "practice": "实践强化",
    "integration": "综合整合",
    "validation": "验证复测",
    "presentation": "成果呈现",
}
_STAGE_ORDINALS = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十")


def _value(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump(mode="json")
        return dumped if isinstance(dumped, dict) else {}
    return {}


def _iso(value: Any) -> str:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _gap_requirement(requirement_type: Any) -> str | None:
    """Map a persisted job requirement type onto the report's must/bonus label."""

    return _REQUIREMENT_LABELS.get(str(_value(requirement_type)))


def _job_title_from_report(result: MatchDetailResult) -> str | None:
    evidence = _as_mapping(result.evidence_report)
    job_profile = _as_mapping(evidence.get("job_profile"))
    title = job_profile.get("job_title")
    return title if isinstance(title, str) and title.strip() else None


def _job_evidence_count(result: MatchDetailResult, skill_id: str) -> int | None:
    evidence = _as_mapping(result.evidence_report)
    job_profile = _as_mapping(evidence.get("job_profile"))
    requirements = job_profile.get("requirements")
    if not isinstance(requirements, list):
        return None
    for raw_requirement in requirements:
        requirement = _as_mapping(raw_requirement)
        if requirement.get("canonical_skill_id") != skill_id:
            continue
        evidence_ids = requirement.get("job_evidence_ids")
        if isinstance(evidence_ids, list) and evidence_ids:
            return len(evidence_ids)
        return None
    return None


def _learning_plan(result: LearningPathResult) -> dict[str, Any]:
    stages: list[dict[str, Any]] = []
    for index, step in enumerate(sorted(result.steps, key=lambda item: item.order)):
        objective = step.objective.strip()
        content = (
            objective
            or " · ".join(step.learning_tasks)
            or " · ".join(step.target_skills)
            or step.deliverable
        )
        resources = " · ".join(step.resources)
        if not resources and step.practice_tasks:
            resources = f"{len(step.practice_tasks)} 项实练任务"
        phase = _value(step.phase_type)
        phase_label = _PHASE_LABELS.get(str(phase), str(phase))
        ordinal = (
            _STAGE_ORDINALS[index] if index < len(_STAGE_ORDINALS) else str(index + 1)
        )
        stages.append(
            {
                "label": f"阶段{ordinal} · {phase_label}",
                "title": step.title,
                "content": content,
                "resources": resources,
                "retest_from": None,
                "retest_to": None,
            }
        )
    if result.summary.strip():
        strategy = f"策略：{result.summary.strip()}"
    elif result.starting_point.strip() and result.target_outcome.strip():
        strategy = (
            f"策略：{result.starting_point.strip()} → {result.target_outcome.strip()}"
        )
    else:
        strategy = "策略：按能力缺口优先级分阶段推进"
    return {
        "learning_path_id": result.learning_path_id,
        "strategy": strategy,
        "stages": stages,
    }


def _match_report(
    result: MatchDetailResult,
    *,
    job: Any | None,
    path: LearningPathResult | None,
    talent_name: str | None = None,
) -> dict[str, Any]:
    owned = [
        {
            "skill": item.skill_name,
            "note": (
                f"{_MATCH_TYPE_LABELS.get(str(_value(item.match_type)), str(_value(item.match_type)))}"
                f" · 匹配度 {round(item.score * 100)}"
            ),
        }
        for item in result.matched_skills
        if item.score >= 0.75
    ]
    owned.extend(
        {"skill": item.skill_name, "note": item.reason}
        for item in result.advantage_skills
    )
    improve = [
        {
            "skill": item.skill_name,
            "required": _gap_requirement(item.requirement_type),
            "note": (
                f"当前匹配度 {round(item.score * 100)} · "
                f"{_MATCH_TYPE_LABELS.get(str(_value(item.match_type)), str(_value(item.match_type)))}"
            ),
        }
        for item in result.matched_skills
        if item.score < 0.75
    ]
    missing = [
        {
            "skill": item.skill_name,
            "required": _gap_requirement(item.requirement_type),
            "note": item.reason,
            "jd_evidence_count": _job_evidence_count(result, item.skill_id),
        }
        for item in result.missing_skills
    ]
    dimension_scores = result.dimension_scores or {}
    match_level = str(_value(result.match_level))
    job_name = (
        getattr(job, "job_name", None)
        or _job_title_from_report(result)
        or result.target_job_id
    )
    return {
        "id": result.match_id,
        "talent_id": result.resume_id or "",
        "talent_name": talent_name or result.candidate_name or "候选人",
        "job_id": result.target_job_id,
        "job_name": job_name,
        # 岗位已不在目录里时如实返回 null，不再编一个 "v—" 冒充版本号。
        "graph_version": f"v{job.version}" if job is not None else None,
        "created_at": _iso(result.created_at),
        "total_score": max(0, min(100, round(result.overall_score * 100))),
        "verdict": _MATCH_LEVEL_VERDICTS.get(match_level, match_level),
        "dims": [
            {
                "key": key,
                "label": label,
                "weight": None,
                "score": max(
                    0, min(100, round(float(dimension_scores.get(key, 0)) * 100))
                ),
            }
            for key, label in _DIMENSIONS
        ],
        "gaps": {"owned": owned, "improve": improve, "missing": missing},
        "path": (
            {
                "strategy": plan["strategy"],
                "stages": plan["stages"],
            }
            if path is not None and (plan := _learning_plan(path))
            else None
        ),
    }


async def _get_catalog_job(service: JobService, job_id: str) -> Any | None:
    try:
        return await service.get_detail(job_id)
    except CatalogJobNotFoundError:
        return None


async def _get_talent_name(
    service: ResumeService,
    result: MatchDetailResult,
) -> str | None:
    if result.candidate_name or result.resume_id is None:
        return result.candidate_name
    try:
        detail = await service.get_confirmed(result.resume_id)
    except WorkbenchResumeNotFoundError:
        return None
    return detail.candidate_name


@router.get(
    "/jobs",
    operation_id="listResumeWorkbenchJobs",
    response_model=ResumeWorkbenchJobListResponse,
    responses={status.HTTP_400_BAD_REQUEST: _VALIDATION_RESPONSE},
)
@require_workspace(Permission.CATALOG_READ)
async def list_workbench_jobs(
    service: FromDishka[JobService],
    query: Annotated[str | None, Query(max_length=200)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    keyword = query.strip() if query and query.strip() else None
    result = await service.list(
        page=page,
        page_size=page_size,
        keyword=keyword,
        status=ReviewStatus.PUBLISHED,
    )
    # 必备/加分数量走一条聚合查询，不再对每个岗位调用 get_detail。
    counts = await service.count_current_version_skills(
        tuple(summary.job_id for summary in result.items)
    )
    items: list[dict[str, Any]] = []
    for summary in result.items:
        count = counts.get(summary.job_id)
        if count is None:
            continue
        items.append(
            {
                "id": summary.job_id,
                "name": summary.job_name,
                "graph_version": f"v{count.version}",
                "required_count": count.required_count + count.preferred_count,
                "must_count": count.required_count,
                "bonus_count": count.preferred_count,
                "estimated_score": None,
            }
        )
    return api_success(
        {
            "items": items,
            "page": result.page,
            "page_size": result.page_size,
            "total": result.total,
            "has_next": result.has_next,
        }
    )


@router.post(
    "/match",
    operation_id="createResumeWorkbenchMatch",
    status_code=status.HTTP_201_CREATED,
    response_model=ResumeWorkbenchMatchCreatedResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: _VALIDATION_RESPONSE,
        status.HTTP_404_NOT_FOUND: _NOT_FOUND_RESPONSE,
        status.HTTP_409_CONFLICT: _CONFLICT_RESPONSE,
        status.HTTP_502_BAD_GATEWAY: _UPSTREAM_RESPONSE,
        status.HTTP_503_SERVICE_UNAVAILABLE: _UPSTREAM_RESPONSE,
        status.HTTP_504_GATEWAY_TIMEOUT: _UPSTREAM_RESPONSE,
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def create_workbench_match(
    request: Request,
    payload: WorkbenchMatchRequest,
    matching_service: FromDishka[MatchingService],
    resume_service: FromDishka[ResumeService],
) -> Any:
    try:
        await resume_service.get_confirmed(payload.talent_id)
    except WorkbenchResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("TALENT_NOT_FOUND", "人才不存在"),
        )
    try:
        result = await matching_service.create_match(
            CreateMatchCommand(
                workspace=request.state.workspace_context,
                target_job_id=payload.job_id,
                resume_id=payload.talent_id,
            )
        )
    except MatchJobNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("JOB_NOT_FOUND", "岗位不存在"),
        )
    except MatchResumeNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("TALENT_NOT_FOUND", "人才不存在或解析尚未完成"),
        )
    except (InvalidCandidateSourceError, InvalidCandidateInputError) as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_MATCH_INPUT", str(error)),
        )
    except CandidateSkillNotFoundError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error(
                "CANDIDATE_SKILL_NOT_FOUND",
                "以下候选技能无法在当前技能库中解析: " + ", ".join(error.skill_names),
            ),
        )
    except DuplicateCandidateSkillError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error(
                "DUPLICATE_CANDIDATE_SKILL",
                "候选技能不能重复: " + ", ".join(error.skill_names),
            ),
        )
    except MatchInputChangedError as error:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error(
                "MATCH_INPUT_CHANGED",
                str(error),
                details=[{"field": "report_id", "reason": error.match_id}],
            ),
        )
    except MatchAnalysisUnavailableError as error:
        response_status = {
            "MATCH_MODEL_INVALID_RESPONSE": status.HTTP_502_BAD_GATEWAY,
            "MATCH_MODEL_RATE_LIMITED": status.HTTP_503_SERVICE_UNAVAILABLE,
            "MATCH_MODEL_TIMEOUT": status.HTTP_504_GATEWAY_TIMEOUT,
        }.get(error.code, status.HTTP_502_BAD_GATEWAY)
        return JSONResponse(
            status_code=response_status,
            content=api_error(
                error.code,
                str(error),
                details=[{"field": "report_id", "reason": error.match_id}],
            ),
            headers=(
                {"Retry-After": "15"}
                if error.code == "MATCH_MODEL_RATE_LIMITED"
                else None
            ),
        )
    return api_success({"report_id": result.match_id})


@router.get(
    "/match/reports/{report_id}",
    operation_id="getResumeWorkbenchMatchReport",
    response_model=ResumeWorkbenchMatchReportResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: _VALIDATION_RESPONSE,
        status.HTTP_404_NOT_FOUND: _NOT_FOUND_RESPONSE,
        status.HTTP_409_CONFLICT: _CONFLICT_RESPONSE,
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def get_workbench_match_report(
    report_id: str,
    request: Request,
    matching_service: FromDishka[MatchingService],
    job_service: FromDishka[JobService],
    recommendation_service: FromDishka[RecommendationService],
    resume_service: FromDishka[ResumeService],
) -> Any:
    try:
        result = await matching_service.get_match_detail(
            GetMatchDetailQuery(
                workspace=request.state.workspace_context,
                match_id=report_id,
            )
        )
    except InvalidCandidateInputError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_REPORT_ID", str(error)),
        )
    if result is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("REPORT_NOT_FOUND", "诊断报告不存在"),
        )
    if str(_value(result.status)) != MatchStatus.SUCCEEDED.value:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("REPORT_NOT_READY", "匹配分析尚未成功完成"),
        )

    job = await _get_catalog_job(job_service, result.target_job_id)
    try:
        path = await recommendation_service.get_latest_learning_path(
            GetLatestLearningPathQuery(
                workspace=request.state.workspace_context,
                match_id=result.match_id,
            )
        )
    except RecommendationValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_REPORT_ID", str(error)),
        )
    talent_name = await _get_talent_name(resume_service, result)
    return api_success(
        _match_report(
            result,
            job=job,
            path=path,
            talent_name=talent_name,
        )
    )


@router.post(
    "/learning-paths",
    operation_id="createResumeWorkbenchLearningPath",
    status_code=status.HTTP_201_CREATED,
    response_model=ResumeWorkbenchLearningPathResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: _VALIDATION_RESPONSE,
        status.HTTP_404_NOT_FOUND: _NOT_FOUND_RESPONSE,
        status.HTTP_409_CONFLICT: _CONFLICT_RESPONSE,
        status.HTTP_502_BAD_GATEWAY: _UPSTREAM_RESPONSE,
    },
)
@require_workspace(Permission.ANALYSIS_RUN)
async def create_workbench_learning_path(
    request: Request,
    payload: WorkbenchLearningPathRequest,
    service: FromDishka[RecommendationService],
) -> Any:
    try:
        result = await service.create_learning_path(
            CreateLearningPathCommand(
                workspace=request.state.workspace_context,
                match_id=payload.report_id,
            )
        )
    except MatchNotFoundError:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=api_error("REPORT_NOT_FOUND", "诊断报告不存在或未完成"),
        )
    except TargetJobMismatchError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=api_error("TARGET_JOB_MISMATCH", "目标岗位与诊断报告不一致"),
        )
    except RecommendationValidationError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_LEARNING_PATH_INPUT", str(error)),
        )
    except RuntimeError:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content=api_error(
                "LEARNING_PATH_GENERATION_FAILED",
                "学习路径生成失败，请稍后重试",
            ),
        )
    return api_success(_learning_plan(result))


__all__ = [
    "WorkbenchLearningPathRequest",
    "WorkbenchMatchRequest",
    "create_workbench_learning_path",
    "create_workbench_match",
    "get_workbench_match_report",
    "list_workbench_jobs",
    "router",
]
