"""岗位演化仓储的证据归因、去重和就绪度纯函数回归。"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from artifex.evolution.service_types import ExtractionCohort, WindowPosting
from artifex.ontology import canonicalize_skill_concept_name
from artifex.storage.postgres.evolution import (
    _aggregate_window,
    _readiness,
    _select_common_cohort,
    _window_diagnostics,
)
from artifex.storage.postgres.role_capability import RoleCapabilityRepository
from artifex.evolution.windowing import enrich_skill_aliases


COHORT_A = ExtractionCohort("model-a", "p1", "s1", "n1")
COHORT_B = ExtractionCohort("model-b", "p1", "s1", "n1")
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def test_role_capability_input_bounds_missing_publish_dates_by_collection_time() -> None:
    repository = RoleCapabilityRepository(object())
    eligible = repository._eligible_runs_subquery(
        role_ids=("job_1",),
        earliest=datetime(2025, 1, 1, tzinfo=UTC),
        current_end=datetime(2026, 1, 1, tzinfo=UTC),
        source_ids=None,
        target_job_name="工程师",
        target_field="it",
        target_level="mid",
        include_logical_leaf=False,
    )

    sql = str(
        select(eligible).compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )

    assert "coalesce(raw_job_postings.published_at, raw_job_postings.collected_at)" in sql
    assert "raw_job_postings.published_at IS NULL" not in sql


def _posting(
    index: int,
    *,
    cohort: ExtractionCohort | None = COHORT_A,
    content_hash: str | None = None,
    current: bool = False,
    source_id: str = "source_1",
) -> WindowPosting:
    prefix = "c" if current else "b"
    return WindowPosting(
        raw_posting_id=f"raw_{prefix}_{index}",
        job_version_id=f"jobv_{prefix}_{index}",
        content_hash=content_hash or f"hash_{prefix}_{index}",
        source_id=source_id,
        published_at=NOW + timedelta(days=index + (100 if current else 0)),
        collected_at=NOW + timedelta(days=index + (100 if current else 0)),
        cohort=cohort,
    )


def test_aggregate_uses_evidence_posting_and_keeps_zero_skill_denominator() -> None:
    selected = (_posting(1), _posting(2))
    rows = [
        ("skill_source", "ev_1", "raw_b_1", "jobv_b_1"),
        # 同一证据重复行和同一帖子多个 span 都不能增加 posting_count。
        ("skill_source", "ev_1", "raw_b_1", "jobv_b_1"),
        ("skill_source", "ev_2", "raw_b_1", "jobv_b_1"),
    ]
    aggregate = _aggregate_window(
        selected,
        rows,
        skills={
            "skill_source": ("PMP认证", "pmp认证", "skill_target"),
            "skill_target": ("PMP", "pmp", None),
        },
        aliases={},
    )
    assert aggregate.counts == {"skill_target": 1}
    assert aggregate.evidence_ids == {"skill_target": ["ev_1", "ev_2"]}
    assert aggregate.source_posting_ids == {"skill_target": ["raw_b_1"]}
    assert aggregate.grounded_content_hashes == {"hash_b_1"}
    # 分母由两条 selected JD 决定，第二条即使零技能也不能消失。
    assert len(selected) == 2


def test_deterministic_concept_wrapper_normalization_is_conservative() -> None:
    assert canonicalize_skill_concept_name("Python编程") == "Python"
    assert canonicalize_skill_concept_name("PMP认证") == "PMP"
    assert canonicalize_skill_concept_name("机械工程专业知识") == "机械工程"
    assert canonicalize_skill_concept_name("面向对象编程") == "面向对象编程"
    assert canonicalize_skill_concept_name("Python数据分析") == "Python数据分析"
    assert canonicalize_skill_concept_name("行业知识") == "行业知识"
    assert canonicalize_skill_concept_name("学习能力") == "学习能力"
    aliases = enrich_skill_aliases(
        {
            "skill_python": ("Python", "python", None),
            "skill_python_programming": (
                "Python编程",
                "python编程",
                None,
            ),
            "skill_oop": ("面向对象编程", "面向对象编程", None),
        },
        {"python编程": "skill_reviewed_target"},
    )
    assert aliases["python编程"] == "skill_reviewed_target"
    assert "面向对象编程" not in aliases


def test_common_cohort_selection_deduplicates_content_hash() -> None:
    baseline = tuple(_posting(index) for index in range(30)) + (
        _posting(99, content_hash="hash_b_0"),
        _posting(100, cohort=COHORT_B),
    )
    current = tuple(_posting(index, current=True) for index in range(30))
    cohort, baseline_selected, current_selected = _select_common_cohort(
        baseline,
        current,
    )
    assert cohort == COHORT_A
    assert len(baseline_selected) == 30
    assert len(current_selected) == 30
    assert len({item.content_hash for item in baseline_selected}) == 30


def test_missing_extraction_counts_only_raw_postings_without_any_success() -> None:
    extracted = _posting(1)
    cloned_without_extraction = replace(
        extracted,
        job_version_id="jobv_clone_without_extraction",
        cohort=None,
    )
    diagnostics = _window_diagnostics(
        (extracted, cloned_without_extraction),
        (extracted,),
        frozenset({extracted.content_hash}),
    )
    assert diagnostics.raw_posting_count == 1
    assert diagnostics.missing_extraction_count == 0


def test_readiness_rejects_low_cohort_and_published_at_coverage() -> None:
    baseline = tuple(_posting(index) for index in range(30)) + tuple(
        _posting(index + 100, cohort=COHORT_B) for index in range(10)
    )
    current = tuple(_posting(index, current=True) for index in range(30))
    cohort, baseline_selected, current_selected = _select_common_cohort(
        baseline,
        current,
    )
    baseline_diagnostics = _window_diagnostics(
        baseline,
        baseline_selected,
        frozenset(item.content_hash for item in baseline_selected),
    )
    current_diagnostics = _window_diagnostics(
        current,
        current_selected,
        frozenset(item.content_hash for item in current_selected),
    )
    readiness = _readiness(
        selected_cohort=cohort,
        baseline=baseline_diagnostics,
        current=current_diagnostics,
        linked_posting_count=70,
        missing_published_at_count=8,
    )
    assert readiness.ready is False
    assert "baseline_cohort_coverage_low" in readiness.reason_codes
    assert "published_at_coverage_low" in readiness.reason_codes


def test_readiness_accepts_two_grounded_versioned_windows() -> None:
    baseline = tuple(_posting(index) for index in range(30))
    current = tuple(_posting(index, current=True) for index in range(30))
    cohort, baseline_selected, current_selected = _select_common_cohort(
        baseline,
        current,
    )
    baseline_diagnostics = _window_diagnostics(
        baseline,
        baseline_selected,
        frozenset(item.content_hash for item in baseline_selected),
    )
    current_diagnostics = _window_diagnostics(
        current,
        current_selected,
        frozenset(item.content_hash for item in current_selected),
    )
    readiness = _readiness(
        selected_cohort=cohort,
        baseline=baseline_diagnostics,
        current=current_diagnostics,
        linked_posting_count=60,
        missing_published_at_count=0,
    )
    assert readiness.ready is True
    assert readiness.reason_codes == ()
    assert readiness.source_mix_overlap == 1.0


def test_readiness_rejects_source_mix_shift() -> None:
    baseline = tuple(_posting(index) for index in range(30))
    current = tuple(
        _posting(index, current=True, source_id="source_2") for index in range(30)
    )
    cohort, baseline_selected, current_selected = _select_common_cohort(
        baseline,
        current,
    )
    baseline_diagnostics = _window_diagnostics(
        baseline,
        baseline_selected,
        frozenset(item.content_hash for item in baseline_selected),
    )
    current_diagnostics = _window_diagnostics(
        current,
        current_selected,
        frozenset(item.content_hash for item in current_selected),
    )
    readiness = _readiness(
        selected_cohort=cohort,
        baseline=baseline_diagnostics,
        current=current_diagnostics,
        linked_posting_count=60,
        missing_published_at_count=0,
    )
    assert readiness.ready is False
    assert readiness.source_mix_overlap == 0.0
    assert "source_mix_shift_high" in readiness.reason_codes
