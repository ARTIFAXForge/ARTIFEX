from __future__ import annotations

import asyncio
from dataclasses import replace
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
    # 待提升同理：preferred 就是 bonus；没有证据报告的历史记录按 match_type 反推
    # 裁定，related -> 可迁移经验 -> 待提升。
    assert [
        (item["skill"], item["required"]) for item in report["gaps"]["improve"]
    ] == [("SQL", "bonus")]
    # exact 反推为直接胜任，即使模型自报置信度只有 0.4 也归入已具备。
    assert [item["skill"] for item in report["gaps"]["owned"]] == ["Python", "Legacy"]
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


# ---------------------------------------------------------------------------
# F044 差距三列：只覆盖岗位要求集合，按证据引擎的裁定强度分桶
# ---------------------------------------------------------------------------


def _report(match: MatchDetailResult, path: LearningPathResult | None = None) -> dict:
    recommendation_service = SimpleNamespace(
        get_latest_learning_path=AsyncMock(return_value=path),
    )
    response = asyncio.run(
        get_workbench_match_report(
            report_id="match_1",
            request=_request(),
            matching_service=SimpleNamespace(
                get_match_detail=AsyncMock(return_value=match)
            ),
            job_service=SimpleNamespace(get_detail=AsyncMock(return_value=_job())),
            recommendation_service=recommendation_service,
            resume_service=SimpleNamespace(
                get_confirmed=AsyncMock(return_value=_resume_detail())
            ),
        )
    )
    return response["data"]


def _evidence_report(verdicts: dict[str, str]) -> dict[str, object]:
    """按真实证据报告的形状构造 job_profile.requirements + assessments。"""

    return {
        "job_profile": {
            "job_title": "数据平台工程师",
            "requirements": [
                {
                    "requirement_id": f"req_{index}",
                    "canonical_skill_id": skill_id,
                    "job_evidence_ids": ["jd_1"],
                }
                for index, skill_id in enumerate(verdicts, start=1)
            ],
        },
        "assessments": [
            {"requirement_id": f"req_{index}", "verdict": verdict, "confidence": 0.9}
            for index, verdict in enumerate(verdicts.values(), start=1)
        ],
    }


def test_advantage_skill_never_counts_as_a_covered_job_requirement() -> None:
    # F044：岗位没要求、候选人却具备的技能是"额外优势"，把它并进「已具备」等于
    # 虚报岗位要求的覆盖度。三列只在岗位要求集合上划分，优势单列。
    report = _report(_match())

    owned_skills = [item["skill"] for item in report["gaps"]["owned"]]
    assert "Docker" not in owned_skills
    assert "Docker" not in [item["skill"] for item in report["gaps"]["improve"]]
    assert "Docker" not in [item["skill"] for item in report["gaps"]["missing"]]
    assert report["gaps"]["advantage"] == [
        {"skill": "Docker", "note": "超出岗位要求"}
    ]
    # 三列 + 优势互不重叠，且三列合起来正好是岗位要求集合（3 条已匹配 + 1 条缺失）。
    assert len(owned_skills) + len(report["gaps"]["improve"]) + len(
        report["gaps"]["missing"]
    ) == 4


