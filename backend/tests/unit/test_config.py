from pathlib import Path
import tomllib

import pytest
from pydantic import SecretStr, ValidationError

from artifex.core.settings import LLM_SCENARIOS, Settings


LLM_ENV_KEYS = (
    "ARTIFEX_LLM_HEALTH_CACHE_TTL_SECONDS",
    "ARTIFEX_LLM_HEALTH_ERROR_CACHE_TTL_SECONDS",
    "ARTIFEX_LLM_CONCURRENCY",
    "ARTIFEX_SKILL_RESOLUTION_LLM_ENABLED",
    "ARTIFEX_SKILL_RESOLUTION_LLM_MAX_PAIRS",
    "ARTIFEX_SKILL_RESOLUTION_LLM_BATCH_SIZE",
    "ARTIFEX_SKILL_RESOLUTION_LLM_CONCURRENCY",
    "ARTIFEX_SKILL_RESOLUTION_LLM_EXACT_THRESHOLD",
    "ARTIFEX_SKILL_RESOLUTION_LLM_CONTEXTS_PER_SKILL",
    "ARTIFEX_SKILL_RESOLUTION_LLM_MAX_PROMPT_CHARS",
    "ARTIFEX_SKILL_RESOLUTION_LLM_MAX_OUTPUT_TOKENS",
    "ARTIFEX_SKILL_RESOLUTION_LLM_MAX_CONTINUATION_PAGES",
)
EXTRACTION_ENV_KEYS = (
    "ARTIFEX_EXTRACTION_TASK_CONCURRENCY",
    "ARTIFEX_IMPORT_WORKER_CONCURRENCY",
    "ARTIFEX_DB_OPERATION_CONCURRENCY",
    "ARTIFEX_EXTRACTION_LEASE_SECONDS",
    "ARTIFEX_IMPORT_WORKER_STALE_AFTER_SECONDS",
    "ARTIFEX_EXTRACTION_LEASE_RENEW_INTERVAL_SECONDS",
)
RESUME_ENV_KEYS = (
    "ARTIFEX_RESUME_WORKER_CONCURRENCY",
)
STATUS_REFRESH_ENV_KEYS = (
    "ARTIFEX_STATUS_REFRESH_POLL_INTERVAL_SECONDS",
    "ARTIFEX_STATUS_REFRESH_LEASE_SECONDS",
    "ARTIFEX_STATUS_REFRESH_LEASE_RENEW_INTERVAL_SECONDS",
    "ARTIFEX_STATUS_FETCH_CONNECT_TIMEOUT_SECONDS",
    "ARTIFEX_STATUS_FETCH_READ_TIMEOUT_SECONDS",
    "ARTIFEX_STATUS_FETCH_TOTAL_TIMEOUT_SECONDS",
    "ARTIFEX_STATUS_FETCH_MAX_REDIRECTS",
    "ARTIFEX_STATUS_FETCH_MAX_RESPONSE_BYTES",
    "ARTIFEX_STATUS_FETCH_DOMAIN_CONCURRENCY",
    "ARTIFEX_STATUS_FETCH_DOMAIN_MINIMUM_INTERVAL_SECONDS",
    "ARTIFEX_STATUS_FETCH_PROXY_URL",
    "ARTIFEX_STATUS_FETCH_ALLOW_LEGACY_TLS",
)
GRAPH_SYNC_ENV_KEYS = (
    "ARTIFEX_GRAPH_SYNC_LEASE_SECONDS",
    "ARTIFEX_GRAPH_SYNC_LEASE_RENEW_INTERVAL_SECONDS",
)
AGENT_ENV_KEYS = (
    "ARTIFEX_AGENT_WORKER_ENABLED",
    "ARTIFEX_AGENT_WORKER_POLL_INTERVAL_SECONDS",
    "ARTIFEX_AGENT_RUN_LEASE_SECONDS",
    "ARTIFEX_AGENT_RUN_LEASE_RENEW_INTERVAL_SECONDS",
    "ARTIFEX_AGENT_RECOVERY_SWEEP_INTERVAL_SECONDS",
    "ARTIFEX_AGENT_RUN_MAX_RECOVERIES",
    "ARTIFEX_AGENT_RETRY_BASE_SECONDS",
    "ARTIFEX_AGENT_RETRY_MAX_SECONDS",
    "ARTIFEX_AGENT_CHECKPOINT_POOL_MIN_SIZE",
    "ARTIFEX_AGENT_CHECKPOINT_POOL_MAX_SIZE",
    "ARTIFEX_AGENT_CHECKPOINT_CONNECT_TIMEOUT_SECONDS",
    "ARTIFEX_AGENT_CHECKPOINT_PROBE_TIMEOUT_SECONDS",
    "ARTIFEX_AGENT_CHECKPOINT_CLOSE_TIMEOUT_SECONDS",
)
OCR_ENV_KEYS = (
    "ARTIFEX_OCR_MAX_NUM_PAGES",
    "ARTIFEX_OCR_MAX_PIXELS_PER_PAGE",
    "ARTIFEX_OCR_DOCUMENT_TIMEOUT_SECONDS",
)
ECOSYSTEM_TREND_ENV_KEYS = (
    "ARTIFEX_ECOSYSTEM_TREND_SCANNER_ENABLED",
    "ARTIFEX_ECOSYSTEM_TREND_SCAN_INTERVAL_HOURS",
    "ARTIFEX_ECOSYSTEM_TREND_SCAN_SOURCES",
    "ARTIFEX_ECOSYSTEM_TREND_SCAN_MAX_ITEMS_PER_REQUEST",
    "ARTIFEX_ECOSYSTEM_TREND_SCAN_SOURCE_CONCURRENCY",
    "ARTIFEX_ECOSYSTEM_TREND_SEMANTIC_REVIEW_ENABLED",
)
POSTGRES_ENV_KEYS = (
    "ARTIFEX_POSTGRES_HOST",
    "ARTIFEX_POSTGRES_PORT",
    "ARTIFEX_POSTGRES_USER",
    "ARTIFEX_POSTGRES_PASSWORD",
    "ARTIFEX_POSTGRES_DB",
    "ARTIFEX_POSTGRES_POOL_SIZE",
    "ARTIFEX_POSTGRES_MAX_OVERFLOW",
    "ARTIFEX_POSTGRES_POOL_TIMEOUT_SECONDS",
    "ARTIFEX_POSTGRES_POOL_RECYCLE_SECONDS",
)
NEO4J_ENV_KEYS = (
    "ARTIFEX_NEO4J_URI",
    "ARTIFEX_NEO4J_USER",
    "ARTIFEX_NEO4J_PASSWORD",
    "ARTIFEX_NEO4J_DB",
)
QDRANT_ENV_KEYS = (
    "ARTIFEX_QDRANT_HOST",
    "ARTIFEX_QDRANT_PORT",
    "ARTIFEX_QDRANT_GRPC_PORT",
    "ARTIFEX_QDRANT_PREFER_GRPC",
    "ARTIFEX_QDRANT_HTTPS",
    "ARTIFEX_QDRANT_API_KEY",
    "ARTIFEX_QDRANT_TIMEOUT_SECONDS",
)
AUTH_ENV_KEYS = (
    "ARTIFEX_AUTH_SESSION_COOKIE_NAME",
    "ARTIFEX_AUTH_CSRF_COOKIE_NAME",
    "ARTIFEX_AUTH_MODE",
    "ARTIFEX_AUTH_DEV_WORKSPACE_ID",
    "ARTIFEX_AUTH_DEV_ORGANIZATION_ID",
    "ARTIFEX_AUTH_SESSION_TTL_SECONDS",
    "ARTIFEX_AUTH_BOOTSTRAP_SESSION_TTL_SECONDS",
    "ARTIFEX_AUTH_BOOTSTRAP_CREDENTIAL_TTL_SECONDS",
    "ARTIFEX_AUTH_INVITATION_TTL_SECONDS",
    "ARTIFEX_AUTH_LOGIN_WINDOW_SECONDS",
    "ARTIFEX_AUTH_LOGIN_ACCOUNT_ATTEMPT_LIMIT",
    "ARTIFEX_AUTH_LOGIN_IP_ATTEMPT_LIMIT",
    "ARTIFEX_AUTH_LOGIN_LOCKOUT_SECONDS",
    "ARTIFEX_AUTH_COOKIE_SECURE",
    "ARTIFEX_AUTH_BOOTSTRAP_CREDENTIALS_PATH",
    "ARTIFEX_AUTH_ENABLED_METHODS",
    "ARTIFEX_FEISHU_APP_ID",
    "ARTIFEX_FEISHU_APP_SECRET",
    "ARTIFEX_FEISHU_REDIRECT_URI",
    "ARTIFEX_DINGTALK_APP_KEY",
    "ARTIFEX_DINGTALK_APP_SECRET",
    "ARTIFEX_DINGTALK_REDIRECT_URI",
    "ARTIFEX_WECHAT_APP_ID",
    "ARTIFEX_WECHAT_APP_SECRET",
    "ARTIFEX_WECHAT_REDIRECT_URI",
    "ARTIFEX_SSO_STATE_TTL_SECONDS",
    "ARTIFEX_SSO_HTTP_TIMEOUT_SECONDS",
    "ARTIFEX_SSO_LOGIN_SUCCESS_REDIRECT_URI",
    "ARTIFEX_SSO_BIND_SUCCESS_REDIRECT_URI",
    "ARTIFEX_SSO_ERROR_REDIRECT_URI",
)


