from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import pytest

from artifex.ontology.skill import normalize_ontology_name
import artifex.ontology.skill_resolver as skill_resolver_module
from artifex.ontology.skill_resolver import (
    InvalidSkillPairReviewError,
    JointOpenWorldSkillResolver,
    PairDecision,
    PairFeatures,
    ResolutionPolicy,
    SkillObservation,
    SkillPairReview,
    SkillProfile,
    SkillRelation,
    _repair_clusters,
    is_llm_review_eligible,
    skill_pair_review_fingerprint,
)


_GOLDEN_CASES = json.loads(
    (
        Path(__file__).parents[1]
        / "fixtures"
        / "skill_resolution_golden.json"
    ).read_text(encoding="utf-8")
)["cases"]


def make_profile(
    name: str,
    *,
    skill_id: str | None = None,
    category: str = "science_engineering",
    status: str = "draft",
    fields: tuple[str, ...] = (),
    job_prefix: str | None = None,
    evidence_prefix: str | None = None,
    aliases: tuple[str, ...] = (),
) -> SkillProfile:
    prefix = job_prefix or normalize_ontology_name(name).replace(" ", "_")
    observations = tuple(
        SkillObservation(
            job_version_id=f"{prefix}_{index}",
            field_name=field_name,
            title=f"{field_name}工程师",
            evidence_ids=frozenset(
                {f"{evidence_prefix}_{index}"} if evidence_prefix else ()
            ),
        )
        for index, field_name in enumerate(fields)
    )
    return SkillProfile(
        skill_id=skill_id or f"skill_{prefix}",
        name=name,
        normalized_name=normalize_ontology_name(name),
        category=category,
        status=status,
        aliases=aliases,
        observations=observations,
    )


def decision_for(
    plan,
    left_skill_id: str,
    right_skill_id: str,
) -> PairDecision | None:
    expected = {left_skill_id, right_skill_id}
    return next(
        (
            decision
            for decision in plan.decisions
            if {decision.left_skill_id, decision.right_skill_id} == expected
        ),
        None,
    )


def test_database_alias_creates_exact_candidate_and_merge() -> None:
    profiles = [
        make_profile("JSON Web Token", skill_id="skill_jwt", fields=("technical_skill",)),
        make_profile(
            "jsonwebtoken",
            skill_id="skill_jsonwebtoken",
            fields=("technical_skill",),
            aliases=("JSON Web Token",),
        ),
    ]
    plan = JointOpenWorldSkillResolver().resolve(profiles)
    decision = decision_for(plan, "skill_jwt", "skill_jsonwebtoken")
    assert decision is not None
    assert decision.relation is SkillRelation.EXACT
    assert "alias_exact" in decision.features.rules


@pytest.mark.parametrize(
    ("left", "right", "category"),
    (
        ("团队合作", "团队协作", "interpersonal"),
        ("团队合作", "团队协作能力", "interpersonal"),
        ("跨部门协作", "跨部门协同", "interpersonal"),
        ("自驱力", "自我驱动能力", "interpersonal"),
        ("文案写作", "文案撰写", "language_communication"),
        ("技术文档编写", "技术文档写作", "language_communication"),
        ("性能调优", "性能优化", "software_development"),
        ("Elasticsearch应用", "Elasticsearch使用", "data_ai"),
        ("Agent 开发", "Agent构建", "data_ai"),
        ("AI Agent使用经验", "AI Agent工具应用", "digital_tools"),
        ("AI agent 使用能力", "AI Agent工具使用", "digital_tools"),
        ("开源贡献", "开源项目贡献", "software_development"),
        ("市场调研", "市场研究", "sales_marketing"),
        ("达人营销", "红人营销", "sales_marketing"),
        ("色彩光影运用", "光影色彩运用", "design_creative"),
    ),
)
def test_resolver_merges_reviewed_semantic_aliases_without_llm_or_context(
    left: str,
    right: str,
    category: str,
) -> None:
    profiles = [
        make_profile(left, skill_id="skill_left", category=category),
        make_profile(right, skill_id="skill_right", category=category),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)
    decision = decision_for(plan, "skill_left", "skill_right")

    assert decision is not None
    assert decision.relation == SkillRelation.EXACT
    assert "curated_semantic_alias" in decision.features.rules
    assert plan.clusters[0].member_skill_ids == {"skill_left", "skill_right"}


