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


class GraphNodeNotFoundError(LookupError):
    pass


class GraphJobSearchIntegrityError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class GraphJobSearchCandidate:
    job_id: str
    job_version_id: str
    projection_revision: int


# 图上可被检索/展开的业务节点标签，以及可遍历的关系类型。
GRAPH_NODE_LABELS: tuple[str, ...] = ("Job", "Field", "Skill", "Evidence", "Source")
GRAPH_REL_TYPES: tuple[str, ...] = (
    "REQUIRES",
    "PREFERS",
    "BELONGS_TO_FIELD",
    "SUPPORTED_BY",
    "FROM_SOURCE",
)

# Dashboard 图的边语义优先级。字母序（belongs_to_field < prefers < requires）会把
# 最重要的硬技能边排到最后并整体截掉，前端因此收到一张「这些岗位没有硬技能要求」
# 的假图；这里改按语义排序，requires 永远排在最前。
DASHBOARD_EDGE_TYPE_PRIORITY: dict[str, int] = {
    "requires": 0,
    "belongs_to_field": 1,
    "prefers": 2,
}
DASHBOARD_EDGE_PRIORITIES: tuple[str, ...] = ("semantic", "weight", "balanced")
# balanced 用的类型折扣：结构边不该压过硬技能边，也不该被加分边压过。
_DASHBOARD_BALANCED_TYPE_WEIGHT: dict[str, float] = {
    "requires": 1.0,
    "belongs_to_field": 0.85,
    "prefers": 0.6,
}
_MAX_EDGE_TYPE_RANK = len(DASHBOARD_EDGE_TYPE_PRIORITY)

# node_id 采用与 Dashboard 图一致的 "<小写标签>:<业务主键>" 复合形式。
_NODE_TYPE_BY_LABEL: dict[str, str] = {
    label: label.lower() for label in GRAPH_NODE_LABELS
}
_LABEL_BY_NODE_TYPE: dict[str, str] = {
    node_type: label for label, node_type in _NODE_TYPE_BY_LABEL.items()
}
_BUSINESS_KEY_BY_LABEL: dict[str, str] = {
    "Job": "job_id",
    "Field": "code",
    "Skill": "skill_id",
    "Evidence": "evidence_id",
    "Source": "source_id",
}
# 节点属性白名单：definition / source_text 这类长正文一律不出图接口。
_NODE_PROPERTY_ALLOWLIST: dict[str, tuple[str, ...]] = {
    "Job": (
        "job_id",
        "job_version_id",
        "version",
        "status",
        "confidence",
        "published_at",
        "projection_revision",
    ),
    "Field": ("code",),
    "Skill": ("skill_id", "normalized_name", "category", "status", "description"),
    "Evidence": (
        "evidence_id",
        "segment_id",
        "text_span",
        "source_order",
        "confidence",
        "extractor_version",
    ),
    "Source": ("source_id", "name", "source_type", "trust_level", "status"),
}


def node_label_from_type(node_type: str) -> str:
    """把对外的小写 node_type 还原成 Neo4j 标签。"""
    label = _LABEL_BY_NODE_TYPE.get(node_type)
    if label is None:
        raise ValueError(f"Unknown graph node type: {node_type}")
    return label


def node_kind_from_labels(labels: Sequence[str]) -> str | None:
    """从节点标签列表里取出唯一的业务标签；没有则返回 None。"""
    for label in labels:
        if label in _NODE_TYPE_BY_LABEL:
            return label
    return None


def compose_node_id(label: str, business_id: str) -> str:
    return f"{_NODE_TYPE_BY_LABEL[label]}:{business_id}"


def parse_node_id(node_id: str) -> tuple[str, str]:
    """把 "skill:skill_python" 拆成 ("Skill", "skill_python")。"""
    node_type, separator, business_id = node_id.partition(":")
    if not separator or not business_id:
        raise ValueError(f"Invalid graph node id: {node_id}")
    return node_label_from_type(node_type), business_id


