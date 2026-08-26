from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import yaml

from artifex.rag.graphrag.exporter import GraphRAGExporter
from artifex.rag.graphrag.indexer import GraphRAGIndexer
from artifex.rag.graphrag.models import GraphRAGDocument, KnowledgeClass, projection_hash
from artifex.rag.graphrag.provider import DynamicKnowledgeProjectionProvider
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.graphrag.workspace import GraphRAGWorkspace
from artifex.rag.graphrag.exceptions import GraphRAGIndexError
from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGQueryResult, validate_index_artifacts
from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.artifex_adapter import Neo4jGraphExpander


def _row(workspace_id: str = "ws_a", status: str = "accepted") -> dict:
    return {
        "workspace_id": workspace_id, "document_id": "kdoc_1", "version_id": "kver_1",
        "relation_id": "krel_1", "source_entity_id": "kent_job", "target_entity_id": "kent_db",
        "source_entity_name": "Backend Engineer", "target_entity_name": "PostgreSQL",
        "relation_type": "REQUIRES", "confidence": 0.91,
        "created_at": datetime(2026, 1, 1, tzinfo=UTC), "status": status,
        "evidence": [{"evidence_id": "kev_1", "evidence_text": "Backend Engineer requires PostgreSQL",
                      "source_id": "src_1", "source_url": "https://example.test", "trust_score": 0.8}],
    }


class _Repository:
    def __init__(self, rows): self.rows = rows
    async def list_current_accepted_knowledge(self, *, workspace_id):
        return [row for row in self.rows if workspace_id is None or row["workspace_id"] == workspace_id]


class _FakeAdapter:
    async def build(self, *, workspace):
        output = workspace.output_dir
        for name in ("entities", "relationships", "text_units", "communities", "community_reports"):
            (output / f"{name}.parquet").write_bytes(b"fake")
        return validate_index_artifacts(output)

    async def local_search(self, *, workspace, query):
        return MicrosoftGraphRAGQueryResult("Backend Engineer uses PostgreSQL", {"text_units": []}, {"backend": "fake"})


class _FailingAdapter:
    async def build(self, *, workspace):
        raise GraphRAGIndexError("vendor failed")


def test_only_current_accepted_rows_are_projected_and_traceable() -> None:
    document = asyncio.run(DynamicKnowledgeProjectionProvider(_Repository([_row()])).list_documents("ws_a"))[0]
    assert document.knowledge_class is KnowledgeClass.DYNAMIC
    assert document.id == "graphrag:dynamic:krel_1:kver_1"
    assert document.evidence_ids == ("kev_1",)
    assert document.source_ids == ("src_1",)
    assert document.metadata["projection_hash"] == projection_hash(document)


def test_projection_is_deterministic_and_workspace_isolated() -> None:
    provider = DynamicKnowledgeProjectionProvider(_Repository([_row("ws_a"), _row("ws_b")]))
    first = asyncio.run(provider.list_documents("ws_a"))
    second = asyncio.run(provider.list_documents("ws_a"))
    assert first == second
    assert all(document.workspace_id == "ws_a" for document in first)
    assert asyncio.run(provider.list_documents("missing")) == []


def test_jsonl_export_is_utf8_parseable_and_stably_ordered(tmp_path: Path) -> None:
    documents = [
        GraphRAGDocument("b", "B", "中文", KnowledgeClass.DYNAMIC),
        GraphRAGDocument("a", "A", "text", KnowledgeClass.DYNAMIC),
    ]
    path = tmp_path / "input" / "documents.jsonl"
    assert GraphRAGExporter().export_jsonl(documents, path) == 2
    parsed = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [item["id"] for item in parsed] == ["a", "b"]
    assert parsed[1]["text"] == "中文"


