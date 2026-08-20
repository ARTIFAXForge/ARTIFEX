"""Verify graph runtime models, examples, routes, and persistence constraints."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_contracts.py::test_static_openapi_matches_runtime_graph_operations",
    "tests/unit/test_contracts.py::test_graph_fixture_matches_shared_data_schema",
    "tests/unit/test_contracts.py::test_graph_examples_match_runtime_models",
    "tests/unit/test_graph_service.py::test_snapshot_create_request_rejects_obsolete_filter_shape",
    "tests/unit/test_graph_service.py::test_graph_routes_publish_typed_success_responses",
    "tests/unit/test_graph_service.py::test_graph_snapshot_model_matches_persisted_constraints",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("graph_contract", CHECKS))