@pytest.fixture(autouse=True)
def clear_auth_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        *AUTH_ENV_KEYS,
        *OCR_ENV_KEYS,
        *STATUS_REFRESH_ENV_KEYS,
        *ECOSYSTEM_TREND_ENV_KEYS,
        *RESUME_ENV_KEYS,
    ):
        monkeypatch.delenv(key, raising=False)


def clear_llm_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in LLM_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def clear_postgres_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in POSTGRES_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def clear_extraction_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in EXTRACTION_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def clear_graph_sync_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in GRAPH_SYNC_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def clear_agent_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in AGENT_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def clear_neo4j_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in NEO4J_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def clear_qdrant_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in QDRANT_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def set_required_postgres_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_postgres_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_POSTGRES_USER", "artifex_user")
    monkeypatch.setenv("ARTIFEX_POSTGRES_PASSWORD", "postgres-secret")
    monkeypatch.setenv("ARTIFEX_POSTGRES_DB", "artifex_db")


def set_required_neo4j_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_NEO4J_USER", "neo4j")
    monkeypatch.setenv("ARTIFEX_NEO4J_PASSWORD", "neo4j-secret")
    monkeypatch.setenv("ARTIFEX_NEO4J_DB", "neo4j")


def test_settings_read_namespaced_llm_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_SKILL_RESOLUTION_LLM_ENABLED", "false")
    monkeypatch.setenv("ARTIFEX_SKILL_RESOLUTION_LLM_MAX_PAIRS", "32")
    monkeypatch.setenv("ARTIFEX_SKILL_RESOLUTION_LLM_BATCH_SIZE", "8")
    monkeypatch.setenv("ARTIFEX_SKILL_RESOLUTION_LLM_CONCURRENCY", "2")
    monkeypatch.setenv("ARTIFEX_SKILL_RESOLUTION_LLM_EXACT_THRESHOLD", "0.97")
    monkeypatch.setenv("ARTIFEX_SKILL_RESOLUTION_LLM_CONTEXTS_PER_SKILL", "3")
    monkeypatch.setenv("ARTIFEX_SKILL_RESOLUTION_LLM_MAX_PROMPT_CHARS", "12000")
    monkeypatch.setenv("ARTIFEX_SKILL_RESOLUTION_LLM_MAX_OUTPUT_TOKENS", "2048")
    monkeypatch.setenv(
        "ARTIFEX_SKILL_RESOLUTION_LLM_MAX_CONTINUATION_PAGES",
        "12",
    )

    settings = Settings(_env_file=None)

    profile = settings.llm_profile("job_extraction")
    assert profile.profile_id == "unit"
    assert profile.provider_id == "test"
    assert profile.base_url == "http://example.invalid/v1"
    assert profile.api_key == SecretStr("unit-test")
    assert profile.model == "unit-test"
    assert profile.timeout_seconds == 60.0
    assert profile.max_retries == 2
    assert profile.temperature == 0.0
    assert settings.skill_resolution_llm_enabled is False
    assert settings.skill_resolution_llm_max_pairs == 32
    assert settings.skill_resolution_llm_batch_size == 8
    assert settings.skill_resolution_llm_concurrency == 2
    assert settings.skill_resolution_llm_exact_threshold == 0.97
    assert settings.skill_resolution_llm_contexts_per_skill == 3
    assert settings.skill_resolution_llm_max_prompt_chars == 12000
    assert settings.skill_resolution_llm_max_output_tokens == 2048
    assert settings.skill_resolution_llm_max_continuation_pages == 12


