from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.core.reasoning import ReasoningEffort
from artifex.core.settings import LLMProfileSettings
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.matching.service import (
    MatchDetailResult,
    MatchedSkillDetail,
    MatchingService,
    MissingSkillDetail,
)
from artifex.models.matching import MatchStatus
from artifex.recommendation.planning_engine import (
    CareerGrowthPlanningEngine,
    GrowthDimension,
    RecommendationDraft,
    _technical_gaps,
)
from artifex.recommendation.service import (
    CreateLearningPathCommand,
    CreateRecommendationCommand,
    GetLatestLearningPathQuery,
    GetLatestRecommendationQuery,
    GetLearningPathQuery,
    GetRecommendationQuery,
    RecommendationService,
)
from artifex.storage.postgres.matching import LearningPathRow, RecommendationRow


NOW = datetime(2026, 8, 25, 10, 0, tzinfo=UTC)
SKILL_REQUIREMENT = "requirement_000000000000000000000001"
RESPONSIBILITY_REQUIREMENT = "requirement_000000000000000000000002"
SCENARIO_REQUIREMENT = "requirement_000000000000000000000003"
SEGMENT = "seg_0123456789abcdef"


def _workspace() -> WorkspaceContext:
    return WorkspaceContext(
        workspace_id="ws_a",
        organization_id="org_1",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=True,
    )


def _match() -> MatchDetailResult:
    return MatchDetailResult(
        match_id="match_growth",
        target_job_id="job_optical",
        resume_id="resume_growth",
        candidate_name="private-candidate@example.com",
        overall_score=0.6181,
        dimension_scores={
            "required_skills": 0.12,
            "preferred_skills": 0.3,
            "project_experience": 0.8,
            "domain_experience": 0.2,
        },
        matched_skills=[
            MatchedSkillDetail(
                skill_id="skill_cpp",
                skill_name="C++",
                candidate_evidence="在光学测试系统中使用 C++ 完成串口通信和 80 项测试",
                job_evidence_ids=[],
                score=0.9,
                match_type="exact",
            )
        ],
        missing_skills=[
            MissingSkillDetail(
                skill_id="skill_arm",
                skill_name="ARM芯片开发",
                importance=0.95,
                reason="现有材料没有 ARM 芯片开发的实际项目动作",
            ),
            MissingSkillDetail(
                skill_id="skill_stm32",
                skill_name="STM32开发",
                importance=0.85,
                reason="尚未证明 STM32 外设驱动的实践经验",
            ),
            MissingSkillDetail(
                skill_id="skill_teamwork",
                skill_name="团队合作",
                importance=0.96,
                reason="团队协作描述不足",
            ),
        ],
        advantage_skills=[],
        status=MatchStatus.SUCCEEDED.value,
        error_message=None,
        match_level="fair",
        created_at=NOW,
        updated_at=NOW,
        evidence_report={
            "job_profile": {
                "job_title": "光电嵌入式工程师",
                "mission": "开发光学设备驱动控制系统",
                "core_responsibilities": ["实现驱动板通信与外设联调"],
                "application_scenarios": ["光学仪器驱动板控制场景"],
                "requirements": [
                    {
                        "requirement_id": SKILL_REQUIREMENT,
                        "category": "skill",
                        "necessity": "required",
                        "priority": 1,
                        "statement": "完成 ARM 芯片外设驱动开发",
                        "canonical_skill_id": "skill_arm",
                        "canonical_skill_name": "ARM芯片开发",
                    },
                    {
                        "requirement_id": RESPONSIBILITY_REQUIREMENT,
                        "category": "responsibility",
                        "necessity": "core",
                        "priority": 1,
                        "statement": "实现驱动板通信与外设联调",
                        "canonical_skill_id": None,
                        "canonical_skill_name": None,
                    },
                    {
                        "requirement_id": SCENARIO_REQUIREMENT,
                        "category": "scenario",
                        "necessity": "required",
                        "priority": 2,
                        "statement": "光学仪器驱动板控制场景",
                        "canonical_skill_id": None,
                        "canonical_skill_name": None,
                    },
                ],
            },
            "assessments": [
                {
                    "requirement_id": SKILL_REQUIREMENT,
                    "category": "skill",
                    "necessity": "required",
                    "statement": "完成 ARM 芯片外设驱动开发",
                    "verdict": "no_evidence",
                    "evidence_segment_ids": [],
                    "proven_facts": [],
                },
                {
                    "requirement_id": RESPONSIBILITY_REQUIREMENT,
                    "category": "responsibility",
                    "necessity": "core",
                    "statement": "实现驱动板通信与外设联调",
                    "verdict": "transferable",
                    "evidence_segment_ids": [SEGMENT],
                    "proven_facts": ["实际使用 C++ 完成仪器通信与系统测试"],
                },
                {
                    "requirement_id": SCENARIO_REQUIREMENT,
                    "category": "scenario",
                    "necessity": "required",
                    "statement": "光学仪器驱动板控制场景",
                    "verdict": "potential",
                    "evidence_segment_ids": [],
                    "proven_facts": [],
                },
            ],
            "critical_gaps": ["必需能力：ARM芯片开发"],
            "unknowns": ["现有经历未说明 ARM 芯片和 STM32 开发经验"],
            "interview_questions": ["如何将现有串口通信经验迁移到 ARM 外设驱动？"],
        },
    )