@pytest.mark.parametrize(
    ("left", "right", "category", "blocker"),
    (
        (
            "英语工作语言能力",
            "日语工作语言能力",
            "language_communication",
            "language_entity_conflict",
        ),
        ("化学教学", "数学教学", "education_training", "subject_entity_conflict"),
        ("土木工程", "岩土工程", "science_engineering", "subject_entity_conflict"),
        ("MySQL", "MSSQL", "data_ai", "technical_entity_conflict"),
        ("ITK", "VTK", "digital_tools", "technical_entity_conflict"),
        (
            "XPath数据解析",
            "JSONPath数据解析",
            "software_development",
            "technical_entity_conflict",
        ),
        (
            "音频数据处理",
            "视频数据处理",
            "data_ai",
            "modality_entity_conflict",
        ),
        (
            "项目经理",
            "项目管理",
            "management_leadership",
            "role_entity_conflict",
        ),
    ),
)
def test_resolver_rejects_distinct_skill_entities_without_llm(
    left: str,
    right: str,
    category: str,
    blocker: str,
) -> None:
    profiles = [
        make_profile(left, skill_id="skill_left", category=category),
        make_profile(right, skill_id="skill_right", category=category),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)
    decision = decision_for(plan, "skill_left", "skill_right")

    assert decision is not None
    assert decision.relation == SkillRelation.DIFFERENT
    assert decision.reason == "distinct_skill_entity"
    assert blocker in decision.features.blockers
    assert not is_llm_review_eligible(decision)
    assert plan.clusters == ()


@pytest.mark.parametrize(
    ("left", "right", "category"),
    (
        ("沟通能力", "沟通表达能力", "interpersonal"),
        ("沟通协作能力", "沟通协调能力", "interpersonal"),
        ("问题解决能力", "问题分析与解决能力", "interpersonal"),
        ("数据分析", "数据处理与分析", "data_ai"),
        ("Python开发", "Python脚本开发", "software_development"),
        ("软件工程能力", "软件工程开发能力", "software_development"),
        ("产品战略规划", "产品策略规划", "management_leadership"),
        ("产品战略规划", "产品规划", "management_leadership"),
        ("产品策略规划", "产品规划", "management_leadership"),
        ("高并发系统设计", "高并发系统研发", "software_development"),
        ("社群运营", "社区运营", "sales_marketing"),
        ("社区电商运营", "社区运营", "sales_marketing"),
        ("市场洞察分析", "市场情报分析", "sales_marketing"),
        ("B站社区文化理解", "B站社区生态理解", "domain_knowledge"),
        ("演示表达能力", "演示能力", "language_communication"),
        ("英语沟通能力", "英语能力", "language_communication"),
        ("数据仓库建模", "数据建模", "data_ai"),
        ("Agent框架", "Agent构建", "data_ai"),
        (
            "大模型Post-training训练",
            "大语言模型Post-training",
            "data_ai",
        ),
        (
            "多模态大模型预训练",
            "大模型后训练",
            "data_ai",
        ),
        ("性能优化", "性能分析与优化", "software_development"),
        ("计划制定能力", "计划监控能力", "management_leadership"),
        ("项目管理", "项目进度管理", "management_leadership"),
        ("数学建模", "数据建模", "quantitative_methods"),
        ("文件系统知识", "操作系统知识", "infrastructure_network"),
        ("电商数据分析", "市场数据分析", "data_ai"),
        ("数据处理", "大数据处理", "data_ai"),
    ),
)
def test_resolver_rejects_additional_scope_or_components_without_llm(
    left: str,
    right: str,
    category: str,
) -> None:
    profiles = [
        make_profile(left, skill_id="skill_left", category=category),
        make_profile(right, skill_id="skill_right", category=category),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)
    decision = decision_for(plan, "skill_left", "skill_right")

    assert decision is not None
    assert decision.relation == SkillRelation.RELATED
    assert decision.reason == "scope_modifier"
    assert any(blocker.startswith("scope:") for blocker in decision.features.blockers)
    assert not is_llm_review_eligible(decision)
    assert plan.clusters == ()