def test_settings_use_safe_llm_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_llm_environment(monkeypatch)
    clear_extraction_environment(monkeypatch)
    clear_graph_sync_environment(monkeypatch)
    clear_qdrant_environment(monkeypatch)
    monkeypatch.delenv("ARTIFEX_ENV", raising=False)
    monkeypatch.delenv("ARTIFEX_EMBEDDED_WORKERS_ENABLED", raising=False)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    settings = Settings(_env_file=None)

    profile = settings.llm_profile("job_extraction")
    assert profile.timeout_seconds == 60.0
    assert profile.max_retries == 2
    assert profile.temperature == 0.0
    assert profile.thinking_enabled is None
    assert profile.reasoning_effort is None
    assert settings.llm_health_cache_ttl_seconds == 300.0
    assert settings.llm_health_error_cache_ttl_seconds == 30.0
    assert settings.environment == "development"
    assert settings.embedded_workers_enabled is True
    assert settings.auth_mode == "required"
    assert settings.auth_dev_workspace_id == "ws_default"
    assert settings.auth_dev_organization_id == "org_default"
    assert settings.extraction_task_concurrency == 200
    assert settings.import_worker_concurrency == 200
    assert settings.llm_concurrency == 50
    assert settings.llm_trust_env_proxy is True
    assert settings.db_operation_concurrency == 10
    assert settings.import_worker_poll_interval_seconds == 1.0
    assert settings.resume_worker_concurrency == 4
    assert settings.extraction_lease_seconds == 900.0
    assert settings.import_worker_stale_after_seconds == 900.0
    assert settings.extraction_lease_renew_interval_seconds == 60.0
    assert settings.skill_resolution_poll_interval_seconds == 1.0
    assert settings.skill_resolution_event_batch_size == 1000
    assert settings.skill_resolution_max_retries == 10
    assert settings.skill_resolution_retry_base_seconds == 5.0
    assert settings.skill_resolution_retry_max_seconds == 300.0
    assert settings.skill_resolution_llm_enabled is True
    assert settings.skill_resolution_llm_max_pairs == 64
    assert settings.skill_resolution_llm_batch_size == 16
    assert settings.skill_resolution_llm_concurrency == 4
    assert settings.skill_resolution_llm_exact_threshold == 0.95
    assert settings.skill_resolution_llm_contexts_per_skill == 5
    assert settings.skill_resolution_llm_max_prompt_chars == 24000
    assert settings.skill_resolution_llm_max_output_tokens == 4096
    assert settings.skill_resolution_llm_max_continuation_pages == 16
    assert settings.graph_sync_poll_interval_seconds == 1.0
    assert settings.graph_sync_lease_seconds == 300.0
    assert settings.graph_sync_lease_renew_interval_seconds == 60.0
    assert settings.graph_sync_max_retries == 10
    assert settings.graph_sync_retry_base_seconds == 2.0
    assert settings.graph_sync_retry_max_seconds == 300.0
    assert settings.ecosystem_trend_scanner_enabled is False
    assert settings.ecosystem_trend_scan_interval_hours == 24.0
    assert settings.ecosystem_trend_scan_sources == "juejin,csdn,cnblogs,v2ex,homebrew"
    assert settings.ecosystem_trend_homebrew_api_base_url == (
        "https://mirrors.tuna.tsinghua.edu.cn/homebrew-bottles/api"
    )
    assert settings.ecosystem_trend_homebrew_fallback_api_base_urls == (
        "https://mirrors.nju.edu.cn/homebrew-bottles/api,"
        "https://mirrors.aliyun.com/homebrew/homebrew-bottles/api,"
        "https://mirrors.cloud.tencent.com/homebrew-bottles/api"
    )
    assert settings.ecosystem_trend_scan_max_items_per_request == 50
    assert settings.ecosystem_trend_semantic_review_enabled is True
    assert settings.ocr_max_num_pages == 50
    assert settings.ocr_max_pixels_per_page == 25_000_000
    assert settings.ocr_document_timeout_seconds == 180.0
    assert settings.qdrant_host == "localhost"
    assert settings.qdrant_port == 6333
    assert settings.qdrant_grpc_port is None
    assert settings.qdrant_prefer_grpc is False
    assert settings.qdrant_https is False
    assert settings.qdrant_api_key is None
    assert settings.qdrant_timeout_seconds == 10.0
    assert settings.postgres_pool_size == 30
    assert settings.postgres_max_overflow == 10
    assert settings.postgres_pool_timeout_seconds == 30.0
    assert settings.postgres_pool_recycle_seconds == 1800


def test_settings_resolve_all_explicit_llm_scenes() -> None:
    settings = _settings_for_auth()

    for scenario in LLM_SCENARIOS:
        profile = settings.llm_profile(scenario)
        assert profile.profile_id == "unit"
        assert profile.model == "unit-test"


def test_settings_read_ocr_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_llm_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_OCR_MAX_NUM_PAGES", "25")
    monkeypatch.setenv("ARTIFEX_OCR_MAX_PIXELS_PER_PAGE", "12000000")
    monkeypatch.setenv("ARTIFEX_OCR_DOCUMENT_TIMEOUT_SECONDS", "90")

    settings = Settings(_env_file=None)

    assert settings.ocr_max_num_pages == 25
    assert settings.ocr_max_pixels_per_page == 12_000_000
    assert settings.ocr_document_timeout_seconds == 90.0


def test_settings_reject_invalid_ocr_limits() -> None:
    with pytest.raises(ValidationError):
        _settings_for_auth(ocr_max_num_pages=0)
    with pytest.raises(ValidationError):
        _settings_for_auth(ocr_max_pixels_per_page=0)
    with pytest.raises(ValidationError):
        _settings_for_auth(ocr_document_timeout_seconds=0)


def test_settings_read_split_extraction_concurrency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    clear_extraction_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_EXTRACTION_TASK_CONCURRENCY", "200")
    monkeypatch.setenv("ARTIFEX_LLM_CONCURRENCY", "40")
    monkeypatch.setenv("ARTIFEX_DB_OPERATION_CONCURRENCY", "8")
    monkeypatch.setenv("ARTIFEX_RESUME_WORKER_CONCURRENCY", "3")
    monkeypatch.setenv("ARTIFEX_EXTRACTION_LEASE_SECONDS", "600")
    monkeypatch.setenv(
        "ARTIFEX_EXTRACTION_LEASE_RENEW_INTERVAL_SECONDS",
        "45",
    )

    settings = Settings(_env_file=None)

    assert settings.extraction_task_concurrency == 200
    assert settings.llm_concurrency == 40
    assert settings.db_operation_concurrency == 8
    assert settings.resume_worker_concurrency == 3
    assert settings.extraction_lease_seconds == 600
    assert settings.extraction_lease_renew_interval_seconds == 45


def test_settings_reject_resume_worker_concurrency_outside_bound() -> None:
    with pytest.raises(ValidationError):
        _settings_for_auth(resume_worker_concurrency=0)
    with pytest.raises(ValidationError):
        _settings_for_auth(resume_worker_concurrency=33)


def test_settings_accept_legacy_import_worker_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    clear_extraction_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_IMPORT_WORKER_CONCURRENCY", "17")
    monkeypatch.setenv("ARTIFEX_IMPORT_WORKER_STALE_AFTER_SECONDS", "300")

    settings = Settings(_env_file=None)

    assert settings.extraction_task_concurrency == 17
    assert settings.extraction_lease_seconds == 300