def test_workspace_settings_are_idempotent_and_rate_limited(tmp_path: Path) -> None:
    workspace = GraphRAGWorkspace(tmp_path / "ws_a")
    workspace.prepare()
    workspace.prepare()
    settings = yaml.safe_load(workspace.settings_path.read_text(encoding="utf-8"))

    assert settings["concurrent_requests"] == 8
    assert settings["embed_text"]["batch_size"] == 10
    assert settings["completion_models"]["default_completion_model"]["retry"]["max_retries"] == 6
    assert settings["completion_models"]["default_completion_model"]["rate_limit"]["requests_per_period"] == 8
    assert settings["completion_models"]["community_structured"]["type"] == "qwen_json_object"
    assert settings["completion_models"]["community_structured"]["call_args"]["extra_body"]["enable_thinking"] is False
    assert settings["community_reports"]["completion_model_id"] == "community_structured"
    assert settings["community_reports"]["max_input_length"] == 4000


def test_adapter_bridges_dedicated_qwen_profile(monkeypatch) -> None:
    settings = type("SettingsStub", (), {
        "llm_model": "deepseek-r1-distill-qwen-7b",
        "llm_api_key": type("Secret", (), {"get_secret_value": lambda self: "llm-key"})(),
        "llm_base_url": "https://llm.example/v1",
        "embedding_api_key": None,
        "embedding_model": "text-embedding-v4",
        "embedding_base_url": "https://embed.example/v1",
        "qwen_structured_model": "qwen3.7-plus",
        "qwen_structured_api_key": type("Secret", (), {"get_secret_value": lambda self: "qwen-key"})(),
        "qwen_structured_base_url": "${ARTIFEX_LLM_BASE_URL}",
    })()
    for name in (
        "ARTIFEX_LLM_MODEL", "ARTIFEX_LLM_API_KEY", "ARTIFEX_LLM_BASE_URL",
        "ARTIFEX_EMBEDDING_MODEL", "ARTIFEX_EMBEDDING_API_KEY", "ARTIFEX_EMBEDDING_BASE_URL",
        "QWEN_STRUCTURED_MODEL", "QWEN_STRUCTURED_API_KEY", "QWEN_STRUCTURED_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    MicrosoftGraphRAGAdapter(settings=settings)._prepare_vendor_environment()
    assert __import__("os").environ["QWEN_STRUCTURED_MODEL"] == "qwen3.7-plus"
    assert __import__("os").environ["QWEN_STRUCTURED_BASE_URL"] == "https://llm.example/v1"


def test_neo4j_properties_use_items_for_node_and_relationship_values() -> None:
    class Neo4jValue:
        def __iter__(self):
            return iter(("wrong", "iteration"))

        def items(self):
            return (("knowledge_entity_id", "entity-1"), ("name", "Python"))

    properties = Neo4jGraphExpander._properties(Neo4jValue())
    assert properties == {"knowledge_entity_id": "entity-1", "name": "Python"}


def test_index_export_and_local_search(tmp_path: Path) -> None:
    def factory(workspace_id: str) -> GraphRAGWorkspace:
        return GraphRAGWorkspace(tmp_path / workspace_id)
    provider = DynamicKnowledgeProjectionProvider(_Repository([_row()]))
    result = asyncio.run(GraphRAGIndexer(provider, factory, adapter=_FakeAdapter()).build("ws_a"))
    assert result.document_count == 1
    retrieval = asyncio.run(GraphRAGRetriever(factory, adapter=_FakeAdapter()).local_search("ws_a", "PostgreSQL skills"))
    assert retrieval.answer == "Backend Engineer uses PostgreSQL"
    assert retrieval.metadata["backend"] == "fake"


def test_index_failure_is_not_silent_fallback(tmp_path: Path) -> None:
    def factory(workspace_id: str) -> GraphRAGWorkspace:
        return GraphRAGWorkspace(tmp_path / workspace_id)
    provider = DynamicKnowledgeProjectionProvider(_Repository([_row()]))
    try:
        asyncio.run(GraphRAGIndexer(provider, factory, adapter=_FailingAdapter()).build("ws_a"))
    except GraphRAGIndexError as exc:
        assert "vendor failed" in str(exc)
    else:
        raise AssertionError("vendor failure must propagate")
