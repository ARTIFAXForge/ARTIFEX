from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from artifex.core.settings import LLMProfileSettings
from artifex.evolution.ecosystem_schema import EcosystemEvidence, TrendTopicSignal
from artifex.evolution.ecosystem_skill_candidates import (
    EcosystemSkillCandidateRecord,
)
from artifex.evolution.ecosystem_topics import TOPIC_DEFINITIONS, resolve_role_family
from artifex.evolution.errors import (
    JobOptimizationLLMUnavailableError,
)
from artifex.evolution.job_optimizer import (
    JobOptimizer,
    JobOptimizationProposal,
    JobOptimizationService,
    _automatic_optimization_direction,
    _JobSnapshot,
    _stable_skill_id,
    match_job_trends,
)
from tests.fakes import FakeStructuredLLMRuntime


NOW = datetime(2026, 8, 25, tzinfo=UTC)


def test_generated_skill_ids_are_workspace_scoped() -> None:
    assert _stable_skill_id("ws_a", "python") != _stable_skill_id("ws_b", "python")
    assert _stable_skill_id("ws_a", "python") == _stable_skill_id("ws_a", "python")


def _profile() -> LLMProfileSettings:
    return LLMProfileSettings(
        profile_id="test",
        provider_id="test",
        catalog_model_id="test-model",
        name="test-model",
        base_url="https://llm.example/v1",
        api_key="secret",
        model="test-model",
        timeout_seconds=5,
        max_retries=0,
        temperature=0,
        max_output_tokens=8192,
    )


def _signal(topic_id: str) -> TrendTopicSignal:
    definition = next(item for item in TOPIC_DEFINITIONS if item.topic_id == topic_id)
    return TrendTopicSignal(
        topic_id=topic_id,
        topic_name=definition.topic_name,
        capability_id=definition.capability_id,
        capability_name=definition.capability_name,
        lifecycle_state="rising",
        weekly_score=0.81,
        monthly_score=0.75,
        quarterly_score=0.69,
        momentum=0.17,
        confidence=0.84,
        independent_event_count=3,
        source_count=3,
        source_role_count=2,
        practice_source_count=1,
        entity_count=3,
        evidence_ids=(f"eco_ev_{topic_id}",),
        event_ids=(f"eco_event_{topic_id}",),
        source_types=("juejin", "csdn", "homebrew"),
        source_roles=("practitioner_adoption", "community_discussion"),
        entities=("project_a", "project_b", "project_c"),
        first_seen_at=NOW,
        last_seen_at=NOW,
        reason_codes=("multi_window_cross_source_growth",),
    )


def _payload(
    *,
    definition: str,
    skills: tuple[str, ...],
    responsibilities: tuple[str, ...] = (),
    scenarios: tuple[str, ...] = (),
) -> dict[str, object]:
    return {
        "definition": {"text": definition},
        "skills": [{"name": item} for item in skills],
        "responsibilities": [{"text": item} for item in responsibilities],
        "application_scenarios": [{"text": item} for item in scenarios],
    }


def _snapshot() -> _JobSnapshot:
    snapshot = _JobSnapshot(
        job_id="job_java",
        job_name="Java开发工程师",
        job_version_id="jobv_1",
        version=1,
        field="software_development",
        level="intermediate",
        payload={
            "definition": {"text": "负责 Java 服务开发"},
            "responsibilities": [{"text": "实现业务服务"}],
            "application_scenarios": [],
            "skills": [
                {
                    "skill_id": "skill_java",
                    "name": "Java",
                    "category": "software_development",
                    "required": True,
                    "weight": 0.9,
                    "confidence": 0.9,
                },
                {
                    "skill_id": "skill_tomcat",
                    "name": "Tomcat应用服务器",
                    "category": "infrastructure_network",
                    "required": True,
                    "weight": 0.5,
                    "confidence": 0.8,
                },
            ],
        },
        revision_id="extrrev_1",
        revision_no=1,
        source_revision_id=None,
        source_content_digest=None,
        ecosystem_signals=(),
    )
    relevant = match_job_trends(
        role_name=snapshot.job_name,
        role_field=snapshot.field,
        payload=snapshot.payload,
        signals=(
            _signal("agent_interoperability"),
            _signal("retrieval_augmented_systems"),
        ),
    )
    return replace(
        snapshot,
        relevant_trends=relevant,
        ecosystem_signals=tuple(item.optimization_payload() for item in relevant),
    )


