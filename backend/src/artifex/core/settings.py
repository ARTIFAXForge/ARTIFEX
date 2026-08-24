from pathlib import Path
from typing import Literal
import ipaddress
from urllib.parse import urlsplit

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from artifex.core.auth_error_codes import AuthErrorCode
from artifex.core.auth_methods import AuthMethod, parse_auth_methods
from artifex.core.reasoning import ReasoningEffort


_SETTINGS_CONFIG = SettingsConfigDict(
    env_prefix="ARTIFEX_",
    env_file=".env",
    env_file_encoding="utf-8",
    extra="ignore",
    populate_by_name=True,
)

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
AuthMode = Literal["required", "dev_auto_login"]
LogCompression = Literal[
    "gz",
    "bz2",
    "xz",
    "lzma",
    "tar",
    "tar.gz",
    "tar.bz2",
    "tar.xz",
    "zip",
]
LLMProfileName = Literal["default", "job", "resume", "agent", "evolution"]


class LLMProfileSettings(BaseModel):
    """Resolved settings for one business LLM profile.

    ``Settings`` keeps the legacy ``llm_*`` fields as a compatibility fallback,
    while role-specific environment variables override them per profile.
    """

    model_config = ConfigDict(frozen=True)

    base_url: str
    api_key: SecretStr
    model: str
    timeout_seconds: float = Field(gt=0)
    max_retries: int = Field(ge=0)
    temperature: float
    thinking_enabled: bool | None = None
    reasoning_effort: ReasoningEffort | None = None


class LoggingSettings(BaseSettings):
    """Logging configuration loaded before the dependency container starts."""

    model_config = _SETTINGS_CONFIG

    log_level: LogLevel = "INFO"
    log_file_enabled: bool = True
    log_file_path: Path = Path("runtime/logs/artifex.log")
    log_rotation: str = Field(default="100 MB", min_length=1)
    log_retention: str = Field(default="30 days", min_length=1)
    log_compression: LogCompression = "zip"
    log_enqueue: bool = True


