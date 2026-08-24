"""Migrate legacy ARTIFEX LLM environment variables into one local JSON file.

Run this only from a clean, isolated checkout.  The generated catalogue is
intentionally git-ignored and written with owner-only permissions.  The tool
never prints API keys.

Example:

    uv run python tools/migrate_llm_configuration.py \
      --source-env /path/to/old/backend/.env \
      --target-env .env \
      --target-config ../configs/llm.json
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import tempfile
from typing import Any
from urllib.parse import urlparse

from artifex.core.llm_config import load_llm_catalog


_LEGACY_COMMON_KEYS = (
    "BASE_URL",
    "API_KEY",
    "MODEL",
    "TIMEOUT_SECONDS",
    "MAX_RETRIES",
    "TEMPERATURE",
    "THINKING_ENABLED",
    "REASONING_EFFORT",
)
_LEGACY_PREFIXES = ("LLM", "JOB_LLM", "RESUME_LLM", "AGENT_LLM", "EVOLUTION_LLM")
_SCENE_ROUTES = {
    "ARTIFEX_LLM_JOB_EXTRACTION_PROFILE": "job",
    "ARTIFEX_LLM_JOB_FIELD_RELABEL_PROFILE": "job",
    "ARTIFEX_LLM_JOB_QUALITY_PROFILE": "agent",
    "ARTIFEX_LLM_RESUME_EXTRACTION_PROFILE": "resume",
    "ARTIFEX_LLM_SKILL_PAIR_REVIEW_PROFILE": "resume",
    "ARTIFEX_LLM_AGENT_PLANNER_PROFILE": "agent",
    "ARTIFEX_LLM_SOURCE_PROFILE_PROFILE": "agent",
    "ARTIFEX_LLM_JOB_STATUS_PROFILE": "agent",
    "ARTIFEX_LLM_EVOLUTION_CONTEXT_PROFILE": "evolution",
    "ARTIFEX_LLM_AGENT_EVAL_JUDGE_PROFILE": "agent",
    "ARTIFEX_LLM_OFFLINE_SKILL_EVALUATION_PROFILE": "default",
    "ARTIFEX_LLM_OFFLINE_TRAINING_RELABEL_PROFILE": "default",
}


class MigrationError(ValueError):
    """The legacy file does not describe a complete, safe LLM route."""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-env", type=Path, required=True)
    parser.add_argument("--target-env", type=Path, required=True)
    parser.add_argument("--target-config", type=Path, required=True)
    args = parser.parse_args()

    source_values = _read_env(args.source_env)
    profiles = _legacy_profiles(source_values)
    config = _catalog_from_profiles(profiles)
    _write_json_secret(args.target_config, config)
    # Validate the exact serialized file before touching the target .env.
    load_llm_catalog(args.target_config)
    _write_migrated_env(
        source=args.source_env,
        target=args.target_env,
        config_path=args.target_config,
    )
    print(
        "LLM migration completed: "
        f"{len(config['provider'])} provider(s), {len(profiles)} profile(s), "
        "no credentials were printed; model costs were not inferred."
    )
    return 0


def _read_env(path: Path) -> dict[str, str]:
    if not path.is_file():
        raise MigrationError(f"source env file does not exist: {path}")
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key.removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


def _legacy_profiles(values: dict[str, str]) -> dict[str, dict[str, Any]]:
    default = _read_legacy_profile(values, "LLM", fallback=None)
    profiles = {"default": default}
    for name, prefix in (
        ("job", "JOB_LLM"),
        ("resume", "RESUME_LLM"),
        ("agent", "AGENT_LLM"),
        ("evolution", "EVOLUTION_LLM"),
    ):
        profiles[name] = _read_legacy_profile(values, prefix, fallback=default)

    # The old evolution profile defaulted to an OpenRouter endpoint but often
    # inherited a non-OpenRouter default key.  Prefer any explicitly configured
    # route with the same endpoint before using the generic fallback key.
    evolution = profiles["evolution"]
    if not _has_own_value(values, "EVOLUTION_LLM", "API_KEY"):
        matching = next(
            (
                candidate
                for candidate in (profiles["job"], profiles["agent"], default)
                if _same_endpoint(candidate["base_url"], evolution["base_url"])
                and candidate["api_key"].strip()
            ),
            None,
        )
        if matching is not None:
            evolution["api_key"] = matching["api_key"]

    for name, profile in profiles.items():
        missing = [field for field in ("base_url", "api_key", "model") if not profile[field]]
        if missing:
            raise MigrationError(f"legacy profile {name} is missing: {', '.join(missing)}")
    return profiles


def _read_legacy_profile(
    values: dict[str, str],
    prefix: str,
    *,
    fallback: dict[str, Any] | None,
) -> dict[str, Any]:
    fallback = fallback or {}

    def get(name: str, default: Any = None) -> Any:
        value = values.get(f"ARTIFEX_{prefix}_{name}")
        if value is not None and value.strip():
            return value.strip()
        return fallback.get(name.lower(), default)

    return {
        "base_url": get("BASE_URL", ""),
        "api_key": get("API_KEY", ""),
        "model": get("MODEL", ""),
        "timeout_seconds": _number(get("TIMEOUT_SECONDS", 60), 60),
        "max_retries": _integer(get("MAX_RETRIES", 2), 2),
        "temperature": _number(get("TEMPERATURE", 0), 0),
        "thinking_enabled": _optional_bool(get("THINKING_ENABLED")),
        "reasoning_effort": _optional_text(get("REASONING_EFFORT")),
    }


def _catalog_from_profiles(profiles: dict[str, dict[str, Any]]) -> dict[str, Any]:
    providers: dict[str, dict[str, Any]] = {}
    references: dict[str, str] = {}
    route_key_to_provider: dict[tuple[str, str], str] = {}

    for profile_name, profile in profiles.items():
        route_key = (profile["base_url"].rstrip("/"), profile["api_key"])
        provider_id = route_key_to_provider.get(route_key)
        if provider_id is None:
            provider_id = _provider_identifier(profile["base_url"], providers)
            route_key_to_provider[route_key] = provider_id
            providers[provider_id] = {
                "npm": "@ai-sdk/openai-compatible",
                "name": provider_id,
                "api": "openai-completions",
                "options": {"baseURL": profile["base_url"].rstrip("/")},
                "apiKey": profile["api_key"],
                "models": {},
            }
        model_id = profile["model"]
        providers[provider_id]["models"].setdefault(
            model_id,
            {"modelID": model_id, "name": model_id},
        )
        references[profile_name] = f"{provider_id}/{model_id}"

    profile_configs: dict[str, Any] = {}
    for profile_name, profile in profiles.items():
        settings = {
            "timeoutSeconds": profile["timeout_seconds"],
            "maxRetries": profile["max_retries"],
            "temperature": profile["temperature"],
        }
        if profile["thinking_enabled"] is not None:
            settings["thinkingEnabled"] = profile["thinking_enabled"]
        if profile["reasoning_effort"] is not None:
            settings["reasoningEffort"] = profile["reasoning_effort"]
        profile_configs[profile_name] = {"model": references[profile_name], "settings": settings}

    return {
        "schemaVersion": "artifex-llm/1.0",
        "provider": providers,
        "profiles": profile_configs,
    }


def _write_migrated_env(*, source: Path, target: Path, config_path: Path) -> None:
    legacy_keys = {
        f"ARTIFEX_{prefix}_{suffix}"
        for prefix in _LEGACY_PREFIXES
        for suffix in _LEGACY_COMMON_KEYS
    }
    legacy_keys.update(
        {
            "ARTIFEX_AGENT_WEBSEARCH_OPENROUTER_ENGINE",
            "ARTIFEX_AGENT_WEBSEARCH_PROVIDER",
            "ARTIFEX_LLM_CONFIG_FILE",
            *_SCENE_ROUTES,
        }
    )
    retained: list[str] = []
    for raw_line in source.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        key = stripped.split("=", 1)[0].strip() if "=" in stripped else ""
        if key in legacy_keys:
            continue
        retained.append(raw_line)

    try:
        relative_config = os.path.relpath(config_path.resolve(), target.parent.resolve())
    except ValueError:
        relative_config = str(config_path.resolve())
    block = [
        "",
        "# Unified LLM catalogue: literal apiKey values stay in this git-ignored JSON file.",
        f"ARTIFEX_LLM_CONFIG_FILE={relative_config}",
        *[f"{key}={value}" for key, value in _SCENE_ROUTES.items()],
        "ARTIFEX_AGENT_WEBSEARCH_PROVIDER=duckduckgo",
        "",
    ]
    _write_text_secret(target, "\n".join(retained + block))


def _write_json_secret(path: Path, content: dict[str, Any]) -> None:
    _write_text_secret(path, json.dumps(content, ensure_ascii=False, indent=2) + "\n")


def _write_text_secret(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        dir=path.parent,
        text=True,
    )
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(temporary_name, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.close(descriptor)
        except OSError:
            pass
        Path(temporary_name).unlink(missing_ok=True)
        raise


def _provider_identifier(base_url: str, existing: dict[str, Any]) -> str:
    hostname = (urlparse(base_url).hostname or "provider").lower()
    preferred = next(
        (
            name
            for marker, name in (
                ("siliconflow", "siliconflow"),
                ("openrouter", "openrouter"),
                ("aliyuncs", "alibaba"),
                ("moonshot", "moonshotai"),
                ("deepseek", "deepseek"),
                ("z.ai", "zai"),
                ("bigmodel", "zai"),
            )
            if marker in hostname
        ),
        hostname.replace(".", "-") or "provider",
    )
    if preferred not in existing:
        return preferred
    suffix = 2
    while f"{preferred}-{suffix}" in existing:
        suffix += 1
    return f"{preferred}-{suffix}"


def _same_endpoint(left: str, right: str) -> bool:
    return left.rstrip("/").lower() == right.rstrip("/").lower()


def _has_own_value(values: dict[str, str], prefix: str, suffix: str) -> bool:
    return bool(values.get(f"ARTIFEX_{prefix}_{suffix}", "").strip())


def _number(value: Any, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _integer(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _optional_bool(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise MigrationError(f"invalid legacy boolean: {value!r}")


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


if __name__ == "__main__":
    raise SystemExit(main())