def _valid_output() -> dict[str, object]:
    return {
        "definition": "设计并交付可集成大模型与 Agent 的 Java 服务。",
        "responsibilities": [
            "设计 Java 服务与模型调用边界。",
            "实现可恢复的 Agent 工具调用链路。",
            "验证模型输出质量、延迟与安全边界。",
        ],
        "application_scenarios": [
            "企业知识库问答与检索增强服务。",
            "业务流程中的 Agent 工具编排。",
        ],
        "skills": [
            {
                "name": "Java",
                "category": "software_development",
                "requirement_type": "required",
                "weight": 0.95,
                "confidence": 0.98,
                "action": "retain",
                "reason": "核心实现语言",
            },
            {
                "name": "Spring AI",
                "category": "software_development",
                "requirement_type": "required",
                "weight": 0.85,
                "confidence": 0.9,
                "action": "add",
                "reason": "Java 原生模型集成框架",
            },
            {
                "name": "Agent 工具调用与编排",
                "category": "data_ai",
                "requirement_type": "required",
                "weight": 0.85,
                "confidence": 0.9,
                "action": "add",
                "reason": "承担 Agent 服务职责",
            },
            {
                "name": "检索增强生成（RAG）",
                "category": "data_ai",
                "requirement_type": "preferred",
                "weight": 0.7,
                "confidence": 0.88,
                "action": "add",
                "reason": "支撑企业知识场景",
            },
            {
                "name": "LLM 应用评测与可观测性",
                "category": "quality_safety",
                "requirement_type": "preferred",
                "weight": 0.7,
                "confidence": 0.86,
                "action": "add",
                "reason": "验证生产质量",
            },
        ],
        "removed_skills": [
            {
                "name": "Tomcat应用服务器",
                "reason": "岗位不再把特定 Servlet 容器作为独立核心能力",
            }
        ],
        "overall_confidence": 0.91,
        "change_summary": "从传统 Java Web 开发升级为 Java AI 应用与 Agent 工程岗位。",
    }


def test_optimizer_requires_complete_llm_skill_decisions() -> None:
    runtime = FakeStructuredLLMRuntime(_valid_output())
    optimizer = JobOptimizer(runtime, _profile())

    result = asyncio.run(
        optimizer.propose(
            direction="面向 AI 时代加入 Java Agent 与相关框架能力",
            snapshot=_snapshot(),
        )
    )

    assert result.model_name == "test-model"
    assert {item.name for item in result.proposal.skills} >= {
        "Java",
        "Spring AI",
        "Agent 工具调用与编排",
    }
    assert [item.name for item in result.proposal.removed_skills] == [
        "Tomcat应用服务器"
    ]
    assert runtime.calls[0]["model_settings"]["max_tokens"] == 4096
    assert "面向 AI 时代" in runtime.calls[0]["prompt"]
    assert "agent_interoperability" in runtime.calls[0]["prompt"]


def test_optimizer_fails_closed_when_llm_omits_a_current_skill() -> None:
    output = _valid_output()
    output["removed_skills"] = []
    runtime = FakeStructuredLLMRuntime(output)
    optimizer = JobOptimizer(runtime, _profile())

    with pytest.raises(JobOptimizationLLMUnavailableError, match="未发布任何变更"):
        asyncio.run(
            optimizer.propose(
                direction="升级岗位",
                snapshot=_snapshot(),
            )
        )


def test_optimizer_fails_closed_on_provider_error() -> None:
    runtime = FakeStructuredLLMRuntime(RuntimeError("provider down"))
    optimizer = JobOptimizer(runtime, _profile())

    with pytest.raises(JobOptimizationLLMUnavailableError, match="未发布任何变更"):
        asyncio.run(
            optimizer.propose(
                direction="升级岗位",
                snapshot=_snapshot(),
            )
        )


