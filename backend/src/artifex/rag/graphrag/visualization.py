"""Read-only projection of Microsoft GraphRAG output for the developer UI."""

from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path
from typing import Any

from artifex.rag.graphrag.exceptions import GraphRAGArtifactValidationError
from artifex.rag.graphrag.workspace import GraphRAGWorkspace


_SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]+$")
_TABLES = ("entities", "relationships", "communities", "text_units")


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, float) and value != value:
        return default
    return str(value)


def _items(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [_text(item) for item in value if _text(item)]
    if isinstance(value, str):
        raw = value.strip()
        if raw.startswith("["):
            try:
                return _items(json.loads(raw))
            except json.JSONDecodeError:
                pass
        return [part.strip() for part in raw.split(",") if part.strip()]
    return [_text(value)]


def _row_value(row: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if name in row and row[name] is not None:
            return row[name]
    return default


class GraphRAGVisualizationService:
    """Load vendor artifacts without mutating the GraphRAG workspace."""

    def __init__(self, workspace_root: Path, *, max_nodes: int = 200, max_edges: int = 500) -> None:
        self.workspace_root = workspace_root
        self.max_nodes = max_nodes
        self.max_edges = max_edges

    def _workspace(self, workspace_id: str) -> GraphRAGWorkspace:
        if not workspace_id or not _SAFE_ID.fullmatch(workspace_id):
            raise GraphRAGArtifactValidationError("非法 workspace_id")
        root = (self.workspace_root / workspace_id).resolve()
        base = self.workspace_root.resolve()
        if root.parent != base:
            raise GraphRAGArtifactValidationError("workspace 路径越界")
        if not root.is_dir():
            raise GraphRAGArtifactValidationError(f"GraphRAG workspace 不存在: {workspace_id}")
        return GraphRAGWorkspace(root)

    @staticmethod
    def _read_table(workspace: GraphRAGWorkspace, name: str) -> list[dict[str, Any]]:
        candidates = sorted(workspace.output_dir.glob(f"{name}.*"))
        if not candidates:
            return []
        path = next((item for item in candidates if item.suffix == ".parquet"), candidates[0])
        try:
            import pandas as pd
            return pd.read_parquet(path).to_dict(orient="records")
        except Exception as exc:  # vendor reader errors are exposed as an artifact error
            raise GraphRAGArtifactValidationError(f"无法读取 GraphRAG artifact: {path.name}") from exc

    @staticmethod
    def _metadata(workspace: GraphRAGWorkspace) -> list[dict[str, Any]]:
        path = workspace.metadata_dir / "document_metadata.jsonl"
        if not path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return rows

    @staticmethod
    def _meta_for(label: str, metadata: list[dict[str, Any]]) -> dict[str, list[str]]:
        normalized = label.casefold()
        matches = []
        for row in metadata:
            nested = row.get("metadata")
            values = dict(nested) if isinstance(nested, dict) else row
            searchable = " ".join(_text(value) for value in (row.get("text"), values.get("text"), values.get("title")))
            if normalized and normalized in searchable.casefold():
                matches.append(values)

        def values_for(plural: str, singular: str) -> set[str]:
            found: set[str] = set()
            for row in matches:
                value = row.get(plural, row.get(singular))
                if isinstance(value, (list, tuple, set)):
                    found.update(_text(item) for item in value if _text(item))
                elif value:
                    found.add(_text(value))
            return found
        return {
            "knowledge_ids": sorted(values_for("knowledge_ids", "knowledge_id")),
            "evidence_ids": sorted(values_for("evidence_ids", "evidence_id")),
            "source_ids": sorted(values_for("source_ids", "source_id")),
            "knowledge_class": sorted({_text(row.get("knowledge_class")) for row in matches if row.get("knowledge_class")}),
        }

    def graph(self, workspace_id: str, *, community_id: str | None = None, entity_id: str | None = None, hops: int = 1) -> dict[str, Any]:
        workspace = self._workspace(workspace_id)
        entities = self._read_table(workspace, "entities")
        relationships = self._read_table(workspace, "relationships")
        communities = self._read_table(workspace, "communities")
        text_units = self._read_table(workspace, "text_units")
        metadata = self._metadata(workspace)
        nodes: list[dict[str, Any]] = []
        id_by_alias: dict[str, str] = {}
        for row in entities:
            node_id = _text(_row_value(row, "id", "human_readable_id", "title"))
            label = _text(_row_value(row, "title", "human_readable_id", "name", "id"), node_id)
            if not node_id:
                continue
            node = {
                "id": node_id, "label": label,
                "type": _text(_row_value(row, "type", "entity_type"), "entity"),
                "description": _text(row.get("description")),
                "community_id": (_items(_row_value(row, "community_ids", "communities")) or [None])[0],
                "community_ids": _items(_row_value(row, "community_ids", "communities")),
                "degree": int(_row_value(row, "degree", default=0) or 0),
                **self._meta_for(label, metadata),
            }
            nodes.append(node)
            for alias in (node_id, label, _text(row.get("human_readable_id"))):
                if alias:
                    id_by_alias[alias.casefold()] = node_id
        edges: list[dict[str, Any]] = []
        for row in relationships:
            source = id_by_alias.get(_text(row.get("source")).casefold(), _text(row.get("source")))
            target = id_by_alias.get(_text(row.get("target")).casefold(), _text(row.get("target")))
            if not source or not target:
                continue
            edge_id = _text(_row_value(row, "id", "human_readable_id"), f"{source}->{target}")
            edges.append({"id": edge_id, "source": source, "target": target,
                          "label": _text(_row_value(row, "human_readable_id", "title", "relationship_type"), "relationship"),
                          "description": _text(row.get("description")),
                          "weight": float(_row_value(row, "weight", default=1) or 1),
                          **self._meta_for(_text(row.get("description")), metadata)})
        if community_id:
            allowed = {node["id"] for node in nodes if community_id in node["community_ids"]}
            nodes = [node for node in nodes if node["id"] in allowed]
            edges = [edge for edge in edges if edge["source"] in allowed and edge["target"] in allowed]
        if entity_id:
            adjacency: dict[str, set[str]] = {node["id"]: set() for node in nodes}
            for edge in edges:
                adjacency.setdefault(edge["source"], set()).add(edge["target"])
                adjacency.setdefault(edge["target"], set()).add(edge["source"])
            seen = {entity_id}
            queue = deque([(entity_id, 0)])
            while queue:
                current, distance = queue.popleft()
                if distance >= hops:
                    continue
                for neighbor in adjacency.get(current, set()):
                    if neighbor not in seen:
                        seen.add(neighbor)
                        queue.append((neighbor, distance + 1))
            nodes = [node for node in nodes if node["id"] in seen]
            edges = [edge for edge in edges if edge["source"] in seen and edge["target"] in seen]
        warning = None
        if len(nodes) > self.max_nodes or len(edges) > self.max_edges:
            warning = f"图规模较大，已限制为最多 {self.max_nodes} 个节点和 {self.max_edges} 条边"
            node_ids = {node["id"] for node in sorted(nodes, key=lambda item: (-item["degree"], item["id"]))[:self.max_nodes]}
            nodes = [node for node in nodes if node["id"] in node_ids]
            edges = [edge for edge in edges if edge["source"] in node_ids and edge["target"] in node_ids][:self.max_edges]
        return {"workspace_id": workspace_id, "index_version": "3.1.1", "build_status": "ready" if entities else "empty",
                "stats": {"documents": len(metadata), "entities": len(entities), "relationships": len(relationships), "communities": len(communities), "text_units": len(text_units)},
                "nodes": nodes, "edges": edges,
                "communities": [{"id": _text(_row_value(row, "id", "community")), "title": _text(_row_value(row, "title", "id")), "level": _row_value(row, "level")} for row in communities],
                "warning": warning}

    def detail(self, workspace_id: str, kind: str, element_id: str) -> dict[str, Any]:
        # Detail endpoints must not hide an element merely because the browse
        # view applied its 200/500 visualization cap.
        result = GraphRAGVisualizationService(
            self.workspace_root,
            max_nodes=10**9,
            max_edges=10**9,
        ).graph(workspace_id)
        collection = result["nodes"] if kind == "entity" else result["edges"]
        for element in collection:
            if element["id"] == element_id:
                return {"kind": kind, "element": element, "evidence": [{"knowledge_id": item} for item in element.get("knowledge_ids", [])]}
        raise GraphRAGArtifactValidationError(f"{kind} 不存在: {element_id}")


__all__ = ["GraphRAGVisualizationService"]