def test_settings_read_status_refresh_safety_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_STATUS_REFRESH_POLL_INTERVAL_SECONDS", "7")
    monkeypatch.setenv("ARTIFEX_STATUS_REFRESH_LEASE_SECONDS", "90")
    monkeypatch.setenv(
        "ARTIFEX_STATUS_REFRESH_LEASE_RENEW_INTERVAL_SECONDS",
        "30",
    )
    monkeypatch.setenv("ARTIFEX_STATUS_FETCH_CONNECT_TIMEOUT_SECONDS", "4")
    monkeypatch.setenv("ARTIFEX_STATUS_FETCH_READ_TIMEOUT_SECONDS", "8")
    monkeypatch.setenv("ARTIFEX_STATUS_FETCH_TOTAL_TIMEOUT_SECONDS", "12")
    monkeypatch.setenv("ARTIFEX_STATUS_FETCH_MAX_REDIRECTS", "2")
    monkeypatch.setenv("ARTIFEX_STATUS_FETCH_MAX_RESPONSE_BYTES", "500000")
    monkeypatch.setenv("ARTIFEX_STATUS_FETCH_DOMAIN_CONCURRENCY", "3")
    monkeypatch.setenv(
        "ARTIFEX_STATUS_FETCH_DOMAIN_MINIMUM_INTERVAL_SECONDS",
        "1.5",
    )
    monkeypatch.setenv(
        "ARTIFEX_STATUS_FETCH_PROXY_URL",
        "http://127.0.0.1:7897",
    )
    monkeypatch.setenv("ARTIFEX_STATUS_FETCH_ALLOW_LEGACY_TLS", "true")

    settings = Settings(_env_file=None)

    assert settings.status_refresh_poll_interval_seconds == 7
    assert settings.status_refresh_lease_seconds == 90
    assert settings.status_refresh_lease_renew_interval_seconds == 30
    assert settings.status_fetch_connect_timeout_seconds == 4
    assert settings.status_fetch_read_timeout_seconds == 8
    assert settings.status_fetch_total_timeout_seconds == 12
    assert settings.status_fetch_max_redirects == 2
    assert settings.status_fetch_max_response_bytes == 500_000
    assert settings.status_fetch_domain_concurrency == 3
    assert settings.status_fetch_domain_minimum_interval_seconds == 1.5
    assert settings.status_fetch_proxy_url == SecretStr("http://127.0.0.1:7897")
    assert settings.status_fetch_allow_legacy_tls is True


def test_settings_reject_invalid_status_refresh_limits() -> None:
    with pytest.raises(ValidationError, match="必须小于"):
        _settings_for_auth(
            status_refresh_lease_seconds=30,
            status_refresh_lease_renew_interval_seconds=30,
        )
    with pytest.raises(ValidationError, match="不能小于"):
        _settings_for_auth(
            status_fetch_connect_timeout_seconds=5,
            status_fetch_read_timeout_seconds=10,
            status_fetch_total_timeout_seconds=9,
        )
    with pytest.raises(ValidationError, match="本机回环代理"):
        _settings_for_auth(
            status_fetch_proxy_url="http://proxy.example.com:7897",
        )


def test_settings_reject_lease_renewal_not_shorter_than_lease() -> None:
    with pytest.raises(ValidationError, match="必须小于"):
        Settings(
            _env_file=None,
            neo4j_user="neo4j",
            neo4j_password="neo4j-secret",
            neo4j_db="neo4j",
            postgres_user="artifex",
            postgres_password="postgres-secret",
            postgres_db="artifex",
            extraction_lease_seconds=30,
            extraction_lease_renew_interval_seconds=30,
        )


def test_settings_reject_graph_sync_renewal_not_shorter_than_lease() -> None:
    with pytest.raises(ValidationError, match="graph_sync_lease"):
        Settings(
            _env_file=None,
            neo4j_user="neo4j",
            neo4j_password="neo4j-secret",
            neo4j_db="neo4j",
            postgres_user="artifex",
            postgres_password="postgres-secret",
            postgres_db="artifex",
            graph_sync_lease_seconds=30,
            graph_sync_lease_renew_interval_seconds=30,
        )


def test_settings_reject_evidence_projection_renewal_not_shorter_than_lease() -> None:
    with pytest.raises(ValidationError, match="evidence_projection_lease"):
        Settings(
            _env_file=None,
            neo4j_user="neo4j",
            neo4j_password="neo4j-secret",
            neo4j_db="neo4j",
            postgres_user="artifex",
            postgres_password="postgres-secret",
            postgres_db="artifex",
            evidence_projection_lease_seconds=30,
            evidence_projection_lease_renew_interval_seconds=30,
        )


def test_settings_reject_database_concurrency_above_pool_capacity() -> None:
    with pytest.raises(ValidationError, match="连接池总容量"):
        Settings(
            _env_file=None,
            neo4j_user="neo4j",
            neo4j_password="neo4j-secret",
            neo4j_db="neo4j",
            postgres_user="artifex",
            postgres_password="postgres-secret",
            postgres_db="artifex",
            db_operation_concurrency=16,
            postgres_pool_size=10,
            postgres_max_overflow=5,
        )


def test_settings_require_two_connections_for_resolution_run_lock() -> None:
    with pytest.raises(ValidationError, match="总容量至少为 2"):
        Settings(
            _env_file=None,
            neo4j_user="neo4j",
            neo4j_password="neo4j-secret",
            neo4j_db="neo4j",
            postgres_user="artifex",
            postgres_password="postgres-secret",
            postgres_db="artifex",
            db_operation_concurrency=1,
            postgres_pool_size=1,
            postgres_max_overflow=0,
        )


def test_settings_defaults_fit_the_embedded_worker_pool_budget() -> None:
    settings = _settings_for_auth(environment="development")

    assert settings.embedded_workers_enabled is True
    budget = settings.embedded_worker_db_concurrency()
    assert budget == {
        "db_operation_concurrency": 10,
        "resume_worker_concurrency": 4,
        "role_capability_supplement_fetch_concurrency": 8,
    }
    assert sum(budget.values()) == 22
    assert sum(budget.values()) <= settings.postgres_pool_size == 30
    assert settings.postgres_pool_size + settings.postgres_max_overflow == 40
    # 随附 Compose 示例还会打开生态趋势扫描，同样必须能启动。
    demo_stack = _settings_for_auth(
        environment="development",
        ecosystem_trend_scanner_enabled=True,
    )
    assert demo_stack.embedded_worker_db_concurrency() == budget