def _service(
    engine: CareerGrowthPlanningEngine | None = None,
) -> tuple[RecommendationService, MagicMock, MagicMock]:
    repository = MagicMock()
    repository.flush = AsyncMock()
    matching = MagicMock(spec=MatchingService)
    matching.get_match_detail = AsyncMock(return_value=_match())
    return RecommendationService(repository, matching, engine), repository, matching


def _recommendation_output(*, skill_name: str = "ARM芯片开发") -> RecommendationDraft:
    return RecommendationDraft.model_validate(
        {
            "summary": "基于真实光学设备项目补齐驱动板交付能力。",
            "positioning_summary": "已有 C++ 通信经验，但 ARM 驱动实践尚未验证。",
            "strengths": ["已完成光学测试系统通信和系统测试"],
            "risk_flags": ["没有 ARM 芯片开发项目证据"],
            "interview_focus": ["如何将串口通信经验迁移到 ARM 外设驱动？"],
            "items": [
                {
                    "dimension": "technical_foundation",
                    "title": "实现 ARM 外设通信最小驱动",
                    "priority": "high",
                    "skill_name": skill_name,
                    "reason": "岗位要求驱动板外设开发，但候选人只证明了 C++ 上位机通信。",
                    "current_state": "已有 C++ 串口通信经历。",
                    "target_state": "可以独立演示 ARM 外设初始化和通信。",
                    "learning_topics": ["芯片启动、时钟树和 UART 寄存器初始化"],
                    "practice_tasks": ["在开发板上完成 GPIO 和 UART 最小驱动"],
                    "deliverable": "可运行的 ARM UART 驱动及测试记录",
                    "success_criteria": ["现场演示 UART 收发并解释初始化顺序"],
                    "evidence_to_collect": ["驱动代码、串口日志和测试结果"],
                    "requirement_ids": [SKILL_REQUIREMENT],
                },
                {
                    "dimension": "hands_on_delivery",
                    "title": "复用既有光学通信项目做驱动板联调",
                    "priority": "high",
                    "skill_name": None,
                    "reason": "已有通信项目可以迁移，但驱动板环境尚未验证。",
                    "current_state": "完成过仪器通信和系统测试。",
                    "target_state": "完成控制板到上位机的数据闭环。",
                    "learning_topics": ["控制指令、数据帧、超时和断线恢复机制"],
                    "practice_tasks": ["搭建开发板与 C++ 上位机联调演示"],
                    "deliverable": "驱动板、上位机、测试报告和演示录屏",
                    "success_criteria": ["保留通信日志和异常场景复盘"],
                    "evidence_to_collect": ["项目仓库、测试报告和联调视频"],
                    "requirement_ids": [RESPONSIBILITY_REQUIREMENT],
                },
            ],
        }
    )