def test_role_family_transfers_ai_and_non_ai_trends_without_existing_keywords() -> None:
    matches = match_job_trends(
        role_name="嵌入式软件工程师",
        role_field="software_development",
        payload=_payload(
            definition="负责汽车 ECU 控制器和 AUTOSAR 嵌入式软件开发。",
            skills=("C/C++", "CAN 总线", "AUTOSAR", "AI辅助软件开发"),
            responsibilities=("开发汽车控制器固件并验证 CAN/LIN 通信。",),
            scenarios=("新能源汽车车身电子控制系统。",),
        ),
        signals=tuple(
            _signal(topic_id)
            for topic_id in (
                "retrieval_augmented_systems",
                "agent_interoperability",
                "llm_inference_infrastructure",
                "edge_ai",
                "rust_systems_engineering",
                "ai_coding_workflows",
                "platform_engineering",
            )
        ),
    )

    by_topic = {item.signal.topic_id: item for item in matches}
    assert set(by_topic) == {
        "edge_ai",
        "rust_systems_engineering",
        "ai_coding_workflows",
    }
    assert by_topic["edge_ai"].role_relation == "DIRECT"
    assert by_topic["edge_ai"].matched_skills == ()
    assert by_topic["rust_systems_engineering"].role_relation == "DIRECT"
    assert by_topic["rust_systems_engineering"].matched_skills == ()
    assert by_topic["ai_coding_workflows"].matched_skills == (
        "AI辅助软件开发",
    )


def test_embedded_edge_ai_job_receives_only_existing_domain_specific_trends() -> None:
    matches = match_job_trends(
        role_name="嵌入式 AI 算法工程师",
        role_field="software_development",
        payload=_payload(
            definition="在 NPU 芯片上实现端侧模型部署和嵌入式系统优化。",
            skills=("C++", "端侧模型量化", "嵌入式软件开发"),
            responsibilities=("验证目标设备的模型推理时延、功耗和稳定性。",),
            scenarios=("工业摄像头端侧视觉识别。",),
        ),
        signals=tuple(
            _signal(topic_id)
            for topic_id in (
                "edge_ai",
                "retrieval_augmented_systems",
                "agent_interoperability",
                "llm_inference_infrastructure",
            )
        ),
    )

    assert resolve_role_family("嵌入式 AI 算法工程师") == "embedded"
    assert [item.signal.topic_id for item in matches] == ["edge_ai"]
    assert matches[0].capability_name == "边缘 AI 部署"
    assert matches[0].matched_skills == ("端侧模型量化", "嵌入式软件开发")


def test_role_resolution_uses_engineering_context_and_rejects_non_technical_titles() -> (
    None
):
    assert (
        resolve_role_family("AI智能体评测高级工程师（WorkBuddy方向）") == "ai_engineer"
    )
    assert resolve_role_family("微信视频号-后台开发工程师") == "backend"
    assert resolve_role_family("终端安全产品高级测试工程师") == "cybersecurity"
    assert resolve_role_family("高级游戏客户端开发工程师") == "software_engineer"
    assert resolve_role_family("TEG招聘经理-大模型方向") == "unknown"
    assert resolve_role_family("Product Manager – AI Creator Platform") == "unknown"
    assert (
        resolve_role_family(
            "中级品牌经理-品牌策略",
            role_context="熟练使用 AI 工具，关注大模型应用。",
        )
        == "unknown"
    )
    assert (
        resolve_role_family(
            "高级研发工程师",
            "software_engineering",
            role_context="负责 Agent 评测、模型推理与 RAG 效果回归。",
        )
        == "ai_engineer"
    )


