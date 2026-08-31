"""Run the ARTIFEX ASGI app with a Psycopg-compatible Windows event loop."""
from __future__ import annotations

import asyncio
import json
import os
import selectors
import tempfile
from pathlib import Path

import uvicorn


def _prepare_local_llm_catalog() -> str:
    """Build an untracked runtime catalog from the configured env credentials."""
    configured_catalog = os.environ.get("ARTIFEX_LLM_CONFIG_FILE")
    if configured_catalog:
        return configured_catalog

    source = Path(__file__).parents[2] / "configs" / "llm.example.json"
    catalog = json.loads(source.read_text(encoding="utf-8"))
    env_file = Path(__file__).parents[1] / ".env"
    env_values: dict[str, str] = {}
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        env_values[name.strip()] = value.strip().strip('"').strip("'")

    def boolean(value: str) -> bool:
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        raise ValueError("ARTIFEX_LLM_THINKING_ENABLED must be a boolean")

    key = os.environ.get("ARTIFEX_LLM_API_KEY") or env_values.get("ARTIFEX_LLM_API_KEY")
    base_url = os.environ.get("ARTIFEX_LLM_BASE_URL") or env_values.get("ARTIFEX_LLM_BASE_URL")
    model = os.environ.get("ARTIFEX_LLM_MODEL") or env_values.get("ARTIFEX_LLM_MODEL")
    if key and base_url:
        provider = catalog["providers"].pop("kimi")
        catalog["providers"]["openrouter"] = provider
        provider["name"] = "OpenRouter"
        provider["apiKey"] = key
        provider["options"]["baseURL"] = base_url
        if model:
            source_model = next(iter(provider["models"].values()))
            provider["models"][model] = {**source_model, "modelID": model, "name": model}
            for profile in catalog["profiles"].values():
                if isinstance(profile, dict) and isinstance(profile.get("model"), str):
                    suffix = "#thinking" if "#thinking" in profile["model"] else ""
                    profile["model"] = f"openrouter/{model}{suffix}"
            planner_profile = catalog["profiles"].get("agent-planner")
            if isinstance(planner_profile, dict):
                planner_settings = planner_profile.setdefault("settings", {})
                env_settings = (
                    ("ARTIFEX_LLM_TIMEOUT_SECONDS", "timeoutSeconds", float),
                    ("ARTIFEX_LLM_MAX_RETRIES", "maxRetries", int),
                    ("ARTIFEX_LLM_TEMPERATURE", "temperature", float),
                    (
                        "ARTIFEX_LLM_REQUEST_MAX_OUTPUT_TOKENS",
                        "requestMaxOutputTokens",
                        int,
                    ),
                    ("ARTIFEX_LLM_SEED", "seed", int),
                    ("ARTIFEX_LLM_TOP_P", "topP", float),
                    ("ARTIFEX_LLM_FREQUENCY_PENALTY", "frequencyPenalty", float),
                    ("ARTIFEX_LLM_PRESENCE_PENALTY", "presencePenalty", float),
                    ("ARTIFEX_LLM_THINKING_ENABLED", "thinkingEnabled", boolean),
                    ("ARTIFEX_LLM_REASONING_EFFORT", "reasoningEffort", str),
                )
                for environment_name, setting_name, converter in env_settings:
                    value = os.environ.get(environment_name) or env_values.get(environment_name)
                    if value is not None and str(value).strip():
                        planner_settings[setting_name] = converter(value)
    handle = tempfile.NamedTemporaryFile(
        mode="w", suffix="-artifex-llm.json", encoding="utf-8", delete=False
    )
    json.dump(catalog, handle, ensure_ascii=False)
    handle.close()
    os.environ["ARTIFEX_LLM_CONFIG_FILE"] = handle.name
    return handle.name


_prepare_local_llm_catalog()
os.environ["ARTIFEX_AGENT_WORKER_ENABLED"] = "true"
os.environ["ARTIFEX_EMBEDDED_WORKERS_ENABLED"] = "false"
from artifex.main import app  # noqa: E402


async def serve() -> None:
    config = uvicorn.Config(app, host="127.0.0.1", port=8008, log_level="info")
    server = uvicorn.Server(config)
    await server.serve()


if __name__ == "__main__":
    asyncio.run(serve(), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