def test_resolver_evaluates_each_name_pair_only_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profiles = [
        make_profile(
            f"Candidate skill {index:02d}",
            skill_id=f"skill_{index:02d}",
        )
        for index in range(18)
    ]
    original = skill_resolver_module._name_rules
    call_count = 0

    def count_calls(*args: object, **kwargs: object) -> set[str]:
        nonlocal call_count
        call_count += 1
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(skill_resolver_module, "_name_rules", count_calls)

    plan = JointOpenWorldSkillResolver().resolve(profiles)

    assert call_count <= plan.metrics.full_pair_count


@pytest.mark.parametrize(
    "case",
    _GOLDEN_CASES,
    ids=lambda case: str(case["id"]),
)
def test_resolver_matches_golden_merge_decisions(
    case: dict[str, object],
) -> None:
    category = str(case.get("category", "science_engineering"))
    profiles = [
        make_profile(
            str(case["left"]),
            skill_id="skill_left",
            category=category,
        ),
        make_profile(
            str(case["right"]),
            skill_id="skill_right",
            category=category,
        ),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)
    should_merge = bool(case["should_merge"])
    merged = any(
        cluster.member_skill_ids == {"skill_left", "skill_right"}
        for cluster in plan.clusters
    )
    decision = decision_for(plan, "skill_left", "skill_right")

    assert merged is should_merge
    if should_merge:
        assert decision is not None
        assert decision.relation == SkillRelation.EXACT
    elif decision is not None:
        assert decision.relation != SkillRelation.EXACT


def test_resolver_merges_explicit_excel_vendor_aliases_without_context() -> None:
    profiles = [
        make_profile("Excel", skill_id="skill_excel"),
        make_profile("Microsoft Excel", skill_id="skill_microsoft_excel"),
        make_profile("MS Excel", skill_id="skill_ms_excel"),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)

    assert len(plan.clusters) == 1
    cluster = plan.clusters[0]
    assert cluster.target_skill_id == "skill_excel"
    assert cluster.member_skill_ids == {
        "skill_excel",
        "skill_microsoft_excel",
        "skill_ms_excel",
    }
    assert cluster.rules == ("vendor_exact",)


def test_resolver_prefers_published_canonical_over_shorter_draft_name() -> None:
    profiles = [
        make_profile("Excel", skill_id="skill_excel"),
        make_profile(
            "Microsoft Excel",
            skill_id="skill_microsoft_excel",
            status="published",
        ),
    ]

    cluster = JointOpenWorldSkillResolver().resolve(profiles).clusters[0]

    assert cluster.target_skill_id == "skill_microsoft_excel"


def test_resolver_incremental_scope_keeps_focus_old_and_focus_focus_pairs() -> None:
    profiles = [
        make_profile("Excel", skill_id="skill_old_excel"),
        make_profile("Microsoft Excel", skill_id="skill_old_ms_excel"),
        make_profile("JSON Web Token", skill_id="skill_old_jwt"),
        make_profile(
            "jsonwebtoken",
            skill_id="skill_focus_jsonwebtoken",
            aliases=("JSON Web Token",),
        ),
        make_profile(
            "JSON Web Token (JWT)",
            skill_id="skill_focus_jwt",
        ),
    ]
    focus_skill_ids = frozenset(
        {"skill_focus_jsonwebtoken", "skill_focus_jwt"}
    )

    plan = JointOpenWorldSkillResolver().resolve(
        profiles,
        focus_skill_ids=focus_skill_ids,
    )

    decision_pairs = {
        frozenset((decision.left_skill_id, decision.right_skill_id))
        for decision in plan.decisions
    }
    assert all(pair & focus_skill_ids for pair in decision_pairs)
    assert frozenset(
        {"skill_old_excel", "skill_old_ms_excel"}
    ) not in decision_pairs
    assert frozenset(
        {"skill_old_jwt", "skill_focus_jsonwebtoken"}
    ) in decision_pairs
    assert frozenset(
        {"skill_focus_jsonwebtoken", "skill_focus_jwt"}
    ) in decision_pairs
    assert plan.metrics.skill_count == 5
    assert plan.metrics.full_pair_count == 10
    assert plan.metrics.focus_skill_count == 2
    assert plan.metrics.evaluated_pair_count == 7