def test_java_ai_jobs_receive_role_specific_integration_capabilities() -> None:
    matches = match_job_trends(
        role_name="Java开发工程师",
        role_field="software_development",
        payload=_payload(
            definition="负责 Spring AI、Agent 工具调用和 RAG 企业知识服务。",
            skills=(
                "Java",
                "Spring AI",
                "Agent 工具与服务集成",
                "向量检索服务集成",
                "LLM 服务集成",
                "服务可观测性",
            ),
            responsibilities=(
                "实现 Agent 工具调用、向量检索和模型推理服务集成。",
                "建设业务服务的日志、追踪和可观测性。",
            ),
            scenarios=("面向企业文档的 RAG 知识库问答。",),
        ),
        signals=tuple(
            _signal(topic_id)
            for topic_id in (
                "retrieval_augmented_systems",
                "agent_interoperability",
                "llm_inference_infrastructure",
                "modern_observability",
                "edge_ai",
            )
        ),
    )

    capabilities = {item.signal.topic_id: item.capability_name for item in matches}
    assert capabilities == {
        "modern_observability": "服务可观测性",
        "agent_interoperability": "Agent 工具与服务集成",
        "retrieval_augmented_systems": "向量检索服务集成",
        "llm_inference_infrastructure": "LLM 服务集成",
    }
    assert "edge_ai" not in capabilities


def test_mature_role_mappings_do_not_require_existing_job_keywords() -> None:
    matches = match_job_trends(
        role_name="Java开发工程师",
        role_field="software_development",
        payload=_payload(
            definition="负责跨境电商 ERP 订单、库存和财务模块开发。",
            skills=("Java", "JVM", "Spring", "MyBatis"),
            responsibilities=("设计订单与库存领域模型。",),
            scenarios=("跨境电商 ERP 订单履约。",),
        ),
        signals=(
            _signal("modern_observability"),
            _signal("retrieval_augmented_systems"),
        ),
    )

    assert {item.signal.topic_id for item in matches} == {
        "modern_observability",
        "retrieval_augmented_systems",
    }
    assert all(not item.matched_skills for item in matches)
    assert all(not item.matched_responsibilities for item in matches)
    assert all(not item.matched_scenarios for item in matches)
    assert all(not item.matches_definition for item in matches)


def test_dynamic_child_requires_its_own_identity_in_current_job_context() -> None:
    parent = next(
        item
        for item in TOPIC_DEFINITIONS
        if item.topic_id == "frontend_application_architecture"
    )
    child = replace(
        parent,
        topic_id="topic_deepseek_harness",
        topic_name="DeepSeek Harness",
        aliases=("DeepSeek", "DeepSeek Harness", "HTML"),
        parent_topic_id=parent.topic_id,
        topic_type="tooling",
        created_by="llm_topic_modeler",
    )
    signal = replace(
        _signal(parent.topic_id),
        topic_id=child.topic_id,
        topic_name=child.topic_name,
        aliases=child.aliases,
        parent_topic_id=parent.topic_id,
        topic_type=child.topic_type,
    )

    matches = match_job_trends(
        role_name="前端开发工程师",
        role_field="software_development",
        payload=_payload(
            definition="负责银行 Web 前端和页面交互开发。",
            skills=("React", "Vue", "HTML5", "JavaScript"),
            responsibilities=("实现银行业务页面和前端组件。",),
            scenarios=("银行 Web 系统。",),
        ),
        signals=(_signal(parent.topic_id), signal),
        definitions=(*TOPIC_DEFINITIONS, child),
    )

    assert [item.signal.topic_id for item in matches] == [parent.topic_id]


def test_agent_engineer_receives_direct_agent_system_capability() -> None:
    matches = match_job_trends(
        role_name="AI Agent 研发工程师(视频创作方向)",
        role_field="artificial_intelligence",
        payload=_payload(
            definition="负责大模型 Agent、工具编排和自动化视频生产流程。",
            skills=("Agent 系统架构设计", "Python", "多模态内容生成"),
            responsibilities=("设计可恢复的 Agent 工具调用工作流。",),
            scenarios=("自动化视频创作 Agent 工作流。",),
        ),
        signals=(_signal("agent_interoperability"),),
    )

    assert len(matches) == 1
    assert matches[0].role_family == "ai_engineer"
    assert matches[0].capability_name == "Agent 系统工程"
    assert matches[0].role_relation == "DIRECT"


