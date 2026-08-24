from pathlib import Path

import pytest

from artifex.rag.graphrag.visualization import GraphRAGVisualizationService
from artifex.rag.graphrag.provenance import GraphRAGProvenanceService


def test_graph_filters_community_and_two_hop_neighbors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "ws_demo"
    (workspace / "output").mkdir(parents=True)
    (workspace / "metadata").mkdir()
    (workspace / "metadata" / "document_metadata.jsonl").write_text(
        '{"knowledge_id":"k1","evidence_id":"e1","source_id":"s1","text":"Python graph"}\n',
        encoding="utf-8",
    )
    tables = {
        "entities": [
            {"id": "a", "title": "Python", "type": "skill", "community_ids": ["c1"], "degree": 2},
            {"id": "b", "title": "Graph", "type": "technology", "community_ids": ["c1"], "degree": 2},
            {"id": "c", "title": "Database", "type": "technology", "community_ids": ["c2"], "degree": 1},
        ],
        "relationships": [
            {"id": "r1", "source": "a", "target": "b", "description": "uses", "weight": 1},
            {"id": "r2", "source": "b", "target": "c", "description": "stores", "weight": 1},
        ],
        "communities": [{"id": "c1", "title": "Core", "level": 0}],
        "text_units": [{"id": "t1"}],
    }
    monkeypatch.setattr(GraphRAGVisualizationService, "_read_table", staticmethod(lambda _workspace, name: tables[name]))
    service = GraphRAGVisualizationService(tmp_path)

    result = service.graph("ws_demo", entity_id="a", hops=2)

    assert {node["id"] for node in result["nodes"]} == {"a", "b", "c"}
    assert result["stats"] == {"documents": 1, "entities": 3, "relationships": 2, "communities": 1, "text_units": 1}
    assert result["nodes"][0]["knowledge_ids"] == ["k1"]


def test_graph_rejects_workspace_escape(tmp_path: Path) -> None:
    service = GraphRAGVisualizationService(tmp_path)
    with pytest.raises(Exception, match="非法 workspace_id"):
        service.graph("../other")


def test_provenance_bridge_resolves_relationship_to_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "ws_demo"
    (workspace / "output").mkdir(parents=True)
    (workspace / "metadata").mkdir()
    (workspace / "input").mkdir()
    (workspace / "input" / "documents.jsonl").write_text(
        '{"id":"doc-1","title":"招聘页","text":"负责基于 RAG 架构构建企业智能 Agent"}\n', encoding="utf-8"
    )
    (workspace / "metadata" / "document_metadata.jsonl").write_text(
        '{"document_id":"doc-1","metadata":{"knowledge_ids":["k001"],"evidence_ids":["kev001"],"evidence":[{"id":"kev001","content":"负责基于 RAG 架构构建企业智能 Agent"}],"sources":[{"source_id":"src001","url":"https://example.test/jobs/1"}]}}\n',
        encoding="utf-8",
    )
    tables = {
        "entities": [{"id": "e1", "title": "AI Agent Engineer"}, {"id": "e2", "title": "RAG"}],
        "relationships": [{"id": "r1", "source": "e1", "target": "e2", "relationship_type": "REQUIRES", "confidence": 0.91}],
        "text_units": [{"id": "t1", "text": "负责基于 RAG 架构构建企业智能 Agent", "relationship_ids": ["r1"], "document_ids": ["doc-1"]}],
    }
    monkeypatch.setattr(GraphRAGProvenanceService, "_read_table", staticmethod(lambda _workspace, name: tables[name]))

    result = GraphRAGProvenanceService(tmp_path).relationship("ws_demo", "r1")

    assert result["relationships"][0]["type"] == "REQUIRES"
    assert result["text_units"][0]["id"] == "t1"
    assert result["documents"][0]["id"] == "doc-1"
    assert result["knowledge_ids"] == ["k001"]
    assert result["evidence"][0]["content"].startswith("负责基于")
    assert result["sources"][0]["url"] == "https://example.test/jobs/1"
