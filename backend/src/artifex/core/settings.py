from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import (
    AliasChoices,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from artifex.core.auth_error_codes import AuthErrorCode
from artifex.core.auth_methods import AuthMethod, parse_auth_methods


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
            self.agent_run_lease_renew_interval_seconds
            >= self.agent_run_lease_seconds
        ):
            raise ValueError(
                "agent_run_lease_renew_interval_seconds 必须小于 "
                "agent_run_lease_seconds"
            )
        if self.agent_retry_max_seconds < self.agent_retry_base_seconds:
            raise ValueError(
                "agent_retry_max_seconds 必须大于等于 "
                "agent_retry_base_seconds"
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
            raise ValueError(
                "auth_mode=dev_auto_login 仅允许在 development 环境启用"
            )
        if self.auth_cookie_secure is None:
            self.auth_cookie_secure = production
        elif production and not self.auth_cookie_secure:
            raise ValueError("生产环境必须启用 auth_cookie_secure")
        return self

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


__all__ = ["AuthMode", "LoggingSettings", "Settings"]