@pytest.mark.parametrize(
    ("role_name", "definition", "skills", "expected_topic_ids"),
    (
        (
            "Shopify电商前端开发工程师",
            "实现电商页面、组件交互和商品购物体验。",
            ("React", "JavaScript", "Shopify"),
            {"frontend_application_architecture"},
        ),
        (
            "运维研发工程师",
            "负责交付流水线、服务监控和故障恢复。",
            ("Kubernetes", "CI/CD", "Prometheus"),
            {
                "platform_engineering",
                "modern_observability",
                "llm_inference_infrastructure",
            },
        ),
        (
            "资深搜索算法工程师",
            "负责广告排序、向量召回和大模型语义检索技术应用。",
            ("机器学习", "排序算法", "搜索推荐", "向量召回", "AI大模型应用"),
            {"retrieval_augmented_systems"},
        ),
        (
            "产品经理",
            "规划产品路线和跨团队交付。",
            ("需求分析", "用户研究"),
            set(),
        ),
    ),
)
def test_topics_follow_role_transfer_map_instead_of_existing_keywords(
    role_name: str,
    definition: str,
    skills: tuple[str, ...],
    expected_topic_ids: set[str],
) -> None:
    matches = match_job_trends(
        role_name=role_name,
        role_field="software_development",
        payload=_payload(
            definition=definition,
            skills=skills,
            responsibilities=(definition,),
            scenarios=(definition,),
        ),
        signals=tuple(
            _signal(topic_id)
            for topic_id in (
                "retrieval_augmented_systems",
                "agent_interoperability",
                "llm_inference_infrastructure",
                "frontend_application_architecture",
                "platform_engineering",
                "modern_observability",
                "ai_coding_workflows",
            )
        ),
    )

    assert {item.signal.topic_id for item in matches} == expected_topic_ids


def test_search_role_receives_transferable_rag_without_existing_hotspot_keyword() -> (
    None
):
    matches = match_job_trends(
        role_name="资深搜索算法工程师",
        role_field="artificial_intelligence",
        payload=_payload(
            definition="负责广告效果优化与在线实验。",
            skills=("Python", "机器学习", "在线实验设计"),
            responsibilities=("设计广告效果实验并分析结果。",),
            scenarios=("广告投放效果优化。",),
        ),
        signals=tuple(
            _signal(topic_id)
            for topic_id in (
                "retrieval_augmented_systems",
                "agent_interoperability",
                "llm_inference_infrastructure",
            )
        ),
    )

    assert resolve_role_family(
        "资深搜索算法工程师", "artificial_intelligence"
    ) == "search_recommendation"
    assert [item.signal.topic_id for item in matches] == [
        "retrieval_augmented_systems"
    ]
    assert matches[0].capability_name == "大模型增强检索与排序"
    assert matches[0].matched_skills == ()
    assert matches[0].matched_responsibilities == ()
    assert matches[0].matched_scenarios == ()
    assert not matches[0].matches_definition


def test_optimizer_passes_role_bridge_and_original_evidence_to_real_model_prompt() -> (
    None
):
    payload = _snapshot().payload
    matches = match_job_trends(
        role_name="Java开发工程师",
        role_field="software_development",
        payload={
            **payload,
            "definition": {"text": "负责 Java Agent 工具调用和模型服务开发"},
            "responsibilities": [{"text": "实现 Agent 工具调用与服务集成"}],
        },
        signals=(_signal("agent_interoperability"),),
    )
    evidence = {
        "evidence_id": "eco_ev_agent_interoperability",
        "source_type": "juejin",
        "source_role": "practitioner_adoption",
        "title": "Java 智能体生产工具接入实践",
        "raw_text": "基于业务 API 构建带鉴权和审计的智能体工具调用链路。",
        "url": "https://juejin.cn/post/job-agent",
        "published_at": NOW.isoformat(),
    }
    reviewed = replace(matches[0], evidence=(evidence,))
    snapshot = replace(
        _snapshot(),
        job_evidence=(
            {"evidence_id": "ev_job_java", "text": "负责 Java 业务服务和工具接口开发"},
        ),
        ecosystem_signals=(reviewed.optimization_payload(),),
        relevant_trends=(reviewed,),
    )
    output = _valid_output()
    output["skills"] = [
        {
            **skill,
            "name": "业务系统集成"
            if skill["name"] == "检索增强生成（RAG）"
            else skill["name"],
        }
        for skill in output["skills"]
    ]
    runtime = FakeStructuredLLMRuntime(output)
    optimizer = JobOptimizer(runtime, _profile())

    asyncio.run(
        optimizer.propose(
            direction=_automatic_optimization_direction(snapshot),
            snapshot=snapshot,
        )
    )

    prompt = runtime.calls[0]["prompt"]
    assert "Java 智能体生产工具接入实践" in prompt
    assert "带鉴权和审计的智能体工具调用链路" in prompt
    assert "负责 Java 业务服务和工具接口开发" in prompt
    assert "Agent 工具与服务集成" in prompt
    assert "role_relation" in prompt
    assert "usage_scenario" in prompt