class Settings(BaseSettings):
    model_config = _SETTINGS_CONFIG

    environment: str = Field(
        default="development",
        validation_alias="ARTIFEX_ENV",
    )
    embedded_workers_enabled: bool | None = None
    agent_worker_enabled: bool = False

    llm_base_url: str
    llm_api_key: SecretStr
    llm_model: str
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    llm_temperature: float = 0.0
    llm_thinking_enabled: bool | None = None
    llm_reasoning_effort: ReasoningEffort | None = None
    # Role-specific overrides.  When omitted, the legacy llm_* value is used
    # so existing deployments can migrate one role at a time.
    job_llm_base_url: str | None = None
    job_llm_api_key: SecretStr | None = None
    job_llm_model: str | None = None
    job_llm_timeout_seconds: float | None = Field(default=None, gt=0)
    job_llm_max_retries: int | None = Field(default=None, ge=0)
    job_llm_temperature: float | None = None
    job_llm_thinking_enabled: bool | None = None
    job_llm_reasoning_effort: ReasoningEffort | None = None
    resume_llm_base_url: str | None = None
    resume_llm_api_key: SecretStr | None = None
    resume_llm_model: str | None = None
    resume_llm_timeout_seconds: float | None = Field(default=None, gt=0)
    resume_llm_max_retries: int | None = Field(default=None, ge=0)
    resume_llm_temperature: float | None = None
    resume_llm_thinking_enabled: bool | None = None
    resume_llm_reasoning_effort: ReasoningEffort | None = None
    agent_llm_base_url: str | None = None
    agent_llm_api_key: SecretStr | None = None
    agent_llm_model: str | None = None
    agent_llm_timeout_seconds: float | None = Field(default=None, gt=0)
    agent_llm_max_retries: int | None = Field(default=None, ge=0)
    agent_llm_temperature: float | None = None
    agent_llm_thinking_enabled: bool | None = None
    agent_llm_reasoning_effort: ReasoningEffort | None = None
    # Capability evolution uses a dedicated profile so event annotation can
    # never silently change the existing JD/Skill extraction model.
    evolution_llm_base_url: str | None = "https://openrouter.ai/api/v1"
    evolution_llm_api_key: SecretStr | None = None
    evolution_llm_model: str | None = "stealth/ox-alpha"
    evolution_llm_timeout_seconds: float | None = Field(default=90.0, gt=0)
    evolution_llm_max_retries: int | None = Field(default=2, ge=0)
    evolution_llm_temperature: float | None = 0.0
    evolution_llm_thinking_enabled: bool | None = None
    evolution_llm_reasoning_effort: ReasoningEffort | None = ReasoningEffort.LOW
    llm_health_cache_ttl_seconds: float = Field(default=300.0, gt=0)
    llm_health_error_cache_ttl_seconds: float = Field(default=30.0, gt=0)
    extraction_task_concurrency: int = Field(
        default=200,
        ge=1,
        validation_alias=AliasChoices(
            "ARTIFEX_EXTRACTION_TASK_CONCURRENCY",
            "ARTIFEX_IMPORT_WORKER_CONCURRENCY",
        ),
    )
    llm_concurrency: int = Field(default=50, ge=1)
    db_operation_concurrency: int = Field(default=10, ge=1)
    import_worker_poll_interval_seconds: float = Field(default=1.0, gt=0)
    extraction_lease_seconds: float = Field(
        default=900.0,
        gt=0,
        validation_alias=AliasChoices(
            "ARTIFEX_EXTRACTION_LEASE_SECONDS",
            "ARTIFEX_IMPORT_WORKER_STALE_AFTER_SECONDS",
        ),
    )
    extraction_lease_renew_interval_seconds: float = Field(default=60.0, gt=0)
    job_quality_lexical_threshold: float = Field(default=0.82, gt=0, le=1)
    job_quality_embedding_batch_size: int = Field(default=64, ge=1, le=256)
    job_quality_embedding_top_k: int = Field(default=30, ge=1, le=100)
    status_refresh_poll_interval_seconds: float = Field(default=5.0, gt=0)
    status_refresh_lease_seconds: float = Field(default=60.0, gt=0)
    status_refresh_lease_renew_interval_seconds: float = Field(default=20.0, gt=0)
    status_fetch_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    status_fetch_read_timeout_seconds: float = Field(default=10.0, gt=0)
    status_fetch_total_timeout_seconds: float = Field(default=15.0, gt=0)
    status_fetch_max_redirects: int = Field(default=3, ge=0, le=10)
    status_fetch_max_response_bytes: int = Field(
        default=1_000_000,
        ge=1024,
        le=10_000_000,
    )
    status_fetch_domain_concurrency: int = Field(default=2, ge=1, le=20)
    status_fetch_domain_minimum_interval_seconds: float = Field(
        default=1.0,
        ge=0,
        le=60,
    )
    status_fetch_proxy_url: SecretStr | None = None
    status_fetch_allow_legacy_tls: bool = False
    source_discovery_poll_interval_seconds: float = Field(default=2.0, gt=0)
    source_discovery_lease_seconds: float = Field(default=120.0, gt=0)
    source_discovery_lease_renew_interval_seconds: float = Field(
        default=30.0,
        gt=0,
    )
    source_discovery_max_candidate_attempts: int = Field(default=5, ge=1, le=20)
    source_discovery_retry_base_seconds: float = Field(default=30.0, gt=0)
    source_discovery_import_check_seconds: float = Field(default=5.0, gt=0)
    source_discovery_schedule_batch_size: int = Field(default=20, ge=1, le=200)
    role_capability_web_supplement_enabled: bool = True
    role_capability_supplement_poll_interval_seconds: float = Field(default=2.0, gt=0)
    role_capability_supplement_lease_seconds: float = Field(default=180.0, gt=0)
    role_capability_supplement_lease_renew_interval_seconds: float = Field(
        default=30.0, gt=0
    )
    role_capability_supplement_import_check_seconds: float = Field(default=5.0, gt=0)
    role_capability_supplement_import_retry_base_seconds: float = Field(
        default=60.0, gt=0
    )
    role_capability_supplement_import_max_retries: int = Field(default=3, ge=0, le=10)
    role_capability_supplement_retry_base_seconds: float = Field(default=30.0, gt=0)
    role_capability_supplement_max_attempts: int = Field(default=3, ge=1, le=10)
    role_capability_supplement_queries_per_window: int = Field(default=3, ge=1, le=3)
    role_capability_supplement_results_per_query: int = Field(default=10, ge=1, le=10)
    role_capability_supplement_search_concurrency: int = Field(default=3, ge=1, le=6)
    role_capability_supplement_max_crawls_per_run: int = Field(default=60, ge=1, le=60)
    role_capability_supplement_max_corpus_replays_per_run: int = Field(
        default=60, ge=0, le=60
    )
    role_capability_supplement_max_crawl4ai_fallbacks: int = Field(
        default=6, ge=0, le=20
    )
    role_capability_supplement_fetch_concurrency: int = Field(default=8, ge=1, le=16)
    role_capability_supplement_minimum_text_chars: int = Field(
        default=300, ge=100, le=5000
    )
    role_capability_supplement_title_match_min: float = Field(default=0.55, ge=0, le=1)
    skill_resolution_poll_interval_seconds: float = Field(default=1.0, gt=0)
    skill_resolution_event_batch_size: int = Field(
        default=1000,
        ge=1,
        le=10000,
    )
    skill_resolution_max_retries: int = Field(default=10, ge=1)
    skill_resolution_retry_base_seconds: float = Field(default=5.0, gt=0)
    skill_resolution_retry_max_seconds: float = Field(default=300.0, gt=0)
    skill_resolution_llm_enabled: bool = True
    skill_resolution_llm_max_pairs: int = Field(default=64, ge=1, le=256)
    skill_resolution_llm_batch_size: int = Field(default=16, ge=1, le=32)
    skill_resolution_llm_concurrency: int = Field(default=4, ge=1, le=16)
    skill_resolution_llm_exact_threshold: float = Field(
        default=0.95,
        ge=0.5,
        le=1.0,
    )
    skill_resolution_llm_contexts_per_skill: int = Field(
        default=5,
        ge=1,
        le=10,
    )
    skill_resolution_llm_max_prompt_chars: int = Field(
        default=24000,
        ge=4000,
        le=100000,
    )
    skill_resolution_llm_max_output_tokens: int = Field(
        default=4096,
        ge=512,
        le=16384,
    )
    skill_resolution_llm_max_continuation_pages: int = Field(
        default=16,
        ge=1,
        le=256,
    )
    graph_sync_poll_interval_seconds: float = Field(default=1.0, gt=0)
    graph_sync_lease_seconds: float = Field(default=300.0, gt=0)
    graph_sync_lease_renew_interval_seconds: float = Field(default=60.0, gt=0)
    graph_sync_max_retries: int = Field(default=10, ge=1)
    graph_sync_retry_base_seconds: float = Field(default=2.0, gt=0)
    graph_sync_retry_max_seconds: float = Field(default=300.0, gt=0)
    graph_projection_poll_interval_seconds: float = Field(default=3.0, gt=0)
    graph_projection_batch_size: int = Field(default=200, ge=1, le=1000)
    resume_storage_path: Path = Path("runtime/resumes")
    resume_max_file_size_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    resume_worker_poll_interval_seconds: float = Field(default=1.0, gt=0)
    resume_parse_lease_seconds: float = Field(default=300.0, gt=0)
    agent_worker_poll_interval_seconds: float = Field(default=1.0, gt=0)
    agent_run_lease_seconds: float = Field(default=120.0, gt=0)
    agent_run_lease_renew_interval_seconds: float = Field(default=30.0, gt=0)
    agent_recovery_sweep_interval_seconds: float = Field(default=15.0, gt=0)
    agent_run_max_recoveries: int = Field(default=10, ge=1, le=100)
    agent_retry_base_seconds: float = Field(default=2.0, gt=0)
    agent_retry_max_seconds: float = Field(default=60.0, gt=0)
    agent_checkpoint_pool_min_size: int = Field(default=1, ge=1)
    agent_checkpoint_pool_max_size: int = Field(default=4, ge=1)
    agent_checkpoint_connect_timeout_seconds: float = Field(default=30.0, gt=0)
    agent_checkpoint_probe_timeout_seconds: float = Field(default=5.0, gt=0)
    agent_checkpoint_close_timeout_seconds: float = Field(default=5.0, gt=0)
    # Shared WebSearchService / Agent Tool data-source configuration. Default
    # offline keeps tests and local runs reproducible. OpenRouter reuses the
    # evolution LLM profile and returns URL citations from its server-side tool.
    agent_websearch_enabled: bool = True
    agent_websearch_provider: Literal["offline", "duckduckgo", "openrouter"] = "offline"
    agent_websearch_timeout_seconds: float = Field(default=8.0, gt=0, le=30)
    agent_websearch_duckduckgo_base_url: str = Field(
        default="https://html.duckduckgo.com/",
        min_length=1,
    )
    agent_websearch_openrouter_engine: Literal[
        "auto", "exa", "firecrawl", "parallel", "perplexity"
    ] = "exa"
    agent_websearch_fetch_timeout_seconds: float = Field(
        default=20.0,
        gt=0,
        le=60,
    )
    agent_websearch_max_response_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=64 * 1024,
        le=50 * 1024 * 1024,
    )
    agent_websearch_max_redirects: int = Field(default=5, ge=0, le=10)
    agent_websearch_cache_ttl_seconds: float = Field(
        default=15 * 60,
        ge=0,
        le=60 * 60,
    )
    agent_websearch_cache_max_bytes: int = Field(
        default=50 * 1024 * 1024,
        ge=0,
        le=250 * 1024 * 1024,
    )
    agent_websearch_max_concurrent_fetches: int = Field(
        default=8,
        ge=1,
        le=32,
    )
    agent_websearch_allow_fake_ip_proxy: bool = False
    agent_websearch_fake_ip_cidrs: str = Field(
        default="198.18.0.0/15,fdfe:dcba:9876::/48",
        min_length=1,
    )
    ocr_max_num_pages: int = Field(default=50, ge=1, le=1000)
    ocr_max_pixels_per_page: int = Field(
        default=25_000_000,
        ge=1,
        le=100_000_000,
    )
    ocr_document_timeout_seconds: float = Field(
        default=180.0,
        gt=0,
        le=1800,
    )

    auth_session_cookie_name: str = Field(
        default="artifex_session",
        min_length=1,
    )
    auth_csrf_cookie_name: str = Field(
        default="artifex_csrf",
        min_length=1,
    )
    auth_mode: AuthMode = "required"
    auth_dev_workspace_id: str = Field(default="ws_default", min_length=1)
    auth_dev_organization_id: str = Field(default="org_default", min_length=1)
    auth_session_ttl_seconds: int = Field(default=12 * 60 * 60, ge=300)
    auth_bootstrap_session_ttl_seconds: int = Field(default=15 * 60, ge=300)
    auth_bootstrap_credential_ttl_seconds: int = Field(default=2 * 60 * 60, ge=300)
    auth_invitation_ttl_seconds: int = Field(default=7 * 24 * 60 * 60, ge=300)
    auth_login_window_seconds: int = Field(default=5 * 60, ge=1)
    auth_login_account_attempt_limit: int = Field(default=5, ge=1)
    auth_login_ip_attempt_limit: int = Field(default=30, ge=1)
    auth_login_lockout_seconds: int = Field(default=15 * 60, ge=1)
    auth_cookie_secure: bool | None = None
    auth_bootstrap_credentials_path: Path = Path(
        "runtime/bootstrap/owner-credentials.json"
    )
    auth_enabled_methods: str = "password"

    feishu_app_id: str | None = None
    feishu_app_secret: SecretStr | None = None
    feishu_redirect_uri: str | None = None
    dingtalk_app_key: str | None = None
    dingtalk_app_secret: SecretStr | None = None
    dingtalk_redirect_uri: str | None = None
    wechat_app_id: str | None = None
    wechat_app_secret: SecretStr | None = None
    wechat_redirect_uri: str | None = None
    sso_state_ttl_seconds: int = Field(default=600, ge=60, le=1800)
    sso_http_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    sso_login_success_redirect_uri: str | None = None
    sso_bind_success_redirect_uri: str | None = None
    sso_error_redirect_uri: str | None = None

    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str
    neo4j_password: SecretStr
    neo4j_db: str

    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_grpc_port: int | None = None
    qdrant_prefer_grpc: bool = False
    qdrant_https: bool = False
    qdrant_api_key: SecretStr | None = None
    qdrant_timeout_seconds: float = Field(default=10.0, gt=0)

    # OpenAI-compatible embedding service (for example SiliconFlow/Qwen).
    embedding_enabled: bool = False
    embedding_base_url: str = "https://api.siliconflow.cn/v1"
    embedding_api_key: SecretStr | None = None
    embedding_model: str = "Qwen/Qwen3-Embedding-0.6B"
    embedding_dimension: int = Field(default=1024, ge=1)
    embedding_timeout_seconds: float = Field(default=30.0, gt=0)

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str
    postgres_pool_size: int = Field(default=10, ge=1)
    postgres_max_overflow: int = Field(default=5, ge=0)
    postgres_pool_timeout_seconds: float = Field(default=30.0, gt=0)
    postgres_pool_recycle_seconds: int = Field(default=1800, ge=1)

    @model_validator(mode="before")
    @classmethod
    def populate_legacy_llm_fallback(cls, value: object) -> object:
        """Allow a role-only configuration while preserving old validation.

        The legacy fields remain required at the model boundary for backward
        compatibility.  If a deployment provides only the new role-specific
        variables, the JD profile seeds those legacy fields before Pydantic
        validates them; every role still resolves its own explicit overrides.
        """
        if not isinstance(value, dict):
            return value
        values = dict(value)
        for legacy_field, role_suffix in (
            ("llm_base_url", "base_url"),
            ("llm_api_key", "api_key"),
            ("llm_model", "model"),
        ):
            if _has_configured_value(values.get(legacy_field)):
                continue
            for profile in ("job", "resume", "agent"):
                candidate = values.get(f"{profile}_llm_{role_suffix}")
                if _has_configured_value(candidate):
                    values[legacy_field] = candidate
                    break
        return values

    @field_validator(
        "feishu_app_id",
        "feishu_app_secret",
        "feishu_redirect_uri",
        "dingtalk_app_key",
        "dingtalk_app_secret",
        "dingtalk_redirect_uri",
        "wechat_app_id",
        "wechat_app_secret",
        "wechat_redirect_uri",
        "sso_login_success_redirect_uri",
        "sso_bind_success_redirect_uri",
        "sso_error_redirect_uri",
        mode="before",
    )
    @classmethod
    def empty_sso_setting_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("status_fetch_proxy_url", mode="before")
    @classmethod
    def empty_status_fetch_proxy_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def validate_runtime_limits(self) -> "Settings":
        if (
            self.extraction_lease_renew_interval_seconds
            >= self.extraction_lease_seconds
        ):
            raise ValueError(
                "extraction_lease_renew_interval_seconds 必须小于 "
                "extraction_lease_seconds"
            )
        if (
            self.graph_sync_lease_renew_interval_seconds
            >= self.graph_sync_lease_seconds
        ):
            raise ValueError(
                "graph_sync_lease_renew_interval_seconds 必须小于 "
                "graph_sync_lease_seconds"
            )
        if (
            self.status_refresh_lease_renew_interval_seconds
            >= self.status_refresh_lease_seconds
        ):
            raise ValueError(
                "status_refresh_lease_renew_interval_seconds 必须小于 "
                "status_refresh_lease_seconds"
            )
        if (
            self.source_discovery_lease_renew_interval_seconds
            >= self.source_discovery_lease_seconds
        ):
            raise ValueError(
                "source_discovery_lease_renew_interval_seconds 必须小于 "
                "source_discovery_lease_seconds"
            )
        if (
            self.role_capability_supplement_lease_renew_interval_seconds
            >= self.role_capability_supplement_lease_seconds
        ):
            raise ValueError(
                "role_capability_supplement_lease_renew_interval_seconds 必须小于 "
                "role_capability_supplement_lease_seconds"
            )
        if self.status_fetch_total_timeout_seconds < max(
            self.status_fetch_connect_timeout_seconds,
            self.status_fetch_read_timeout_seconds,
        ):
            raise ValueError(
                "status_fetch_total_timeout_seconds 不能小于连接或读取超时"
            )
        if self.status_fetch_proxy_url is not None:
            _validate_status_fetch_proxy_url(
                self.status_fetch_proxy_url.get_secret_value()
            )
        if self.agent_run_lease_renew_interval_seconds >= self.agent_run_lease_seconds:
            raise ValueError(
                "agent_run_lease_renew_interval_seconds 必须小于 "
                "agent_run_lease_seconds"
            )
        if self.agent_retry_max_seconds < self.agent_retry_base_seconds:
            raise ValueError(
                "agent_retry_max_seconds 必须大于等于 agent_retry_base_seconds"
            )
        if self.agent_checkpoint_pool_max_size < self.agent_checkpoint_pool_min_size:
            raise ValueError(
                "agent_checkpoint_pool_max_size 必须大于等于 "
                "agent_checkpoint_pool_min_size"
            )
        pool_capacity = self.postgres_pool_size + self.postgres_max_overflow
        if pool_capacity < 2:
            raise ValueError(
                "PostgreSQL 连接池总容量至少为 2，以便技能解析锁与短事务并行"
            )
        if self.db_operation_concurrency > pool_capacity:
            raise ValueError(
                "db_operation_concurrency 不能大于 PostgreSQL 连接池总容量"
            )
        normalized_environment = self.environment.lower()
        production = normalized_environment in {"production", "prod"}
        if self.auth_session_cookie_name == self.auth_csrf_cookie_name:
            raise ValueError(
                f"{AuthErrorCode.AUTH_METHOD_CONFIGURATION_INVALID.value}: "
                "会话 Cookie 与 CSRF Cookie 名称不能相同"
            )
        enabled_methods = parse_auth_methods(self.auth_enabled_methods)
        required_sso_settings = {
            AuthMethod.FEISHU: (
                ("ARTIFEX_FEISHU_APP_ID", self.feishu_app_id),
                ("ARTIFEX_FEISHU_APP_SECRET", self.feishu_app_secret),
                ("ARTIFEX_FEISHU_REDIRECT_URI", self.feishu_redirect_uri),
            ),
            AuthMethod.DINGTALK: (
                ("ARTIFEX_DINGTALK_APP_KEY", self.dingtalk_app_key),
                ("ARTIFEX_DINGTALK_APP_SECRET", self.dingtalk_app_secret),
                ("ARTIFEX_DINGTALK_REDIRECT_URI", self.dingtalk_redirect_uri),
            ),
            AuthMethod.WECHAT: (
                ("ARTIFEX_WECHAT_APP_ID", self.wechat_app_id),
                ("ARTIFEX_WECHAT_APP_SECRET", self.wechat_app_secret),
                ("ARTIFEX_WECHAT_REDIRECT_URI", self.wechat_redirect_uri),
            ),
        }
        for method in enabled_methods:
            if method is AuthMethod.PASSWORD:
                continue
            missing = [
                name
                for name, value in required_sso_settings[method]
                if not _has_configured_value(value)
            ]
            if missing:
                raise ValueError(
                    f"{AuthErrorCode.AUTH_METHOD_CONFIGURATION_INVALID.value}: "
                    f"{method.value} 缺少配置: {', '.join(missing)}"
                )
        redirect_settings = {
            "ARTIFEX_FEISHU_REDIRECT_URI": self.feishu_redirect_uri,
            "ARTIFEX_DINGTALK_REDIRECT_URI": self.dingtalk_redirect_uri,
            "ARTIFEX_WECHAT_REDIRECT_URI": self.wechat_redirect_uri,
            "ARTIFEX_SSO_LOGIN_SUCCESS_REDIRECT_URI": (
                self.sso_login_success_redirect_uri
            ),
            "ARTIFEX_SSO_BIND_SUCCESS_REDIRECT_URI": (
                self.sso_bind_success_redirect_uri
            ),
            "ARTIFEX_SSO_ERROR_REDIRECT_URI": self.sso_error_redirect_uri,
        }
        for name, value in redirect_settings.items():
            if value is not None:
                _validate_redirect_uri(name, value, production=production)
        if self.embedded_workers_enabled is None:
            self.embedded_workers_enabled = normalized_environment == "development"
        if (
            self.auth_mode == "dev_auto_login"
            and self.environment.lower() != "development"
        ):
            raise ValueError("auth_mode=dev_auto_login 仅允许在 development 环境启用")
        if self.auth_cookie_secure is None:
            self.auth_cookie_secure = production
        elif production and not self.auth_cookie_secure:
            raise ValueError("生产环境必须启用 auth_cookie_secure")
        return self

    def llm_profile(self, profile: LLMProfileName) -> LLMProfileSettings:
        """Return the effective configuration for one LLM business role."""
        if profile == "default":
            prefix = None
        else:
            prefix = f"{profile}_llm"

        def text_value(field: str, fallback: str) -> str:
            if prefix is not None:
                value = getattr(self, f"{prefix}_{field}")
                if isinstance(value, str) and value.strip():
                    return value
            return fallback

        def secret_value(field: str, fallback: SecretStr) -> SecretStr:
            if prefix is not None:
                value = getattr(self, f"{prefix}_{field}")
                if _has_configured_value(value):
                    return value
            return fallback

        def scalar_value(field: str, fallback: object) -> object:
            if prefix is not None:
                value = getattr(self, f"{prefix}_{field}")
                if value is not None:
                    return value
            return fallback

        return LLMProfileSettings(
            base_url=text_value("base_url", self.llm_base_url),
            api_key=secret_value("api_key", self.llm_api_key),
            model=text_value("model", self.llm_model),
            timeout_seconds=scalar_value("timeout_seconds", self.llm_timeout_seconds),
            max_retries=scalar_value("max_retries", self.llm_max_retries),
            temperature=scalar_value("temperature", self.llm_temperature),
            thinking_enabled=scalar_value(
                "thinking_enabled", self.llm_thinking_enabled
            ),
            reasoning_effort=scalar_value(
                "reasoning_effort", self.llm_reasoning_effort
            ),
        )

    @property
    def import_worker_concurrency(self) -> int:
        """Backward-compatible name for the scheduler concurrency."""
        return self.extraction_task_concurrency

    @property
    def import_worker_stale_after_seconds(self) -> float:
        """Backward-compatible name for the extraction lease duration."""
        return self.extraction_lease_seconds

    @property
    def enabled_auth_methods(self) -> tuple[AuthMethod, ...]:
        return parse_auth_methods(self.auth_enabled_methods)