def test_resolver_rejects_unknown_incremental_focus_skill() -> None:
    with pytest.raises(ValueError, match="unknown active skills"):
        JointOpenWorldSkillResolver().resolve(
            [make_profile("Excel", skill_id="skill_excel")],
            focus_skill_ids=frozenset({"skill_missing"}),
        )


def test_semantic_recall_only_expands_candidates_and_cannot_force_exact_merge() -> None:
    profiles = [
        make_profile(
            "Kubernetes集群编排",
            skill_id="skill_kubernetes",
            category="infrastructure_network",
        ),
        make_profile(
            "容器平台运维",
            skill_id="skill_container_ops",
            category="infrastructure_network",
        ),
    ]
    resolver = JointOpenWorldSkillResolver()

    lexical_plan = resolver.resolve(profiles)
    semantic_plan = resolver.resolve(
        profiles,
        semantic_candidate_pairs=(("skill_kubernetes", "skill_container_ops"),),
    )
    decision = decision_for(
        semantic_plan,
        "skill_kubernetes",
        "skill_container_ops",
    )

    assert decision_for(
        lexical_plan,
        "skill_kubernetes",
        "skill_container_ops",
    ) is None
    assert decision is not None
    assert "semantic_recall" in decision.features.rules
    assert decision.relation is not SkillRelation.EXACT
    assert semantic_plan.clusters == ()


def test_resolver_keeps_scope_extensions_independent() -> None:
    shared_fields = ("data_engineering",) * 3
    profiles = [
        make_profile(
            "Python",
            skill_id="skill_python",
            category="software_development",
            fields=shared_fields,
            job_prefix="python",
        ),
        make_profile(
            "Python数据分析",
            skill_id="skill_python_analysis",
            category="software_development",
            fields=shared_fields,
            job_prefix="python_analysis",
        ),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)
    decision = decision_for(plan, "skill_python", "skill_python_analysis")

    assert plan.clusters == ()
    assert decision is not None
    assert decision.relation == SkillRelation.RELATED
    assert decision.reason == "scope_modifier"


def test_resolver_keeps_semantic_punctuation_languages_independent() -> None:
    profiles = [
        make_profile("C", skill_id="skill_c", category="software_development"),
        make_profile("C++", skill_id="skill_cpp", category="software_development"),
        make_profile("C#", skill_id="skill_csharp", category="software_development"),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)

    assert plan.clusters == ()


def test_resolver_requires_context_for_ability_suffix() -> None:
    dense_fields = ("software_engineering",) * 3
    profiles = [
        make_profile(
            "快速学习",
            skill_id="skill_fast_learning",
            category="interpersonal",
            fields=dense_fields,
            job_prefix="fast_base",
        ),
        make_profile(
            "快速学习能力",
            skill_id="skill_fast_learning_ability",
            category="interpersonal",
            fields=dense_fields,
            job_prefix="fast_ability",
        ),
        make_profile(
            "销售",
            skill_id="skill_sales",
            category="interpersonal",
            fields=dense_fields,
            job_prefix="sales_base",
        ),
        make_profile(
            "销售能力",
            skill_id="skill_sales_ability",
            category="interpersonal",
            fields=dense_fields,
            job_prefix="sales_ability",
        ),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)

    assert any(
        cluster.member_skill_ids
        == {"skill_fast_learning", "skill_fast_learning_ability"}
        for cluster in plan.clusters
    )
    assert all(
        {"skill_sales", "skill_sales_ability"} != cluster.member_skill_ids
        for cluster in plan.clusters
    )
    sales_decision = decision_for(plan, "skill_sales", "skill_sales_ability")
    assert sales_decision is not None
    assert sales_decision.relation == SkillRelation.RELATED
    assert sales_decision.reason == "ability_changes_skill_scope"


@pytest.mark.parametrize(
    ("left", "right", "category"),
    (
        ("业务建模", "业务建模能力", "quantitative_methods"),
        ("IRDrop仿真", "IRDrop仿真分析", "hardware_automation"),
        ("Gerber文件", "Gerber文件处理", "digital_tools"),
        ("8D", "8D问题解决法", "quality_safety"),
    ),
)
def test_resolver_merges_context_aligned_concept_wrappers(
    left: str,
    right: str,
    category: str,
) -> None:
    fields = ("shared_job_field",)
    profiles = [
        make_profile(
            left,
            skill_id="skill_left",
            category=category,
            fields=fields,
            job_prefix="left",
        ),
        make_profile(
            right,
            skill_id="skill_right",
            category=category,
            fields=fields,
            job_prefix="right",
        ),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)
    decision = decision_for(plan, "skill_left", "skill_right")

    assert decision is not None
    assert decision.relation == SkillRelation.EXACT
    assert decision.reason == "contextual_wrapper_with_aligned_sense"
    assert plan.clusters[0].member_skill_ids == {"skill_left", "skill_right"}


