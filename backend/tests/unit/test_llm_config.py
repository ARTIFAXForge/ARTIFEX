from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifex.core.llm_config import LLMConfigurationError, load_llm_catalog
from artifex.core.reasoning import ReasoningEffort
from artifex.core.settings import Settings


def _write(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _provider(
    *, api_key: str = "literal-key", models: object | None = None
) -> dict[str, object]:
    return {
        "baseUrl": "https://llm.example.test/v1",
        "apiKey": api_key,
        "api": "openai-completions",
        "models": models
        or [
            {
                "id": "model-a",
                "name": "Model A",
                "cost": {"input": 1, "output": 2, "currency": "CNY"},
                "contextWindow": 8192,
            }
        ],
    }


def test_repository_local_lora_example_routes_only_job_extraction_to_vllm() -> None:
    repository_root = Path(__file__).resolve().parents[3]
    catalog = load_llm_catalog(repository_root / "configs/llm.local-lora.example.json")

    resolved = catalog.resolve("job-extraction")

    assert resolved.provider_id == "local-vllm"
    assert resolved.model == "artifex-jd-extraction"
    assert resolved.base_url == "http://lora-model:8000/v1"
    assert resolved.route_config_version == (
        "job-extraction-qwen35-08b-lora-checkpoint1600-v1"
    )
    assert resolved.body == {"chat_template_kwargs": {"enable_thinking": False}}
    remote_profiles = set(catalog.profiles) - {"job-extraction"}
    assert remote_profiles
    assert {
        catalog.resolve(profile_id).provider_id for profile_id in remote_profiles
    } == {"kimi"}


def test_loads_pi_style_single_provider_and_literal_key(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            **_provider(),
            "profiles": {
                "extract": {
                    "model": "default/model-a",
                    "settings": {"timeoutSeconds": 12, "temperature": 0.3},
                }
            },
        },
    )

    resolved = load_llm_catalog(path).resolve("extract")

    assert resolved.provider_id == "default"
    assert resolved.model == "model-a"
    assert resolved.timeout_seconds == 12
    assert resolved.temperature == 0.3
    assert resolved.cost is not None
    assert resolved.cost.currency == "CNY"
    assert resolved.context_window == 8192


def test_open_code_provider_model_variant_overlays_are_merged(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            "providers": {
                "acme": {
                    "api": "openai-completions",
                    "settings": {"baseURL": "https://acme.example/v1", "timeout": 10},
                    "apiKey": "literal-key",
                    "headers": {"X-Provider": "provider"},
                    "body": {"provider": {"enabled": True}},
                    "models": {
                        "catalog-id": {
                            "modelID": "upstream/model",
                            "settings": {"maxRetries": 1},
                            "headers": {"X-Model": "model"},
                            "body": {"provider": {"model": True}},
                            "limit": {"context": 65536, "output": 4096},
                            "variants": {
                                "fast": {
                                    "settings": {"temperature": 0.1},
                                    "headers": {"X-Variant": "fast"},
                                    "body": {"variant": True},
                                }
                            },
                        }
                    },
                }
            },
            "profiles": {
                "scene": {
                    "model": "acme/catalog-id#fast",
                    "settings": {
                        "maxRetries": 3,
                        "seed": 42,
                        "requestMaxOutputTokens": 2048,
                        "topP": 0.25,
                        "responseFormat": {"type": "json_object"},
                        "routeConfigVersion": "scene-route-v3",
                    },
                    "headers": {"X-Profile": "scene"},
                    "body": {"provider": {"profile": True}},
                }
            },
        },
    )

    resolved = load_llm_catalog(path).resolve("scene")

    assert resolved.model == "upstream/model"
    assert resolved.headers == {
        "X-Provider": "provider",
        "X-Model": "model",
        "X-Variant": "fast",
        "X-Profile": "scene",
    }
    assert resolved.body == {
        "provider": {"enabled": True, "model": True, "profile": True},
        "variant": True,
    }
    assert resolved.timeout_seconds == 10
    assert resolved.max_retries == 3
    assert resolved.temperature == 0.1
    assert resolved.seed == 42
    assert resolved.request_max_output_tokens == 2048
    assert resolved.route_config_version == "scene-route-v3"
    assert resolved.context_window == 65536
    assert resolved.max_output_tokens == 4096
    assert resolved.request_settings["topP"] == 0.25
    assert resolved.request_settings["responseFormat"] == {"type": "json_object"}


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"seed": True}, "seed 必须是非负整数"),
        ({"seed": 2**31}, "seed 必须在 0 到 2147483647 之间"),
        (
            {"requestMaxOutputTokens": 4097},
            "requestMaxOutputTokens 不能超过模型上限 4096",
        ),
        ({"routeConfigVersion": "x" * 101}, "最长为 100 个字符"),
    ],
)
def test_rejects_invalid_frozen_generation_settings(
    tmp_path: Path,
    settings: dict[str, object],
    message: str,
) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            "providers": {
                "acme": _provider(models=[{"id": "model-a", "limit": {"output": 4096}}])
            },
            "profiles": {
                "scene": {
                    "model": "acme/model-a",
                    "settings": settings,
                }
            },
        },
    )

    with pytest.raises(LLMConfigurationError, match=message):
        load_llm_catalog(path).resolve("scene")