def test_optimizer_rejects_rag_when_only_embedded_coding_trend_is_relevant() -> None:
    coding = match_job_trends(
        role_name="嵌入式软件工程师",
        role_field="software_development",
        payload=_payload(
            definition="负责汽车 ECU 嵌入式软件开发。",
            skills=("C/C++", "AI辅助软件开发"),
            responsibilities=("使用 AI辅助开发工具验证控制器固件。",),
        ),
        signals=(_signal("ai_coding_workflows"),),
    )
    snapshot = replace(_snapshot(), relevant_trends=coding)
    output = _valid_output()
    output["skills"] = [
        {
            **skill,
            "name": (
                "固件质量验证"
                if skill["name"] == "Spring AI"
                else "控制器通信测试"
                if skill["name"] == "Agent 工具调用与编排"
                else skill["name"]
            ),
        }
        for skill in output["skills"]
    ]
    runtime = FakeStructuredLLMRuntime(output)
    optimizer = JobOptimizer(runtime, _profile())

    with pytest.raises(JobOptimizationLLMUnavailableError, match="未发布任何变更"):
        asyncio.run(
            optimizer.propose(
                direction=_automatic_optimization_direction(snapshot),
                snapshot=snapshot,
            )
        )


def test_automatic_optimization_can_refine_job_without_relevant_trends() -> None:
    snapshot = replace(_snapshot(), relevant_trends=(), ecosystem_signals=())

    direction = _automatic_optimization_direction(snapshot)

    assert "当前没有通过岗位相关性校验的生态热点" in direction
    assert "不得引入新的热门技术方向" in direction


def _optimization_candidate(
    *,
    candidate_id: str,
    name: str,
    category: str,
    evidence_id: str,
) -> EcosystemSkillCandidateRecord:
    return EcosystemSkillCandidateRecord(
        candidate_id=candidate_id,
        capability_id=f"cap_{candidate_id}",
        normalized_name=name.casefold().replace(" ", "_"),
        name=name,
        category=category,
        description=f"{name} 的生态证据支持的工程能力",
        lifecycle_state="rising",
        status="verified",
        confidence=0.9,
        independent_event_count=3,
        source_count=3,
        source_role_count=2,
        entity_count=3,
        practice_source_count=1,
        evidence_ids=(evidence_id,),
        topic_ids=("agent_interoperability",),
        aliases=(name,),
        verification_reasons=("ecosystem_evidence",),
        first_seen_at=NOW,
        last_seen_at=NOW,
    )


def _optimization_service_for_payload() -> JobOptimizationService:
    jobs = MagicMock()
    jobs.get_skills_by_normalized_names = AsyncMock(return_value={})
    return JobOptimizationService(
        session=MagicMock(),
        jobs=jobs,
        ecosystem=MagicMock(),
        revisions=MagicMock(),
        optimizer=MagicMock(),
    )


