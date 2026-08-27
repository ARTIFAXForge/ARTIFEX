"""Phase 7 unified retrieval boundary.

This module owns only routing, adaptation and orchestration.  Evidence and
GraphRAG algorithms remain in their existing modules.
"""

from __future__ import annotations

import asyncio
from hashlib import sha256
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from time import perf_counter
from typing import Any, Protocol

from sqlalchemy import distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.enums import ReviewStatus
from artifex.models.job import Job, JobVersion, JobVersionSkill
from artifex.models.skill import Skill
from artifex.rag.evidence_policy import EvidenceRetrievalPolicy
from artifex.rag.graphrag.retriever import GraphRAGRetriever
from artifex.rag.hybrid_retrieval import HybridEvidenceRetriever
from artifex.rag.reranker import EvidenceReranker
from artifex.rag.telemetry import RetrievalTelemetry
from artifex.core.settings import Settings


class RetrieverType(StrEnum):
    SQL = "sql"
    EVIDENCE = "evidence"
    GRAPH = "graph"


class RouteStatus(StrEnum):
    NOT_SELECTED = "not_selected"
    SUCCESS = "success"
    EMPTY = "empty"
    FAILED = "failed"
    TIMEOUT = "timeout"
    UNSUPPORTED = "unsupported"


class UnsupportedRetrieval(RuntimeError):
    """The selected route cannot serve the requested contract."""


class Retriever(Protocol):
    retriever_type: RetrieverType

    async def retrieve(
        self, request: "RetrievalRequest"
    ) -> list["RetrievalResult"]: ...


@dataclass(frozen=True, slots=True)
class RetrievalRequest:
    query: str
    workspace_id: str
    top_k: int = 10
    version_id: str | None = None


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    result_id: str
    retriever_type: RetrieverType
    title: str
    content: str
    rank: int
    workspace_id: str
    version_id: str | None
    provenance: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RoutePlan:
    routes: tuple[RetrieverType, ...]
    confidence: float
    reason: str
    matched_intents: tuple[str, ...] = ()
    decision_version: str = "rule-v1"


@dataclass(frozen=True, slots=True)
class RouteExecution:
    status: RouteStatus
    results: tuple[RetrievalResult, ...] = ()
    latency_ms: int = 0
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class RetrievalBundle:
    query: str
    route_plan: RoutePlan
    sql_results: tuple[RetrievalResult, ...]
    evidence_results: tuple[RetrievalResult, ...]
    graph_results: tuple[RetrievalResult, ...]
    route_status: Mapping[str, RouteStatus]
    latency: Mapping[str, int]
    degraded: bool
    trace_id: str | None = None
    errors: Mapping[str, str] = field(default_factory=dict)


class RuleQueryRouter:
    """Deterministic V1 router; it never calls an LLM or a database."""

    _sql = (
        "多少",
        "几个",
        "数量",
        "哪个版本",
        "最新版本",
        "什么时候",
        "最近新增",
        "状态",
        "count",
        "latest",
        "status",
    )
    _evidence = ("证据", "依据", "来源", "原文", "证明", "为什么", "evidence", "source")
    _graph = (
        "关系",
        "关联",
        "路径",
        "连接",
        "能力群",
        "上下游",
        "相关技能",
        "vector database",
        "graph",
        "知识图谱",
        "为什么",
    )

    def route(self, query: str) -> RoutePlan:
        normalized = " ".join(query.casefold().split())
        matched: list[str] = []
        routes: list[RetrieverType] = []
        if any(term in normalized for term in self._sql):
            matched.append("sql")
            routes.append(RetrieverType.SQL)
        if any(term in normalized for term in self._evidence):
            matched.append("evidence")
            routes.append(RetrieverType.EVIDENCE)
        if any(term in normalized for term in self._graph):
            matched.append("graph")
            routes.append(RetrieverType.GRAPH)
        if not routes:
            routes = [RetrieverType.EVIDENCE]
            matched = ["default_evidence"]
        reason = "_and_".join(matched)
        return RoutePlan(tuple(routes), 1.0, reason, tuple(matched))