def test_open_code_options_and_direct_variant_options_are_supported(
    tmp_path: Path,
) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            "provider": {
                "gateway": {
                    "api": "openai-completions",
                    "apiKey": "literal-key",
                    "options": {
                        "baseURL": "https://gateway.example/v1",
                        "timeoutSeconds": 20,
                    },
                    "models": {
                        "code": {
                            "id": "upstream-code",
                            "options": {"temperature": 0.2},
                            "variants": {
                                "fast": {
                                    "reasoningEffort": "low",
                                    "textVerbosity": "low",
                                }
                            },
                        }
                    },
                }
            },
            "profiles": {"scene": "gateway/code#fast"},
        },
    )

    resolved = load_llm_catalog(path).resolve("scene")

    assert resolved.api == "openai-completions"
    assert resolved.base_url == "https://gateway.example/v1"
    assert resolved.model == "upstream-code"
    assert resolved.timeout_seconds == 20
    assert resolved.temperature == 0.2
    assert resolved.reasoning_effort is not None
    assert resolved.reasoning_effort.value == "low"
    assert resolved.supported_reasoning_efforts == (ReasoningEffort.LOW,)
    assert resolved.body == {"textVerbosity": "low"}


def test_model_capability_max_output_is_not_a_request_override(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            "providers": {
                "gateway": {
                    **_provider(
                        models=[
                            {
                                "id": "model-a",
                                "maxOutputTokens": 4096,
                            }
                        ]
                    )
                }
            },
            "profiles": {"scene": "gateway/model-a"},
        },
    )

    resolved = load_llm_catalog(path).resolve("scene")

    assert resolved.max_output_tokens == 4096
    assert resolved.request_max_output_tokens is None
    assert "maxOutputTokens" not in resolved.request_settings


def test_model_variants_declare_exact_reasoning_efforts(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            "providers": {
                "gateway": {
                    **_provider(
                        models={
                            "reasoner": {
                                "settings": {"reasoningEffort": "max"},
                                "variants": [
                                    {
                                        "id": "low",
                                        "settings": {"reasoningEffort": "low"},
                                    },
                                    {
                                        "id": "max",
                                        "settings": {"reasoningEffort": "max"},
                                    },
                                ],
                            }
                        }
                    )
                }
            },
            "profiles": {"scene": "gateway/reasoner"},
        },
    )

    resolved = load_llm_catalog(path).resolve("scene")

    assert resolved.reasoning_effort is ReasoningEffort.MAX
    assert resolved.supported_reasoning_efforts == (
        ReasoningEffort.LOW,
        ReasoningEffort.MAX,
    )


