from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from dishka.integrations.fastapi import FromDishka
from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse

from artifex.api.access import AccessControlledRoute, require_workspace
from artifex.api.responses import api_error, api_success
from artifex.api.schemas.data_source import ErrorResponse
from artifex.api.schemas.resume_workbench import (
    ResumeWorkbenchQueueResponse,
    ResumeWorkbenchTalentListResponse,
    ResumeWorkbenchTalentResponse,
    ResumeWorkbenchTodayStatsResponse,
)
from artifex.identity.permissions import Permission
from artifex.ingestion.resume_service import (
    InvalidResumeFileError,
    ResumeNotFoundError,
    ResumeService,
)
from artifex.matching import (
    GetMatchDetailQuery,
    LatestMatchesByResumeQuery,
    ListMatchesQuery,
    MatchingService,
)
from artifex.models.matching import MatchStatus


router = APIRouter(
    prefix="/resume-workbench",
    tags=["resume-workbench"],
    route_class=AccessControlledRoute,
)

# 单个候选人的匹配历史一次最多回传这么多条。上限公开在 history_limit 里，
# 前端的截断提示因此可以说出真实数字而不是编一个。
TALENT_HISTORY_LIMIT = 100

_VALIDATION_RESPONSE = {"model": ErrorResponse, "description": "请求参数不合法"}
_NOT_FOUND_RESPONSE = {"model": ErrorResponse, "description": "请求的记录不存在"}


@router.get(
    "/stats/today",
    operation_id="getResumeWorkbenchTodayStats",
    response_model=ResumeWorkbenchTodayStatsResponse,
    responses={status.HTTP_400_BAD_REQUEST: _VALIDATION_RESPONSE},
)
@require_workspace(Permission.DATA_MANAGE)
async def get_today_stats(
    service: FromDishka[ResumeService],
    timezone: str = Query(default="Asia/Shanghai", min_length=1, max_length=100),
) -> Any:
    try:
        data = await service.workbench_today_stats(timezone)
    except InvalidResumeFileError as error:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content=api_error("INVALID_TIMEZONE", str(error)),
        )
    return api_success(data)