def test_alternative_skill_group_only_plans_the_remaining_minimum() -> None:
    match = _match()
    report = dict(match.evidence_report or {})
    profile = dict(report["job_profile"])
    profile["skill_groups"] = [
        {
            "skill_group_id": "skill_group_0123456789abcdef01234567",
            "minimum_required": 1,
            "member_skill_ids": ["skill_arm", "skill_stm32"],
            "member_skill_names": ["ARM芯片开发", "STM32开发"],
            "member_requirement_ids": [
                SKILL_REQUIREMENT,
                "requirement_000000000000000000000004",
            ],
            "source_logic": "原文要求 ARM 或 STM32 中至少一项",
        }
    ]
    report["job_profile"] = profile
    report["skill_group_assessments"] = [
        {
            "skill_group_id": "skill_group_0123456789abcdef01234567",
            "minimum_required": 1,
            "matched_skill_count": 0,
            "satisfied": False,
        }
    ]

    gaps = _technical_gaps(replace(match, evidence_report=report))

    assert [item.skill_name for item in gaps] == ["ARM芯片开发"]


def test_fallback_recommendations_cover_multiple_evidence_dimensions() -> None:
    engine = CareerGrowthPlanningEngine()

    result = asyncio.run(engine.create_development_plan(_match(), max_items=5))

    assert result.generator == "evidence_fallback"
    assert {item.dimension for item in result.draft.items} == {
        GrowthDimension.TECHNICAL_FOUNDATION,
        GrowthDimension.HANDS_ON_DELIVERY,
        GrowthDimension.DOMAIN_CONTEXT,
        GrowthDimension.EVIDENCE_STRENGTH,
        GrowthDimension.INTERVIEW_READINESS,
    }
    assert result.draft.items[0].skill_name == "ARM芯片开发"
    assert all(item.skill_name != "团队合作" for item in result.draft.items)
    assert "80 项测试" in result.draft.strengths[0]
    assert all(item.learning_topics for item in result.draft.items)
    assert all(item.practice_tasks for item in result.draft.items)
    assert all(item.success_criteria for item in result.draft.items)


@pytest.mark.parametrize(
    ("configured_effort", "supported_efforts", "expected_effort"),
    [
        (
            ReasoningEffort.MAX,
            (ReasoningEffort.LOW, ReasoningEffort.HIGH, ReasoningEffort.MAX),
            ReasoningEffort.MAX,
        ),
        (
            ReasoningEffort.XHIGH,
            (ReasoningEffort.LOW, ReasoningEffort.XHIGH),
            ReasoningEffort.XHIGH,
        ),
        (
            ReasoningEffort.HIGH,
            (ReasoningEffort.LOW, ReasoningEffort.HIGH),
            ReasoningEffort.HIGH,
        ),
        (ReasoningEffort.MAX, (ReasoningEffort.MAX,), ReasoningEffort.MAX),
    ],
)
def test_growth_planning_honors_configured_reasoning_when_supported(
    configured_effort: ReasoningEffort,
    supported_efforts: tuple[ReasoningEffort, ...],
    expected_effort: ReasoningEffort,
) -> None:
    settings = LLMProfileSettings(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-secret",
        model="stealth/ox-alpha",
        timeout_seconds=60,
        max_retries=4,
        temperature=0,
        reasoning_effort=configured_effort,
        supported_reasoning_efforts=supported_efforts,
    )

    engine = CareerGrowthPlanningEngine(MagicMock(), settings)

    assert engine._model_settings["extra_body"]["reasoning"]["effort"] == (
        expected_effort.value
    )
    assert engine._retries == 4
    assert engine._timeout_seconds == 300


def test_structured_recommendation_uses_only_bound_match_context() -> None:
    runtime = MagicMock()
    runtime.run = AsyncMock(
        return_value=SimpleNamespace(
            output=_recommendation_output(),
            model_name="stealth/ox-alpha",
        )
    )
    engine = CareerGrowthPlanningEngine(runtime)

    result = asyncio.run(engine.create_development_plan(_match(), max_items=5))

    assert result.generator == "structured_llm"
    assert result.model_name == "stealth/ox-alpha"
    request = runtime.run.await_args.kwargs
    assert request["output_type"] is RecommendationDraft
    assert "ARM芯片开发" in request["prompt"]
    assert "private-candidate@example.com" not in request["prompt"]
    assert "团队合作" not in request["validation_context"]["allowed_skills"]
    assert SKILL_REQUIREMENT in request["validation_context"]["requirement_ids"]


