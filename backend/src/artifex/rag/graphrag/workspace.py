"""Filesystem boundary for GraphRAG artifacts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class GraphRAGWorkspace:
    root: Path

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
        else:
            # Upgrade workspaces created before GraphRAG 3.1.1 started
            # treating file_pattern as a regular expression.
            settings = self.settings_path.read_text(encoding="utf-8")
            legacy_pattern = 'file_pattern: "*.txt"'
            if legacy_pattern in settings:
                self.settings_path.write_text(
                    settings.replace(legacy_pattern, "file_pattern: '.*\\.txt'"),
                    encoding="utf-8",
                )
                settings = self.settings_path.read_text(encoding="utf-8")
            if "  community_structured:" not in settings:
                settings = settings.replace(
                    "    api_key: ${ARTIFEX_LLM_API_KEY}\nembedding_models:",
                    "    api_key: ${ARTIFEX_LLM_API_KEY}\n"
                    "  community_structured:\n"
                    "    model_provider: openai\n"
                    "    model: ${QWEN_STRUCTURED_MODEL}\n"
                    "    api_base: ${QWEN_STRUCTURED_BASE_URL}\n"
                    "    auth_method: api_key\n"
                    "    api_key: ${QWEN_STRUCTURED_API_KEY}\n"
                    "embedding_models:",
                )
            settings = settings.replace(
                "community_reports:\n  completion_model_id: default_completion_model",
                "community_reports:\n  completion_model_id: community_structured",
            )
            settings = settings.replace(
                "embed_text:\n  embedding_model_id: default_embedding_model\n",
                "embed_text:\n  embedding_model_id: default_embedding_model\n  batch_size: 10\n",
            )
            self.settings_path.write_text(settings, encoding="utf-8")


__all__ = ["GraphRAGWorkspace"]