@router.get(
    "/queue",
    operation_id="getResumeWorkbenchQueue",
    response_model=ResumeWorkbenchQueueResponse,
)
@require_workspace(Permission.DATA_MANAGE)
async def get_queue(
    service: FromDishka[ResumeService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: Literal["parsing", "review", "confirmed", "failed"] | None = Query(
        default=None, alias="status"
    ),
    keyword: str | None = Query(default=None, max_length=200),
) -> Any:
    return api_success(
        await service.workbench_queue(
            page=page,
            page_size=page_size,
            keyword=keyword,
            status_filter=status_filter,
        )
    )


def _talent_skill_level(value: Any) -> int:
    normalized = str(value or "").strip().casefold()
    if normalized in {"3", "expert", "senior", "advanced", "专家", "高级", "精通"}:
        return 3
    if normalized in {"2", "intermediate", "middle", "mid", "熟练", "中级"}:
        return 2
    return 1


def _highest_degree(education: Any) -> str | None:
    text = str(education or [])
    for degree in ("博士后", "博士", "硕士", "MBA", "本科", "学士", "大专", "专科"):
        if degree in text:
            return degree
    return None


def _target_job_label(match: Any | None) -> str | None:
    if match is None:
        return None
    return match.target_job_title or match.target_job_id


def _percent_score(value: Any) -> int:
    """Clamp a 0–1 model score into the 0–100 integer the report contract promises."""

    return max(0, min(100, round(float(value) * 100)))


@router.get(
    "/talents",
    operation_id="listResumeWorkbenchTalents",
    response_model=ResumeWorkbenchTalentListResponse,
)
@require_workspace(Permission.DATA_MANAGE)
async def list_talents(
    request: Request,
    service: FromDishka[ResumeService],
    matching_service: FromDishka[MatchingService],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: str | None = Query(default=None, max_length=200),
    skill: str | None = Query(default=None, max_length=200),
    job: str | None = Query(default=None, max_length=200),
) -> Any:
    # 姓名/技能过滤与技能聚合都在服务层的一次快照里完成；「最近匹配」再用一条
    # 按 resume_id 收敛的查询补齐，不再翻遍整个 workspace 的匹配记录。
    snapshot = await service.workbench_talents(keyword=keyword, skill=skill)
    latest_match_by_resume = await matching_service.latest_matches_by_resume(
        LatestMatchesByResumeQuery(
            workspace=request.state.workspace_context,
            resume_ids=tuple(talent.resume_id for talent in snapshot.items),
            status_filter=MatchStatus.SUCCEEDED,
        )
    )
    normalized_job = (job or "").strip().casefold()
    items: list[dict[str, Any]] = []
    for talent in snapshot.items:
        latest_match = latest_match_by_resume.get(talent.resume_id)
        target_job = _target_job_label(latest_match)
        if normalized_job and normalized_job not in (target_job or "").casefold():
            continue
        items.append(
            {
                "id": talent.resume_id,
                "name": talent.candidate_name,
                "target_job": target_job,
                "top_skills": talent.top_skills,
                "skill_total": talent.skill_total,
                # 解析没算出置信度时保持 null：前端据此显示「—」，
                # 而不是把「未知」渲染成 0.0%。
                "confidence": talent.confidence,
                "manual_confirmed": talent.manual_confirmed,
                "last_score": (
                    _percent_score(latest_match.overall_score)
                    if latest_match is not None
                    else None
                ),
                "imported_at": talent.imported_at,
            }
        )
    offset = (page - 1) * page_size
    return api_success(
        {
            "items": items[offset : offset + page_size],
            "page": page,
            "page_size": page_size,
            "total": len(items),
            "has_next": offset + page_size < len(items),
            "snapshot_limit": snapshot.snapshot_limit,
            "snapshot_truncated": snapshot.snapshot_truncated,
            # 最近匹配现在按快照内的 resume_id 精确取，不再有独立的扫描上限。
            "match_snapshot_limit": snapshot.snapshot_limit,
            "match_snapshot_truncated": snapshot.snapshot_truncated,
        }
    )


async def _talent_match_history(
    matching_service: MatchingService,
    request: Request,
    resume_id: str,
) -> tuple[list[Any], bool]:
    result = await matching_service.list_matches(
        ListMatchesQuery(
            workspace=request.state.workspace_context,
            page=1,
            page_size=TALENT_HISTORY_LIMIT,
            resume_id=resume_id,
            status_filter=MatchStatus.SUCCEEDED,
        )
    )
    # 仓储层已按 created_at 倒序返回，第一页就是最近的一段。
    return list(result.items), result.total > TALENT_HISTORY_LIMIT


@router.get(
    "/talents/{talent_id}",
    operation_id="getResumeWorkbenchTalent",
    response_model=ResumeWorkbenchTalentResponse,
    responses={status.HTTP_404_NOT_FOUND: _NOT_FOUND_RESPONSE},
)
@require_workspace(Permission.DATA_MANAGE)
async def get_talent(
    talent_id: str,
    request: Request,
    service: FromDishka[ResumeService],
    matching_service: FromDishka[MatchingService],
) -> Any:
    try:
        detail = await service.get_confirmed(talent_id)
        versions = await service.versions(talent_id)
    except ResumeNotFoundError:
        return _not_found()
    if detail.candidate_profile is None:
        return _not_found()
    profile = detail.candidate_profile
    matches, history_truncated = await _talent_match_history(
        matching_service,
        request,
        talent_id,
    )
    latest_match = matches[0] if matches else None
    latest_match_detail = (
        await matching_service.get_match_detail(
            GetMatchDetailQuery(
                workspace=request.state.workspace_context,
                match_id=latest_match.match_id,
            )
        )
        if latest_match is not None
        else None
    )
    grouped: dict[str, list[dict[str, Any]]] = {}
    for skill in profile.get("skills") or []:
        category = str(skill.get("category") or "其他")
        grouped.setdefault(category, []).append(
            {
                "name": skill.get("skill_name"),
                "level": _talent_skill_level(skill.get("level")),
                "evidence_count": len(skill.get("evidence_segment_ids") or []),
                "evidence_snippet": skill.get("evidence_text") or None,
                "normalization_path": [
                    mapping.get("skill_id")
                    for mapping in skill.get("mapped_job_skills") or []
                ],
            }
        )
    raw_confidence = profile.get("overall_confidence")
    raw_years = profile.get("work_experience_years")
    years = float(raw_years) if raw_years is not None else None
    return api_success(
        {
            "id": detail.resume_id,
            "name": detail.candidate_name or Path(detail.file_name).stem,
            "status_label": "已确认入库",
            "confidence": (
                float(raw_confidence) if raw_confidence is not None else None
            ),
            "manual_confirmed": detail.confirmation_source == "manual",
            "degree": (
                str(profile.get("highest_degree") or "").strip()
                or _highest_degree(profile.get("education"))
            ),
            # :g 去掉 float 的尾零，避免「3.0 年经验」这种机器味文案。
            "years_label": f"{years:g} 年经验" if years is not None else "工作年限未知",
            "work_experience_years": years,
            "city": None,
            "target_job": _target_job_label(latest_match),
            "skill_total": sum(len(values) for values in grouped.values()),
            "skill_groups": [
                {"label": label, "skills": values} for label, values in grouped.items()
            ],
            "versions": [
                {
                    "version": f"v{version.run_no}",
                    "date": version.created_at,
                    # 解析没有产出置信度时保持 null，不要落成 0 再显示「0.0%」。
                    "confidence": version.overall_confidence,
                    "current": (
                        detail.latest_run is not None
                        and version.parse_run_id == detail.latest_run.parse_run_id
                    ),
                    "parse_run_id": version.parse_run_id,
                    "status": version.parse_status,
                }
                for version in versions
            ],
            "history_reports": [
                {
                    "report_id": match.match_id,
                    "job_name": _target_job_label(match) or match.target_job_id,
                    "score": _percent_score(match.overall_score),
                    "date": match.created_at,
                }
                for match in matches
            ],
            "history_truncated": history_truncated,
            "history_limit": TALENT_HISTORY_LIMIT,
            "latest_report": (
                {
                    "report_id": latest_match.match_id,
                    "score": _percent_score(latest_match.overall_score),
                    "job_name": (
                        _target_job_label(latest_match) or latest_match.target_job_id
                    ),
                    "missing": len(latest_match_detail.missing_skills),
                    "improve": len(
                        [
                            value
                            for value in latest_match_detail.matched_skills
                            if value.score < 0.75
                        ]
                    ),
                    "owned": len(
                        [
                            value
                            for value in latest_match_detail.matched_skills
                            if value.score >= 0.75
                        ]
                    )
                    + len(latest_match_detail.advantage_skills),
                }
                if latest_match is not None and latest_match_detail is not None
                else None
            ),
        }
    )


def _not_found() -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content=api_error("RESUME_NOT_FOUND", "简历不存在"),
    )


__all__ = ["TALENT_HISTORY_LIMIT", "router"]