def test_unknown_model_skill_is_rejected_and_replaced_by_evidence_fallback() -> None:
    runtime = MagicMock()
    runtime.run = AsyncMock(
        return_value=SimpleNamespace(
            output=_recommendation_output(skill_name="虚构 CUDA 资质"),
            model_name="stealth/ox-alpha",
        )
    )

    result = asyncio.run(
        CareerGrowthPlanningEngine(runtime).create_development_plan(
            _match(), max_items=5
        )
    )

    assert result.generator == "evidence_fallback"
    assert result.warning is not None
    assert all(item.skill_name != "虚构 CUDA 资质" for item in result.draft.items)


def test_model_failure_returns_safe_evidence_based_development_plan() -> None:
    runtime = MagicMock()
    runtime.run = AsyncMock(side_effect=TimeoutError())

    result = asyncio.run(
        CareerGrowthPlanningEngine(runtime).create_development_plan(
            _match(), max_items=5
        )
    )

    assert result.generator == "evidence_fallback"
    assert result.warning is not None
    assert result.draft.items[0].skill_name == "ARM芯片开发"
    assert all(item.learning_topics for item in result.draft.items)
    assert all(item.deliverable for item in result.draft.items)


def test_recommendation_persists_dimension_and_real_requirement_evidence() -> None:
    runtime = MagicMock()
    runtime.run = AsyncMock(
        return_value=SimpleNamespace(
            output=_recommendation_output(), model_name="stealth/ox-alpha"
        )
    )
    service, repository, _ = _service(CareerGrowthPlanningEngine(runtime))

    result = asyncio.run(
        service.create_recommendations(
            CreateRecommendationCommand(workspace=_workspace(), match_id="match_growth")
        )
    )

    assert result.generator == "structured_llm"
    assert result.items[0].dimension == "technical_foundation"
    assert result.items[1].evidence_ids == [SEGMENT]
    assert result.items[0].learning_topics == ["芯片启动、时钟树和 UART 寄存器初始化"]
    assert result.items[0].deliverable == "可运行的 ARM UART 驱动及测试记录"
    aggregate = repository.add_recommendation.call_args.args[0]
    assert aggregate.planning_metadata["model_name"] == "stealth/ox-alpha"
    assert (
        aggregate.planning_metadata["positioning_summary"] == result.positioning_summary
    )
    persisted = repository.add_recommendation_items.call_args.args[0]
    assert persisted[1].planning_details["related_requirement_ids"] == [
        RESPONSIBILITY_REQUIREMENT
    ]


def test_legacy_learning_path_projects_the_same_growth_plan_without_time() -> None:
    runtime = MagicMock()
    runtime.run = AsyncMock(
        return_value=SimpleNamespace(
            output=_recommendation_output(), model_name="stealth/ox-alpha"
        )
    )
    service, repository, _ = _service(CareerGrowthPlanningEngine(runtime))

    result = asyncio.run(
        service.create_learning_path(
            CreateLearningPathCommand(
                workspace=_workspace(),
                match_id="match_growth",
            )
        )
    )

    assert result.generator == "structured_llm"
    assert result.model_name == "stealth/ox-alpha"
    assert len(result.steps) == 2
    assert result.steps[0].phase_type == "foundation"
    assert "UART" in result.steps[0].learning_tasks[0]
    assert result.steps[0].practice_tasks == ["在开发板上完成 GPIO 和 UART 最小驱动"]
    aggregate = repository.add_learning_path.call_args.args[0]
    assert aggregate.planning_metadata["target_outcome"] == result.target_outcome
    persisted = repository.add_learning_path_steps.call_args.args[0]
    assert persisted[0].planning_details["checkpoints"] == result.steps[0].checkpoints