def test_optimizer_payload_binds_each_new_skill_to_verified_ecosystem_candidate() -> (
    None
):
    output = deepcopy(_valid_output())
    candidates = (
        _optimization_candidate(
            candidate_id="ecand_spring_ai",
            name="Spring AI",
            category="software_development",
            evidence_id="eco_ev_spring_ai",
        ),
        _optimization_candidate(
            candidate_id="ecand_agent_tools",
            name="Agent 工具调用与编排",
            category="data_ai",
            evidence_id="eco_ev_agent_tools",
        ),
        _optimization_candidate(
            candidate_id="ecand_rag",
            name="检索增强生成（RAG）",
            category="data_ai",
            evidence_id="eco_ev_rag",
        ),
        _optimization_candidate(
            candidate_id="ecand_observability",
            name="LLM 应用评测与可观测性",
            category="quality_safety",
            evidence_id="eco_ev_observability",
        ),
    )
    candidate_by_name = {item.name: item for item in candidates}
    for item in output["skills"]:  # type: ignore[index]
        candidate = candidate_by_name.get(item["name"])  # type: ignore[index]
        if candidate is not None:
            item["ecosystem_evidence_ids"] = list(candidate.evidence_ids)
            item["ecosystem_skill_candidate_ids"] = [candidate.candidate_id]

    service = _optimization_service_for_payload()
    snapshot = replace(_snapshot(), skill_candidates=candidates)
    proposal = JobOptimizationProposal.model_validate(output)

    payload, _, _ = asyncio.run(
        service._build_payload(
            snapshot=snapshot,
            proposal=proposal,
            model_name="test-model",
            direction="test direction",
        )
    )

    spring_ai = next(item for item in payload["skills"] if item["name"] == "Spring AI")
    assert spring_ai["evidence_ids"] == []
    assert spring_ai["ecosystem_evidence_ids"] == ["eco_ev_spring_ai"]
    assert spring_ai["ecosystem_skill_candidate_ids"] == ["ecand_spring_ai"]


def test_optimizer_refuses_new_skill_without_verified_candidate_before_publish() -> (
    None
):
    service = _optimization_service_for_payload()
    proposal = JobOptimizationProposal.model_validate(_valid_output())

    with pytest.raises(JobOptimizationLLMUnavailableError, match="没有唯一、已验证"):
        asyncio.run(
            service._build_payload(
                snapshot=_snapshot(),
                proposal=proposal,
                model_name="test-model",
                direction="test direction",
            )
        )


@pytest.mark.parametrize(
    ("snapshot", "expected_status", "expected_role_family"),
    (
        (_snapshot(), "matched", "backend"),
        (
            replace(_snapshot(), relevant_trends=(), ecosystem_signals=()),
            "no_relevant_topics",
            "backend",
        ),
        (
            replace(
                _snapshot(),
                job_name="资深海外SLG营销",
                relevant_trends=(),
                ecosystem_signals=(),
            ),
            "unsupported_role",
            None,
        ),
    ),
)
def test_relevant_trend_match_explains_every_empty_result(
    snapshot: _JobSnapshot,
    expected_status: str,
    expected_role_family: str | None,
) -> None:
    service = JobOptimizationService(
        session=MagicMock(),
        jobs=MagicMock(),
        ecosystem=MagicMock(),
        revisions=MagicMock(),
        optimizer=MagicMock(),
    )
    service._snapshot = AsyncMock(return_value=snapshot)  # type: ignore[method-assign]

    result = asyncio.run(service.get_relevant_trend_match(job_id=snapshot.job_id))

    assert result.status == expected_status
    assert result.role_family == expected_role_family
    assert result.trends == snapshot.relevant_trends


