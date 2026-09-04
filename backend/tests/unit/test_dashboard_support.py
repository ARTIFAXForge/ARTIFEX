from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from sqlalchemy.dialects import postgresql

from artifex.api.schemas.dashboard import (
    DashboardCleaningValidationData,
    DashboardEvaluationSummaryData,
    DashboardRoleGrowthData,
)
from artifex.dashboard.schema import (
    CleaningAggregateRow,
    CrossSourceValidationRow,
    EvaluationSummaryRow,
    RoleGrowthPopulationRow,
    build_cleaning_validation,
    build_evaluation_summary,
    build_role_growth,
    prepare_comparison_windows,
)
from artifex.storage.postgres.dashboard import DashboardRepository


NOW = datetime(2026, 8, 25, tzinfo=UTC)


def _evaluation_row(
    evaluation_type: str = "jd_parsing",
) -> EvaluationSummaryRow:
    return EvaluationSummaryRow(
        evaluation_type=evaluation_type,
        dataset_id=f"dataset_{evaluation_type}",
        run_id=f"run_{evaluation_type}",
        model_version="extractor-v1",
        metrics={
            "f1": 0.92,
            "f1_numerator": 92,
            "f1_denominator": 100,
            "repeat_extraction_consistency": 0.75,
            "repeat_extraction_consistency_numerator": 3,
            "repeat_extraction_consistency_denominator": 4,
        },
        thresholds={"f1": 0.9},
        primary_metric="f1",
        metric_policy_version="normalized_fact_set_v1",
        sample_count=50,
        passed=True,
        finished_at=NOW,
    )


def test_evaluation_summary_never_fills_missing_accuracy_with_demo_values() -> None:
    view = build_evaluation_summary(rows=[_evaluation_row()], as_of=NOW)

    assert [item.evaluation_type for item in view.items] == [
        "jd_parsing",
        "resume_extraction",
        "matching",
    ]
    assert view.items[0].status == "certified"
    assert view.items[0].value == 0.92
    assert (view.items[0].numerator, view.items[0].denominator) == (92, 100)
    assert view.items[1].status == "unavailable"
    assert view.items[1].value is None
    assert view.items[1].run_id is None
    DashboardEvaluationSummaryData.model_validate(asdict(view))


def test_role_growth_uses_equal_windows_deduplicated_shares_and_zero_baseline() -> None:
    baseline, current = prepare_comparison_windows(
        from_=NOW - timedelta(days=7),
        to=NOW,
    )
    view = build_role_growth(
        rows=[
            RoleGrowthPopulationRow(
                job_id="job_new",
                job_name="AI Agent 工程师",
                field="artificial_intelligence",
                level="senior",
                baseline_count=0,
                current_count=10,
                support_source_count=3,
                support_company_count=8,
            ),
            RoleGrowthPopulationRow(
                job_id="job_stable",
                job_name="Python 工程师",
                field="software_engineering",
                level="senior",
                baseline_count=20,
                current_count=20,
                support_source_count=2,
                support_company_count=15,
            ),
        ],
        as_of=NOW,
        baseline_window=baseline,
        current_window=current,
        baseline_total=100,
        current_total=100,
        page=1,
        page_size=20,
    )

    assert baseline.to == current.from_
    new_role = next(item for item in view.items if item.job_id == "job_new")
    assert new_role.growth_rate is None
    assert new_role.trend == "new"
    assert new_role.baseline_share == 0
    assert new_role.current_share == 0.1
    assert new_role.change_significant is True
    DashboardRoleGrowthData.model_validate(asdict(view))


def test_cleaning_validation_separates_operational_and_certified_metrics() -> None:
    _, window = prepare_comparison_windows(
        from_=NOW - timedelta(days=7),
        to=NOW,
    )
    view = build_cleaning_validation(
        aggregate=CleaningAggregateRow(
            raw_record_count=10,
            cleaned_record_count=8,
            duplicate_record_count=2,
            removed_duplicate_segment_count=4,
            retained_segment_count=36,
            extraction_attempt_count=6,
            valid_extraction_count=5,
        ),
        cross_source_rows=[
            CrossSourceValidationRow("job_1", 2, 2, 1),
            CrossSourceValidationRow("job_2", 1, 1, 1),
        ],
        evaluation_rows=[_evaluation_row()],
        as_of=NOW,
        window=window,
        source_id=None,
    )

    assert view.cleaning_coverage.value == 0.8
    assert view.duplicate_record_rate.value == 0.25
    assert view.duplicate_segment_rate.value == 0.1
    assert view.schema_evidence_valid_rate.value == 0.833333
    assert view.cross_source_coverage.value == 0.5
    assert view.cross_source_field_agreement.value == 1.0
    assert view.repeat_extraction_consistency.value == 0.75
    assert view.repeat_extraction_consistency.source_run_id == "run_jd_parsing"
    DashboardCleaningValidationData.model_validate(asdict(view))


