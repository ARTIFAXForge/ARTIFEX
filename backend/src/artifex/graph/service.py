from __future__ import annotations

import base64
import csv
import io
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Any
from uuid import uuid4

from artifex.models.graph_snapshot import GraphSnapshot
from artifex.storage.neo4j.graph_queries import Neo4jGraphQueryRepository
from artifex.storage.postgres.graph_snapshots import GraphSnapshotRepository


SCHEMA_VERSION = "1.0.0"
EXPORT_TTL = timedelta(minutes=15)
LEGEND = {
    "job": "岗位",
    "skill": "技能",
}


class GraphNotFoundError(LookupError):
    pass


class GraphSnapshotNotFoundError(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class GraphExportResult:
    snapshot_id: str
    format: str
    download_url: str
    expires_at: datetime


class GraphService:
    def __init__(
        self,
        query_repository: Neo4jGraphQueryRepository,
        snapshot_repository: GraphSnapshotRepository,
    ) -> None:
        self._query_repository = query_repository
        self._snapshot_repository = snapshot_repository

    async def get_job_graph(
        self,
        job_id: str,
        *,
        view: str,
        level: str,
    ) -> dict[str, Any]:
        result = await self._query_repository.get_job_graph(job_id)
        if result is None:
            raise GraphNotFoundError(job_id)
        return {
            "graph_id": f"graph_{job_id}",
            "graph_version": result.graph_version,
            "schema_version": SCHEMA_VERSION,
            "job_id": job_id,
            "view": view,
            "level": level,
            "nodes": result.nodes,
            "edges": result.edges,
            "legend": LEGEND,
        }

    async def get_field_graph(
        self,
        field: str,
        *,
        view: str,
        level: str,
        source_ids: list[str] | None = None,
        include_statuses: list[str] | None = None,
    ) -> dict[str, Any]:
        result = await self._query_repository.get_field_graph(
            field,
            source_ids=source_ids,
            include_statuses=include_statuses,
        )
        if result is None:
            raise GraphNotFoundError(field)
        return {
            "graph_id": f"graph_field_{field}",
            "schema_version": SCHEMA_VERSION,
            "field": result.field,
            "view": view,
            "level": level,
            "nodes": result.nodes,
            "edges": result.edges,
            "legend": LEGEND,
        }

    async def create_snapshot(
        self,
        *,
        field: str,
        source_ids: list[str],
        include_statuses: list[str],
        snapshot_note: str | None,
    ) -> str:
        snapshot_id = f"snapshot_{uuid4().hex}"
        graph = await self.get_field_graph(
            field,
            view="skill",
            level="skill_point",
            source_ids=source_ids,
            include_statuses=include_statuses,
        )
        graph["snapshot_id"] = snapshot_id
        graph["graph_version"] = snapshot_id
        self._snapshot_repository.add(
            GraphSnapshot(
                snapshot_id=snapshot_id,
                field=field,
                source_ids=source_ids,
                include_statuses=include_statuses,
                snapshot_note=snapshot_note,
                graph_data=graph,
            )
        )
        await self._snapshot_repository.flush()
        return snapshot_id

    async def export_snapshot(
        self,
        snapshot_id: str,
        export_format: str,
    ) -> GraphExportResult:
        snapshot = await self._snapshot_repository.get(snapshot_id)
        if snapshot is None:
            raise GraphSnapshotNotFoundError(snapshot_id)
        content, media_type = _serialize_graph(snapshot.graph_data, export_format)
        encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
        return GraphExportResult(
            snapshot_id=snapshot_id,
            format=export_format,
            download_url=f"data:{media_type};base64,{encoded}",
            expires_at=datetime.now(UTC) + EXPORT_TTL,
        )


def _serialize_graph(
    graph: dict[str, Any],
    export_format: str,
) -> tuple[str, str]:
    if export_format == "json":
        return (
            json.dumps(graph, ensure_ascii=False, separators=(",", ":")),
            "application/json",
        )
    if export_format == "graphml":
        return _graphml(graph), "application/graphml+xml"
    if export_format == "csv":
        return _csv(graph), "text/csv"
    raise ValueError(f"Unsupported graph export format: {export_format}")


def _graphml(graph: dict[str, Any]) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
        '<key id="type" for="all" attr.name="type" attr.type="string"/>',
        '<key id="label" for="node" attr.name="label" attr.type="string"/>',
        '<graph edgedefault="directed">',
    ]
    for node in graph["nodes"]:
        lines.append(
            f'<node id="{escape(str(node["node_id"]), quote=True)}">'
            f'<data key="type">{escape(str(node["node_type"]))}</data>'
            f'<data key="label">{escape(str(node["label"]))}</data>'
            "</node>"
        )
    for edge in graph["edges"]:
        lines.append(
            f'<edge id="{escape(str(edge["edge_id"]), quote=True)}" '
            f'source="{escape(str(edge["source"]), quote=True)}" '
            f'target="{escape(str(edge["target"]), quote=True)}">'
            f'<data key="type">{escape(str(edge["edge_type"]))}</data>'
            "</edge>"
        )
    lines.extend(["</graph>", "</graphml>"])
    return "\n".join(lines)


def _csv(graph: dict[str, Any]) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["record_type", "id", "source", "target", "type", "label"])
    for node in graph["nodes"]:
        writer.writerow(
            ["node", node["node_id"], "", "", node["node_type"], node["label"]]
        )
    for edge in graph["edges"]:
        writer.writerow(
            [
                "edge",
                edge["edge_id"],
                edge["source"],
                edge["target"],
                edge["edge_type"],
                "",
            ]
        )
    return output.getvalue()


__all__ = [
    "GraphExportResult",
    "GraphNotFoundError",
    "GraphService",
    "GraphSnapshotNotFoundError",
]