def test_transferable_verdict_lands_in_improve_regardless_of_self_reported_score() -> (
    None
):
    # F044：分桶依据是证据引擎的裁定强度，不是模型自报的置信度。
    # 高置信度的"可迁移经验"仍是待提升；低置信度的"直接胜任"仍是已具备。
    match = _match()
    high_confidence_transferable = MatchedSkillDetail(
        skill_id="skill_python",
        skill_name="Python",
        candidate_evidence="项目证据",
        job_evidence_ids=["e_1"],
        score=0.98,
        match_type="exact",
        requirement_type="required",
    )
    low_confidence_direct = MatchedSkillDetail(
        skill_id="skill_sql",
        skill_name="SQL",
        candidate_evidence="工作证据",
        job_evidence_ids=["e_2"],
        score=0.12,
        match_type="related",
        requirement_type="preferred",
    )
    match = replace(
        match,
        matched_skills=[high_confidence_transferable, low_confidence_direct],
        evidence_report=_evidence_report(
            {"skill_python": "transferable", "skill_sql": "direct"}
        ),
    )

    gaps = _report(match)["gaps"]

    assert [item["skill"] for item in gaps["improve"]] == ["Python"]
    assert [item["skill"] for item in gaps["owned"]] == ["SQL"]
    # 说明文案带裁定标签与证据强度，匹配度仍原样展示但不再是分桶依据。
    assert gaps["improve"][0]["note"].startswith("可迁移经验 · 证据强度 65 · ")
    assert "当前匹配度 98" in gaps["improve"][0]["note"]
    assert gaps["owned"][0]["note"].startswith("直接胜任 · ")
    assert "匹配度 12" in gaps["owned"][0]["note"]


def test_equivalent_verdict_is_owned_and_unsupported_verdicts_fall_back() -> None:
    # 等价胜任与直接胜任同属已具备；证据报告给出的 potential 等非"支持"裁定不在
    # 强度表里，退回 match_type 的反向投影，不能让报告因 KeyError 崩掉。
    match = replace(
        _match(),
        matched_skills=[
            MatchedSkillDetail(
                skill_id="skill_python",
                skill_name="Python",
                candidate_evidence="项目证据",
                job_evidence_ids=["e_1"],
                score=0.5,
                match_type="related",
                requirement_type="required",
            ),
            MatchedSkillDetail(
                skill_id="skill_sql",
                skill_name="SQL",
                candidate_evidence="工作证据",
                job_evidence_ids=["e_2"],
                score=0.5,
                match_type="equivalent",
                requirement_type="preferred",
            ),
        ],
        evidence_report=_evidence_report(
            {"skill_python": "equivalent", "skill_sql": "potential"}
        ),
    )

    gaps = _report(match)["gaps"]

    assert [item["skill"] for item in gaps["owned"]] == ["Python", "SQL"]
    assert gaps["owned"][0]["note"].startswith("等价胜任 · ")
    assert gaps["owned"][1]["note"].startswith("等价胜任 · ")
    assert gaps["improve"] == []


def test_talent_aggregate_uses_the_same_partition_as_the_report() -> None:
    # F044：人才详情上的三列计数与诊断报告必须同源，否则同一份匹配在两个页面
    # 给出互相矛盾的数字（优势技能曾被计进「已具备」）。
    from artifex.api.routers.resume_workbench import get_talent

    match = _match()
    latest = SimpleNamespace(
        match_id="match_1",
        target_job_id="job_1",
        target_job_title="数据平台工程师",
        status=MatchStatus.SUCCEEDED.value,
        overall_score=0.78,
        created_at=NOW,
        updated_at=NOW,
    )
    detail = _resume_detail()
    detail.file_name = "张明.pdf"
    detail.confirmation_source = "manual"
    detail.latest_run.parse_run_id = "run_1"
    response = asyncio.run(
        get_talent(
            talent_id="resume_1",
            request=_request(),
            service=SimpleNamespace(
                get_confirmed=AsyncMock(return_value=detail),
                versions=AsyncMock(return_value=[]),
            ),
            matching_service=SimpleNamespace(
                list_matches=AsyncMock(
                    return_value=SimpleNamespace(items=[latest], total=1)
                ),
                get_match_detail=AsyncMock(return_value=match),
            ),
        )
    )

    report = _report(match)
    latest_report = response["data"]["latest_report"]
    assert latest_report["owned"] == len(report["gaps"]["owned"])
    assert latest_report["improve"] == len(report["gaps"]["improve"])
    assert latest_report["missing"] == len(report["gaps"]["missing"])
    # 额外优势（Docker）不计入「已具备」。
    assert latest_report["owned"] == 2