def test_cleaning_validation_marks_cross_source_metrics_unavailable_per_source() -> None:
    """A single-source filter makes cross-source corroboration undefined.

    The population is restricted to one ``source_id``, so ``source_count >= 2``
    can never hold. Reporting the ratio anyway yields an ``available`` metric
    that is permanently 0 -- read as "nothing corroborated", which is an
    artefact of the filter rather than an observation.
    """

    _, window = prepare_comparison_windows(
        from_=NOW - timedelta(days=7),
        to=NOW,
    )
    view = build_cleaning_validation(
        aggregate=CleaningAggregateRow(
            raw_record_count=10,
            cleaned_record_count=8,
            duplicate_record_count=2,
            removed_duplicate_segment_count=4,
            retained_segment_count=36,
            extraction_attempt_count=6,
            valid_extraction_count=5,
        ),
        cross_source_rows=[
            CrossSourceValidationRow("job_1", 1, 1, 1),
            CrossSourceValidationRow("job_2", 1, 1, 1),
        ],
        evaluation_rows=[_evaluation_row()],
        as_of=NOW,
        window=window,
        source_id="source_internal",
    )

    assert view.cross_source_coverage.status == "unavailable"
    assert view.cross_source_coverage.value is None
    assert view.cross_source_coverage.denominator == 0
    assert view.cross_source_field_agreement.status == "unavailable"
    assert view.cross_source_field_agreement.value is None
    # Single-source metrics stay observable; only the cross-source pair is scoped out.
    assert view.cleaning_coverage.value == 0.8
    assert view.repeat_extraction_consistency.value == 0.75
    DashboardCleaningValidationData.model_validate(asdict(view))


def test_cleaning_validation_marks_empty_denominators_unavailable() -> None:
    _, window = prepare_comparison_windows(
        from_=NOW - timedelta(days=7),
        to=NOW,
    )
    view = build_cleaning_validation(
        aggregate=CleaningAggregateRow(0, 0, 0, 0, 0, 0, 0),
        cross_source_rows=[],
        evaluation_rows=[],
        as_of=NOW,
        window=window,
        source_id=None,
    )

    assert view.cleaning_coverage.status == "unavailable"
    assert view.cleaning_coverage.value is None
    assert view.repeat_extraction_consistency.status == "unavailable"
    assert view.repeat_extraction_consistency.source_run_id is None


def _sql(statement: object) -> str:
    return str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def test_dashboard_support_queries_compile_with_traceable_denominators() -> None:
    repository = object.__new__(DashboardRepository)
    baseline_from = NOW - timedelta(days=14)
    current_from = NOW - timedelta(days=7)
    growth_sql = _sql(
        repository._role_growth_population_query(
            baseline_from=baseline_from,
            current_from=current_from,
            current_to=NOW,
            field="artificial_intelligence",
            level="senior",
        )
    )
    assert "canonical_raw_posting_id" in growth_sql
    assert "count(distinct" in growth_sql.lower()
    assert "identity_type = 'concept'" in growth_sql
    assert "published_at" in growth_sql

    cleaning_sql = _sql(
        repository._cleaning_aggregate_query(
            from_=current_from,
            to=NOW,
            source_id="src_1",
        )
    )
    assert "removed_duplicate_count" in cleaning_sql
    assert "json_array_length" in cleaning_sql
    assert "extraction_rank = 1" in cleaning_sql
    assert "raw_job_postings.collected_at >=" in cleaning_sql
    assert "raw_job_postings.collected_at <" in cleaning_sql

    evaluation_sql = _sql(repository._latest_evaluation_summary_query())
    assert "row_number() OVER" in evaluation_sql
    assert "evaluation_runs.status = 'succeeded'" in evaluation_sql