@pytest.mark.parametrize("artifact", ["recommendation", "learning_path"])
def test_latest_artifact_lookup_is_scoped_to_match_and_workspace(
    artifact: str,
) -> None:
    service, repository, _ = _service()
    if artifact == "recommendation":
        repository.get_latest_recommendation_by_match = AsyncMock(return_value=None)
        result = asyncio.run(
            service.get_latest_recommendation(
                GetLatestRecommendationQuery(
                    workspace=_workspace(), match_id="match_growth"
                )
            )
        )
        repository.get_latest_recommendation_by_match.assert_awaited_once_with(
            "match_growth", workspace_id="ws_a"
        )
    else:
        repository.get_latest_learning_path_by_match = AsyncMock(return_value=None)
        result = asyncio.run(
            service.get_latest_learning_path(
                GetLatestLearningPathQuery(
                    workspace=_workspace(), match_id="match_growth"
                )
            )
        )
        repository.get_latest_learning_path_by_match.assert_awaited_once_with(
            "match_growth", workspace_id="ws_a"
        )
    assert result is None


def test_persisted_recommendation_restores_all_planning_details() -> None:
    service, repository, _ = _service()
    recommendation_item = SimpleNamespace(
        recommendation_item_id="item_1",
        skill_id="skill_arm",
        title="实现 ARM 驱动",
        priority="high",
        reason="岗位需要可验证的驱动开发经验",
        evidence_ids=[SEGMENT],
        suggested_actions=["实现 UART 驱动"],
        planning_details={
            "dimension": "technical_foundation",
            "current_state": "已有 C++ 通信项目",
            "target_state": "完成开发板串口驱动",
            "learning_topics": ["时钟树和 UART 寄存器初始化"],
            "practice_tasks": ["实现 UART 驱动"],
            "deliverable": "可运行的 UART 驱动和测试记录",
            "success_criteria": ["演示 UART 收发"],
            "evidence_to_collect": ["驱动代码和串口日志"],
            "related_requirement_ids": [SKILL_REQUIREMENT],
        },
    )
    repository.get_recommendation_by_id = AsyncMock(
        return_value=RecommendationRow(
            recommendation_id="rec_1",
            match_id="match_growth",
            created_at=NOW,
            items=[recommendation_item],
            planning_metadata={
                "summary": "围绕驱动板开发准备可核验作品",
                "generator": "structured_llm",
                "model_name": "stealth/ox-alpha",
                "strengths": ["已有 C++ 串口通信项目"],
            },
        )
    )

    result = asyncio.run(
        service.get_recommendation(
            GetRecommendationQuery(workspace=_workspace(), recommendation_id="rec_1")
        )
    )

    assert result is not None
    assert result.model_name == "stealth/ox-alpha"
    assert result.summary == "围绕驱动板开发准备可核验作品"
    assert result.items[0].current_state == "已有 C++ 通信项目"
    assert result.items[0].learning_topics == ["时钟树和 UART 寄存器初始化"]
    assert result.items[0].deliverable == "可运行的 UART 驱动和测试记录"
    assert result.items[0].success_criteria == ["演示 UART 收发"]


def test_persisted_learning_plan_restores_ordered_tasks_without_time() -> None:
    service, repository, _ = _service()
    steps = [
        SimpleNamespace(
            step_order=index,
            title=f"阶段{index}",
            target_skills=["ARM芯片开发"],
            deliverable=f"成果{index}",
            resources=[],
            planning_details={
                "phase_type": "foundation" if index == 1 else "integration",
                "learning_tasks": ["学习外设初始化"],
                "practice_tasks": ["完成 UART 驱动"],
                "checkpoints": ["现场演示串口收发"],
                "evidence_to_collect": ["测试日志"],
            },
        )
        for index in (1, 2)
    ]
    repository.get_learning_path_by_id = AsyncMock(
        return_value=LearningPathRow(
            learning_path_id="path_1",
            match_id="match_growth",
            created_at=NOW,
            steps=steps,
            planning_metadata={
                "summary": "按真实光电设备岗位分阶段补齐驱动能力",
                "generator": "structured_llm",
                "model_name": "stealth/ox-alpha",
            },
        )
    )

    result = asyncio.run(
        service.get_learning_path(
            GetLearningPathQuery(workspace=_workspace(), learning_path_id="path_1")
        )
    )

    assert result is not None
    assert [step.order for step in result.steps] == [1, 2]
    assert result.steps[1].practice_tasks == ["完成 UART 驱动"]
    assert result.steps[0].evidence_to_collect == ["测试日志"]
