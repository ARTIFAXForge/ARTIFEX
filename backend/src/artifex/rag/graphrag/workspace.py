"""Filesystem boundary for GraphRAG artifacts."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from artifex.core.settings import LLMProfileSettings
from artifex.llm.model import (
    build_llm_model_settings,
    detect_llm_backend,
    model_request_capabilities,
)


@dataclass(frozen=True, slots=True)
class GraphRAGWorkspace:
    root: Path
    llm_profile: LLMProfileSettings | None = None

    @property
    def input_dir(self) -> Path: return self.root / "input"
    @property
    def output_dir(self) -> Path: return self.root / "output"
    @property
    def cache_dir(self) -> Path: return self.root / "cache"
    @property
    def prompts_dir(self) -> Path: return self.root / "prompts"
    @property
    def documents_path(self) -> Path: return self.input_dir / "documents.jsonl"
    @property
    def vendor_input_dir(self) -> Path: return self.input_dir / "vendor"
    @property
    def metadata_dir(self) -> Path: return self.root / "metadata"
    @property
    def settings_path(self) -> Path: return self.root / "settings.yaml"

    def prepare(self) -> None:
        for directory in (self.input_dir, self.output_dir, self.cache_dir, self.prompts_dir, self.vendor_input_dir, self.metadata_dir):
            directory.mkdir(parents=True, exist_ok=True)
        if not self.settings_path.exists():
            self.settings_path.write_text(
                """# Microsoft GraphRAG 3.1.x settings; secrets are environment-expanded.
completion_models:
  default_completion_model:
    model_provider: openai
    model: ${ARTIFEX_LLM_MODEL}
    api_base: ${ARTIFEX_LLM_BASE_URL}
    auth_method: api_key
    api_key: ${ARTIFEX_LLM_API_KEY}
  community_structured:
    type: qwen_json_object
    model_provider: openai
    model: ${QWEN_STRUCTURED_MODEL}
    api_base: ${QWEN_STRUCTURED_BASE_URL}
    auth_method: api_key
    api_key: ${QWEN_STRUCTURED_API_KEY}
embedding_models:
  default_embedding_model:
    model_provider: openai
    model: ${ARTIFEX_EMBEDDING_MODEL}
    api_base: ${ARTIFEX_EMBEDDING_BASE_URL}
    auth_method: api_key
    api_key: ${ARTIFEX_EMBEDDING_API_KEY}
input:
  type: text
file_pattern: '.*\\.txt'
input_storage:
  type: file
  base_dir: input/vendor
output_storage:
  type: file
  base_dir: output
reporting:
  type: file
  base_dir: logs
cache:
  type: json
  storage:
    type: file
    base_dir: cache
vector_store:
  type: lancedb
  db_uri: output/lancedb
chunking:
  type: tokens
  size: 1200
  overlap: 100
  encoding_model: o200k_base
embed_text:
  embedding_model_id: default_embedding_model
  batch_size: 10
extract_graph:
  completion_model_id: default_completion_model
  entity_types: [organization, person, geo, event, occupation, skill, technology]
summarize_descriptions:
  completion_model_id: default_completion_model
  max_length: 500
community_reports:
  completion_model_id: community_structured
local_search:
  completion_model_id: default_completion_model
  embedding_model_id: default_embedding_model
basic_search:
  completion_model_id: default_completion_model
  embedding_model_id: default_embedding_model