@pytest.mark.parametrize("original_evidence_available", (True, False))
def test_job_snapshot_joins_original_trend_evidence_and_current_jd_spans(
    original_evidence_available: bool,
) -> None:
    ecosystem_evidence = EcosystemEvidence(
        source_type="juejin",
        source_role="practitioner_adoption",
        source_item_id="spring-ai-agent-tool-integration",
        url="https://juejin.cn/post/spring-ai-agent-tool-integration",
        title="Java 智能体工具接入生产实践",
        raw_text="通过业务 API 构建带鉴权、幂等和审计的智能体工具接入。",
        published_at=NOW,
        collected_at=NOW,
        time_window="weekly",
        rank=1,
        canonical_entity="spring-ai-agent-tool-integration",
    )
    signal = replace(
        _signal("agent_interoperability"),
        evidence_ids=(ecosystem_evidence.evidence_id,),
    )
    payload = {
        "title": "Java开发工程师",
        "field": "software_development",
        "level": "intermediate",
        "definition": {
            "text": "负责 Java 智能体工具接入和业务服务开发。",
            "confidence": 0.9,
            "evidence_ids": ["ev_definition"],
        },
        "responsibilities": [
            {
                "text": "实现具备鉴权和审计能力的 Agent 工具调用。",
                "confidence": 0.9,
                "evidence_ids": ["ev_responsibility"],
            }
        ],
        "application_scenarios": [
            {
                "text": "企业智能体调用内部业务服务。",
                "confidence": 0.9,
                "evidence_ids": [],
            }
        ],
        "skills": [
            {
                "skill_id": "skill_agent",
                "name": "Agent 工具与服务集成",
                "required": True,
                "weight": 0.8,
                "confidence": 0.9,
                "evidence_ids": ["ev_skill"],
                "category": "software_development",
            }
        ],
        "overall_confidence": 0.9,
        "warnings": [],
    }
    jobs = MagicMock()
    jobs.get_by_id_with_version = AsyncMock(
        return_value=SimpleNamespace(
            job=SimpleNamespace(field="software_development", level="intermediate"),
            version=SimpleNamespace(
                job_name="Java开发工程师",
                job_version_id="jobv_java_1",
                version=1,
                definition=payload["definition"]["text"],
                confidence=0.9,
            ),
        )
    )
    jobs.get_version_skills = AsyncMock(
        return_value=[
            SimpleNamespace(
                skill_id="skill_agent",
                skill_name="Agent 工具与服务集成",
                requirement_type="required",
                weight=0.8,
                confidence=0.9,
                evidence_ids=["ev_skill"],
                category="software_development",
            )
        ]
    )
    jobs.get_responsibilities = AsyncMock(
        return_value=[payload["responsibilities"][0]["text"]]
    )
    jobs.get_scenarios = AsyncMock(
        return_value=[payload["application_scenarios"][0]["text"]]
    )
    revisions = MagicMock()
    revisions.get_current = AsyncMock(
        return_value=SimpleNamespace(
            revision_id="revision_java_1",
            revision_no=1,
            source_revision_id=None,
            source_content_digest=None,
            payload=payload,
        )
    )
    ecosystem = MagicMock()
    ecosystem.load_latest_signals = AsyncMock(return_value=(signal,))
    ecosystem.load_topic_definitions = AsyncMock(return_value=TOPIC_DEFINITIONS)
    ecosystem.get_evidence_batch = AsyncMock(
        return_value=(ecosystem_evidence,) if original_evidence_available else ()
    )
    ecosystem.get_job_evidence_batch = AsyncMock(
        return_value={
            "ev_definition": "JD 原文：建设 Java 智能体工具服务。",
            "ev_responsibility": "JD 原文：工具调用必须具备鉴权和审计。",
            "ev_skill": "JD 原文：熟悉 Agent 工具与服务集成。",
        }
    )
    service = JobOptimizationService(
        session=MagicMock(),
        jobs=jobs,
        ecosystem=ecosystem,
        revisions=revisions,
        optimizer=MagicMock(),
    )

    snapshot = asyncio.run(service._snapshot("job_java"))

    ecosystem.load_topic_definitions.assert_awaited_once_with()
    ecosystem.get_evidence_batch.assert_awaited_once_with(
        (ecosystem_evidence.evidence_id,)
    )
    ecosystem.get_job_evidence_batch.assert_awaited_once_with(
        ("ev_definition", "ev_responsibility", "ev_skill")
    )
    assert len(snapshot.job_evidence) == 3
    if original_evidence_available:
        assert len(snapshot.relevant_trends) == 1
        assert snapshot.ecosystem_signals[0]["role_capability"] == {
            "capability_id": "cap_agent_tool_integration",
            "capability_name": "Agent 工具与服务集成",
        }
        assert (
            snapshot.ecosystem_signals[0]["ecosystem_evidence"][0]["raw_text"]
            == ecosystem_evidence.raw_text
        )
    else:
        assert snapshot.relevant_trends == ()
        assert snapshot.ecosystem_signals == ()
