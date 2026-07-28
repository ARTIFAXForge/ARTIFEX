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
    label_studio_base_url: str = "http://127.0.0.1:8080"
    label_studio_api_token: SecretStr = SecretStr("")
    label_studio_timeout_seconds: float = Field(default=30.0, gt=0)
    label_studio_max_retries: int = Field(default=3, ge=0)
    import_worker_concurrency: int = Field(default=4, ge=1)
    import_worker_poll_interval_seconds: float = Field(default=1.0, gt=0)
    import_worker_stale_after_seconds: float = Field(default=900.0, gt=0)
    graph_sync_poll_interval_seconds: float = Field(default=1.0, gt=0)
    graph_sync_max_retries: int = Field(default=10, ge=1)
    graph_sync_retry_base_seconds: float = Field(default=2.0, gt=0)
    graph_sync_retry_max_seconds: float = Field(default=300.0, gt=0)

    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str
    neo4j_password: SecretStr
    neo4j_db: str

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str


__all__ = ["LoggingSettings", "Settings"]
