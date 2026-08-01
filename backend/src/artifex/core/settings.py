from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


_SETTINGS_CONFIG = SettingsConfigDict(
    env_prefix="ARTIFEX_",
    env_file=".env",
    env_file_encoding="utf-8",
    extra="ignore",
)

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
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

    llm_base_url: str
    llm_api_key: SecretStr
    llm_model: str
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    llm_temperature: float = 0.0
    llm_thinking_enabled: bool | None = None
    llm_health_cache_ttl_seconds: float = Field(default=300.0, gt=0)
    llm_health_error_cache_ttl_seconds: float = Field(default=30.0, gt=0)
    import_worker_concurrency: int = Field(default=4, ge=1)
    import_worker_poll_interval_seconds: float = Field(default=1.0, gt=0)
    import_worker_stale_after_seconds: float = Field(default=900.0, gt=0)
    skill_resolution_poll_interval_seconds: float = Field(default=1.0, gt=0)
    skill_resolution_event_batch_size: int = Field(
        default=1000,
        ge=1,
        le=10000,
    )
    skill_resolution_max_retries: int = Field(default=10, ge=1)
    skill_resolution_retry_base_seconds: float = Field(default=5.0, gt=0)
    skill_resolution_retry_max_seconds: float = Field(default=300.0, gt=0)
    graph_sync_poll_interval_seconds: float = Field(default=1.0, gt=0)
    graph_sync_max_retries: int = Field(default=10, ge=1)
    graph_sync_retry_base_seconds: float = Field(default=2.0, gt=0)
    graph_sync_retry_max_seconds: float = Field(default=300.0, gt=0)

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

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str


__all__ = ["LoggingSettings", "Settings"]
