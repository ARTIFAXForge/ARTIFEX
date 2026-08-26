from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from neo4j import AsyncTransaction

from artifex.graph.projection import JobGraphProjection
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.storage.neo4j.migrations import MIGRATION_LABEL
from artifex.storage.neo4j.queries import load_cypher_query


class JobGraphNotFoundError(LookupError):
    pass


class FieldGraphNotFoundError(LookupError):
    pass


class GraphJobSearchIntegrityError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class GraphJobSearchCandidate:
    job_id: str
    job_version_id: str
    projection_revision: int


def _to_serializable(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _clean_properties(props: dict[str, Any] | None) -> dict[str, Any] | None:
    if props is None:
        return None
    return {key: _to_serializable(value) for key, value in props.items()}


class Neo4jGraphRepository:
    """Write projections and read graph views inside a caller-owned transaction."""

    def __init__(self, transaction: AsyncTransaction) -> None:
        self._transaction = transaction

    async def replace_job_projection(
        self,
        projection: JobGraphProjection,
    ) -> None:
        result = await self._transaction.run(
            load_cypher_query("replace_job_projection"),
            parameters=projection.to_cypher_parameters(),
        )
        await result.consume()

    async def replace_job_projections_batch(
        self,
        projections: Sequence[JobGraphProjection],
    ) -> None:
        if not projections:
            return
        result = await self._transaction.run(
            load_cypher_query("replace_job_projections_batch"),
            parameters={
                "jobs": [
                    {
                        **projection.to_cypher_parameters()["job"],
                        "workspace_id": projection.workspace_id,
                        "skills": projection.to_cypher_parameters()["skills"],
                    }
                    for projection in projections
                ]
            },
        )
        await result.consume()

    async def search_published_jobs(
        self,
        *,
        workspace_id: str,
        job_ids: tuple[str, ...],
        normalized_name_query: str | None,
        field_codes: tuple[str, ...],
        levels: tuple[str, ...],
        skill_ids: tuple[str, ...],
        skill_match: str,
        skill_requirement: str,
        candidate_limit: int,
    ) -> tuple[GraphJobSearchCandidate, ...]:
        """Use the most selective indexed graph anchor for candidate lookup."""

        if skill_ids:
            query_name = "search_jobs_by_skills"
        elif field_codes:
            query_name = "search_jobs_by_fields"
        elif job_ids:
            query_name = "search_jobs_by_ids"
        elif normalized_name_query is not None:
            query_name = "search_jobs_by_name"
        else:  # The Tool contract requires at least one discovery predicate.
            raise ValueError("Job graph search requires an indexed predicate")

        result = await self._transaction.run(
            load_cypher_query(query_name),
            parameters={
                "workspace_id": workspace_id,
                "job_ids": list(job_ids),
                "name_query": normalized_name_query,
                "field_codes": list(field_codes),
                "levels": list(levels),
                "skill_ids": list(skill_ids),
                "skill_match": skill_match,
                "skill_requirement": skill_requirement,
                "candidate_limit": candidate_limit,
            },
        )
        candidates: list[GraphJobSearchCandidate] = []
        async for record in result:
            job_id = record["job_id"]
            job_version_id = record["job_version_id"]
            projection_revision = record["projection_revision"]
            if not isinstance(job_id, str) or not job_id:
                raise GraphJobSearchIntegrityError(
                    "Neo4j Job candidate has no stable job_id"
                )
            if not isinstance(job_version_id, str) or not job_version_id:
                raise GraphJobSearchIntegrityError(
                    "Neo4j Job candidate has no stable job_version_id"
                )
            if not isinstance(projection_revision, int) or projection_revision < 1:
                raise GraphJobSearchIntegrityError(
                    "Neo4j Job candidate has no valid projection revision"
                )
            candidates.append(
                GraphJobSearchCandidate(
                    job_id=job_id,
                    job_version_id=job_version_id,
                    projection_revision=projection_revision,
                )
            )
        return tuple(candidates)

    async def delete_merged_skills(
        self,
        skill_ids: Sequence[str],
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
    ) -> None:
        if not skill_ids:
            return
        result = await self._transaction.run(
            load_cypher_query("delete_merged_skills"),
            parameters={
                "skill_ids": sorted(set(skill_ids)),
                "workspace_id": workspace_id,
            },
        )
        await result.consume()

    async def delete_job_projection(
        self,
        job_id: str,
        job_version_id: str,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
    ) -> None:
        result = await self._transaction.run(
            load_cypher_query("delete_job_projection"),
            parameters={
                "job_id": job_id,
                "job_version_id": job_version_id,
                "workspace_id": workspace_id,
            },
        )
        await result.consume()

    async def clear_business_graph(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
    ) -> None:
        result = await self._transaction.run(
            load_cypher_query("clear_business_graph"),
            parameters={
                "migration_label": MIGRATION_LABEL,
                "workspace_id": workspace_id,
            },
        )
        await result.consume()

    async def read_job_graph(
        self,
        job_id: str,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
    ) -> dict[str, Any]:
        job_result = await self._transaction.run(
            load_cypher_query("read_job_graph"),
            parameters={"job_id": job_id, "workspace_id": workspace_id},
        )
        job_record = await job_result.single()
        if job_record is None or job_record["job"] is None:
            raise JobGraphNotFoundError(f"岗位图谱不存在: {job_id}")
        job_data = _clean_properties(dict(job_record["job"]))
        field_data = (
            _clean_properties(dict(job_record["field"]))
            if job_record["field"]
            else None
        )

        skills_result = await self._transaction.run(
            load_cypher_query("read_job_skills"),
            parameters={"job_id": job_id, "workspace_id": workspace_id},
        )
        skills = []
        async for record in skills_result:
            rel = _clean_properties(dict(record["relationship"])) or {}
            rel["type"] = str(record["rel_type"])
            skill = _clean_properties(dict(record["skill"]))
            skills.append({"relationship": rel, "skill": skill})

        evidences_result = await self._transaction.run(
            load_cypher_query("read_job_evidences"),
            parameters={"job_id": job_id, "workspace_id": workspace_id},
        )
        evidences = []
        async for record in evidences_result:
            evidence = _clean_properties(dict(record["evidence"]))
            source = (
                _clean_properties(dict(record["source"])) if record["source"] else None
            )
            evidences.append({"evidence": evidence, "source": source})

        return {
            "job": job_data,
            "field": field_data,
            "skills": skills,
            "evidences": evidences,
        }

    async def read_field_graph(
        self,
        field_code: str,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
    ) -> dict[str, Any]:
        field_result = await self._transaction.run(
            load_cypher_query("read_field"),
            parameters={
                "field_code": field_code,
                "workspace_id": workspace_id,
            },
        )
        field_record = await field_result.single()
        if field_record is None or field_record["field"] is None:
            raise FieldGraphNotFoundError(f"领域图谱不存在: {field_code}")
        field_data = _clean_properties(dict(field_record["field"]))

        jobs_result = await self._transaction.run(
            load_cypher_query("read_field_jobs"),
            parameters={
                "field_code": field_code,
                "workspace_id": workspace_id,
            },
        )
        jobs = []
        async for record in jobs_result:
            jobs.append(_clean_properties(dict(record["job"])))

        skills_result = await self._transaction.run(
            load_cypher_query("read_field_skills"),
            parameters={
                "field_code": field_code,
                "workspace_id": workspace_id,
            },
        )
        skill_edges = []
        async for record in skills_result:
            rel = _clean_properties(dict(record["relationship"])) or {}
            rel["type"] = str(record["rel_type"])
            rel["job_id"] = str(record["job_id"])
            skill = _clean_properties(dict(record["skill"]))
            skill_edges.append({"relationship": rel, "skill": skill})

        job_ids = {job["job_id"] for job in jobs}
        evidences_by_job: dict[str, list[dict[str, Any]]] = {
            job_id: [] for job_id in job_ids
        }
        for job_id in job_ids:
            ev_result = await self._transaction.run(
                load_cypher_query("read_job_evidences"),
                parameters={"job_id": job_id, "workspace_id": workspace_id},
            )
            async for record in ev_result:
                evidence = _clean_properties(dict(record["evidence"]))
                source = (
                    _clean_properties(dict(record["source"]))
                    if record["source"]
                    else None
                )
                evidences_by_job[job_id].append(
                    {"evidence": evidence, "source": source}
                )

        return {
            "field": field_data,
            "jobs": jobs,
            "skill_edges": skill_edges,
            "evidences_by_job": evidences_by_job,
        }

    async def read_dashboard_graph(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        field: str | None = None,
        level: str | None = None,
        category: str | None = None,
        job_limit: int = 80,
        edge_limit: int = 400,
    ) -> dict[str, Any]:
        parameters = {
            "workspace_id": workspace_id,
            "field": field,
            "level": level,
            "category": category,
        }
        jobs_result = await self._transaction.run(
            load_cypher_query("read_dashboard_jobs"),
            parameters={**parameters, "job_fetch_limit": job_limit + 1},
        )
        job_records = [record async for record in jobs_result]
        job_truncated = len(job_records) > job_limit
        job_records = job_records[:job_limit]

        base_nodes: dict[str, dict[str, Any]] = {}
        skill_nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []
        job_ids: list[str] = []
        for record in job_records:
            job = _clean_properties(dict(record["job"])) or {}
            job_id = str(job.get("job_id") or "")
            if not job_id:
                raise GraphJobSearchIntegrityError(
                    "Dashboard graph Job has no stable job_id"
                )
            job_ids.append(job_id)
            job_node_id = f"job:{job_id}"
            base_nodes[job_node_id] = {
                "node_id": job_node_id,
                "node_type": "job",
                "label": str(job.get("name") or job.get("normalized_name") or job_id),
                "field": job.get("field"),
                "level": job.get("level"),
                "category": None,
                "properties": {
                    key: job[key]
                    for key in (
                        "job_id",
                        "job_version_id",
                        "version",
                        "status",
                        "confidence",
                        "published_at",
                        "projection_revision",
                    )
                    if key in job
                },
            }

            field_node = (
                _clean_properties(dict(record["field"]))
                if record["field"] is not None
                else None
            )
            field_code = str((field_node or {}).get("code") or job.get("field") or "")
            if field_code:
                field_node_id = f"field:{field_code}"
                base_nodes[field_node_id] = {
                    "node_id": field_node_id,
                    "node_type": "field",
                    "label": field_code,
                    "field": field_code,
                    "level": None,
                    "category": None,
                    "properties": {"code": field_code},
                }
                relationship = (
                    _clean_properties(dict(record["relationship"]))
                    if record["relationship"] is not None
                    else {}
                ) or {}
                edges.append(
                    {
                        "edge_id": f"belongs:{job_id}:{field_code}",
                        "source_node_id": job_node_id,
                        "target_node_id": field_node_id,
                        "edge_type": "belongs_to_field",
                        "weight": None,
                        "confidence": None,
                        "properties": {
                            key: relationship[key]
                            for key in ("job_version_id",)
                            if key in relationship
                        },
                    }
                )

        if job_ids:
            skill_result = await self._transaction.run(
                load_cypher_query("read_dashboard_skill_edges"),
                parameters={
                    "workspace_id": workspace_id,
                    "job_ids": job_ids,
                    "category": category,
                    "skill_edge_fetch_limit": edge_limit + job_limit + 1,
                },
            )
            async for record in skill_result:
                skill = _clean_properties(dict(record["skill"])) or {}
                skill_id = str(skill.get("skill_id") or "")
                if not skill_id:
                    raise GraphJobSearchIntegrityError(
                        "Dashboard graph Skill has no stable skill_id"
                    )
                skill_node_id = f"skill:{skill_id}"
                skill_nodes[skill_node_id] = {
                    "node_id": skill_node_id,
                    "node_type": "skill",
                    "label": str(
                        skill.get("name") or skill.get("normalized_name") or skill_id
                    ),
                    "field": None,
                    "level": None,
                    "category": skill.get("category"),
                    "properties": {
                        key: skill[key]
                        for key in (
                            "skill_id",
                            "normalized_name",
                            "status",
                            "description",
                        )
                        if key in skill
                    },
                }
                relationship = _clean_properties(dict(record["relationship"])) or {}
                relationship_type = str(record["relationship_type"])
                job_id = str(record["job_id"])
                edge_id = str(
                    relationship.get("edge_id")
                    or f"{relationship_type.lower()}:{job_id}:{skill_id}"
                )
                edges.append(
                    {
                        "edge_id": edge_id,
                        "source_node_id": f"job:{job_id}",
                        "target_node_id": skill_node_id,
                        "edge_type": relationship_type.lower(),
                        "weight": (
                            float(relationship["weight"])
                            if relationship.get("weight") is not None
                            else None
                        ),
                        "confidence": (
                            float(relationship["confidence"])
                            if relationship.get("confidence") is not None
                            else None
                        ),
                        "properties": {
                            key: relationship[key]
                            for key in ("job_version_id",)
                            if key in relationship
                        },
                    }
                )

        edges.sort(
            key=lambda edge: (
                edge["edge_type"],
                edge["source_node_id"],
                edge["target_node_id"],
                edge["edge_id"],
            )
        )
        returned_edges = edges[:edge_limit]
        referenced_skill_ids = {
            edge["target_node_id"]
            for edge in returned_edges
            if edge["target_node_id"].startswith("skill:")
        }
        nodes = list(base_nodes.values()) + [
            skill_nodes[node_id]
            for node_id in sorted(referenced_skill_ids)
            if node_id in skill_nodes
        ]
        nodes.sort(key=lambda node: (node["node_type"], node["node_id"]))

        job_count_result = await self._transaction.run(
            load_cypher_query("count_dashboard_jobs"),
            parameters=parameters,
        )
        job_count_record = await job_count_result.single()
        skill_count_result = await self._transaction.run(
            load_cypher_query("count_dashboard_skill_edges"),
            parameters=parameters,
        )
        skill_count_record = await skill_count_result.single()
        field_edge_count_result = await self._transaction.run(
            load_cypher_query("count_dashboard_field_edges"),
            parameters=parameters,
        )
        field_edge_count_record = await field_edge_count_result.single()

        total_job_count = int(job_count_record["job_count"] or 0)
        total_skill_count = int(skill_count_record["skill_count"] or 0)
        total_edge_count = int(skill_count_record["skill_edge_count"] or 0) + int(
            field_edge_count_record["field_edge_count"] or 0
        )
        returned_job_count = sum(1 for node in nodes if node["node_type"] == "job")
        returned_field_count = sum(1 for node in nodes if node["node_type"] == "field")
        returned_skill_count = sum(1 for node in nodes if node["node_type"] == "skill")
        return {
            "truncated": job_truncated or total_edge_count > len(returned_edges),
            "nodes": nodes,
            "edges": returned_edges,
            "stats": {
                "returned_job_count": returned_job_count,
                "returned_field_count": returned_field_count,
                "returned_skill_count": returned_skill_count,
                "returned_edge_count": len(returned_edges),
                "total_job_count": total_job_count,
                "total_skill_count": total_skill_count,
                "total_edge_count": total_edge_count,
            },
        }

    async def read_full_graph(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
    ) -> dict[str, Any]:
        nodes_result = await self._transaction.run(
            load_cypher_query("read_all_nodes"),
            parameters={"workspace_id": workspace_id},
        )
        nodes: list[dict[str, Any]] = []
        async for record in nodes_result:
            labels = list(record["labels"])
            props = _clean_properties(dict(record["properties"]))
            nodes.append(
                {
                    "element_id": str(record["element_id"]),
                    "labels": labels,
                    "properties": props,
                }
            )

        edges_result = await self._transaction.run(
            load_cypher_query("read_all_relationships"),
            parameters={"workspace_id": workspace_id},
        )
        edges: list[dict[str, Any]] = []
        async for record in edges_result:
            props = _clean_properties(dict(record["properties"])) or {}
            props["type"] = str(record["rel_type"])
            edges.append(
                {
                    "source_element_id": str(record["source_element_id"]),
                    "target_element_id": str(record["target_element_id"]),
                    "relationship_id": str(record["relationship_id"]),
                    "rel_type": str(record["rel_type"]),
                    "properties": props,
                }
            )

        count_result = await self._transaction.run(
            load_cypher_query("count_graph_nodes"),
            parameters={"workspace_id": workspace_id},
        )
        count_record = await count_result.single()
        stats = {
            "job_count": int(count_record["job_count"]),
            "skill_count": int(count_record["skill_count"]),
            "field_count": int(count_record["field_count"]),
            "evidence_count": int(count_record["evidence_count"]),
            "source_count": int(count_record["source_count"]),
        }

        return {"nodes": nodes, "edges": edges, "stats": stats}


__all__ = [
    "FieldGraphNotFoundError",
    "GraphJobSearchIntegrityError",
    "GraphJobSearchCandidate",
    "JobGraphNotFoundError",
    "Neo4jGraphRepository",
]
