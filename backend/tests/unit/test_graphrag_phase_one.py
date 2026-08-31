from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import yaml

from artifex.rag.graphrag.exporter import GraphRAGExporter
from artifex.rag.graphrag.indexer import GraphRAGIndexer
from artifex.rag.graphrag.models import (
    GraphRAGDocument,
    KnowledgeClass,
    projection_hash,
)
from artifex.rag.graphrag.provider import DynamicKnowledgeProjectionProvider
from artifex.rag.graphrag.workspace import GraphRAGWorkspace
from artifex.rag.graphrag.exceptions import GraphRAGIndexError
from artifex.rag.graphrag.microsoft_adapter import (
    MicrosoftGraphRAGQueryResult,
    validate_index_artifacts,
)
from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.artifex_adapter import (
    ArtifexGraphRAGAdapter,
    Neo4jGraphExpander,
)
from artifex.core.settings import LLMProfileSettings
from artifex.storage.postgres.evidence_retrieval import GraphIdValidation


def _row(workspace_id: str = "ws_a", status: str = "accepted") -> dict:
    return {
        "workspace_id": workspace_id,
        "document_id": "kdoc_1",
        "version_id": "kver_1",
        "relation_id": "krel_1",
        "source_entity_id": "kent_job",
        "target_entity_id": "kent_db",
        "source_entity_name": "Backend Engineer",
        "target_entity_name": "PostgreSQL",
        "relation_type": "REQUIRES",
        "confidence": 0.91,
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "status": status,
        "evidence": [
            {
                "evidence_id": "kev_1",
                "evidence_text": "Backend Engineer requires PostgreSQL",
                "source_id": "src_1",
                "source_url": "https://example.test",
                "trust_score": 0.8,
            }
        ],
    }


class _Repository:
    def __init__(self, rows):
        self.rows = rows

    async def list_current_accepted_knowledge(self, *, workspace_id):
        return [
            row
            for row in self.rows
            if workspace_id is None or row["workspace_id"] == workspace_id
        ]


class _FakeAdapter:
    async def build(self, *, workspace):
        output = workspace.output_dir
        for name in (
            "entities",
            "relationships",
            "text_units",
            "communities",
            "community_reports",
        ):
            (output / f"{name}.parquet").write_bytes(b"fake")
        return validate_index_artifacts(output)

    async def local_search(self, *, workspace, query):
        return MicrosoftGraphRAGQueryResult(
            "Backend Engineer uses PostgreSQL", {"text_units": []}, {"backend": "fake"}
        )


class _FailingAdapter:
    async def build(self, *, workspace):
        raise GraphRAGIndexError("vendor failed")


def test_only_current_accepted_rows_are_projected_and_traceable() -> None:
    document = asyncio.run(
        DynamicKnowledgeProjectionProvider(_Repository([_row()])).list_documents("ws_a")
    )[0]
    assert document.knowledge_class is KnowledgeClass.DYNAMIC
    assert document.id == "graphrag:dynamic:krel_1:kver_1"
    assert document.evidence_ids == ("kev_1",)
    assert document.source_ids == ("src_1",)
    assert document.metadata["projection_hash"] == projection_hash(document)


def test_projection_is_deterministic_and_workspace_isolated() -> None:
    provider = DynamicKnowledgeProjectionProvider(
        _Repository([_row("ws_a"), _row("ws_b")])
    )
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
    parsed = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
    ]
    assert [item["id"] for item in parsed] == ["a", "b"]
    assert parsed[1]["text"] == "中文"


def test_workspace_settings_are_idempotent_and_rate_limited(tmp_path: Path) -> None:
    workspace = GraphRAGWorkspace(tmp_path / "ws_a")
    workspace.prepare()
    workspace.prepare()
    settings = yaml.safe_load(workspace.settings_path.read_text(encoding="utf-8"))

    assert settings["concurrent_requests"] == 8
    assert settings["embed_text"]["batch_size"] == 10
    assert (
        settings["completion_models"]["default_completion_model"]["retry"][
            "max_retries"
        ]
        == 6
    )
    assert (
        settings["completion_models"]["default_completion_model"]["rate_limit"][
            "requests_per_period"
        ]
        == 8
    )
    assert (
        settings["completion_models"]["community_structured"]["type"]
        == "qwen_json_object"
    )
    assert (
        settings["completion_models"]["community_structured"]["call_args"][
            "extra_body"
        ]["enable_thinking"]
        is False
    )
    assert (
        settings["community_reports"]["completion_model_id"] == "community_structured"
    )
    assert settings["community_reports"]["max_input_length"] == 4000


