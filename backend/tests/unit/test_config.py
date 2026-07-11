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
)


def clear_llm_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in LLM_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_settings_read_namespaced_llm_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("ARTIFEX_LLM_API_KEY", "secret-key")
    monkeypatch.setenv("ARTIFEX_LLM_MODEL", "example-model")
    monkeypatch.setenv("ARTIFEX_LLM_TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("ARTIFEX_LLM_MAX_RETRIES", "4")
    monkeypatch.setenv("ARTIFEX_LLM_TEMPERATURE", "0.2")

    settings = Settings(_env_file=None)

    assert settings.llm_base_url == "https://llm.example.com/v1"
    assert settings.llm_api_key == SecretStr("secret-key")
    assert settings.llm_model == "example-model"
    assert settings.llm_timeout_seconds == 30.0
    assert settings.llm_max_retries == 4
    assert settings.llm_temperature == 0.2


def test_settings_use_safe_llm_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_llm_environment(monkeypatch)
    monkeypatch.setenv("ARTIFEX_LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("ARTIFEX_LLM_API_KEY", "secret-key")
    monkeypatch.setenv("ARTIFEX_LLM_MODEL", "example-model")

    settings = Settings(_env_file=None)

    assert settings.llm_timeout_seconds == 60.0
    assert settings.llm_max_retries == 2
    assert settings.llm_temperature == 0.0


def test_settings_require_llm_connection_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_llm_environment(monkeypatch)

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    missing_fields = {item["loc"][0] for item in error.value.errors()}
    assert missing_fields == {"llm_base_url", "llm_api_key", "llm_model"}


def test_llm_environment_example_documents_all_settings() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    example = (backend_root / ".env.example").read_text(encoding="utf-8")

    assert "ARTIFEX_LLM_BASE_URL=" in example
    assert "ARTIFEX_LLM_API_KEY=" in example
    assert "ARTIFEX_LLM_MODEL=" in example
    assert "ARTIFEX_LLM_TIMEOUT_SECONDS=" in example
    assert "ARTIFEX_LLM_MAX_RETRIES=" in example
    assert "ARTIFEX_LLM_TEMPERATURE=" in example
