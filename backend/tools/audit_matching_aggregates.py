"""Verify recommendation and learning-path parent aggregates and budgets."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_migrations.py::test_recommendation_aggregate_migration_backfills_children_and_is_reversible",
    "tests/unit/test_recommendation_service.py::test_create_recommendation_persists_aggregate_when_items_are_empty",
    "tests/unit/test_recommendation_service.py::test_create_artifact_rejects_target_job_mismatch",
    "tests/unit/test_recommendation_service.py::test_create_learning_path_persists_requested_budget",
    "tests/unit/test_recommendation_service.py::test_learning_path_budget_allocation_is_positive_and_exact",
    "tests/unit/test_recommendation_service.py::test_get_recommendation_returns_persisted_empty_aggregate",
    "tests/unit/test_recommendation_service.py::test_get_learning_path_uses_persisted_aggregate_budget",
    "tests/unit/test_recommendation_service.py::test_matching_artifact_models_include_parent_foreign_keys",
    "tests/unit/test_recommendation_service.py::test_create_artifact_endpoint_maps_target_job_mismatch_to_conflict",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("matching_aggregates", CHECKS))
