"""Verify the Job detail route, static contract, and example share one shape."""

from _audit_regressions import run_regression_audit


CHECKS = (
    "tests/unit/test_contracts.py::test_job_detail_component_matches_runtime_contract",
    "tests/unit/test_contracts.py::test_job_detail_example_matches_runtime_response_model",
    "tests/unit/test_contracts.py::test_new_examples_match_openapi_schema[JobDetailResponse-job-detail.json]",
    "tests/unit/test_contracts.py::test_api_example_data_matches_data_schema[job-job.schema.json-job-detail.json-value_path0-False]",
    "tests/unit/test_job_service.py::test_get_job_endpoint_returns_complete_detail",
)


if __name__ == "__main__":
    raise SystemExit(run_regression_audit("job_detail_contract", CHECKS))
