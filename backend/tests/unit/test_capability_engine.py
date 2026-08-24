"""Adversarial tests for contamination-resistant capability evolution."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import random

from artifex.evolution.capability_engine import analyze_role_capabilities
from artifex.evolution.capability_schema import (
    ExtractionCohort,
    PostingObservation,
    PreviousProfileItem,
    SkillObservation,
    SkillProfilePolicy,
)


START = datetime(2026, 1, 1, tzinfo=UTC)
BASELINE_START = START
BASELINE_END = START + timedelta(days=90) - timedelta(microseconds=1)
CURRENT_START = START + timedelta(days=90)
CURRENT_END = START + timedelta(days=180) - timedelta(microseconds=1)
COHORT = ExtractionCohort(
    model_name="stealth/ox-alpha",
    prompt_version="job-extraction/1.3.1",
    schema_version="1.3.0",
    normalizer_version="extraction-normalizer/1.1",
)


def _skill(
    skill_id: str,
    name: str,
    *,
    evidence: str | None = None,
) -> SkillObservation:
    return SkillObservation(
        skill_id=skill_id,
        skill_name=name,
        confidence=0.95,
        requirement_type="required",
        evidence_ids=(f"ev_{skill_id}",),
        evidence_texts=((evidence,) if evidence else ()),
    )


def _posting(
    *,
    role_id: str,
    role_name: str,
    parent_role_id: str | None,
    month: int,
    index: int,
    skills: tuple[SkillObservation, ...],
    company: str | None = None,
    source_id: str | None = None,
    content_hash: str | None = None,
    cohort: ExtractionCohort | None = COHORT,
) -> PostingObservation:
    published = START + timedelta(days=month * 30 + index % 29)
    posting_id = f"p_{role_id}_{month}_{index}_{source_id or index % 2}"
    return PostingObservation(
        posting_id=posting_id,
        role_id=role_id,
        role_name=role_name,
        parent_role_id=parent_role_id,
        published_at=published,
        collected_at=published + timedelta(hours=1),
        source_id=source_id or f"src_{index % 2}",
        source_weight=1.0,
        company=(
            company if company is not None else f"company_{(month * 7 + index) % 20}"
        ),
        content_hash=content_hash or f"hash_{role_id}_{month}_{index}",
        role_confidence=0.95,
        cohort=cohort,
        skills=skills,
        title=role_name,
    )


def _six_month_role(
    *,
    role_id: str,
    role_name: str,
    monthly_prevalence: tuple[float, float, float, float, float, float],
    skill_factory,
    parent_role_id: str | None = None,
    per_month: int = 20,
) -> list[PostingObservation]:
    rows: list[PostingObservation] = []
    for month, prevalence in enumerate(monthly_prevalence):
        support = round(per_month * prevalence)
        for index in range(per_month):
            rows.append(
                _posting(
                    role_id=role_id,
                    role_name=role_name,
                    parent_role_id=parent_role_id,
                    month=month,
                    index=index,
                    skills=skill_factory() if index < support else (),
                )
            )
    return rows


def _analyze(
    observations: list[PostingObservation],
    *,
    role_id: str,
    role_name: str,
    previous_items=(),
):
    return analyze_role_capabilities(
        observations,
        role_id=role_id,
        role_name=role_name,
        baseline_start=BASELINE_START,
        baseline_end=BASELINE_END,
        current_start=CURRENT_START,
        current_end=CURRENT_END,
        policies=(
            SkillProfilePolicy(
                skill_id="skill_ai",
                semantic_class="generic_context",
                generic_context=True,
                profile_eligible=False,
                requires_context_resolution=True,
                context_family="ai",
            ),
        ),
        previous_items=previous_items,
    )


def test_generic_ai_never_promotes_without_context_anchors() -> None:
    observations = _six_month_role(
        role_id="role_ops",
        role_name="运维工程师",
        monthly_prevalence=(0.05, 0.05, 0.05, 0.60, 0.70, 0.80),
        skill_factory=lambda: (_skill("skill_ai", "AI"),),
    )

    result = _analyze(observations, role_id="role_ops", role_name="运维工程师")

    assert result.diagnostics.ready
    ai = next(item for item in result.items if item.item_id == "skill_ai")
    assert ai.requirement_level == "excluded"
    assert ai.scope == "context_only"
    assert not ai.publishable
    assert ai.context is not None
    assert ai.context.derived_capability_id is None
    assert not any(item.item_type == "derived_capability" for item in result.items)


def test_llmops_leaf_derives_bounded_ai_operations_capability() -> None:
    def ai_infra_skills() -> tuple[SkillObservation, ...]:
        evidence = "负责大模型推理服务部署与监控，处理服务故障。"
        return (
            _skill("skill_ai", "AI", evidence=evidence),
            _skill("skill_vllm", "vLLM", evidence=evidence),
            _skill("skill_k8s", "Kubernetes", evidence=evidence),
            _skill("skill_prom", "Prometheus", evidence=evidence),
        )

    observations = _six_month_role(
        role_id="role_llmops",
        role_name="LLMOps工程师",
        monthly_prevalence=(0.05, 0.05, 0.05, 0.30, 0.50, 0.70),
        skill_factory=ai_infra_skills,
    )

    result = _analyze(
        observations,
        role_id="role_llmops",
        role_name="LLMOps工程师",
    )

    assert result.diagnostics.ready
    ai = next(item for item in result.items if item.item_id == "skill_ai")
    assert ai.requirement_level == "excluded"
    derived = next(
        item
        for item in result.items
        if item.item_id == "cap_ai_model_service_operations"
    )
    assert derived.name == "AI模型服务部署与运维"
    assert derived.requirement_level in {"common", "core"}
    assert derived.trend_state == "emerging"
    assert derived.scope == "exact_role"
    assert derived.publishable
    assert derived.context is not None
    assert derived.context.context_type == "AI_INFRASTRUCTURE"
    assert derived.context.evidence_grade == "A"


def test_parent_growth_from_llmops_mix_is_specialization_not_parent_skill() -> None:
    observations: list[PostingObservation] = []
    ai_infra = (
        _skill("skill_ai", "AI", evidence="负责推理服务部署与监控"),
        _skill("skill_vllm", "vLLM"),
        _skill("skill_k8s", "Kubernetes"),
        _skill("skill_prom", "Prometheus"),
    )
    for month in range(6):
        normal_count = 18 if month < 3 else 10
        llmops_count = 2 if month < 3 else 10
        for index in range(normal_count):
            observations.append(
                _posting(
                    role_id="role_normal_ops",
                    role_name="系统运维工程师",
                    parent_role_id="role_ops_parent",
                    month=month,
                    index=index,
                    skills=(),
                )
            )
        for index in range(llmops_count):
            observations.append(
                _posting(
                    role_id="role_llmops",
                    role_name="LLMOps工程师",
                    parent_role_id="role_ops_parent",
                    month=month,
                    index=100 + index,
                    skills=ai_infra if index < round(llmops_count * 0.8) else (),
                )
            )

    result = _analyze(
        observations,
        role_id="role_ops_parent",
        role_name="运维工程师",
    )

    assert result.diagnostics.ready
    derived = next(
        item
        for item in result.items
        if item.item_id == "cap_ai_model_service_operations"
    )
    assert derived.scope == "child_specialization"
    assert derived.specialization_role_id == "role_llmops"
    assert derived.requirement_level == "excluded"
    assert not derived.publishable
    assert derived.composition is not None
    assert derived.composition.composition_ratio > 0.60
    assert derived.composition.dominant_child_contribution > 0.60
    assert any(
        event.event_type == "SPECIALIZATION_EMERGED"
        and event.item_id == derived.item_id
        for event in result.events
    )


def test_shared_within_child_growth_can_generalize_to_parent() -> None:
    observations: list[PostingObservation] = []
    monthly = (0.10, 0.15, 0.20, 0.35, 0.50, 0.65)
    for child_id in ("role_devops", "role_sre"):
        observations.extend(
            _six_month_role(
                role_id=child_id,
                role_name=child_id,
                parent_role_id="role_ops_parent",
                monthly_prevalence=monthly,
                skill_factory=lambda: (_skill("skill_k8s", "Kubernetes"),),
                per_month=20,
            )
        )

    result = _analyze(
        observations,
        role_id="role_ops_parent",
        role_name="运维工程师",
    )

    kubernetes = next(item for item in result.items if item.item_id == "skill_k8s")
    assert kubernetes.scope == "parent_generalized"
    assert kubernetes.requirement_level in {"common", "core"}
    assert kubernetes.publishable
    assert kubernetes.composition is not None
    assert kubernetes.composition.dominant_child_contribution <= 0.60
    assert kubernetes.composition.composition_ratio <= 0.40
    assert any(
        event.event_type == "PARENT_GENERALIZED" and event.item_id == "skill_k8s"
        for event in result.events
    )


def test_one_employer_burst_is_dampened_without_company_count_gate() -> None:
    observations: list[PostingObservation] = []
    for month in range(6):
        for index in range(20):
            skills = (
                (_skill("skill_burst", "爆发技能"),)
                if month >= 3 and index < 16
                else ()
            )
            observations.append(
                _posting(
                    role_id="role_ops",
                    role_name="运维工程师",
                    parent_role_id=None,
                    month=month,
                    index=index,
                    skills=skills,
                    company=("single_employer" if skills else f"company_{index}"),
                )
            )

    result = _analyze(observations, role_id="role_ops", role_name="运维工程师")

    item = next(item for item in result.items if item.item_id == "skill_burst")
    assert item.current.company_support_count == 1
    assert item.requirement_level == "optional"
    assert item.publishable
    assert "employer_concentration_adjusted" in item.reason_codes
    assert "company_support_low" not in item.reason_codes


def test_source_mix_shift_freezes_publication() -> None:
    observations: list[PostingObservation] = []
    for month in range(6):
        for index in range(20):
            if month < 3:
                source_id = f"baseline_{index % 2}"
            else:
                source_id = f"current_{index % 2}"
            observations.append(
                _posting(
                    role_id="role_ops",
                    role_name="运维工程师",
                    parent_role_id=None,
                    month=month,
                    index=index,
                    skills=(_skill("skill_k8s", "Kubernetes"),),
                    source_id=source_id,
                )
            )

    result = _analyze(observations, role_id="role_ops", role_name="运维工程师")

    assert not result.diagnostics.ready
    assert result.diagnostics.source_mix_overlap == 0
    assert "source_mix_shift_high" in result.diagnostics.reason_codes
    assert all(not item.publishable for item in result.items)


def test_content_duplicates_reduce_confidence_without_sample_count_gate() -> None:
    observations: list[PostingObservation] = []
    for month in range(6):
        for index in range(20):
            content_index = index if month < 3 else index % 3
            observations.append(
                _posting(
                    role_id="role_ops",
                    role_name="运维工程师",
                    parent_role_id=None,
                    month=month,
                    index=index,
                    skills=(_skill("skill_k8s", "Kubernetes"),),
                    content_hash=(
                        f"current_duplicate_{content_index}"
                        if month >= 3
                        else f"baseline_{month}_{content_index}"
                    ),
                )
            )

    result = _analyze(observations, role_id="role_ops", role_name="运维工程师")

    assert result.diagnostics.ready
    assert result.diagnostics.current_selected_count == 3
    assert "current_effective_sample_too_small" not in result.diagnostics.reason_codes
    assert result.diagnostics.duplicate_posting_count >= 50
    item = next(item for item in result.items if item.item_id == "skill_k8s")
    assert item.confidence < 0.75


def test_extraction_cohort_mismatch_is_not_market_change() -> None:
    other = ExtractionCohort(
        model_name="other-model",
        prompt_version=COHORT.prompt_version,
        schema_version=COHORT.schema_version,
        normalizer_version=COHORT.normalizer_version,
    )
    observations: list[PostingObservation] = []
    for month in range(6):
        for index in range(20):
            observations.append(
                _posting(
                    role_id="role_ops",
                    role_name="运维工程师",
                    parent_role_id=None,
                    month=month,
                    index=index,
                    skills=(_skill("skill_k8s", "Kubernetes"),),
                    cohort=COHORT if month < 3 else other,
                )
            )

    result = _analyze(observations, role_id="role_ops", role_name="运维工程师")

    assert not result.diagnostics.ready
    assert "no_common_extraction_cohort" in result.diagnostics.reason_codes
    assert result.events == ()


def test_preferred_cohort_cannot_be_masked_by_larger_legacy_cohort() -> None:
    preferred = ExtractionCohort(
        model_name=COHORT.model_name,
        prompt_version=COHORT.prompt_version,
        schema_version=COHORT.schema_version,
        normalizer_version="extraction-normalizer/1.2",
    )
    observations = [
        _posting(
            role_id="role_ops",
            role_name="运维工程师",
            parent_role_id=None,
            month=month,
            index=index,
            skills=(_skill("skill_k8s", "Kubernetes"),),
        )
        for month in (0, 3)
        for index in range(20)
    ]
    observations.extend(
        _posting(
            role_id="role_ops",
            role_name="运维工程师",
            parent_role_id=None,
            month=month,
            index=100 + month,
            skills=(_skill("skill_java", "Java"),),
            cohort=preferred,
        )
        for month in (0, 3)
    )

    result = analyze_role_capabilities(
        observations,
        role_id="role_ops",
        role_name="运维工程师",
        baseline_start=BASELINE_START,
        baseline_end=BASELINE_END,
        current_start=CURRENT_START,
        current_end=CURRENT_END,
        preferred_cohort=preferred,
    )

    assert result.diagnostics.selected_cohort == preferred
    assert result.diagnostics.baseline_selected_count == 1
    assert result.diagnostics.current_selected_count == 1


def test_requirement_hysteresis_keeps_common_until_exit_threshold() -> None:
    observations = _six_month_role(
        role_id="role_ops",
        role_name="运维工程师",
        monthly_prevalence=(0.30, 0.30, 0.30, 0.20, 0.20, 0.20),
        skill_factory=lambda: (_skill("skill_k8s", "Kubernetes"),),
    )
    previous = PreviousProfileItem(
        item_type="skill",
        item_id="skill_k8s",
        requirement_level="common",
    )

    result = _analyze(
        observations,
        role_id="role_ops",
        role_name="运维工程师",
        previous_items=(previous,),
    )

    item = next(value for value in result.items if value.item_id == "skill_k8s")
    assert item.current.prevalence >= 0.18
    assert item.requirement_level == "common"


def test_exit_requires_three_consecutive_windows_below_threshold() -> None:
    observations = _six_month_role(
        role_id="role_ops",
        role_name="运维工程师",
        monthly_prevalence=(0.30, 0.30, 0.30, 0.20, 0.0, 0.0),
        skill_factory=lambda: (_skill("skill_k8s", "Kubernetes"),),
    )
    previous = PreviousProfileItem(
        item_type="skill",
        item_id="skill_k8s",
        requirement_level="common",
    )

    result = _analyze(
        observations,
        role_id="role_ops",
        role_name="运维工程师",
        previous_items=(previous,),
    )

    item = next(value for value in result.items if value.item_id == "skill_k8s")
    assert item.requirement_level == "common"


def test_non_significant_fluctuation_cannot_promote_profile() -> None:
    observations = _six_month_role(
        role_id="role_ops",
        role_name="运维工程师",
        monthly_prevalence=(0.05, 0.05, 0.05, 0.10, 0.15, 0.20),
        skill_factory=lambda: (_skill("skill_noise", "NoiseDB"),),
    )

    result = _analyze(observations, role_id="role_ops", role_name="运维工程师")

    item = next(value for value in result.items if value.item_id == "skill_noise")
    assert not item.change_significant
    assert "fdr_not_significant" in item.reason_codes
    assert item.requirement_level == "excluded"
    assert not item.publishable
    assert not any(event.item_id == item.item_id for event in result.events)


def test_parent_ignores_jds_mapped_directly_to_coarse_parent() -> None:
    observations = _six_month_role(
        role_id="role_ops_parent",
        role_name="运维工程师",
        monthly_prevalence=(1.0, 1.0, 1.0, 1.0, 1.0, 1.0),
        skill_factory=lambda: (_skill("skill_parent_noise", "父岗位噪声"),),
    )
    for child_id in ("role_devops", "role_sre"):
        observations.extend(
            _six_month_role(
                role_id=child_id,
                role_name=child_id,
                parent_role_id="role_ops_parent",
                monthly_prevalence=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
                skill_factory=tuple,
            )
        )

    result = _analyze(
        observations,
        role_id="role_ops_parent",
        role_name="运维工程师",
    )

    assert result.diagnostics.ready
    assert result.diagnostics.linked_posting_count == 240
    assert all(item.item_id != "skill_parent_noise" for item in result.items)


def test_profile_evidence_confidence_is_not_change_significance() -> None:
    observations = _six_month_role(
        role_id="role_ops",
        role_name="运维工程师",
        monthly_prevalence=(0.30, 0.30, 0.30, 0.30, 0.30, 0.30),
        skill_factory=lambda: (_skill("skill_k8s", "Kubernetes"),),
    )

    result = _analyze(observations, role_id="role_ops", role_name="运维工程师")

    item = next(value for value in result.items if value.item_id == "skill_k8s")
    assert item.publishable
    assert item.confidence > 0.70
    assert item.change_confidence < 0.10
    assert item.change_p_value > 0.90


def test_profile_hash_is_order_independent_and_reproducible() -> None:
    observations = _six_month_role(
        role_id="role_ops",
        role_name="运维工程师",
        monthly_prevalence=(0.10, 0.15, 0.20, 0.30, 0.40, 0.50),
        skill_factory=lambda: (_skill("skill_k8s", "Kubernetes"),),
    )
    shuffled = list(observations)
    random.Random(20260824).shuffle(shuffled)

    first = _analyze(observations, role_id="role_ops", role_name="运维工程师")
    second = _analyze(shuffled, role_id="role_ops", role_name="运维工程师")

    assert first.profile_hash == second.profile_hash
    assert first.items == second.items
    assert first.events == second.events
