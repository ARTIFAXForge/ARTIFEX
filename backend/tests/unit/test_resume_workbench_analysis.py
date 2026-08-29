from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from artifex.api.routers.resume_workbench_analysis import (
    WorkbenchLearningPathRequest,
    WorkbenchMatchRequest,
    create_workbench_learning_path,
    create_workbench_match,
    get_workbench_match_report,
    list_workbench_jobs,
    router,
)
from artifex.identity.permissions import Permission, WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.ingestion.resume_service import ResumeNotFoundError
from artifex.matching import (
    AdvantageSkillDetail,
    MatchedSkillDetail,
    MatchDetailResult,
    MissingSkillDetail,
)
from artifex.models.matching import MatchStatus
from artifex.ontology.job_service import JobSkillCountResult
from artifex.recommendation import LearningPathResult, LearningPathStepResult


NOW = datetime(2026, 8, 28, 9, 30, tzinfo=UTC)


def _workspace() -> WorkspaceContext:
    return WorkspaceContext(
        workspace_id="ws_1",
        organization_id="org_1",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=True,
    )


def _request() -> SimpleNamespace:
    return SimpleNamespace(
        state=SimpleNamespace(workspace_context=_workspace()),
    )


def _job() -> SimpleNamespace:
    return SimpleNamespace(
        job_id="job_1",
        job_name="数据平台工程师",
        version=4,
        required_skills=[SimpleNamespace(skill_id="skill_python")],
        preferred_skills=[SimpleNamespace(skill_id="skill_sql")],
    )


def _path() -> LearningPathResult:
    return LearningPathResult(
        learning_path_id="path_1",
        match_id="match_1",
        target_job_id="job_1",
        created_at=NOW,
        summary="先补齐必备能力，再完成项目复测",
        steps=[
            LearningPathStepResult(
                order=1,
                title="完成流式计算实练",
                target_skills=["Flink"],
                deliverable="一个可运行的流式任务",
                resources=["内部课程"],
                phase_type="practice",
                objective="掌握流式处理的核心机制",
            )
        ],
    )


def _match() -> MatchDetailResult:
    return MatchDetailResult(
        match_id="match_1",
        target_job_id="job_1",
        resume_id="resume_1",
        candidate_name="张明",
        overall_score=0.78,
        dimension_scores={
            "required_skills": 0.72,
            "preferred_skills": 0.66,
            "project_experience": 0.8,
            "domain_experience": 0.9,
        },
        matched_skills=[
            MatchedSkillDetail(
                skill_id="skill_python",
                skill_name="Python",
                candidate_evidence="项目证据",
                job_evidence_ids=["e_1"],
                score=0.9,
                match_type="exact",
            ),
            MatchedSkillDetail(
                skill_id="skill_sql",
                skill_name="SQL",
                candidate_evidence="工作证据",
                job_evidence_ids=["e_2"],
                score=0.6,
                match_type="related",
                requirement_type="preferred",
            ),
            # 旧记录里没有 requirement_type：报告必须回传 null，
            # 不能用 match_type 猜一个「必备」出来。
            MatchedSkillDetail(
                skill_id="skill_legacy",
                skill_name="Legacy",
                candidate_evidence="历史证据",
                job_evidence_ids=[],
                score=0.4,
                match_type="exact",
            ),
        ],
        missing_skills=[
            MissingSkillDetail(
                skill_id="skill_flink",
                skill_name="Flink",
                importance=0.8,
                reason="岗位要求实时计算经验",
                requirement_type="required",
            )
        ],
        advantage_skills=[
            AdvantageSkillDetail(
                skill_id="skill_docker",
                skill_name="Docker",
                reason="超出岗位要求",
            )
        ],
        status=MatchStatus.SUCCEEDED.value,
        error_message=None,
        match_level="fair",
        created_at=NOW,
        updated_at=NOW,
        evidence_report={
            "job_profile": {
                "job_title": "数据平台工程师",
                "requirements": [
                    {
                        "canonical_skill_id": "skill_flink",
                        "job_evidence_ids": ["jd_1", "jd_2"],
                    }
                ],
            }
        },
    )


def _resume_detail(*, confirmed: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        resume_id="resume_1",
        candidate_name="张明",
        review_status="confirmed" if confirmed else "pending",
        pending_count=1,
        latest_run=SimpleNamespace(
            auto_confirm_threshold=0.9,
            latency_ms=2450,
        ),
        basic_fields=[
            {
                "key": "candidate_name",
                "label": "姓名",
                "value": "张明",
                "confidence": 0.99,
                "confirmed": True,
            }
        ],
        candidate_profile={
            "overall_confidence": 0.91,
            "skills": [
                {
                    "resume_run_skill_id": "run_skill_1",
                    "resume_skill_id": "resume_skill_1",
                    "skill_name": "Python",
                    "confidence": 0.95,
                    "review_status": "confirmed",
                }
            ],
        },
    )


def _json_response(response: JSONResponse) -> dict[str, object]:
    return json.loads(response.body)


def test_request_models_are_strict() -> None:
    with pytest.raises(ValidationError):
        WorkbenchMatchRequest.model_validate(
            {"talent_id": "resume_1", "job_id": "job_1", "extra": True}
        )
    with pytest.raises(ValidationError):
        WorkbenchLearningPathRequest.model_validate(
            {"report_id": "match_1", "job_id": "job_1"}
        )


