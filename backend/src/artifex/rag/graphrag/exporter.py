"""Deterministic, Microsoft GraphRAG-compatible input export."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from artifex.rag.graphrag.models import GraphRAGDocument


class GraphRAGExporter:
    def export_jsonl(self, documents: Iterable[GraphRAGDocument], path: Path) -> int:
        ordered = sorted(documents, key=lambda item: item.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            for document in ordered:
                stream.write(json.dumps({
                    "id": document.id, "title": document.title, "text": document.text,
                    "metadata": document.metadata,
                }, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
        return len(ordered)

    def export_metadata(self, documents: Iterable[GraphRAGDocument], path: Path) -> int:
        """Write the ARTIFEX traceability sidecar."""
        ordered = sorted(documents, key=lambda item: item.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            for document in ordered:
                stream.write(json.dumps({"document_id": document.id, "metadata": document.metadata}, ensure_ascii=False, sort_keys=True) + "\n")
        return len(ordered)


__all__ = ["GraphRAGExporter"]