class SQLRetriever:
    retriever_type = RetrieverType.SQL

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def retrieve(self, request: RetrievalRequest) -> list[RetrievalResult]:
        query = request.query.casefold()
        if not any(term in query for term in RuleQueryRouter._sql):
            raise UnsupportedRetrieval("query is not a supported structured SQL intent")
        terms = tuple(
            dict.fromkeys(re.findall(r"[A-Za-z][A-Za-z0-9_+#.-]{1,}", request.query))
        )
        filters = [
            Job.workspace_id == request.workspace_id,
            JobVersion.workspace_id == request.workspace_id,
            JobVersion.job_id == Job.job_id,
            Job.status == ReviewStatus.PUBLISHED.value,
            JobVersion.review_status == ReviewStatus.PUBLISHED.value,
            JobVersion.version == Job.published_version,
        ]
        if request.version_id:
            filters.append(JobVersion.job_version_id == request.version_id)
        if terms:
            patterns = [f"%{term}%" for term in terms]
            filters.append(
                or_(
                    *[JobVersion.job_name.ilike(pattern) for pattern in patterns],
                    *[Skill.name.ilike(pattern) for pattern in patterns],
                    *[Skill.normalized_name.ilike(pattern) for pattern in patterns],
                )
            )
            statement = (
                select(func.count(distinct(Job.job_id)))
                .select_from(Job)
                .join(JobVersion, JobVersion.job_id == Job.job_id)
                .outerjoin(
                    JobVersionSkill,
                    JobVersionSkill.job_version_id == JobVersion.job_version_id,
                )
                .outerjoin(Skill, Skill.skill_id == JobVersionSkill.skill_id)
                .where(*filters)
            )
        else:
            statement = (
                select(func.count(distinct(Job.job_id)))
                .select_from(Job)
                .join(JobVersion, JobVersion.job_id == Job.job_id)
                .where(*filters)
            )
        count = int(await self._session.scalar(statement) or 0)
        return [
            RetrievalResult(
                result_id=f"sql:count:{request.workspace_id}:{request.version_id or 'published'}",
                retriever_type=self.retriever_type,
                title="Structured count",
                content=f"匹配岗位数量：{count}",
                rank=1,
                workspace_id=request.workspace_id,
                version_id=request.version_id,
                provenance={"query_intent": "count", "parameterized": True},
                metadata={"count": count, "terms": terms},
            )
        ]


class EvidenceRetrieverAdapter:
    retriever_type = RetrieverType.EVIDENCE

    def __init__(
        self,
        hybrid: HybridEvidenceRetriever,
        policy: EvidenceRetrievalPolicy,
        reranker: EvidenceReranker,
        settings: Settings,
    ) -> None:
        self._hybrid = hybrid
        self._policy = policy
        self._reranker = reranker
        self._settings = settings

    async def retrieve(self, request: RetrievalRequest) -> list[RetrievalResult]:
        candidate_k = max(
            request.top_k,
            self._settings.evidence_sparse_top_k,
            self._settings.evidence_dense_top_k,
            self._settings.evidence_rerank_candidate_k
            if self._settings.evidence_rerank_enabled
            else 0,
        )
        hybrid = await self._hybrid.search(
            workspace_id=request.workspace_id,
            query=request.query,
            top_k=candidate_k,
            version_id=request.version_id,
        )
        candidates = self._policy.filter_candidates(
            hybrid.candidates, workspace_id=request.workspace_id
        )
        if self._settings.evidence_rerank_enabled and candidates:
            candidates = (
                await self._reranker.rerank(
                    query=request.query, candidates=candidates, top_k=request.top_k
                )
            ).candidates
        candidates = self._policy.apply(
            candidates, workspace_id=request.workspace_id, top_k=request.top_k
        )
        return [
            RetrievalResult(
                result_id=item.evidence_id,
                retriever_type=self.retriever_type,
                title=item.row.document.title,
                content=item.row.evidence.evidence_text,
                rank=rank,
                workspace_id=request.workspace_id,
                version_id=item.row.version.version_id,
                provenance={
                    "evidence_id": item.evidence_id,
                    "source_url": item.row.evidence.source_url,
                },
                metadata={
                    "sparse_rank": item.sparse_rank,
                    "dense_rank": item.dense_rank,
                    "rrf_rank": item.rrf_rank,
                    "rerank_rank": item.rerank_rank,
                    "policy_score": item.policy_score,
                    "degraded_mode": hybrid.degraded_mode,
                },
            )
            for rank, item in enumerate(candidates, 1)
        ]


class GraphRetrieverAdapter:
    retriever_type = RetrieverType.GRAPH

    def __init__(self, retriever: GraphRAGRetriever) -> None:
        self._retriever = retriever

    async def retrieve(self, request: RetrievalRequest) -> list[RetrievalResult]:
        result = await self._retriever.local_search(
            request.workspace_id,
            request.query,
            version_id=request.version_id,
        )
        context = result.context
        if context is None or context.is_empty:
            return []
        evidence_text = [
            str(item.get("text", "")).strip()[:3000]
            for item in context.direct_evidence
            if str(item.get("text", "")).strip()
        ]
        content = "\n\n".join(evidence_text)
        if not content:
            graph_items = (
                *context.graph_entities[:10],
                *context.graph_relationships[:20],
                *context.communities[:10],
            )
            content = "\n".join(
                json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
                for item in graph_items
            )
        evidence_ids = tuple(
            str(item["evidence_id"])
            for item in context.direct_evidence
            if item.get("evidence_id")
        )
        return [
            RetrievalResult(
                result_id=f"graph:{request.workspace_id}:{sha256(request.query.encode('utf-8')).hexdigest()[:16]}",
                retriever_type=self.retriever_type,
                title="Graph retrieval context",
                content=content,
                rank=1,
                workspace_id=request.workspace_id,
                version_id=request.version_id,
                provenance={
                    "retriever": "GraphRAGRetriever",
                    "evidence_ids": evidence_ids,
                    "sources": context.provenance,
                },
                metadata={
                    **result.metadata,
                    "evidence_count": len(context.direct_evidence),
                    "entity_count": len(context.graph_entities),
                    "relationship_count": len(context.graph_relationships),
                    "community_count": len(context.communities),
                },
            )
        ]


