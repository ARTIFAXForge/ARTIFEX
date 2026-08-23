from pathlib import Path

import pytest

from artifex.rag.graphrag.visualization import GraphRAGVisualizationService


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
