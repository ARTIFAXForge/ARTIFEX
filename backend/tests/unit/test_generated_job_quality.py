from datetime import UTC, datetime

from artifex.evaluation.generated_job_quality import (
    GENERATED_JOB_QUALITY_EVALUATOR_VERSION,
    GeneratedJobQualityAssessment,
    GeneratedJobQualitySkillInput,
    evaluate_generated_job_quality,
    generated_job_direction_anchors,
    generated_job_quality_gate_failures,
    generated_job_skill_is_direction_aligned,
    summarize_generated_job_quality,
)


def _skills(count: int = 10) -> tuple[GeneratedJobQualitySkillInput, ...]:
    names = (
        "智能体工作流编排",
        "RAG 检索增强生成",
        "向量检索",
        "Python",
        "LangGraph",
        "智能体工具调用",
        "知识库访问控制",
        "可观测性工程",
        "模型输出质量评估",
        "API 设计",
    )
    categories = (
        "data_ai",
        "data_ai",
        "data_ai",
        "software_development",
        "data_ai",
        "data_ai",
        "cybersecurity_privacy",
        "software_development",
        "quality_safety",
        "software_development",
    )
    return tuple(
        GeneratedJobQualitySkillInput(
            name=name,
            category=categories[index],
            requirement_type="required" if index < 6 else "preferred",
        )
        for index, name in enumerate(names[:count])
    )


def test_generated_quality_scores_only_applicable_role_dimensions() -> None:
    assessment = evaluate_generated_job_quality(
        direction="生成企业知识库 RAG 检索与多智能体 Agent 编排岗位",
        job_name="企业知识智能体架构工程师",
        definition=(
            "负责设计、建设并持续演进企业知识智能体平台，统一规划知识采集、RAG 检索、"
            "多智能体协作、工具调用、权限控制和服务治理边界。与算法、后端、安全、数据治理"
            "及业务团队共同定义接口和验收标准，通过离线评测、链路观测、故障演练与人工复核"
            "验证检索相关性、回答可靠性、执行安全和系统稳定性，并沉淀可复用架构规范、运行手册、"
            "质量基线和迭代决策记录，确保岗位产出可以审计、复现和持续维护。"
        ),
        responsibilities=(
            "设计企业知识采集、切分、索引、召回与重排链路，明确更新策略并交付可复现的检索质量基线。",
            "实现多智能体任务编排、状态管理和失败恢复机制，为工具调用定义输入输出契约与权限边界。",
            "建设覆盖检索相关性、回答忠实度、任务完成率和拒答安全性的评测集，持续分析失败样本。",
            "落地租户隔离、知识访问控制、审计日志及敏感信息处理规则，并完成安全和业务联合验收。",
            "建立延迟、成本、模型调用、检索命中和工作流异常指标，通过压测与故障演练保障稳定运行。",
        ),
        application_scenarios=(
            "在企业制度和技术文档持续更新的环境中，提供带引用且受权限约束的知识问答服务。",
            "在客服和运维流程中编排多个智能体与受控工具，要求任务可恢复且全过程能够审计。",
            "在模型与知识源频繁变更的生产环境中，通过回归评测控制质量、延迟与调用成本。",
        ),
        skills=_skills(),
        scored_at=datetime(2026, 8, 26, tzinfo=UTC),
    )

    assert assessment.overall_score >= 82
    assert generated_job_quality_gate_failures(assessment) == ()
    assert assessment.excluded_dimensions == ("temporal", "extraction_evidence")
    payload = assessment.model_dump(mode="json")
    assert "temporal_score" not in payload
    assert "extraction_evidence_score" not in payload
    assert payload["weights"] == {
        "content_detail": 0.45,
        "skill_profile": 0.35,
        "direction_alignment": 0.2,
    }
    summary = summarize_generated_job_quality(
        evaluation_id="gjqe_test",
        assessment=assessment,
    )
    assert summary.evaluation_id == "gjqe_test"


def test_generated_quality_gate_rejects_sparse_concepts() -> None:
    assessment = evaluate_generated_job_quality(
        direction="生成企业知识智能体岗位",
        job_name="企业知识智能体工程师",
        definition="负责知识智能体。",
        responsibilities=("开发功能。",),
        application_scenarios=("企业问答。",),
        skills=_skills(2),
    )

    failures = generated_job_quality_gate_failures(assessment)
    assert any(item.startswith("综合质量") for item in failures)
    assert any(item.startswith("内容细节") for item in failures)
    assert any(item.startswith("技能画像") for item in failures)


def test_generated_quality_normalizes_bilingual_direction_concepts() -> None:
    assessment = evaluate_generated_job_quality(
        direction="生成面向企业 AI Agent 的高级岗位",
        job_name="企业智能体工程师",
        definition="负责建设企业智能体运行平台并交付可验证的任务编排能力。",
        responsibilities=("设计智能体运行流程并定义明确的验收边界。",),
        application_scenarios=("企业智能体在受控工具范围内完成任务。",),
        skills=_skills(8),
    )

    assert generated_job_direction_anchors("AI Agent") == {"concept:agent"}
    assert generated_job_skill_is_direction_aligned(
        direction="AI Agent 平台",
        skill_name="智能体状态与记忆管理",
    )
    assert not generated_job_skill_is_direction_aligned(
        direction="生成 AI 平台岗位",
        skill_name="AI 模型部署",
    )
    assert assessment.metrics.direction_term_count == 1
    assert assessment.metrics.direction_term_coverage == 1
    assert assessment.metrics.title_direction_aligned is True
    assert assessment.evaluator_version == GENERATED_JOB_QUALITY_EVALUATOR_VERSION

    legacy_payload = assessment.model_dump()
    legacy_payload["evaluator_version"] = "generated-role-quality/1.0.0"
    restored = GeneratedJobQualityAssessment.model_validate(legacy_payload)
    assert restored.evaluator_version == "generated-role-quality/1.0.0"