class RetrievalOrchestrator:
    def __init__(
        self,
        retrievers: Mapping[RetrieverType, Retriever],
        router: RuleQueryRouter | None = None,
        telemetry: RetrievalTelemetry | None = None,
        timeout_seconds: float = 30.0,
        *,
        parallel_routes: bool = True,
    ) -> None:
        self._retrievers = retrievers
        self._router = router or RuleQueryRouter()
        self._telemetry = telemetry or RetrievalTelemetry(enabled=False)
        self._timeout_seconds = timeout_seconds
        self._parallel_routes = parallel_routes

    async def retrieve(self, request: RetrievalRequest) -> RetrievalBundle:
        started = perf_counter()
        plan = self._router.route(request.query)
        executions: dict[RetrieverType, RouteExecution] = {}
        trace_id: str | None = None
        with self._telemetry.span(
            "retrieval.orchestrate", {"selected_routes": ",".join(plan.routes)}
        ) as root:

            async def run(route: RetrieverType) -> tuple[RetrieverType, RouteExecution]:
                route_started = perf_counter()
                with self._telemetry.span(
                    f"{route.value}.retrieve", {"top_k": request.top_k}
                ):
                    try:
                        retriever = self._retrievers[route]
                        results = await asyncio.wait_for(
                            retriever.retrieve(request), timeout=self._timeout_seconds
                        )
                        status = RouteStatus.SUCCESS if results else RouteStatus.EMPTY
                        return route, RouteExecution(
                            status,
                            tuple(results),
                            round((perf_counter() - route_started) * 1000),
                        )
                    except UnsupportedRetrieval as exc:
                        return route, RouteExecution(
                            RouteStatus.UNSUPPORTED,
                            latency_ms=round((perf_counter() - route_started) * 1000),
                            error_code="UNSUPPORTED_ROUTE",
                            error_message=str(exc),
                        )
                    except TimeoutError:
                        return route, RouteExecution(
                            RouteStatus.TIMEOUT,
                            latency_ms=round((perf_counter() - route_started) * 1000),
                            error_code="RETRIEVAL_TIMEOUT",
                            error_message="retriever timed out",
                        )
                    except Exception as exc:
                        return route, RouteExecution(
                            RouteStatus.FAILED,
                            latency_ms=round((perf_counter() - route_started) * 1000),
                            error_code="RETRIEVER_FAILED",
                            error_message=str(exc),
                        )

            if self._parallel_routes:
                results = await asyncio.gather(*(run(route) for route in plan.routes))
            else:
                # Request-scoped production retrievers share one AsyncSession
                # and one Neo4j transaction. Run selected routes serially so
                # multi-route queries cannot concurrently provision the same
                # database resources.
                results = [await run(route) for route in plan.routes]
            executions.update(results)
            root.set_attributes(
                {
                    "degraded": any(
                        item.status not in {RouteStatus.SUCCESS, RouteStatus.EMPTY}
                        for item in executions.values()
                    )
                }
            )
            trace_id = RetrievalTelemetry.trace_id(root)
        statuses = {
            route.value: executions.get(
                route, RouteExecution(RouteStatus.NOT_SELECTED)
            ).status
            for route in RetrieverType
        }
        errors = {
            route.value: execution.error_message
            for route, execution in executions.items()
            if execution.error_message
        }
        selected_failed = all(
            executions[route].status not in {RouteStatus.SUCCESS, RouteStatus.EMPTY}
            for route in plan.routes
        )
        if selected_failed and plan.routes:
            raise RuntimeError("all selected retrieval routes failed")
        return RetrievalBundle(
            query=request.query,
            route_plan=plan,
            sql_results=executions.get(
                RetrieverType.SQL, RouteExecution(RouteStatus.NOT_SELECTED)
            ).results,
            evidence_results=executions.get(
                RetrieverType.EVIDENCE, RouteExecution(RouteStatus.NOT_SELECTED)
            ).results,
            graph_results=executions.get(
                RetrieverType.GRAPH, RouteExecution(RouteStatus.NOT_SELECTED)
            ).results,
            route_status=statuses,
            latency={route.value: executions[route].latency_ms for route in executions}
            | {"total_ms": round((perf_counter() - started) * 1000)},
            degraded=any(
                status
                not in {
                    RouteStatus.SUCCESS,
                    RouteStatus.EMPTY,
                    RouteStatus.NOT_SELECTED,
                }
                for status in statuses.values()
            ),
            trace_id=trace_id,
            errors=errors,
        )


__all__ = [
    "EvidenceRetrieverAdapter",
    "GraphRetrieverAdapter",
    "RetrievalBundle",
    "RetrievalOrchestrator",
    "RetrievalRequest",
    "RetrievalResult",
    "Retriever",
    "RetrieverType",
    "RoutePlan",
    "RouteStatus",
    "RuleQueryRouter",
    "SQLRetriever",
    "UnsupportedRetrieval",
]