def test_settings_reject_embedded_worker_budget_above_pool_capacity() -> None:
    with pytest.raises(ValidationError, match="合计 22") as caught:
        _settings_for_auth(
            embedded_workers_enabled=True,
            db_operation_concurrency=10,
            resume_worker_concurrency=4,
            role_capability_supplement_fetch_concurrency=8,
            postgres_pool_size=10,
            postgres_max_overflow=5,
        )

    message = str(caught.value)
    assert "连接池总容量 15" in message
    assert "postgres_pool_size 10 + postgres_max_overflow 5" in message
    assert (
        "db_operation_concurrency 10 + resume_worker_concurrency 4 + "
        "role_capability_supplement_fetch_concurrency 8"
    ) in message


def test_settings_skip_embedded_worker_budget_when_workers_are_not_embedded() -> None:
    api_only = _settings_for_auth(
        embedded_workers_enabled=False,
        db_operation_concurrency=10,
        resume_worker_concurrency=4,
        role_capability_supplement_fetch_concurrency=8,
        postgres_pool_size=10,
        postgres_max_overflow=5,
    )
    assert api_only.embedded_workers_enabled is False

    without_supplement = _settings_for_auth(
        embedded_workers_enabled=True,
        role_capability_web_supplement_enabled=False,
        db_operation_concurrency=10,
        resume_worker_concurrency=4,
        role_capability_supplement_fetch_concurrency=8,
        postgres_pool_size=10,
        postgres_max_overflow=5,
    )
    assert without_supplement.embedded_worker_db_concurrency() == {
        "db_operation_concurrency": 10,
        "resume_worker_concurrency": 4,
    }


def test_multi_host_deployment_example_fits_the_pool_budget() -> None:
    root = Path(__file__).resolve().parents[3]
    example = (
        root / "deployments" / "docker" / "multi-host" / "app" / ".env.example"
    ).read_text(encoding="utf-8")
    values = dict(
        line.split("=", 1)
        for line in example.splitlines()
        if line and not line.startswith("#") and "=" in line
    )

    settings = _settings_for_auth(
        embedded_workers_enabled=values["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] == "true",
        ecosystem_trend_scanner_enabled=(
            values["ARTIFEX_ECOSYSTEM_TREND_SCANNER_ENABLED"] == "true"
        ),
        db_operation_concurrency=int(values["ARTIFEX_DB_OPERATION_CONCURRENCY"]),
        resume_worker_concurrency=int(values["ARTIFEX_RESUME_WORKER_CONCURRENCY"]),
        postgres_pool_size=int(values["ARTIFEX_POSTGRES_POOL_SIZE"]),
        postgres_max_overflow=int(values["ARTIFEX_POSTGRES_MAX_OVERFLOW"]),
    )

    assert settings.embedded_workers_enabled is True
    assert sum(settings.embedded_worker_db_concurrency().values()) == 16
    assert settings.postgres_pool_size + settings.postgres_max_overflow == 30


def test_settings_require_llm_routing_and_connection_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    clear_postgres_environment(monkeypatch)
    clear_neo4j_environment(monkeypatch)
    clear_qdrant_environment(monkeypatch)
    monkeypatch.delenv("ARTIFEX_LLM_CONFIG_FILE", raising=False)
    for scenario in LLM_SCENARIOS:
        monkeypatch.delenv(
            f"ARTIFEX_LLM_{scenario.upper()}_PROFILE",
            raising=False,
        )

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    missing_fields = {item["loc"][0] for item in error.value.errors()}
    assert {
        "llm_config_file",
        "llm_job_extraction_profile",
        "llm_offline_training_relabel_profile",
        "neo4j_user",
        "neo4j_password",
        "neo4j_db",
        "postgres_user",
        "postgres_password",
        "postgres_db",
    } <= missing_fields


def test_settings_read_runtime_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    clear_agent_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_ENV", "production")
    monkeypatch.setenv("ARTIFEX_EMBEDDED_WORKERS_ENABLED", "false")

    settings = Settings(
        _env_file=None,
    )

    assert settings.environment == "production"
    assert settings.embedded_workers_enabled is False
    assert settings.agent_worker_enabled is False


def test_agent_websearch_defaults_to_duckduckgo_and_is_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    clear_agent_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)

    settings = Settings(
        _env_file=None,
    )

    assert settings.agent_websearch_enabled is True
    assert settings.agent_websearch_provider == "duckduckgo"
    assert settings.agent_websearch_timeout_seconds > 0
    assert settings.agent_websearch_duckduckgo_base_url.startswith("https://")
    assert settings.agent_websearch_fetch_timeout_seconds > 0
    assert settings.agent_websearch_max_response_bytes > 0
    assert settings.agent_websearch_max_redirects >= 0
    assert settings.agent_websearch_cache_ttl_seconds > 0
    assert settings.agent_websearch_cache_max_bytes > 0
    assert settings.agent_websearch_max_concurrent_fetches >= 1
    assert settings.agent_websearch_allow_fake_ip_proxy is False
    assert "198.18.0.0/15" in settings.agent_websearch_fake_ip_cidrs


def test_agent_worker_is_opt_in_and_lease_renewal_is_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    clear_agent_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_AGENT_WORKER_ENABLED", "true")
    monkeypatch.setenv("ARTIFEX_AGENT_RUN_LEASE_SECONDS", "90")
    monkeypatch.setenv(
        "ARTIFEX_AGENT_RUN_LEASE_RENEW_INTERVAL_SECONDS",
        "20",
    )

    settings = Settings(
        _env_file=None,
    )

    assert settings.agent_worker_enabled is True
    assert settings.agent_run_lease_seconds == 90
    assert settings.agent_run_lease_renew_interval_seconds == 20
    assert settings.agent_retry_base_seconds == 2
    assert settings.agent_retry_max_seconds == 60
    assert settings.agent_checkpoint_pool_min_size == 1
    assert settings.agent_checkpoint_pool_max_size == 4

    with pytest.raises(ValidationError, match="必须小于"):
        Settings(
            _env_file=None,
            neo4j_user="neo4j",
            neo4j_password="neo4j-secret",
            neo4j_db="neo4j",
            postgres_user="artifex",
            postgres_password="postgres-secret",
            postgres_db="artifex",
            agent_run_lease_seconds=30,
            agent_run_lease_renew_interval_seconds=30,
        )

    with pytest.raises(ValidationError, match="retry_max"):
        Settings(
            _env_file=None,
            neo4j_user="neo4j",
            neo4j_password="neo4j-secret",
            neo4j_db="neo4j",
            postgres_user="artifex",
            postgres_password="postgres-secret",
            postgres_db="artifex",
            agent_retry_base_seconds=10,
            agent_retry_max_seconds=5,
        )

    with pytest.raises(ValidationError, match="pool_max"):
        Settings(
            _env_file=None,
            neo4j_user="neo4j",
            neo4j_password="neo4j-secret",
            neo4j_db="neo4j",
            postgres_user="artifex",
            postgres_password="postgres-secret",
            postgres_db="artifex",
            agent_checkpoint_pool_min_size=2,
            agent_checkpoint_pool_max_size=1,
        )