def test_workspace_completion_models_honor_llm_profile(tmp_path: Path) -> None:
    profile = LLMProfileSettings(
        profile_id="agent-planner",
        provider_id="gateway",
        base_url="https://llm.example/v1",
        api_key="test-secret",
        model="model-a",
        timeout_seconds=37,
        max_retries=3,
        temperature=0.25,
        request_max_output_tokens=2048,
        request_settings={"top_p": 0.4},
    )
    workspace = GraphRAGWorkspace(tmp_path / "ws_profile", llm_profile=profile)

    workspace.prepare()
    settings = yaml.safe_load(workspace.settings_path.read_text(encoding="utf-8"))
    call_args = settings["completion_models"]["default_completion_model"]["call_args"]

    assert call_args["timeout"] == 37
    assert call_args["max_tokens"] == 2048
    assert call_args["temperature"] == 0.25
    assert call_args["top_p"] == 0.4
    assert settings["completion_models"]["default_completion_model"]["retry"][
        "max_retries"
    ] == 3


def test_workspace_applies_profile_to_late_created_structured_model(tmp_path: Path) -> None:
    profile = LLMProfileSettings(
        profile_id="agent-planner",
        provider_id="gateway",
        base_url="https://llm.example/v1",
        api_key="test-secret",
        model="model-a",
        timeout_seconds=41,
        max_retries=4,
        temperature=0.15,
        request_max_output_tokens=3072,
        request_settings={"top_p": 0.35},
    )
    workspace = GraphRAGWorkspace(tmp_path / "ws_structured_profile", llm_profile=profile)
    workspace.prepare()
    settings = yaml.safe_load(workspace.settings_path.read_text(encoding="utf-8"))
    call_args = settings["completion_models"]["community_structured"]["call_args"]

    assert call_args["timeout"] == 41
    assert call_args["max_tokens"] == 3072
    assert call_args["temperature"] == 0.15
    assert call_args["top_p"] == 0.35
    assert call_args["extra_body"]["enable_thinking"] is False