def test_resolver_keeps_contextual_wrapper_without_observations_unmerged() -> None:
    profiles = [
        make_profile("业务建模", skill_id="skill_base"),
        make_profile("业务建模能力", skill_id="skill_wrapper"),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)
    decision = decision_for(plan, "skill_base", "skill_wrapper")

    assert plan.clusters == ()
    assert decision is not None
    assert decision.relation == SkillRelation.ABSTAIN
    assert decision.reason == "contextual_wrapper_without_aligned_sense"


def test_resolver_rejects_repeated_distinct_cooccurrence_before_alias_rule() -> None:
    shared_jobs = ("software_engineering",) * 3
    profiles = [
        make_profile(
            "Excel",
            skill_id="skill_excel",
            fields=shared_jobs,
            job_prefix="shared",
            evidence_prefix="excel",
        ),
        make_profile(
            "Microsoft Excel",
            skill_id="skill_microsoft_excel",
            fields=shared_jobs,
            job_prefix="shared",
            evidence_prefix="microsoft",
        ),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)
    decision = decision_for(plan, "skill_excel", "skill_microsoft_excel")

    assert plan.clusters == ()
    assert decision is not None
    assert decision.relation == SkillRelation.DIFFERENT
    assert decision.reason == "repeated_distinct_cooccurrence"


def test_resolver_does_not_treat_upper_concept_parentheses_as_alias() -> None:
    profiles = [
        make_profile(
            "Python",
            skill_id="skill_python",
            category="software_development",
        ),
        make_profile(
            "编程语言(Python)",
            skill_id="skill_programming_language_python",
            category="software_development",
        ),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)

    assert plan.clusters == ()


def test_resolver_rejects_broad_or_ability_parenthetical_wrappers() -> None:
    profiles = [
        make_profile("Excel", skill_id="skill_excel"),
        make_profile(
            "Office办公软件（Excel）",
            skill_id="skill_office_excel",
        ),
        make_profile("CET-4", skill_id="skill_cet4"),
        make_profile(
            "英语能力（CET-4）",
            skill_id="skill_english_cet4",
        ),
        make_profile("LLM", skill_id="skill_llm"),
        make_profile(
            "大语言模型(LLM)应用",
            skill_id="skill_llm_application",
        ),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)

    assert plan.clusters == ()


def test_resolver_merges_explicit_parenthetical_aliases() -> None:
    profiles = [
        make_profile("PS (Photoshop)", skill_id="skill_ps"),
        make_profile("Photoshop", skill_id="skill_photoshop"),
        make_profile(
            "自然语言处理(NLP)",
            skill_id="skill_natural_language_processing",
            category="data_ai",
        ),
        make_profile(
            "NLP",
            skill_id="skill_nlp",
            category="data_ai",
        ),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)

    assert {
        cluster.member_skill_ids for cluster in plan.clusters
    } == {
        frozenset({"skill_ps", "skill_photoshop"}),
        frozenset({"skill_natural_language_processing", "skill_nlp"}),
    }


def test_resolver_does_not_strip_unlisted_vendor_prefix_without_context() -> None:
    profiles = [
        make_profile("Project", skill_id="skill_project"),
        make_profile("Microsoft Project", skill_id="skill_microsoft_project"),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)
    decision = decision_for(plan, "skill_project", "skill_microsoft_project")

    assert plan.clusters == ()
    assert decision is not None
    assert decision.relation == SkillRelation.ABSTAIN
    assert decision.reason == "ambiguous_vendor_residual"


