from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from artifex.core.settings import Settings


LLM_ENV_KEYS = (
    "ARTIFEX_LLM_BASE_URL",
    "ARTIFEX_LLM_API_KEY",
    "ARTIFEX_LLM_MODEL",
    "ARTIFEX_LLM_TIMEOUT_SECONDS",
    "ARTIFEX_LLM_MAX_RETRIES",
    "ARTIFEX_LLM_TEMPERATURE",
    "ARTIFEX_LLM_THINKING_ENABLED",
    "ARTIFEX_LLM_HEALTH_CACHE_TTL_SECONDS",
    "ARTIFEX_LLM_HEALTH_ERROR_CACHE_TTL_SECONDS",
)
POSTGRES_ENV_KEYS = (
    "ARTIFEX_POSTGRES_HOST",
    "ARTIFEX_POSTGRES_PORT",
    "ARTIFEX_POSTGRES_USER",
    "ARTIFEX_POSTGRES_PASSWORD",
    "ARTIFEX_POSTGRES_DB",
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


def clear_llm_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in LLM_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def clear_postgres_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in POSTGRES_ENV_KEYS:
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
    monkeypatch.setenv("ARTIFEX_LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("ARTIFEX_LLM_API_KEY", "secret-key")
    monkeypatch.setenv("ARTIFEX_LLM_MODEL", "example-model")
    monkeypatch.setenv("ARTIFEX_LLM_TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("ARTIFEX_LLM_MAX_RETRIES", "4")
    monkeypatch.setenv("ARTIFEX_LLM_TEMPERATURE", "0.2")
    monkeypatch.setenv("ARTIFEX_LLM_THINKING_ENABLED", "false")

    settings = Settings(_env_file=None)

    assert settings.llm_base_url == "https://llm.example.com/v1"
    assert settings.llm_api_key == SecretStr("secret-key")
    assert settings.llm_model == "example-model"
    assert settings.llm_timeout_seconds == 30.0
    assert settings.llm_max_retries == 4
    assert settings.llm_temperature == 0.2
    assert settings.llm_thinking_enabled is False


def test_settings_use_safe_llm_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_llm_environment(monkeypatch)
    clear_qdrant_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("ARTIFEX_LLM_API_KEY", "secret-key")
    monkeypatch.setenv("ARTIFEX_LLM_MODEL", "example-model")

    settings = Settings(_env_file=None)

    assert settings.llm_timeout_seconds == 60.0
    assert settings.llm_max_retries == 2
    assert settings.llm_temperature == 0.0
    assert settings.llm_thinking_enabled is None
    assert settings.llm_health_cache_ttl_seconds == 300.0
    assert settings.llm_health_error_cache_ttl_seconds == 30.0
    assert settings.environment == "development"
    assert settings.import_worker_concurrency == 4
    assert settings.import_worker_poll_interval_seconds == 1.0
    assert settings.import_worker_stale_after_seconds == 900.0
    assert settings.skill_resolution_poll_interval_seconds == 1.0
    assert settings.skill_resolution_event_batch_size == 1000
    assert settings.skill_resolution_max_retries == 10
    assert settings.skill_resolution_retry_base_seconds == 5.0
    assert settings.skill_resolution_retry_max_seconds == 300.0
    assert settings.graph_sync_poll_interval_seconds == 1.0
    assert settings.graph_sync_max_retries == 10
    assert settings.graph_sync_retry_base_seconds == 2.0
    assert settings.graph_sync_retry_max_seconds == 300.0
    assert settings.qdrant_host == "localhost"
    assert settings.qdrant_port == 6333
    assert settings.qdrant_grpc_port is None
    assert settings.qdrant_prefer_grpc is False
    assert settings.qdrant_https is False
    assert settings.qdrant_api_key is None
    assert settings.qdrant_timeout_seconds == 10.0


def test_settings_require_connection_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    clear_postgres_environment(monkeypatch)
    clear_neo4j_environment(monkeypatch)
    clear_qdrant_environment(monkeypatch)

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    missing_fields = {item["loc"][0] for item in error.value.errors()}
    assert missing_fields == {
        "llm_base_url",
        "llm_api_key",
        "llm_model",
        "neo4j_user",
        "neo4j_password",
        "neo4j_db",
        "postgres_user",
        "postgres_password",
        "postgres_db",
    }


def test_settings_read_runtime_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    set_required_postgres_environment(monkeypatch)
    set_required_neo4j_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_ENV", "production")

    settings = Settings(
        _env_file=None,
        llm_base_url="https://llm.example.com/v1",
        llm_api_key="secret-key",
        llm_model="example-model",
    )

    assert settings.environment == "production"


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
        llm_base_url="https://llm.example.com/v1",
        llm_api_key="secret-key",
        llm_model="example-model",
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
        llm_base_url="https://llm.example.com/v1",
        llm_api_key="secret-key",
        llm_model="example-model",
    )

    assert settings.postgres_host == "localhost"
    assert settings.postgres_port == 5432


def test_llm_environment_example_documents_all_settings() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    example = (backend_root / ".env.example").read_text(encoding="utf-8")

    assert "ARTIFEX_ENV=development" in example
    assert "ARTIFEX_LOG_LEVEL=INFO" in example
    assert "ARTIFEX_LOG_FILE_ENABLED=true" in example
    assert "ARTIFEX_LOG_FILE_PATH=runtime/logs/artifex.log" in example
    assert 'ARTIFEX_LOG_ROTATION="100 MB"' in example
    assert 'ARTIFEX_LOG_RETENTION="30 days"' in example
    assert "ARTIFEX_LOG_COMPRESSION=zip" in example
    assert "ARTIFEX_LOG_ENQUEUE=true" in example
    assert "ARTIFEX_LLM_BASE_URL=" in example
    assert "ARTIFEX_LLM_API_KEY=" in example
    assert "ARTIFEX_LLM_MODEL=" in example
    assert "ARTIFEX_LLM_TIMEOUT_SECONDS=" in example
    assert "ARTIFEX_LLM_MAX_RETRIES=" in example
    assert "ARTIFEX_LLM_TEMPERATURE=" in example
    assert "ARTIFEX_LLM_THINKING_ENABLED=" in example
    assert "ARTIFEX_IMPORT_WORKER_CONCURRENCY=" in example
    assert "ARTIFEX_IMPORT_WORKER_POLL_INTERVAL_SECONDS=" in example
    assert "ARTIFEX_IMPORT_WORKER_STALE_AFTER_SECONDS=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_POLL_INTERVAL_SECONDS=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_EVENT_BATCH_SIZE=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_MAX_RETRIES=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_RETRY_BASE_SECONDS=" in example
    assert "ARTIFEX_SKILL_RESOLUTION_RETRY_MAX_SECONDS=" in example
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
        llm_base_url="https://llm.example.com/v1",
        llm_api_key="secret-key",
        llm_model="example-model",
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