def test_settings_disable_embedded_workers_by_default_outside_development(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.delenv("ARTIFEX_EMBEDDED_WORKERS_ENABLED", raising=False)

    production = Settings(
        _env_file=None,
        environment="production",
    )
    dedicated_worker = Settings(
        _env_file=None,
        environment="production",
        embedded_workers_enabled=True,
    )

    assert production.embedded_workers_enabled is False
    assert dedicated_worker.embedded_workers_enabled is True


@pytest.mark.parametrize("environment", ["production", "prod", "test"])
def test_settings_reject_dev_auto_login_outside_development(
    environment: str,
) -> None:
    with pytest.raises(ValidationError, match="仅允许在 development 环境启用"):
        Settings(
            _env_file=None,
            environment=environment,
            auth_mode="dev_auto_login",
            neo4j_user="neo4j",
            neo4j_password="neo4j-secret",
            neo4j_db="neo4j",
            postgres_user="artifex",
            postgres_password="postgres-secret",
            postgres_db="artifex",
        )


def test_settings_default_to_password_only() -> None:
    settings = _settings_for_auth()

    assert [method.value for method in settings.enabled_auth_methods] == ["password"]


def test_settings_parse_all_configured_auth_methods() -> None:
    settings = _settings_for_auth(
        auth_enabled_methods="password,feishu,dingtalk,wechat",
        feishu_app_id="cli_feishu",
        feishu_app_secret="feishu-secret",
        feishu_redirect_uri="https://api.example.com/auth/feishu/callback",
        dingtalk_app_key="ding-app-key",
        dingtalk_app_secret="dingtalk-secret",
        dingtalk_redirect_uri="https://api.example.com/auth/dingtalk/callback",
        wechat_app_id="wx-app-id",
        wechat_app_secret="wechat-secret",
        wechat_redirect_uri="https://api.example.com/auth/wechat/callback",
    )

    assert [method.value for method in settings.enabled_auth_methods] == [
        "password",
        "feishu",
        "dingtalk",
        "wechat",
    ]


def test_settings_reject_unknown_auth_method() -> None:
    with pytest.raises(ValidationError, match="UNKNOWN_AUTH_METHOD"):
        _settings_for_auth(auth_enabled_methods="password,magic")


def test_settings_reject_empty_auth_methods() -> None:
    with pytest.raises(ValidationError, match="NO_AUTH_METHOD_ENABLED"):
        _settings_for_auth(auth_enabled_methods=" , ")


def test_settings_reject_enabled_wechat_without_secret() -> None:
    with pytest.raises(
        ValidationError,
        match="ARTIFEX_WECHAT_APP_SECRET",
    ):
        _settings_for_auth(
            auth_enabled_methods="wechat",
            wechat_app_id="wx-app-id",
            wechat_redirect_uri="https://api.example.com/auth/wechat/callback",
        )


def test_settings_reject_open_or_insecure_redirects() -> None:
    with pytest.raises(ValidationError, match=r"绝对 HTTP\(S\) URL"):
        _settings_for_auth(
            sso_login_success_redirect_uri="//evil.example.com/callback",
        )
    with pytest.raises(ValidationError, match="必须使用 HTTPS"):
        _settings_for_auth(
            environment="production",
            sso_login_success_redirect_uri="http://app.example.com/callback",
        )


def test_settings_require_distinct_session_and_csrf_cookie_names() -> None:
    with pytest.raises(
        ValidationError,
        match="AUTH_METHOD_CONFIGURATION_INVALID",
    ):
        _settings_for_auth(
            auth_session_cookie_name="artifex_auth",
            auth_csrf_cookie_name="artifex_auth",
        )


def test_settings_read_namespaced_postgres_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_POSTGRES_HOST", "db.internal")
    monkeypatch.setenv("ARTIFEX_POSTGRES_PORT", "5433")
    monkeypatch.setenv("ARTIFEX_POSTGRES_USER", "artifex_user")
    monkeypatch.setenv("ARTIFEX_POSTGRES_PASSWORD", "postgres-secret")
    monkeypatch.setenv("ARTIFEX_POSTGRES_DB", "artifex_db")

    settings = Settings(
        _env_file=None,
    )

    assert settings.postgres_host == "db.internal"
    assert settings.postgres_port == 5433
    assert settings.postgres_user == "artifex_user"
    assert settings.postgres_password == SecretStr("postgres-secret")
    assert settings.postgres_db == "artifex_db"


def test_settings_use_safe_postgres_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_postgres_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)

    settings = Settings(
        _env_file=None,
    )

    assert settings.postgres_host == "localhost"
    assert settings.postgres_port == 5432


def test_llm_environment_example_documents_all_settings() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    example = (backend_root / ".env.example").read_text(encoding="utf-8")

    assert "ARTIFEX_ENV=development" in example
    assert "ARTIFEX_AUTH_MODE=required" in example
    assert "ARTIFEX_AUTH_DEV_WORKSPACE_ID=ws_default" in example
    assert "ARTIFEX_AUTH_DEV_ORGANIZATION_ID=org_default" in example
    assert "ARTIFEX_LOG_LEVEL=INFO" in example
    assert "ARTIFEX_LOG_FILE_ENABLED=true" in example
    assert "ARTIFEX_LOG_FILE_PATH=runtime/logs/artifex.log" in example
    assert 'ARTIFEX_LOG_ROTATION="100 MB"' in example
    assert 'ARTIFEX_LOG_RETENTION="30 days"' in example
    assert "ARTIFEX_LOG_COMPRESSION=zip" in example
    assert "ARTIFEX_LOG_ENQUEUE=true" in example
    assert "ARTIFEX_LLM_CONFIG_FILE=" in example
    for scenario in LLM_SCENARIOS:
        env_name = f"ARTIFEX_LLM_{scenario.upper()}_PROFILE="
        assert env_name in example
    assert "ARTIFEX_EXTRACTION_TASK_CONCURRENCY=" in example
    assert "ARTIFEX_RESUME_WORKER_CONCURRENCY=" in example
    assert "ARTIFEX_LLM_CONCURRENCY=" in example
    assert "ARTIFEX_DB_OPERATION_CONCURRENCY=" in example
    assert "ARTIFEX_IMPORT_WORKER_POLL_INTERVAL_SECONDS=" in example
    assert "ARTIFEX_EXTRACTION_LEASE_SECONDS=" in example
    assert "ARTIFEX_EXTRACTION_LEASE_RENEW_INTERVAL_SECONDS=" in example
    for key in STATUS_REFRESH_ENV_KEYS:
        assert f"{key}=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_POLL_INTERVAL_SECONDS=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_EVENT_BATCH_SIZE=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_MAX_RETRIES=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_RETRY_BASE_SECONDS=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_RETRY_MAX_SECONDS=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_LLM_ENABLED=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_LLM_MAX_PAIRS=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_LLM_BATCH_SIZE=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_LLM_CONCURRENCY=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_LLM_EXACT_THRESHOLD=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_LLM_CONTEXTS_PER_SKILL=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_LLM_MAX_PROMPT_CHARS=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_LLM_MAX_OUTPUT_TOKENS=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_LLM_MAX_CONTINUATION_PAGES=" in example
    assert "ARTIFEX_GRAPH_SYNC_POLL_INTERVAL_SECONDS=" in example
    assert "ARTIFEX_GRAPH_SYNC_MAX_RETRIES=" in example
    assert "ARTIFEX_GRAPH_SYNC_RETRY_BASE_SECONDS=" in example
    assert "ARTIFEX_GRAPH_SYNC_RETRY_MAX_SECONDS=" in example