def test_available_models_are_enabled_deduplicated_and_provider_scoped(
    tmp_path: Path,
) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            "providers": {
                "planner-provider": {
                    **_provider(
                        models={
                            # This alias intentionally precedes the selected
                            # catalogue model and points at the same upstream ID.
                            "default-alias": {
                                "modelID": "upstream/default",
                                "name": "Alias label",
                            },
                            "default": {
                                "modelID": "upstream/default",
                                "name": "Planner Default",
                                "variants": {
                                    "high": {"reasoningEffort": "high"},
                                    "max": {"reasoningEffort": "max"},
                                },
                            },
                            "fast": {
                                "modelID": "upstream/fast",
                                "name": "Planner Fast",
                                "variants": {
                                    "low": {"reasoningEffort": "low"},
                                },
                            },
                            "other-endpoint": {
                                "modelID": "upstream/other-endpoint",
                                "name": "Different Client Endpoint",
                                "settings": {
                                    "baseURL": "https://isolated.example.test/v1"
                                },
                            },
                            "other-headers": {
                                "modelID": "upstream/other-headers",
                                "name": "Different Client Headers",
                                "headers": {"x-model-route": "isolated"},
                            },
                            "disabled": {
                                "modelID": "upstream/disabled",
                                "disabled": True,
                            },
                        }
                    )
                },
                "foreign-provider": {
                    **_provider(
                        models={
                            "foreign": {
                                "modelID": "foreign/model",
                                "name": "Must Not Leak",
                            }
                        }
                    ),
                    "baseUrl": "https://foreign.example.test/v1",
                    "apiKey": "foreign-key",
                },
            },
            "profiles": {"agent-planner": "planner-provider/default"},
        },
    )

    catalog = load_llm_catalog(path)
    available = catalog.available_models_for_profile("agent-planner")

    assert [(item.model, item.name) for item in available] == [
        ("upstream/default", "Planner Default"),
        ("upstream/fast", "Planner Fast"),
    ]
    assert all(item.provider_id == "planner-provider" for item in available)
    assert available[0].supported_reasoning_efforts == (
        ReasoningEffort.HIGH,
        ReasoningEffort.MAX,
    )
    assert available[1].supported_reasoning_efforts == (ReasoningEffort.LOW,)

    # Settings is the public bridge consumed by dependency injection; it must
    # preserve the catalogue order and public metadata without exposing the
    # catalogue's private provider/model descriptor types.
    settings = Settings.model_construct(llm_agent_planner_profile="agent-planner")
    settings._llm_catalog = catalog
    projected = settings.llm_available_models("agent_planner")
    assert [(item.model, item.name) for item in projected] == [
        ("upstream/default", "Planner Default"),
        ("upstream/fast", "Planner Fast"),
    ]


def test_available_models_inherit_scenario_client_overlays(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            "providers": {
                "planner-provider": {
                    **_provider(
                        models={
                            "default": {"modelID": "upstream/default"},
                            "fast": {"modelID": "upstream/fast"},
                        }
                    )
                }
            },
            "profiles": {
                "agent-planner": {
                    "model": "planner-provider/default",
                    "settings": {
                        "baseURL": "https://agent-gateway.example.test/v1",
                        "temperature": 0.2,
                    },
                    "headers": {"x-scenario": "agent"},
                }
            },
        },
    )

    available = load_llm_catalog(path).available_models_for_profile("agent-planner")

    assert [item.model for item in available] == [
        "upstream/default",
        "upstream/fast",
    ]
    assert all(
        item.base_url == "https://agent-gateway.example.test/v1"
        and item.headers == {"x-scenario": "agent"}
        and item.temperature == 0.2
        for item in available
    )


