"""Opt-in GraphRAG smoke boundary; never runs in default CI."""

import os
import asyncio
from pathlib import Path

import pytest

from artifex.rag.graphrag.exporter import GraphRAGExporter
from artifex.rag.graphrag.microsoft_adapter import MicrosoftGraphRAGAdapter
from artifex.rag.graphrag.models import GraphRAGDocument, KnowledgeClass
from artifex.rag.graphrag.workspace import GraphRAGWorkspace


@pytest.mark.skipif(
    os.getenv("ARTIFEX_GRAPHRAG_SMOKE") != "1", reason="opt-in GraphRAG smoke test"
)
def test_graphrag_smoke_is_explicitly_opt_in(tmp_path: Path) -> None:
    workspace = GraphRAGWorkspace(tmp_path / "smoke")
    workspace.prepare()
    documents = [
        GraphRAGDocument(
            "smoke:1",
            "Backend Engineer REQUIRES PostgreSQL",
            "Backend Engineer requires PostgreSQL",
            KnowledgeClass.DYNAMIC,
        ),
        GraphRAGDocument(
            "smoke:2",
            "Backend Engineer REQUIRES Python",
            "Backend Engineer requires Python",
            KnowledgeClass.DYNAMIC,
        ),
        GraphRAGDocument(
            "smoke:3",
            "AI Agent Engineer REQUIRES RAG",
            "AI Agent Engineer requires RAG",
            KnowledgeClass.DYNAMIC,
        ),
        GraphRAGDocument(
            "smoke:4",
            "AI Agent Engineer REQUIRES MCP",
            "AI Agent Engineer requires MCP",
            KnowledgeClass.DYNAMIC,
        ),
        GraphRAGDocument(
            "smoke:5",
            "FastAPI RELATED_TO Python",
            "FastAPI is related to Python",
            KnowledgeClass.DYNAMIC,
        ),
    ]
    GraphRAGExporter().export_jsonl(documents, workspace.documents_path)
    adapter = MicrosoftGraphRAGAdapter(
        timeout_seconds=float(os.getenv("ARTIFEX_GRAPHRAG_SMOKE_TIMEOUT", "1800"))
    )
    artifacts = asyncio.run(adapter.build(workspace=workspace))
    assert set(artifacts.tables) == {
        "entities",
        "relationships",
        "text_units",
        "communities",
        "community_reports",
    }
    result = asyncio.run(
        adapter.local_search(
            workspace=workspace,
            query="What skills are associated with Backend Engineer?",
        )
    )
    text = f"{result.answer} {result.context}".casefold()
    assert "postgresql" in text and "python" in text