""",
                encoding="utf-8",
            )
        self._upgrade_settings()

    def _upgrade_settings(self) -> None:
        """Apply idempotent ARTIFEX safeguards to vendor settings.

        These are GraphRAG 3.1.1 configuration features. Keeping them in the
        workspace config means the vendor CLI and local-search API share the
        same retry, quota, and structured-output behavior.
        """
        settings = yaml.safe_load(self.settings_path.read_text(encoding="utf-8")) or {}
        if not isinstance(settings, dict):
            raise ValueError(f"GraphRAG settings must be a YAML mapping: {self.settings_path}")

        concurrent_requests = int(os.getenv("ARTIFEX_GRAPHRAG_CONCURRENT_REQUESTS", "8"))
        requests_per_period = int(os.getenv("ARTIFEX_GRAPHRAG_REQUESTS_PER_PERIOD", "8"))
        tokens_per_period = int(os.getenv("ARTIFEX_GRAPHRAG_TOKENS_PER_PERIOD", "12000"))
        vendor_request_timeout_seconds = float(
            os.getenv("ARTIFEX_GRAPHRAG_REQUEST_TIMEOUT_SECONDS", "120")
        )
        completion_request_timeout_seconds = (
            self.llm_profile.timeout_seconds
            if self.llm_profile is not None
            else vendor_request_timeout_seconds
        )
        if min(concurrent_requests, requests_per_period, tokens_per_period) < 1:
            raise ValueError("GraphRAG concurrency and rate limits must be positive")
        if vendor_request_timeout_seconds <= 0 or completion_request_timeout_seconds <= 0:
            raise ValueError("GraphRAG request timeout must be positive")
        settings["concurrent_requests"] = concurrent_requests
        settings["file_pattern"] = r".*\.txt"
        vector_store = settings.setdefault("vector_store", {})
        if isinstance(vector_store, dict):
            index_schema = vector_store.setdefault("index_schema", {})
            if isinstance(index_schema, dict):
                for field_name in (
                    "text_unit_text",
                    "entity_description",
                    "community_full_content",
                ):
                    schema = index_schema.setdefault(field_name, {})
                    if isinstance(schema, dict):
                        schema.setdefault("vector_size", 1024)
        retry = {
            "type": "exponential_backoff",
            "max_retries": (
                self.llm_profile.max_retries
                if self.llm_profile is not None
                else 6
            ),
            "base_delay": 2.0,
            "jitter": True,
            "max_delay": 60.0,
        }
        embedding_retry = {
            **retry,
            "max_retries": 6,
        }
        rate_limit = {
            "type": "sliding_window",
            "period_in_seconds": 60,
            "requests_per_period": requests_per_period,
            "tokens_per_period": tokens_per_period,
        }
        completion_models = settings.setdefault("completion_models", {})
        if not isinstance(completion_models, dict):
            raise ValueError("GraphRAG completion_models must be a YAML mapping")
        completion_type = os.getenv("ARTIFEX_GRAPHRAG_COMPLETION_TYPE")
        if completion_type:
            default_completion = completion_models.get("default_completion_model")
            if isinstance(default_completion, dict):
                default_completion["type"] = completion_type
        embedding_models = settings.setdefault("embedding_models", {})
        if not isinstance(embedding_models, dict):
            raise ValueError("GraphRAG embedding_models must be a YAML mapping")
        profile_call_args = _profile_call_args(self.llm_profile)
        for model in completion_models.values():
            if isinstance(model, dict):
                model["retry"] = dict(retry)
                model["rate_limit"] = dict(rate_limit)
                call_args = model.setdefault("call_args", {})
                if isinstance(call_args, dict):
                    call_args["timeout"] = completion_request_timeout_seconds
                    _merge_call_args(call_args, profile_call_args)
        for model in embedding_models.values():
            if isinstance(model, dict):
                model["retry"] = dict(embedding_retry)
                model["rate_limit"] = dict(rate_limit)
                call_args = model.setdefault("call_args", {})
                if isinstance(call_args, dict):
                    call_args["timeout"] = vendor_request_timeout_seconds

        structured = completion_models.setdefault(
            "community_structured",
            {
                "model_provider": "openai",
                "model": "${QWEN_STRUCTURED_MODEL}",
                "api_base": "${QWEN_STRUCTURED_BASE_URL}",
                "auth_method": "api_key",
                "api_key": "${QWEN_STRUCTURED_API_KEY}",
            },
        )
        if isinstance(structured, dict):
            # GraphRAG passes a Pydantic schema at call time. The dedicated
            # completion adapter maps that schema to Qwen JSON object mode,
            # while LiteLLM still validates the returned payload locally.
            structured["type"] = "qwen_json_object"
            call_args = structured.setdefault("call_args", {})
            if isinstance(call_args, dict):
                extra_body = call_args.setdefault("extra_body", {})
                if isinstance(extra_body, dict):
                    extra_body.setdefault("enable_thinking", False)
                _merge_call_args(call_args, profile_call_args)

        settings.setdefault("community_reports", {})["completion_model_id"] = "community_structured"
        community_reports = settings["community_reports"]
        if isinstance(community_reports, dict):
            # The compatible Qwen endpoint returns an empty content for the
            # largest level-1 contexts. Keep the prompt bounded while leaving
            # the normal GraphRAG request concurrency at eight.
            community_reports["max_input_length"] = 4000
        max_context_tokens = os.getenv("ARTIFEX_GRAPHRAG_LOCAL_MAX_CONTEXT_TOKENS")
        if max_context_tokens:
            settings.setdefault("local_search", {})["max_context_tokens"] = int(max_context_tokens)
        embed_text = settings.setdefault("embed_text", {})
        if isinstance(embed_text, dict):
            embed_text["batch_size"] = 10
            requested_fields = os.getenv("ARTIFEX_GRAPHRAG_EMBED_FIELDS")
            if requested_fields:
                fields = [field.strip() for field in requested_fields.split(",") if field.strip()]
                if not fields:
                    raise ValueError("ARTIFEX_GRAPHRAG_EMBED_FIELDS must not be empty")
                embed_text["names"] = fields

        self.settings_path.write_text(
            yaml.safe_dump(settings, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )


def _profile_call_args(profile: LLMProfileSettings | None) -> dict[str, Any]:
    """Project configured chat request controls into GraphRAG ``call_args``."""
    if profile is None:
        return {}

    settings = build_llm_model_settings(profile)
    call_args: dict[str, Any] = {"timeout": profile.timeout_seconds}
    for key in (
        "frequency_penalty",
        "logit_bias",
        "logprobs",
        "max_completion_tokens",
        "max_tokens",
        "n",
        "parallel_tool_calls",
        "presence_penalty",
        "reasoning_effort",
        "response_format",
        "seed",
        "service_tier",
        "stop",
        "temperature",
        "top_logprobs",
        "top_p",
        "user",
    ):
        if key in settings:
            call_args[key] = settings.pop(key)

    extra_body = settings.pop("extra_body", {})
    if not isinstance(extra_body, dict):
        raise TypeError("LLM profile extra_body must be an object")
    extra_body = dict(extra_body)
    thinking = settings.pop("thinking", None)
    if thinking is not None:
        extra_body["thinking"] = thinking
    if settings:
        extra_body.update(settings)
    if extra_body:
        call_args["extra_body"] = extra_body

    capabilities = model_request_capabilities(
        detect_llm_backend(profile.base_url),
        profile.model,
        endpoint_hostname=urlsplit(profile.base_url).hostname,
    )
    if (
        capabilities.max_tokens_parameter == "max_completion_tokens"
        and "max_tokens" in call_args
        and "max_completion_tokens" not in call_args
    ):
        call_args["max_completion_tokens"] = call_args.pop("max_tokens")
    return call_args


def _merge_call_args(
    call_args: dict[str, Any],
    profile_call_args: Mapping[str, Any],
) -> None:
    """Overlay profile controls without dropping vendor defaults in extra_body."""
    for key, value in profile_call_args.items():
        if (
            key == "extra_body"
            and isinstance(call_args.get(key), Mapping)
            and isinstance(value, Mapping)
        ):
            merged = dict(call_args[key])
            merged.update(deepcopy(dict(value)))
            call_args[key] = merged
        else:
            call_args[key] = deepcopy(value)


__all__ = ["GraphRAGWorkspace"]