def test_rejects_reasoning_effort_not_declared_by_variants(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            "providers": {
                "gateway": {
                    **_provider(
                        models={
                            "reasoner": {
                                "variants": [
                                    {
                                        "id": "low",
                                        "settings": {"reasoningEffort": "low"},
                                    }
                                ]
                            }
                        }
                    )
                }
            },
            "profiles": {
                "scene": {
                    "model": "gateway/reasoner",
                    "settings": {"reasoningEffort": "off"},
                }
            },
        },
    )

    with pytest.raises(LLMConfigurationError, match="未由模型 variants 声明"):
        load_llm_catalog(path)


def test_open_code_top_level_model_becomes_default_profile(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            "provider": {
                "gateway": {
                    "api": "openai-completions",
                    "apiKey": "literal-key",
                    "options": {"baseURL": "https://gateway.example/v1"},
                    "models": {"code": {"id": "upstream-code"}},
                }
            },
            "model": "gateway/code",
        },
    )

    resolved = load_llm_catalog(path).resolve("default")

    assert resolved.profile_id == "default"
    assert resolved.model == "upstream-code"


def test_rejects_profile_targeting_disabled_open_code_variant(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "llm.json",
        {
            "provider": {
                "gateway": {
                    "api": "openai-completions",
                    "apiKey": "literal-key",
                    "options": {"baseURL": "https://gateway.example/v1"},
                    "models": {
                        "code": {
                            "variants": {"fast": {"disabled": True}},
                        }
                    },
                }
            },
            "profiles": {"scene": "gateway/code#fast"},
        },
    )

    with pytest.raises(LLMConfigurationError, match="已禁用 variant"):
        load_llm_catalog(path)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"providers": {"a": _provider(api_key="")}}, "apiKey"),
        ({"providers": {"a": _provider(api_key="${LLM_KEY}")}}, "环境变量引用"),
        (
            {"providers": {"a": {**_provider(), "baseUrl": "not-a-url"}}},
            r"http\(s\) URL",
        ),
        (
            {
                "providers": {
                    "a": {
                        **_provider(),
                        "npm": "@ai-sdk/openai-compatible",
                    }
                }
            },
            "npm 已移除",
        ),
        (
            {
                "providers": {
                    "a": {
                        **_provider(),
                        "package": "@opencode-ai/ai/providers/openai-compatible",
                    }
                }
            },
            "package 已移除",
        ),
        (
            {
                "providers": {
                    "a": _provider(
                        models=[{"id": "same"}, {"id": "same"}],
                    )
                }
            },
            "重复模型",
        ),
        (
            {
                "providers": {"a": _provider()},
                "profiles": {"bad": {"model": "a/absent"}},
            },
            "不存在的模型",
        ),
    ],
)
def test_rejects_unsafe_or_ambiguous_catalogues(
    tmp_path: Path,
    payload: dict[str, object],
    message: str,
) -> None:
    path = _write(tmp_path / "llm.json", payload)

    with pytest.raises(LLMConfigurationError, match=message):
        load_llm_catalog(path)


def test_rejects_duplicate_json_object_key(tmp_path: Path) -> None:
    path = tmp_path / "llm.json"
    path.write_text(
        '{"providers":{"a":{"baseUrl":"https://a/v1","apiKey":"one",'
        '"apiKey":"two","models":[{"id":"m"}]}}}',
        encoding="utf-8",
    )

    with pytest.raises(LLMConfigurationError, match="重复键"):
        load_llm_catalog(path)


def test_settings_fail_before_startup_when_catalog_missing(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="LLM 配置文件不存在"):
        Settings(_env_file=None, llm_config_file=tmp_path / "missing.json")


def test_settings_fail_before_startup_when_scene_profile_is_missing(
    tmp_path: Path,
) -> None:
    path = _write(
        tmp_path / "llm.json",
        {"providers": {"a": _provider()}, "profiles": {"ok": "a/model-a"}},
    )
    with pytest.raises(ValidationError, match="无法解析"):
        Settings(
            _env_file=None,
            llm_config_file=path,
            llm_job_extraction_profile="missing",
        )