def _has_configured_value(value: str | SecretStr | None) -> bool:
    if isinstance(value, SecretStr):
        return bool(value.get_secret_value().strip())
    return bool(value and value.strip())


def _validate_redirect_uri(
    name: str,
    value: str,
    *,
    production: bool,
) -> None:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
    ):
        raise ValueError(
            f"{AuthErrorCode.AUTH_METHOD_CONFIGURATION_INVALID.value}: "
            f"{name} 必须是无片段的绝对 HTTP(S) URL"
        )
    if production and parsed.scheme != "https":
        raise ValueError(
            f"{AuthErrorCode.AUTH_METHOD_CONFIGURATION_INVALID.value}: "
            f"生产环境中的 {name} 必须使用 HTTPS"
        )


def _validate_status_fetch_proxy_url(value: str) -> None:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("status_fetch_proxy_url 必须是本机回环 HTTP(S) 代理 URL")
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("status_fetch_proxy_url 端口无效") from error
    if port is None:
        raise ValueError("status_fetch_proxy_url 必须显式指定端口")
    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost":
        return
    try:
        address = ipaddress.ip_address(host)
    except ValueError as error:
        raise ValueError("status_fetch_proxy_url 只允许本机回环代理") from error
    if not address.is_loopback:
        raise ValueError("status_fetch_proxy_url 只允许本机回环代理")


__all__ = [
    "AuthMode",
    "LLMProfileName",
    "LLMProfileSettings",
    "ReasoningEffort",
    "LoggingSettings",
    "Settings",
]