def test_adapter_bridges_dedicated_qwen_profile(monkeypatch) -> None:
    settings = type(
        "SettingsStub",
        (),
        {
            "llm_model": "deepseek-r1-distill-qwen-7b",
            "llm_api_key": type(
                "Secret", (), {"get_secret_value": lambda self: "llm-key"}
            )(),
            "llm_base_url": "https://llm.example/v1",
            "embedding_api_key": None,
            "embedding_model": "text-embedding-v4",
            "embedding_base_url": "https://embed.example/v1",
            "qwen_structured_model": "qwen3.7-plus",
            "qwen_structured_api_key": type(
                "Secret", (), {"get_secret_value": lambda self: "qwen-key"}
            )(),
            "qwen_structured_base_url": "${ARTIFEX_LLM_BASE_URL}",
        },
    )()
    for name in (
        "ARTIFEX_LLM_MODEL",
        "ARTIFEX_LLM_API_KEY",
        "ARTIFEX_LLM_BASE_URL",
        "ARTIFEX_EMBEDDING_MODEL",
        "ARTIFEX_EMBEDDING_API_KEY",
        "ARTIFEX_EMBEDDING_BASE_URL",
        "QWEN_STRUCTURED_MODEL",
        "QWEN_STRUCTURED_API_KEY",
        "QWEN_STRUCTURED_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    MicrosoftGraphRAGAdapter(settings=settings)._prepare_vendor_environment()
    assert __import__("os").environ["QWEN_STRUCTURED_MODEL"] == "qwen3.7-plus"
    assert (
        __import__("os").environ["QWEN_STRUCTURED_BASE_URL"] == "https://llm.example/v1"
    )


def test_adapter_profile_overrides_stale_vendor_environment(monkeypatch) -> None:
    profile = LLMProfileSettings(
        profile_id="agent-planner",
        provider_id="catalog-gateway",
        base_url="https://catalog.example/v1",
        api_key="catalog-key",
        model="catalog-model",
        timeout_seconds=60,
        max_retries=2,
        temperature=0,
    )
    settings = type(
        "SettingsStub",
        (),
        {
            "llm_profile": lambda self, scenario: profile,
            "embedding_api_key": None,
            "embedding_model": "embedding-model",
            "embedding_base_url": "https://embed.example/v1",
        },
    )()
    monkeypatch.setenv("ARTIFEX_LLM_MODEL", "stale-model")
    monkeypatch.setenv("ARTIFEX_LLM_API_KEY", "stale-key")
    monkeypatch.setenv("ARTIFEX_LLM_BASE_URL", "https://stale.example/v1")
    monkeypatch.setenv("QWEN_STRUCTURED_MODEL", "stale-structured-model")
    monkeypatch.setenv("QWEN_STRUCTURED_API_KEY", "stale-structured-key")
    monkeypatch.setenv("QWEN_STRUCTURED_BASE_URL", "https://stale.example/v1")

    MicrosoftGraphRAGAdapter(settings=settings)._prepare_vendor_environment()

    import os

    assert os.environ["ARTIFEX_LLM_MODEL"] == "catalog-model"
    assert os.environ["ARTIFEX_LLM_API_KEY"] == "catalog-key"
    assert os.environ["ARTIFEX_LLM_BASE_URL"] == "https://catalog.example/v1"
    assert os.environ["QWEN_STRUCTURED_MODEL"] == "catalog-model"
    assert os.environ["QWEN_STRUCTURED_API_KEY"] == "catalog-key"
    assert os.environ["QWEN_STRUCTURED_BASE_URL"] == "https://catalog.example/v1"


def test_neo4j_properties_use_items_for_node_and_relationship_values() -> None:
    class Neo4jValue:
        def __iter__(self):
            return iter(("wrong", "iteration"))

        def items(self):
            return (("knowledge_entity_id", "entity-1"), ("name", "Python"))

    properties = Neo4jGraphExpander._properties(Neo4jValue())
    assert properties == {"knowledge_entity_id": "entity-1", "name": "Python"}


def test_neo4j_expansion_is_hop_path_seed_and_relation_bounded() -> None:
    async def exercise() -> None:
        result = SimpleNamespace(
            data=AsyncMock(
                return_value=[
                    {
                        "path_nodes": [
                            {"knowledge_entity_id": "kent_2"},
                            {"knowledge_entity_id": "kent_1"},
                        ],
                        "path_relationships": [
                            {
                                "properties": {"knowledge_relation_id": "krel_1"},
                                "relationship_type": "REQUIRES",
                            }
                        ],
                        "hop_count": 2,
                    }
                ]
            )
        )
        transaction = SimpleNamespace(run=AsyncMock(return_value=result))
        expander = Neo4jGraphExpander(
            transaction,
            max_hops=2,
            max_paths=17,
        )

        entities, relationships = await expander.expand(
            workspace_id="ws_a",
            entity_ids=["kent_1", "kent_1"],
            relation_ids=["krel_1"],
        )

        query = transaction.run.await_args.args[0]
        parameters = transaction.run.await_args.kwargs
        assert "*1..2" in query
        assert "all(node IN nodes(path)" in query
        assert "type(relationship) IN $allowed_relation_types" in query
        assert "LIMIT $max_paths" in query
        assert parameters["entity_ids"] == ["kent_1"]
        assert parameters["max_paths"] == 17
        assert "REQUIRES" in parameters["allowed_relation_types"]
        assert [item["id"] for item in entities] == ["kent_1", "kent_2"]
        assert relationships[0]["id"] == "krel_1"
        assert relationships[0]["properties"]["relationship_type"] == "REQUIRES"

    asyncio.run(exercise())


def test_artifex_graph_expansion_drops_ids_not_validated_by_postgres() -> None:
    candidate = SimpleNamespace(
        evidence_id="kev-1",
        row=SimpleNamespace(
            evidence=SimpleNamespace(
                evidence_text="Backend Engineer requires PostgreSQL",
                source_url="https://example.test",
            ),
            entity=SimpleNamespace(entity_id="kent-valid"),
            relation=SimpleNamespace(relation_id="krel-valid"),
        ),
        rerank_score=None,
        rrf_score=0.9,
    )
    hybrid = SimpleNamespace(
        search=AsyncMock(
            return_value=SimpleNamespace(
                candidates=[candidate],
                degraded_mode="sparse_only",
            )
        )
    )
    expander = SimpleNamespace(
        expand=AsyncMock(
            return_value=(
                ({"id": "kent-valid"}, {"id": "kent-stale"}),
                ({"id": "krel-valid"}, {"id": "krel-stale"}),
            )
        )
    )
    resolver = SimpleNamespace(
        validate_graph_ids=AsyncMock(
            return_value=GraphIdValidation(
                frozenset({"kent-valid"}),
                frozenset({"krel-valid"}),
            )
        ),
        resolve=AsyncMock(return_value=()),
    )

    context = asyncio.run(
        ArtifexGraphRAGAdapter(
            hybrid,
            graph_expander=expander,
            provenance_resolver=resolver,
        ).retrieve(
            workspace_id="ws_a",
            query="PostgreSQL",
            top_k=5,
        )
    )

    assert [item["id"] for item in context.graph_entities] == ["kent-valid"]
    assert [item["id"] for item in context.graph_relationships] == ["krel-valid"]
    assert context.retrieval_metadata["graph_validation"] == "postgres_validated"


def test_artifex_graph_validation_fails_closed_but_keeps_direct_evidence() -> None:
    candidate = SimpleNamespace(
        evidence_id="kev-1",
        row=SimpleNamespace(
            evidence=SimpleNamespace(evidence_text="evidence", source_url=None),
            entity=SimpleNamespace(entity_id="kent-1"),
            relation=None,
        ),
        rerank_score=None,
        rrf_score=0.9,
    )
    hybrid = SimpleNamespace(
        search=AsyncMock(
            return_value=SimpleNamespace(candidates=[candidate], degraded_mode=None)
        )
    )
    resolver = SimpleNamespace(
        validate_graph_ids=AsyncMock(side_effect=RuntimeError("postgres down")),
        resolve=AsyncMock(return_value=()),
    )
    expander = SimpleNamespace(expand=AsyncMock(return_value=(({"id": "kent-1"},), ())))

    context = asyncio.run(
        ArtifexGraphRAGAdapter(
            hybrid,
            graph_expander=expander,
            provenance_resolver=resolver,
        ).retrieve(workspace_id="ws_a", query="evidence", top_k=5)
    )

    assert context.direct_evidence[0]["evidence_id"] == "kev-1"
    assert context.graph_entities == ()
    assert context.retrieval_metadata["graph_validation"] == "failed_closed"
    assert context.retrieval_metadata["graph_error_type"] == "RuntimeError"


def test_versioned_artifex_retrieval_skips_current_state_graph_expansion() -> None:
    candidate = SimpleNamespace(
        evidence_id="kev-1",
        row=SimpleNamespace(
            evidence=SimpleNamespace(
                evidence_text="Backend Engineer requires PostgreSQL",
                source_url="https://example.test",
            ),
            entity=None,
            relation=SimpleNamespace(relation_id="krel-1"),
        ),
        rerank_score=None,
        rrf_score=0.9,
    )

    class _Hybrid:
        version_id = None
        top_k = None

        async def search(self, **kwargs):
            self.version_id = kwargs["version_id"]
            self.top_k = kwargs["top_k"]
            return SimpleNamespace(candidates=[candidate], degraded_mode="sparse_only")

    class _Expander:
        calls = 0

        async def expand(self, **kwargs):
            self.calls += 1
            return ({"id": "wrong-version"},), ()

    hybrid = _Hybrid()
    expander = _Expander()
    context = asyncio.run(
        ArtifexGraphRAGAdapter(
            hybrid,
            graph_expander=expander,
            candidate_k=20,
        ).retrieve(
            workspace_id="ws-a",
            query="PostgreSQL",
            top_k=5,
            version_id="kver-1",
        )
    )

    assert hybrid.version_id == "kver-1"
    assert hybrid.top_k == 20
    assert expander.calls == 0
    assert context.graph_entities == ()
    assert context.retrieval_metadata["graph_expansion"] == "skipped_for_version_filter"


def test_index_export_and_explicit_vendor_local_search(tmp_path: Path) -> None:
    def factory(workspace_id: str) -> GraphRAGWorkspace:
        return GraphRAGWorkspace(tmp_path / workspace_id)

    provider = DynamicKnowledgeProjectionProvider(_Repository([_row()]))
    adapter = _FakeAdapter()
    result = asyncio.run(
        GraphRAGIndexer(provider, factory, adapter=adapter).build("ws_a")
    )
    assert result.document_count == 1
    retrieval = asyncio.run(
        adapter.local_search(
            workspace=factory("ws_a"),
            query="PostgreSQL skills",
        )
    )
    assert retrieval.answer == "Backend Engineer uses PostgreSQL"
    assert retrieval.metadata["backend"] == "fake"


def test_index_failure_is_not_silent_fallback(tmp_path: Path) -> None:
    def factory(workspace_id: str) -> GraphRAGWorkspace:
        return GraphRAGWorkspace(tmp_path / workspace_id)

    provider = DynamicKnowledgeProjectionProvider(_Repository([_row()]))
    try:
        asyncio.run(
            GraphRAGIndexer(provider, factory, adapter=_FailingAdapter()).build("ws_a")
        )
    except GraphRAGIndexError as exc:
        assert "vendor failed" in str(exc)
    else:
        raise AssertionError("vendor failure must propagate")
