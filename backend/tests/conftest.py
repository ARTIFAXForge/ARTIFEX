import os
from pathlib import Path

import pytest


_REQUIRED_TEST_SETTINGS = {
    "ARTIFEX_ENV": "development",
    "ARTIFEX_LLM_CONFIG_FILE": str(Path(__file__).parent / "fixtures" / "llm.json"),
    "ARTIFEX_LLM_JOB_EXTRACTION_PROFILE": "unit",
    "ARTIFEX_LLM_JOB_FIELD_RELABEL_PROFILE": "unit",
    "ARTIFEX_LLM_JOB_QUALITY_PROFILE": "unit",
    "ARTIFEX_LLM_RESUME_EXTRACTION_PROFILE": "unit",
    "ARTIFEX_LLM_SKILL_PAIR_REVIEW_PROFILE": "unit",
    "ARTIFEX_LLM_AGENT_PLANNER_PROFILE": "unit",
    "ARTIFEX_LLM_SOURCE_PROFILE_PROFILE": "unit",
    "ARTIFEX_LLM_JOB_STATUS_PROFILE": "unit",
    "ARTIFEX_LLM_EVOLUTION_CONTEXT_PROFILE": "unit",
    "ARTIFEX_LLM_AGENT_EVAL_JUDGE_PROFILE": "unit",
    "ARTIFEX_LLM_OFFLINE_SKILL_EVALUATION_PROFILE": "unit",
    "ARTIFEX_LLM_OFFLINE_TRAINING_RELABEL_PROFILE": "unit",
    "ARTIFEX_LLM_ACCEPTANCE_JD_PROFILE": "unit",
    "ARTIFEX_LLM_ACCEPTANCE_RESUME_PROFILE": "unit",
    "ARTIFEX_NEO4J_USER": "unit_test",
    "ARTIFEX_NEO4J_PASSWORD": "unit-test",
    "ARTIFEX_NEO4J_DB": "unit_test",
    "ARTIFEX_POSTGRES_USER": "unit_test",
    "ARTIFEX_POSTGRES_PASSWORD": "unit-test",
    "ARTIFEX_POSTGRES_DB": "unit_test",
}
_AUTH_TEST_SETTINGS = {
    "ARTIFEX_AUTH_MODE": "required",
    "ARTIFEX_AUTH_DEV_WORKSPACE_ID": "ws_default",
    "ARTIFEX_AUTH_DEV_ORGANIZATION_ID": "org_default",
    "ARTIFEX_AUTH_ENABLED_METHODS": "password",
}
_POSTGRES_TEST_SETTINGS = {
    "ARTIFEX_POSTGRES_USER",
    "ARTIFEX_POSTGRES_PASSWORD",
    "ARTIFEX_POSTGRES_DB",
}


# Importing artifex.main configures logging at collection time. Keep test runs
# from writing application logs into the repository runtime directory.
os.environ["ARTIFEX_LOG_FILE_ENABLED"] = "false"


@pytest.fixture(autouse=True)
def provide_required_test_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests independent from the developer's git-ignored .env file."""
    preserve_postgres = os.environ.get("ARTIFEX_RUN_POSTGRES_INTEGRATION") == "1"
    for name, value in _REQUIRED_TEST_SETTINGS.items():
        if preserve_postgres and name in _POSTGRES_TEST_SETTINGS and name in os.environ:
            continue
        monkeypatch.setenv(name, value)
    for name, value in _AUTH_TEST_SETTINGS.items():
        monkeypatch.setenv(name, value)