def test_resolver_keeps_numeric_and_version_modifiers_independent() -> None:
    dense_fields = ("artificial_intelligence",) * 3
    profiles = [
        make_profile(
            "TensorFlow 1.x 深度学习框架应用开发",
            skill_id="skill_tensorflow_1",
            category="software_development",
            fields=dense_fields,
            job_prefix="tensorflow_1",
        ),
        make_profile(
            "TensorFlow 2.x 深度学习框架应用开发",
            skill_id="skill_tensorflow_2",
            category="software_development",
            fields=dense_fields,
            job_prefix="tensorflow_2",
        ),
        make_profile(
            "Python 2 enterprise application development",
            skill_id="skill_python_2",
            category="software_development",
            fields=dense_fields,
            job_prefix="python_2",
        ),
        make_profile(
            "Python 3 enterprise application development",
            skill_id="skill_python_3",
            category="software_development",
            fields=dense_fields,
            job_prefix="python_3",
        ),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)

    assert plan.clusters == ()
    for left, right in (
        ("skill_tensorflow_1", "skill_tensorflow_2"),
        ("skill_python_2", "skill_python_3"),
    ):
        decision = decision_for(plan, left, right)
        assert decision is not None
        assert decision.relation == SkillRelation.RELATED
        assert decision.reason == "numeric_or_version_modifier"


def test_resolver_preserves_unicode_letters_in_compact_keys() -> None:
    dense_fields = ("software_engineering",) * 3
    profiles = [
        make_profile(
            name,
            skill_id=f"skill_unicode_{index}",
            fields=dense_fields,
            job_prefix=f"unicode_{index}",
        )
        for index, name in enumerate(
            (
                "Продажи",
                "Дизайн",
                "데이터",
                "영업",
                "ひらがな",
                "カタカナ",
                "résumé",
                "rsum",
            )
        )
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)

    assert plan.clusters == ()


def test_resolver_abstains_on_function_word_variant_without_context() -> None:
    profiles = [
        make_profile("需求调研与分析", skill_id="skill_with_function_word"),
        make_profile("需求调研分析", skill_id="skill_without_function_word"),
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)
    decision = decision_for(
        plan,
        "skill_with_function_word",
        "skill_without_function_word",
    )

    assert plan.clusters == ()
    assert decision is not None
    assert decision.relation == SkillRelation.ABSTAIN


def test_complete_link_repair_rejects_bridge_without_all_exact_edges() -> None:
    profiles = {
        profile.skill_id: profile
        for profile in (
            make_profile("Alpha", skill_id="skill_a"),
            make_profile("Beta", skill_id="skill_b"),
            make_profile("Gamma", skill_id="skill_c"),
        )
    }

    def features(left: str, right: str) -> PairFeatures:
        return PairFeatures(
            left_skill_id=left,
            right_skill_id=right,
            lexical_score=1.0,
            category_score=1.0,
            field_score=1.0,
            title_score=1.0,
            context_score=1.0,
            sense_score=1.0,
            left_sense_coverage=1.0,
            right_sense_coverage=1.0,
            score=1.0,
            rules=("test",),
            blockers=(),
            repeated_distinct_cooccurrence=0,
        )

    decisions = (
        PairDecision(
            "skill_a",
            "skill_b",
            SkillRelation.EXACT,
            0.99,
            "test",
            features("skill_a", "skill_b"),
        ),
        PairDecision(
            "skill_b",
            "skill_c",
            SkillRelation.EXACT,
            0.98,
            "test",
            features("skill_b", "skill_c"),
        ),
        PairDecision(
            "skill_a",
            "skill_c",
            SkillRelation.ABSTAIN,
            0.90,
            "test",
            features("skill_a", "skill_c"),
        ),
    )

    clusters, metrics = _repair_clusters(
        profiles,
        decisions,
        ResolutionPolicy(),
    )

    assert len(clusters) == 1
    assert clusters[0].member_skill_ids == {"skill_a", "skill_b"}
    assert metrics["rejected_by_constraint"] == 0
    assert metrics["rejected_as_bridge"] == 1


def test_resolver_abstains_instead_of_splitting_overlarge_alias_component() -> None:
    profiles = [
        make_profile(
            f"A{'-' * index}lias",
            skill_id=f"skill_alias_{index:02d}",
        )
        for index in range(17)
    ]

    plan = JointOpenWorldSkillResolver().resolve(profiles)

    assert plan.clusters == ()
    assert plan.decisions
    assert all(
        decision.relation == SkillRelation.ABSTAIN
        and decision.reason == "overlarge_alias_component"
        for decision in plan.decisions
    )