def test_routes_expose_required_permissions_and_error_statuses() -> None:
    routes = {route.path: route for route in router.routes}
    assert routes["/resume-workbench/jobs"]._access_requirement.permissions == {
        Permission.CATALOG_READ
    }
    assert routes["/resume-workbench/match"]._access_requirement.permissions == {
        Permission.ANALYSIS_RUN
    }
    assert routes[
        "/resume-workbench/learning-paths"
    ]._access_requirement.permissions == {Permission.ANALYSIS_RUN}
    assert {400, 404, 409, 502, 503, 504} <= set(
        routes["/resume-workbench/match"].responses
    )


def test_jobs_page_uses_one_aggregate_count_instead_of_per_job_details() -> None:
    service = SimpleNamespace(
        list=AsyncMock(
            return_value=SimpleNamespace(
                items=[
                    SimpleNamespace(job_id="job_1", job_name="数据平台工程师"),
                    SimpleNamespace(job_id="job_missing", job_name="已下线岗位"),
                ],
                page=2,
                page_size=50,
                total=120,
                has_next=True,
            )
        ),
        count_current_version_skills=AsyncMock(
            return_value={
                "job_1": JobSkillCountResult(
                    version=4,
                    required_count=1,
                    preferred_count=1,
                )
            }
        ),
        get_detail=AsyncMock(),
    )

    response = asyncio.run(
        list_workbench_jobs(service=service, query=" 数据 ", page=2, page_size=50)
    )

    assert response["data"] == {
        "items": [
            {
                "id": "job_1",
                "name": "数据平台工程师",
                "graph_version": "v4",
                "required_count": 2,
                "must_count": 1,
                "bonus_count": 1,
                "estimated_score": None,
            }
        ],
        "page": 2,
        "page_size": 50,
        "total": 120,
        "has_next": True,
    }
    assert service.list.await_args.kwargs["keyword"] == "数据"
    assert service.list.await_args.kwargs["page"] == 2
    assert service.list.await_args.kwargs["page_size"] == 50
    assert service.list.await_args.kwargs["status"].value == "published"
    # 岗位详情是过去 N+1 的来源，分页版本不应该再逐个加载。
    service.get_detail.assert_not_awaited()
    assert service.count_current_version_skills.await_args.args[0] == (
        "job_1",
        "job_missing",
    )


def test_match_requires_confirmed_resume_and_creates_real_match() -> None:
    matching_service = SimpleNamespace(create_match=AsyncMock(return_value=_match()))
    resume_service = SimpleNamespace(
        get_confirmed=AsyncMock(return_value=_resume_detail())
    )

    response = asyncio.run(
        create_workbench_match(
            request=_request(),
            payload=WorkbenchMatchRequest(talent_id="resume_1", job_id="job_1"),
            matching_service=matching_service,
            resume_service=resume_service,
        )
    )

    assert response["data"] == {"report_id": "match_1"}
    command = matching_service.create_match.await_args.args[0]
    assert command.resume_id == "resume_1"
    assert command.target_job_id == "job_1"
    assert command.workspace.workspace_id == "ws_1"

    resume_service.get_confirmed.side_effect = ResumeNotFoundError("resume_1")
    rejected = asyncio.run(
        create_workbench_match(
            request=_request(),
            payload=WorkbenchMatchRequest(talent_id="resume_1", job_id="job_1"),
            matching_service=matching_service,
            resume_service=resume_service,
        )
    )
    assert isinstance(rejected, JSONResponse)
    assert rejected.status_code == 404
    assert _json_response(rejected)["error"]["code"] == "TALENT_NOT_FOUND"


def test_report_and_learning_path_map_real_domain_results() -> None:
    matching_service = SimpleNamespace(
        get_match_detail=AsyncMock(return_value=_match())
    )
    job_service = SimpleNamespace(get_detail=AsyncMock(return_value=_job()))
    recommendation_service = SimpleNamespace(
        get_latest_learning_path=AsyncMock(return_value=_path()),
        create_learning_path=AsyncMock(return_value=_path()),
    )
    resume_service = SimpleNamespace(
        get_confirmed=AsyncMock(return_value=_resume_detail())
    )

    response = asyncio.run(
        get_workbench_match_report(
            report_id="match_1",
            request=_request(),
            matching_service=matching_service,
            job_service=job_service,
            recommendation_service=recommendation_service,
            resume_service=resume_service,
        )
    )
    report = response["data"]
    assert report["id"] == "match_1"
    assert report["job_name"] == "数据平台工程师"
    assert report["graph_version"] == "v4"
    assert report["total_score"] == 78
    assert report["gaps"]["missing"] == [
        {
            "skill": "Flink",
            # 岗位版本上真实标注的 required，不是从 importance 阈值猜的。
            "required": "must",
            "note": "岗位要求实时计算经验",
            "jd_evidence_count": 2,
        }
    ]
    # 待提升同理：preferred 就是 bonus，缺少标注的历史记录回传 null。
    assert [
        (item["skill"], item["required"]) for item in report["gaps"]["improve"]
    ] == [("SQL", "bonus"), ("Legacy", None)]
    assert report["path"]["stages"][0]["title"] == "完成流式计算实练"

    created = asyncio.run(
        create_workbench_learning_path(
            request=_request(),
            payload=WorkbenchLearningPathRequest(report_id="match_1"),
            service=recommendation_service,
        )
    )
    assert created["data"]["learning_path_id"] == "path_1"
    assert created["data"]["strategy"].startswith("策略：先补齐")
    command = recommendation_service.create_learning_path.await_args.args[0]
    assert command.match_id == "match_1"
    assert command.workspace.workspace_id == "ws_1"
