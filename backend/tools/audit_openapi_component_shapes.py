"""Verify shared backend OpenAPI components have one runtime/static shape."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_contracts.py::test_shared_openapi_component_shapes_match_runtime",
    "tests/unit/test_contracts.py::test_required_field_examples_match_runtime_models",
    "tests/unit/test_contracts.py::test_extraction_mutation_rejects_missing_contract_fields",
    "tests/unit/test_agent_stream.py",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("openapi_component_shapes", CHECKS))