def test_resolver_is_order_stable_and_candidate_graph_is_sparse() -> None:
    profiles = [
        make_profile(
            f"Skill {index:04d}",
            skill_id=f"skill_{index:04d}",
            category="software_development",
        )
        for index in range(500)
    ]
    policy = ResolutionPolicy(candidate_window=16, top_k=8)
    resolver = JointOpenWorldSkillResolver(policy)

    forward = resolver.resolve(profiles)
    reverse = resolver.resolve(list(reversed(profiles)))

    assert forward == reverse
    assert forward.metrics.candidate_pair_count <= len(profiles) * policy.top_k
    assert forward.metrics.candidate_pair_count < forward.metrics.full_pair_count
    assert forward.metrics.llm_calls == 0
    assert forward.metrics.llm_cached_pair_count == 0


def make_review(
    profiles: list[SkillProfile],
    decision: PairDecision,
    *,
    confidence: float = 0.98,
) -> SkillPairReview:
    profile_by_id = {profile.skill_id: profile for profile in profiles}
    return SkillPairReview(
        left_skill_id=decision.left_skill_id,
        right_skill_id=decision.right_skill_id,
        input_fingerprint=skill_pair_review_fingerprint(
            profile_by_id[decision.left_skill_id],
            profile_by_id[decision.right_skill_id],
            decision,
        ),
        reported_relation=SkillRelation.EXACT,
        relation=SkillRelation.EXACT,
        confidence=confidence,
        reason_code="same_entity_alias",
        rationale="同一能力名称的别名",
        model_name="test-model",
        prompt_version="1.0.0",
        policy_fingerprint="policy-fingerprint",
    )


def test_resolver_replays_fingerprinted_review_and_repairs_clusters() -> None:
    profiles = [
        make_profile("沟通", skill_id="skill_a"),
        make_profile("沟通能力", skill_id="skill_b"),
        make_profile("沟通的能力", skill_id="skill_c"),
    ]
    resolver = JointOpenWorldSkillResolver()
    base_plan = resolver.resolve(profiles)
    ab = decision_for(base_plan, "skill_a", "skill_b")
    bc = decision_for(base_plan, "skill_b", "skill_c")
    assert ab is not None
    assert bc is not None

    reviewed = resolver.apply_reviews(
        profiles,
        base_plan,
        [make_review(profiles, ab, confidence=0.99), make_review(profiles, bc)],
    )

    assert len(reviewed.clusters) == 1
    assert reviewed.clusters[0].member_skill_ids == {"skill_a", "skill_b"}
    assert reviewed.metrics.llm_promoted_exact_pair_count == 2
    assert reviewed.metrics.rejected_by_constraint == 1
    assert all(
        review.policy_fingerprint == "policy-fingerprint"
        for review in reviewed.reviews
    )


def test_resolver_rejects_review_after_profile_context_changes() -> None:
    profiles = [
        make_profile("沟通", skill_id="skill_a"),
        make_profile("沟通能力", skill_id="skill_b"),
    ]
    resolver = JointOpenWorldSkillResolver()
    base_plan = resolver.resolve(profiles)
    decision = decision_for(base_plan, "skill_a", "skill_b")
    assert decision is not None
    review = make_review(profiles, decision)
    changed_profiles = [
        replace(
            profiles[0],
            observations=(
                SkillObservation(
                    job_version_id="jobv_changed",
                    field_name="sales",
                    title="销售经理",
                    evidence_ids=frozenset({"ev_changed"}),
                ),
            ),
        ),
        profiles[1],
    ]
    current_plan = resolver.resolve(changed_profiles)

    with pytest.raises(InvalidSkillPairReviewError, match="fingerprint mismatch"):
        resolver.apply_reviews(changed_profiles, current_plan, [review])


def test_resolver_rejects_stale_normalized_name() -> None:
    profile = make_profile("Python", skill_id="skill_python")

    try:
        JointOpenWorldSkillResolver().resolve(
            [replace(profile, normalized_name="not-python")]
        )
    except ValueError as error:
        assert "normalized_name mismatch" in str(error)
    else:
        raise AssertionError("expected normalized-name validation failure")