def test_postgres_environment_example_documents_all_settings() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    example = (backend_root / ".env.example").read_text(encoding="utf-8")

    assert "ARTIFEX_POSTGRES_HOST=" in example
    assert "ARTIFEX_POSTGRES_PORT=" in example
    assert "ARTIFEX_POSTGRES_USER=" in example
    assert "ARTIFEX_POSTGRES_PASSWORD=" in example
    assert "ARTIFEX_POSTGRES_DB=" in example
    assert "ARTIFEX_POSTGRES_POOL_SIZE=" in example
    assert "ARTIFEX_POSTGRES_MAX_OVERFLOW=" in example
    assert "ARTIFEX_POSTGRES_POOL_TIMEOUT_SECONDS=" in example
    assert "ARTIFEX_POSTGRES_POOL_RECYCLE_SECONDS=" in example


def test_settings_read_namespaced_qdrant_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_qdrant_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_QDRANT_HOST", "qdrant.internal")
    monkeypatch.setenv("ARTIFEX_QDRANT_PORT", "6334")
    monkeypatch.setenv("ARTIFEX_QDRANT_GRPC_PORT", "6335")
    monkeypatch.setenv("ARTIFEX_QDRANT_PREFER_GRPC", "true")
    monkeypatch.setenv("ARTIFEX_QDRANT_HTTPS", "true")
    monkeypatch.setenv("ARTIFEX_QDRANT_API_KEY", "qdrant-secret")
    monkeypatch.setenv("ARTIFEX_QDRANT_TIMEOUT_SECONDS", "5.5")

    settings = Settings(
        _env_file=None,
    )

    assert settings.qdrant_host == "qdrant.internal"
    assert settings.qdrant_port == 6334
    assert settings.qdrant_grpc_port == 6335
    assert settings.qdrant_prefer_grpc is True
    assert settings.qdrant_https is True
    assert settings.qdrant_api_key == SecretStr("qdrant-secret")
    assert settings.qdrant_timeout_seconds == 5.5


def test_qdrant_environment_example_documents_all_settings() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    example = (backend_root / ".env.example").read_text(encoding="utf-8")

    assert "ARTIFEX_QDRANT_HOST=" in example
    assert "ARTIFEX_QDRANT_PORT=" in example
    assert "ARTIFEX_QDRANT_GRPC_PORT=" in example
    assert "ARTIFEX_QDRANT_PREFER_GRPC=" in example
    assert "ARTIFEX_QDRANT_HTTPS=" in example
    assert "ARTIFEX_QDRANT_API_KEY=" in example
    assert "ARTIFEX_QDRANT_TIMEOUT_SECONDS=" in example


def test_ecosystem_trend_schedule_and_sources_read_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_ECOSYSTEM_TREND_SCANNER_ENABLED", "true")
    monkeypatch.setenv("ARTIFEX_ECOSYSTEM_TREND_SCAN_INTERVAL_HOURS", "6")
    monkeypatch.setenv(
        "ARTIFEX_ECOSYSTEM_TREND_SCAN_SOURCES",
        " GitHub, npm,github ",
    )
    monkeypatch.setenv(
        "ARTIFEX_ECOSYSTEM_TREND_SEMANTIC_REVIEW_ENABLED",
        "false",
    )
    monkeypatch.setenv(
        "ARTIFEX_ECOSYSTEM_TREND_HOMEBREW_API_BASE_URL",
        " https://mirror.example.cn/homebrew/api/ ",
    )
    monkeypatch.setenv(
        "ARTIFEX_ECOSYSTEM_TREND_HOMEBREW_FALLBACK_API_BASE_URLS",
        " https://backup.example.cn/api/,https://backup.example.cn/api ",
    )

    settings = Settings(_env_file=None)

    assert settings.ecosystem_trend_scanner_enabled is True
    assert settings.ecosystem_trend_scan_interval_hours == 6.0
    assert settings.ecosystem_trend_scan_sources == "github,npm"
    assert settings.ecosystem_trend_homebrew_api_base_url == (
        "https://mirror.example.cn/homebrew/api"
    )
    assert settings.ecosystem_trend_homebrew_fallback_api_base_urls == (
        "https://backup.example.cn/api"
    )
    assert settings.ecosystem_trend_semantic_review_enabled is False


def test_ecosystem_trend_interval_and_empty_sources_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, ecosystem_trend_scan_interval_hours=0.1)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ecosystem_trend_scan_sources=" , ")
    for url in (
        "http://mirror.example.cn/api",
        "https://user:secret@mirror.example.cn/api",
        "https://mirror.example.cn/api?token=private",
        "https://mirror.example.cn/api#fragment",
    ):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, ecosystem_trend_homebrew_api_base_url=url)
        with pytest.raises(ValidationError):
            Settings(
                _env_file=None,
                ecosystem_trend_homebrew_fallback_api_base_urls=(
                    f"https://mirror.example.cn/api,{url}"
                ),
            )


def test_ecosystem_trend_environment_example_documents_schedule_and_sources() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    example = (backend_root / ".env.example").read_text(encoding="utf-8")

    assert "ARTIFEX_ECOSYSTEM_TREND_SCAN_INTERVAL_HOURS=" in example
    assert "ARTIFEX_ECOSYSTEM_TREND_SCAN_SOURCES=" in example
    assert "ARTIFEX_ECOSYSTEM_TREND_SCAN_SOURCES=juejin,csdn,cnblogs,v2ex,homebrew" in (
        example
    )
    assert "ARTIFEX_ECOSYSTEM_TREND_HOMEBREW_API_BASE_URL=" in example
    assert "ARTIFEX_ECOSYSTEM_TREND_HOMEBREW_FALLBACK_API_BASE_URLS=" in example
    assert "ARTIFEX_ECOSYSTEM_TREND_SCAN_MAX_ITEMS_PER_REQUEST=50" in example
    assert "ARTIFEX_ECOSYSTEM_TREND_SCAN_INTERVAL_SECONDS=" not in example