# ---------------------------------------------------------------------------
# F045 学习路径：逐阶段主题 / 任务 / 验收标准 / 交付物 + 来源标记
# ---------------------------------------------------------------------------


def _structured_path() -> LearningPathResult:
    return LearningPathResult(
        learning_path_id="path_1",
        match_id="match_1",
        target_job_id="job_1",
        created_at=NOW,
        summary="先补齐必备能力，再完成项目复测",
        generator="structured_llm",
        generation_warning=None,
        steps=[
            LearningPathStepResult(
                order=1,
                title="完成流式计算实练",
                target_skills=["Flink"],
                deliverable="一个可运行的流式任务",
                resources=["内部课程"],
                phase_type="practice",
                objective="掌握流式处理的核心机制",
                learning_tasks=["窗口与水位线", "状态后端与检查点"],
                practice_tasks=["实现一个 5 分钟滚动窗口作业"],
                checkpoints=["作业在故障重启后不丢数据"],
                evidence_to_collect=["作业运行截图"],
            )
        ],
    )


def test_learning_stage_carries_topics_tasks_acceptance_and_deliverables() -> None:
    # F045：报告不能只回传一句 content，规划引擎产出的主题 / 实练任务 /
    # 验收标准 / 交付物必须逐阶段透传，界面才能真正呈现"可执行"的路径。
    stage = _report(_match(), _structured_path())["path"]["stages"][0]

    assert stage["topics"] == ["窗口与水位线", "状态后端与检查点"]
    assert stage["tasks"] == ["实现一个 5 分钟滚动窗口作业"]
    assert stage["acceptance_criteria"] == ["作业在故障重启后不丢数据"]
    assert stage["deliverables"] == ["一个可运行的流式任务"]
    assert stage["evidence_to_collect"] == ["作业运行截图"]
    assert stage["label"] == "阶段一 · 实践强化"


def test_learning_path_marks_the_no_model_fallback_as_evidence_fallback() -> None:
    # F045：无模型时按既有证据拼出的保守兜底方案必须带来源标记与说明，
    # 界面据此显式标注，不得冒充 AI 规划。
    fallback = replace(
        _structured_path(),
        generator="evidence_fallback",
        generation_warning="未配置规划模型，按既有证据生成保守方案",
    )

    path = _report(_match(), fallback)["path"]

    assert path["generator"] == "evidence_fallback"
    assert path["generation_warning"] == "未配置规划模型，按既有证据生成保守方案"

    structured = _report(_match(), _structured_path())["path"]
    assert structured["generator"] == "structured_llm"
    assert structured["generation_warning"] is None


def test_unknown_generator_is_reported_as_the_conservative_fallback() -> None:
    # 未知 / 缺失的 generator 一律按兜底处理：宁可多标一次「保守兜底」，
    # 也不能把非模型输出说成 AI 规划。
    for value in ("", "  ", "legacy_planner"):
        path = _report(
            _match(), replace(_structured_path(), generator=value)
        )["path"]
        assert path["generator"] == "evidence_fallback"


def test_created_learning_path_response_carries_stage_details_and_generator() -> None:
    # 生成接口与报告接口共用同一投影：新增字段必须两处都在。
    service = SimpleNamespace(
        create_learning_path=AsyncMock(
            return_value=replace(_structured_path(), generator="evidence_fallback")
        )
    )

    created = asyncio.run(
        create_workbench_learning_path(
            request=_request(),
            payload=WorkbenchLearningPathRequest(report_id="match_1"),
            service=service,
        )
    )

    data = created["data"]
    assert data["generator"] == "evidence_fallback"
    assert data["stages"][0]["topics"] == ["窗口与水位线", "状态后端与检查点"]
    assert data["stages"][0]["acceptance_criteria"] == ["作业在故障重启后不丢数据"]