def build_graph_node_view(
    labels: Sequence[str],
    properties: dict[str, Any] | None,
) -> dict[str, Any]:
    """把一个图节点整形成对外的统一视图（含 node_id、白名单属性）。"""
    label = node_kind_from_labels(labels)
    if label is None:
        raise GraphJobSearchIntegrityError(
            f"Graph node has no business label: {sorted(labels)}"
        )
    props = _clean_properties(properties) or {}
    business_id = str(props.get(_BUSINESS_KEY_BY_LABEL[label]) or "")
    if not business_id:
        raise GraphJobSearchIntegrityError(
            f"Graph node of label {label} has no stable business id"
        )
    if label == "Job":
        display = str(props.get("name") or props.get("normalized_name") or business_id)
        sublabel = props.get("field")
    elif label == "Field":
        display = business_id
        sublabel = None
    elif label == "Skill":
        display = str(props.get("name") or props.get("normalized_name") or business_id)
        sublabel = props.get("category")
    elif label == "Evidence":
        display = business_id
        sublabel = props.get("segment_id")
    else:
        display = str(props.get("name") or business_id)
        sublabel = props.get("source_type")
    return {
        "node_id": compose_node_id(label, business_id),
        "node_type": _NODE_TYPE_BY_LABEL[label],
        "label": display,
        "sublabel": sublabel if sublabel is None else str(sublabel),
        "field": props.get("field") if label == "Job" else (
            business_id if label == "Field" else None
        ),
        "level": props.get("level") if label == "Job" else None,
        "category": props.get("category") if label == "Skill" else None,
        "business_id": business_id,
        "properties": {
            key: props[key]
            for key in _NODE_PROPERTY_ALLOWLIST[label]
            if key in props
        },
    }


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
        edge_priority: str = "semantic",
        per_job_edge_floor: int = 3,
        job_offset: int = 0,
    ) -> dict[str, Any]:
        parameters = {
            "workspace_id": workspace_id,
            "field": field,
            "level": level,
            "category": category,
        }
        jobs_result = await self._transaction.run(
            load_cypher_query("read_dashboard_jobs"),
            parameters={
                **parameters,
                "job_offset": job_offset,
                "job_fetch_limit": job_limit + 1,
            },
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

        skill_edge_totals_by_job: dict[str, int] = {}
        fetched_skill_edges_by_job: dict[str, int] = {}
        if job_ids:
            per_job_edge_fetch_limit = max(
                per_job_edge_floor + 1,
                -(-edge_limit // len(job_ids)) + 1,
            )
            skill_result = await self._transaction.run(
                load_cypher_query("read_dashboard_skill_edges"),
                parameters={
                    "workspace_id": workspace_id,
                    "job_ids": job_ids,
                    "category": category,
                    "per_job_edge_fetch_limit": per_job_edge_fetch_limit,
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
                fetched_skill_edges_by_job[job_id] = (
                    fetched_skill_edges_by_job.get(job_id, 0) + 1
                )
                # 子查询已按 per-job 上限截断，总量由 Cypher 单独回报，
                # 缺省时退化为「取到多少就是多少」，绝不谎报为 0。
                skill_edge_totals_by_job[job_id] = max(
                    _optional_record_int(record, "job_skill_edge_total"),
                    fetched_skill_edges_by_job[job_id],
                )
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

        returned_edges = _select_dashboard_edges(
            edges,
            edge_limit=edge_limit,
            edge_priority=edge_priority,
            per_job_edge_floor=per_job_edge_floor,
            job_count=len(job_ids),
        )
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

        # 孤立岗位不隐藏（隐藏会读成「这个领域没有这些岗位」），改为在节点上
        # 打角标：还有多少条边没画出来，前端据此接 /graphs/nodes/{id}/neighbors。
        fetched_degree: dict[str, int] = {}
        returned_degree: dict[str, int] = {}
        for edge in edges:
            for endpoint in (edge["source_node_id"], edge["target_node_id"]):
                fetched_degree[endpoint] = fetched_degree.get(endpoint, 0) + 1
        for edge in returned_edges:
            for endpoint in (edge["source_node_id"], edge["target_node_id"]):
                returned_degree[endpoint] = returned_degree.get(endpoint, 0) + 1
        for node in nodes:
            node_id = node["node_id"]
            known_total = fetched_degree.get(node_id, 0)
            if node["node_type"] == "job":
                job_id = str(node["properties"].get("job_id") or "")
                known_total += max(
                    0,
                    skill_edge_totals_by_job.get(job_id, 0)
                    - fetched_skill_edges_by_job.get(job_id, 0),
                )
            missing = max(0, known_total - returned_degree.get(node_id, 0))
            node["truncated_edge_count"] = missing
            node["has_more_neighbors"] = missing > 0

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
        total_field_edge_count = int(field_edge_count_record["field_edge_count"] or 0)
        total_skill_edge_count = int(skill_count_record["skill_edge_count"] or 0)
        total_edge_count = total_skill_edge_count + total_field_edge_count
        total_field_count = _optional_record_int(field_edge_count_record, "field_count")
        total_required_edge_count = _optional_record_int(
            skill_count_record, "required_edge_count"
        )
        total_preferred_edge_count = _optional_record_int(
            skill_count_record, "preferred_edge_count"
        )
        returned_job_count = sum(1 for node in nodes if node["node_type"] == "job")
        returned_field_count = sum(1 for node in nodes if node["node_type"] == "field")
        returned_skill_count = sum(1 for node in nodes if node["node_type"] == "skill")
        total_field_count = max(total_field_count, returned_field_count)

        returned_by_edge_type: dict[str, int] = {}
        for edge in returned_edges:
            returned_by_edge_type[edge["edge_type"]] = (
                returned_by_edge_type.get(edge["edge_type"], 0) + 1
            )
        totals_by_edge_type = {
            "requires": total_required_edge_count,
            "belongs_to_field": total_field_edge_count,
            "prefers": total_preferred_edge_count,
        }
        jobs_truncated = job_truncated or (
            job_offset + returned_job_count < total_job_count
        )
        edges_truncated = total_edge_count > len(returned_edges)
        return {
            # 旧字段保留，前端未升级时行为不变。
            "truncated": jobs_truncated or edges_truncated,
            "nodes": nodes,
            "edges": returned_edges,
            "truncation": {
                "jobs": {
                    "returned": returned_job_count,
                    "total": total_job_count,
                    "truncated": jobs_truncated,
                    "offset": job_offset,
                },
                "edges": {
                    "returned": len(returned_edges),
                    "total": total_edge_count,
                    "truncated": edges_truncated,
                    "by_edge_type": [
                        {
                            "edge_type": edge_type,
                            "returned": returned_by_edge_type.get(edge_type, 0),
                            "total": max(
                                totals_by_edge_type[edge_type],
                                returned_by_edge_type.get(edge_type, 0),
                            ),
                        }
                        for edge_type in DASHBOARD_EDGE_TYPE_PRIORITY
                    ],
                },
                "skills": {
                    "returned": returned_skill_count,
                    "total": max(total_skill_count, returned_skill_count),
                    "truncated": total_skill_count > returned_skill_count,
                },
                "fields": {
                    "returned": returned_field_count,
                    "total": total_field_count,
                    "truncated": total_field_count > returned_field_count,
                },
            },
            "stats": {
                "returned_job_count": returned_job_count,
                "returned_field_count": returned_field_count,
                "returned_skill_count": returned_skill_count,
                "returned_edge_count": len(returned_edges),
                "total_job_count": total_job_count,
                "total_skill_count": total_skill_count,
                "total_field_count": total_field_count,
                "total_edge_count": total_edge_count,
            },
        }

    async def search_nodes(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        query: str | None,
        node_kinds: Sequence[str],
        field: str | None,
        level: str | None,
        category: str | None,
        alias_ranks: dict[str, int],
        offset: int,
        limit: int,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """跨类型服务端搜索：返回本页命中与按 kind 的总数分布。"""
        parameters = {
            "workspace_id": workspace_id,
            "q": query,
            "node_kinds": list(node_kinds),
            "field": field,
            "level": level,
            "category": category,
            "alias_skill_ids": sorted(alias_ranks),
            "alias_ranks": dict(alias_ranks),
        }
        result = await self._transaction.run(
            load_cypher_query("search_graph_nodes"),
            parameters={**parameters, "offset": offset, "limit": limit},
        )
        hits: list[dict[str, Any]] = []
        async for record in result:
            view = build_graph_node_view(
                list(record["labels"]),
                dict(record["properties"]),
            )
            hits.append(
                {
                    **view,
                    "degree": int(record["degree"] or 0),
                    "matched_on": str(record["matched_on"]),
                }
            )

        count_result = await self._transaction.run(
            load_cypher_query("count_graph_node_kinds"),
            parameters=parameters,
        )
        by_kind: dict[str, int] = {}
        async for record in count_result:
            by_kind[str(record["kind"])] = int(record["node_count"] or 0)
        return hits, by_kind

    async def read_graph_node(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        label: str,
        business_id: str,
    ) -> dict[str, Any]:
        result = await self._transaction.run(
            load_cypher_query("read_graph_node"),
            parameters={
                "workspace_id": workspace_id,
                "kind": label,
                "business_id": business_id,
            },
        )
        record = await result.single()
        if record is None:
            raise GraphNodeNotFoundError(
                f"图节点不存在: {compose_node_id(label, business_id)}"
            )
        view = build_graph_node_view(
            list(record["labels"]),
            dict(record["properties"]),
        )
        return {
            **view,
            "element_id": str(record["element_id"]),
            "degree": int(record["degree"] or 0),
        }

    async def read_node_neighbors(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        label: str,
        business_id: str,
        hops: int,
        node_kinds: Sequence[str],
        rel_types: Sequence[str],
        min_weight: float | None,
        min_confidence: float | None,
        exclude_node_ids: Sequence[str],
        order_by: str,
        offset: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        """按权重/置信度/度数排序取一页邻居；排序与截断都发生在 Cypher 内。"""
        result = await self._transaction.run(
            load_cypher_query("read_node_neighbors"),
            parameters={
                "workspace_id": workspace_id,
                "kind": label,
                "business_id": business_id,
                "hops": hops,
                "node_kinds": list(node_kinds),
                "rel_types": list(rel_types),
                "min_weight": min_weight,
                "min_confidence": min_confidence,
                "exclude_node_ids": list(exclude_node_ids),
                "order_by": order_by,
                "offset": offset,
                "limit": limit,
            },
        )
        neighbors: list[dict[str, Any]] = []
        async for record in result:
            view = build_graph_node_view(
                list(record["labels"]),
                dict(record["properties"]),
            )
            neighbors.append(
                {
                    **view,
                    "element_id": str(record["element_id"]),
                    "hop_distance": int(record["hop_distance"] or 0),
                    "anchor_rel_types": tuple(
                        str(rel_type) for rel_type in record["anchor_rel_types"]
                    ),
                    "degree": int(record["degree"] or 0),
                }
            )
        return neighbors

    async def read_node_neighbor_edges(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        scope_element_ids: Sequence[str],
        visible_node_ids: Sequence[str],
        rel_types: Sequence[str],
        min_weight: float | None,
        min_confidence: float | None,
        edge_limit: int,
    ) -> list[dict[str, Any]]:
        if not scope_element_ids:
            return []
        result = await self._transaction.run(
            load_cypher_query("read_node_neighbor_edges"),
            parameters={
                "workspace_id": workspace_id,
                "scope_element_ids": list(scope_element_ids),
                "visible_node_ids": list(visible_node_ids),
                "rel_types": list(rel_types),
                "min_weight": min_weight,
                "min_confidence": min_confidence,
                "edge_limit": edge_limit,
            },
        )
        edges: list[dict[str, Any]] = []
        async for record in result:
            edges.append(
                {
                    "edge_id": str(record["edge_id"]),
                    "source_node_id": str(record["source_node_id"]),
                    "target_node_id": str(record["target_node_id"]),
                    "edge_type": str(record["rel_type"]).lower(),
                    "weight": (
                        float(record["weight"])
                        if record["weight"] is not None
                        else None
                    ),
                    "confidence": (
                        float(record["confidence"])
                        if record["confidence"] is not None
                        else None
                    ),
                    "evidence_count": int(record["evidence_count"] or 0),
                }
            )
        return edges

    async def count_node_neighbors(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        label: str,
        business_id: str,
        hops: int,
        node_kinds: Sequence[str],
        rel_types: Sequence[str],
        min_weight: float | None,
        min_confidence: float | None,
    ) -> tuple[dict[str, int], dict[str, int]]:
        """返回 (按 kind 的邻居总数, 按贴近邻居那条边类型的邻居总数)。"""
        result = await self._transaction.run(
            load_cypher_query("count_node_neighbors"),
            parameters={
                "workspace_id": workspace_id,
                "kind": label,
                "business_id": business_id,
                "hops": hops,
                "node_kinds": list(node_kinds),
                "rel_types": list(rel_types),
                "min_weight": min_weight,
                "min_confidence": min_confidence,
            },
        )
        by_kind: dict[str, int] = {}
        by_rel_type: dict[str, int] = {}
        async for record in result:
            group_key = record["group_key"]
            if group_key is None:
                continue
            bucket = (
                by_kind if str(record["group_type"]) == "kind" else by_rel_type
            )
            bucket[str(group_key)] = int(record["group_count"] or 0)
        return by_kind, by_rel_type

    async def count_node_facet(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        facet: str,
        query: str | None,
        node_kinds: Sequence[str],
        field: str | None,
        level: str | None,
        category: str | None,
        alias_skill_ids: Sequence[str] = (),
    ) -> dict[str, int]:
        """按 node_kind / field / level / skill_category 聚合节点数。

        谓词与 ``search_nodes`` 完全一致；OLAP facet 口径由调用方通过把该分面
        自身的入参置空/放全集来实现，这里不做任何隐式排除。
        """
        result = await self._transaction.run(
            load_cypher_query("count_graph_node_facet"),
            parameters={
                "workspace_id": workspace_id,
                "facet": facet,
                "q": query,
                "node_kinds": list(node_kinds),
                "field": field,
                "level": level,
                "category": category,
                "alias_skill_ids": sorted(alias_skill_ids),
            },
        )
        return await _collect_facet_counts(result)

    async def count_edge_facet(
        self,
        *,
        workspace_id: str = DEFAULT_WORKSPACE_ID,
        facet: str,
        rel_types: Sequence[str],
        field: str | None,
        level: str | None,
        category: str | None,
        min_weight: float | None,
        min_confidence: float | None,
    ) -> dict[str, int]:
        """按 rel_type / confidence_bucket 聚合边数；端点走 dashboard 图的口径。"""
        result = await self._transaction.run(
            load_cypher_query("count_graph_edge_facet"),
            parameters={
                "workspace_id": workspace_id,
                "facet": facet,
                "rel_types": list(rel_types),
                "field": field,
                "level": level,
                "category": category,
                "min_weight": min_weight,
                "min_confidence": min_confidence,
            },
        )
        return await _collect_facet_counts(result)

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


def _optional_record_int(record: Any, key: str) -> int:
    """读一个可能不存在的计数列；缺列返回 0，不让 KeyError 冒到调用方。"""
    try:
        value = record[key]
    except (KeyError, IndexError):
        return 0
    return int(value or 0)


def _dashboard_edge_strength(edge: dict[str, Any]) -> float:
    weight = edge.get("weight")
    confidence = edge.get("confidence")
    if weight is None and confidence is None:
        # 结构边（belongs_to_field）不带权重，但它承载布局，按满强度处理。
        return 1.0
    if weight is None:
        return float(confidence or 0.0)
    if confidence is None:
        return float(weight)
    return (float(weight) + float(confidence)) / 2.0


def _dashboard_edge_sort_key(
    edge: dict[str, Any],
    *,
    edge_priority: str,
) -> tuple[Any, ...]:
    edge_type = str(edge["edge_type"])
    rank = DASHBOARD_EDGE_TYPE_PRIORITY.get(edge_type, _MAX_EDGE_TYPE_RANK)
    weight = float(edge["weight"]) if edge.get("weight") is not None else 0.0
    confidence = (
        float(edge["confidence"]) if edge.get("confidence") is not None else 0.0
    )
    source = str(edge["source_node_id"])
    edge_id = str(edge["edge_id"])
    if edge_priority == "weight":
        return (-weight, -confidence, rank, source, edge_id)
    if edge_priority == "balanced":
        blended = _DASHBOARD_BALANCED_TYPE_WEIGHT.get(
            edge_type, 0.5
        ) * _dashboard_edge_strength(edge)
        return (-blended, rank, -weight, source, edge_id)
    return (rank, -weight, -confidence, source, edge_id)


def _select_dashboard_edges(
    edges: list[dict[str, Any]],
    *,
    edge_limit: int,
    edge_priority: str,
    per_job_edge_floor: int,
    job_count: int,
) -> list[dict[str, Any]]:
    """
    在 ``edge_limit`` 内选边：先给每个岗位保底若干条技能边，再按全局排序补满。

    没有保底时，排序靠后的岗位会一条技能边都拿不到，图上就出现「无技能要求」的
    空岗位；保底额度受 ``edge_limit // job_count`` 约束，保证不会反过来撑爆上限。
    """
    ordered = sorted(
        edges,
        key=lambda edge: _dashboard_edge_sort_key(edge, edge_priority=edge_priority),
    )
    if len(ordered) <= edge_limit:
        return ordered

    chosen: set[int] = set()
    effective_floor = min(per_job_edge_floor, edge_limit // max(job_count, 1))
    if effective_floor > 0:
        taken_by_job: dict[str, int] = {}
        for position, edge in enumerate(ordered):
            if len(chosen) >= edge_limit:
                break
            if not str(edge["target_node_id"]).startswith("skill:"):
                continue
            source = str(edge["source_node_id"])
            taken = taken_by_job.get(source, 0)
            if taken >= effective_floor:
                continue
            taken_by_job[source] = taken + 1
            chosen.add(position)

    for position in range(len(ordered)):
        if len(chosen) >= edge_limit:
            break
        chosen.add(position)
    return [ordered[position] for position in sorted(chosen)]


async def _collect_facet_counts(result: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    async for record in result:
        value = record["facet_value"]
        if value is None:
            continue
        counts[str(value)] = int(record["facet_count"] or 0)
    return counts


__all__ = [
    "DASHBOARD_EDGE_PRIORITIES",
    "DASHBOARD_EDGE_TYPE_PRIORITY",
    "FieldGraphNotFoundError",
    "GRAPH_NODE_LABELS",
    "GRAPH_REL_TYPES",
    "GraphJobSearchIntegrityError",
    "GraphJobSearchCandidate",
    "GraphNodeNotFoundError",
    "JobGraphNotFoundError",
    "Neo4jGraphRepository",
    "build_graph_node_view",
    "compose_node_id",
    "node_kind_from_labels",
    "node_label_from_type",
    "parse_node_id",
]