def test_ocr_environment_example_documents_all_settings() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    example = (backend_root / ".env.example").read_text(encoding="utf-8")

    assert "ARTIFEX_OCR_MAX_NUM_PAGES=" in example
    assert "ARTIFEX_OCR_MAX_PIXELS_PER_PAGE=" in example
    assert "ARTIFEX_OCR_DOCUMENT_TIMEOUT_SECONDS=" in example


def test_ocr_lock_keeps_onnx_runtime_dependencies() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    lock = tomllib.loads((backend_root / "uv.lock").read_text(encoding="utf-8"))
    package_names = {package["name"] for package in lock["package"]}
    backend_package = next(
        package for package in lock["package"] if package["name"] == "artifex-backend"
    )
    onnxruntime = next(
        package for package in lock["package"] if package["name"] == "onnxruntime"
    )

    assert {"onnxruntime", "pypdfium2", "rapidocr"} <= package_names
    assert onnxruntime["version"] == "1.27.0"
    assert any("cp314" in wheel["url"] for wheel in onnxruntime["wheels"])
    default_dependencies = {
        dependency["name"] for dependency in backend_package["dependencies"]
    }
    local_ml_dependencies = {
        dependency["name"]
        for dependency in backend_package["optional-dependencies"]["local-ml"]
    }
    assert "flagembedding" not in default_dependencies
    assert local_ml_dependencies == {"flagembedding"}
    # OCR remains on ONNX Runtime. Local Torch/FlagEmbedding is retained only
    # in the explicit local-ml extra, while the Docker backend uses remote TEI.
    assert "docling" not in package_names


def _settings_for_auth(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "neo4j_user": "neo4j",
        "neo4j_password": "neo4j-secret",
        "neo4j_db": "neo4j",
        "postgres_user": "artifex",
        "postgres_password": "postgres-secret",
        "postgres_db": "artifex",
    }
    values.update(overrides)
    return Settings(**values)


def test_acceptance_llm_scenes_fall_back_to_production_routes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 评测页真实验收的两个场景不单独配置时沿用生产抽取路由；空串等同于没配置。
    monkeypatch.delenv("ARTIFEX_LLM_ACCEPTANCE_JD_PROFILE", raising=False)
    monkeypatch.setenv("ARTIFEX_LLM_ACCEPTANCE_RESUME_PROFILE", "   ")
    settings = _settings_for_auth()

    assert settings.llm_acceptance_jd_profile is None
    assert settings.llm_acceptance_resume_profile is None
    assert settings.llm_profile("acceptance_jd") == settings.llm_profile("job_extraction")
    assert settings.llm_profile("acceptance_resume") == settings.llm_profile(
        "resume_extraction"
    )
    assert [item.model for item in settings.llm_available_models("acceptance_resume")] == [
        item.model for item in settings.llm_available_models("resume_extraction")
    ]

    routed = _settings_for_auth(llm_acceptance_resume_profile="test/unit-test")
    assert routed.llm_profile("acceptance_resume").profile_id == "test/unit-test"
    assert routed.llm_profile("acceptance_jd").profile_id == "unit"


def test_acceptance_concurrency_is_bounded_at_40() -> None:
    settings = _settings_for_auth(
        evaluation_acceptance_jd_concurrency=40,
        evaluation_acceptance_resume_concurrency=40,
    )

    assert settings.evaluation_acceptance_jd_concurrency == 40
    assert settings.evaluation_acceptance_resume_concurrency == 40
    with pytest.raises(ValidationError):
        _settings_for_auth(evaluation_acceptance_jd_concurrency=41)


def test_blank_resume_acceptance_dataset_falls_back_to_global_package() -> None:
    settings = _settings_for_auth(evaluation_acceptance_resume_dataset_dir="   ")

    assert settings.evaluation_acceptance_resume_dataset_dir is None


def test_settings_support_local_embedding_backend() -> None:
    settings = _settings_for_auth(
        embedding_backend="local",
        embedding_model="BAAI/bge-m3",
        embedding_dimension=1024,
        embedding_local_device="mps",
        embedding_local_batch_size=16,
        embedding_local_files_only=False,
        embedding_local_model_path="/models/bge-m3",
        evidence_qdrant_collection_name="artifex_evidence_local",
        evidence_sparse_rrf_weight=3,
        evidence_dense_rrf_weight=1,
        evidence_sparse_anchor_k=5,
    )

    assert settings.embedding_backend == "local"
    assert settings.embedding_model == "BAAI/bge-m3"
    assert settings.embedding_local_device == "mps"
    assert settings.embedding_local_batch_size == 16
    assert settings.embedding_local_files_only is False
    assert settings.embedding_local_model_path == "/models/bge-m3"
    assert settings.evidence_qdrant_collection_name == "artifex_evidence_local"
    assert settings.evidence_sparse_rrf_weight == 3
    assert settings.evidence_dense_rrf_weight == 1
    assert settings.evidence_sparse_anchor_k == 5

    with pytest.raises(ValidationError):
        _settings_for_auth(embedding_backend="unsupported")
    with pytest.raises(ValidationError):
        _settings_for_auth(evidence_qdrant_collection_name="invalid/name")


def test_settings_support_remote_reranker_provider() -> None:
    settings = _settings_for_auth(
        evidence_rerank_provider="remote",
        evidence_rerank_base_url="http://reranker:80",
        evidence_rerank_api_key="reranker-secret",
        evidence_rerank_protocol="siliconflow",
    )

    assert settings.evidence_rerank_provider == "remote"
    assert settings.evidence_rerank_protocol == "siliconflow"
    assert settings.evidence_rerank_base_url == "http://reranker:80"
    assert settings.evidence_rerank_api_key is not None
    assert settings.evidence_rerank_api_key.get_secret_value() == "reranker-secret"

    with pytest.raises(ValidationError):
        _settings_for_auth(evidence_rerank_provider="unsupported")
    with pytest.raises(ValidationError):
        _settings_for_auth(evidence_rerank_protocol="unsupported")


def test_retrieval_corpora_require_distinct_qdrant_collections() -> None:
    settings = _settings_for_auth()

    assert len(
        {
            settings.evidence_qdrant_collection_name,
            settings.job_qdrant_collection_name,
            settings.skill_qdrant_collection_name,
            settings.ecosystem_qdrant_collection_name,
        }
    ) == 4
    assert settings.job_semantic_search_mode == "active"
    assert settings.skill_resolution_semantic_mode == "shadow"
    assert settings.matching_semantic_retrieval_mode == "shadow"

    with pytest.raises(ValidationError, match="collections must be distinct"):
        _settings_for_auth(
            job_qdrant_collection_name="shared_catalog",
            skill_qdrant_collection_name="shared_catalog",
        )
