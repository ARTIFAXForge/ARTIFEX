"""自然语言驱动的动态知识发现闭环。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import logging
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from artifex.llm import LLMUsage, LLMUsageAccumulator, StructuredLLMRuntime
from artifex.llm.prompts import (
    KNOWLEDGE_QUERY_PLANNING_INSTRUCTIONS,
    KNOWLEDGE_TASK_INTERPRETATION_INSTRUCTIONS,
    render_query_planning_prompt,
    render_task_interpretation_prompt,
)
from artifex.rag.contracts import (
    ClaimCandidate,
    ChangeType,
    EvidenceSpan,
    FetchedDocument,
    KnowledgeCandidate,
    KnowledgeStatus,
    SearchMetrics,
    SearchRequest,
    utc_now,
)
from artifex.rag.evidence import cluster_documents, evidence_span, independent_source_clusters
from artifex.rag.errors import FetchError, TaskPlanningError
from artifex.rag.websearch.core import SearchOrchestrator
from artifex.rag.websearch.relevance import FetchabilityStats
from artifex.rag.websearch.document_gate import gate_document
from artifex.rag.knowledge_gate import KnowledgeGateConfig
from artifex.rag.trend import derive_added_skill_candidates

logger = logging.getLogger(__name__)


class DiscoveryTaskType(StrEnum):
    OCCUPATION_DISCOVERY = "OCCUPATION_DISCOVERY"
    OCCUPATION_SKILL_DISCOVERY = "OCCUPATION_SKILL_DISCOVERY"
    OCCUPATION_CHANGE_DETECTION = "OCCUPATION_CHANGE_DETECTION"
    TECHNOLOGY_TREND_DISCOVERY = "TECHNOLOGY_TREND_DISCOVERY"


class KnowledgeType(StrEnum):
    OCCUPATION = "OCCUPATION"
    SKILL = "SKILL"
    TECHNOLOGY = "TECHNOLOGY"
    RELATION = "RELATION"
    TREND = "TREND"


class SourcePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preferred_source_types: tuple[str, ...] = ()
    allowed_source_types: tuple[str, ...] = ()
    blocked_source_types: tuple[str, ...] = ()
    preferred_domains: tuple[str, ...] = ()
    allowed_domains: tuple[str, ...] = ()
    blocked_domains: tuple[str, ...] = ()


class SearchLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_queries_per_task: int = Field(default=8, ge=1, le=50)
    max_queries_per_round: int = Field(default=4, ge=1, le=20)
    max_results_per_query: int = Field(default=10, ge=1, le=100)
    max_total_results: int = Field(default=40, ge=1, le=500)
    max_documents: int = Field(default=20, ge=1, le=200)
    max_search_rounds: int = Field(default=2, ge=1, le=2)
    max_fetch_content_length: int = Field(default=500_000, ge=1_000, le=2_000_000)
    max_llm_requests: int = Field(default=20, ge=1, le=100)
    # Dynamic-first 分轮预算；保留全局字段以兼容已有调用方。
    round1_max_results_per_query: int = Field(default=8, ge=1, le=100)
    round1_max_documents: int = Field(default=8, ge=1, le=200)
    round2_max_results_per_query: int = Field(default=5, ge=1, le=100)
    round2_max_documents: int = Field(default=10, ge=1, le=200)
    max_verification_candidates: int = Field(default=3, ge=1, le=20)
    max_queries_per_candidate: int = Field(default=2, ge=1, le=20)


class ValidationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minimum_evidence_count: int = Field(default=3, ge=1)
    minimum_independent_source_clusters: int = Field(default=2, ge=1)
    require_cross_source_validation: bool = True


class OutputRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")
    include_evidence: bool = True
    include_trend: bool = True
    include_graph_projection: bool = True


class KnowledgeDiscoveryTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(min_length=1)
    task_type: DiscoveryTaskType
    original_request: str = Field(min_length=1)
    target: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    knowledge_types: tuple[KnowledgeType, ...] = Field(min_length=1)
    time_range: str | None = None
    source_policy: SourcePolicy = Field(default_factory=SourcePolicy)
    search_limits: SearchLimits = Field(default_factory=SearchLimits)
    validation_policy: ValidationPolicy = Field(default_factory=ValidationPolicy)
    output_requirements: OutputRequirements = Field(default_factory=OutputRequirements)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("original_request", "target", "objective")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("任务字段不能为空")
        return value.strip()

    @field_validator("target")
    @classmethod
    def validate_target(cls, value: str) -> str:
        normalized = value.strip()
        if normalized.casefold() in {"unknown", "未指定", "none", "n/a", "?"}:
            raise ValueError("target 必须是明确的职业、技术或领域")
        if not any(char.isalnum() for char in normalized):
            raise ValueError("target 必须包含可识别字符")
        return normalized


class DiscoveryTaskDraft(KnowledgeDiscoveryTask):
    """LLM 输出的任务草案；task_id 由应用生成，避免模型伪造身份。"""

    task_id: str = Field(default="draft", min_length=1)


class DiscoveryQueryPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    queries: tuple[str, ...] = Field(min_length=1, max_length=20)
    query_families: tuple[str, ...] = ()

    @field_validator("queries")
    @classmethod
    def clean_queries(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        cleaned = tuple(dict.fromkeys(value.strip() for value in values if value.strip()))
        if not cleaned:
            raise ValueError("查询计划不能为空")
        return cleaned


@dataclass(frozen=True, slots=True)
class DiscoveryContext:
    task_id: str
    task: KnowledgeDiscoveryTask
    search_round: int
    query_origin: str
    candidate_focus: tuple[str, ...] = ()
    created_at: datetime = field(default_factory=utc_now)
    propagated: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class DiscoveryLLMUsage:
    task_interpreter: LLMUsage = field(default_factory=LLMUsage)
    planner: LLMUsage = field(default_factory=LLMUsage)
    extractor: LLMUsage = field(default_factory=LLMUsage)

    @property
    def requests(self) -> int:
        return self.task_interpreter.requests + self.planner.requests + self.extractor.requests


@dataclass(frozen=True, slots=True)
class KnowledgeDiscoveryResult:
    task: KnowledgeDiscoveryTask
    planned_queries: tuple[SearchRequest, ...]
    search_rounds: int
    search_metrics: SearchMetrics
    fetched_documents: tuple[FetchedDocument, ...]
    evidence_count: int
    candidate_count: int
    validated_count: int
    accepted_count: int
    review_required_count: int
    rejected_count: int
    accepted_knowledge: tuple[KnowledgeCandidate, ...]
    review_required_knowledge: tuple[KnowledgeCandidate, ...]
    errors: tuple[str, ...]
    llm_usage: DiscoveryLLMUsage


class KnowledgeTaskInterpreter:
    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        *,
        retries: int | None = None,
    ) -> None:
        self._runtime = runtime
        self._retries = retries

    async def interpret(self, natural_language_task: str) -> tuple[KnowledgeDiscoveryTask, LLMUsage]:
        if not natural_language_task.strip():
            raise TaskPlanningError("自然语言任务不能为空")
        usage = LLMUsageAccumulator()
        try:
            result = await self._runtime.run(
                output_type=DiscoveryTaskDraft,
                instructions=KNOWLEDGE_TASK_INTERPRETATION_INSTRUCTIONS,
                prompt=render_task_interpretation_prompt(natural_language_task),
                retries=self._retries,
                usage=usage,
            )
            draft = result.output
            task = KnowledgeDiscoveryTask.model_validate(
                {**draft.model_dump(), "task_id": f"task_{uuid4().hex}", "original_request": natural_language_task}
            )
        except Exception as exc:
            detail = str(exc).strip()
            suffix = f": {detail[:500]}" if detail else ""
            raise TaskPlanningError(
                f"任务解释失败，已耗尽修复重试：{type(exc).__name__}{suffix}"
            ) from exc
        return task, usage.snapshot()


class DiscoveryPlanner:
    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        *,
        retries: int | None = None,
    ) -> None:
        self._runtime = runtime
        self._retries = retries

    async def plan(self, context: DiscoveryContext) -> tuple[tuple[SearchRequest, ...], LLMUsage]:
        limits = context.task.search_limits
        if context.search_round == 2 and not context.candidate_focus:
            raise TaskPlanningError("Round 2 must have discovered candidate focus")
        if context.search_round not in (1, 2) or context.search_round > limits.max_search_rounds:
            raise TaskPlanningError("DiscoveryPlanner 只允许最多两轮搜索")
        usage = LLMUsageAccumulator()
        try:
            result = await self._runtime.run(
                output_type=DiscoveryQueryPlan,
                instructions=KNOWLEDGE_QUERY_PLANNING_INSTRUCTIONS,
                prompt=render_query_planning_prompt(
                    context.task.model_dump(mode="json"),
                    round_no=context.search_round,
                    candidate_focus=context.candidate_focus,
                ),
                retries=self._retries,
                usage=usage,
            )
            queries = result.output.queries[: limits.max_queries_per_round]
            if not queries:
                raise ValueError("本轮没有有效查询")
        except Exception as exc:
            detail = str(exc).strip()
            suffix = f": {detail[:500]}" if detail else ""
            raise TaskPlanningError(
                f"查询规划失败：{type(exc).__name__}{suffix}"
            ) from exc
        policy = context.task.source_policy
        if context.search_round == 1:
            families = result.output.query_families or (
                "job_requirements",
                "technical_skills",
                "technology_stack",
                "company_recruitment",
            )
            purpose = "candidate_discovery"
        else:
            families = ("candidate_verification",)
            purpose = "candidate_verification"
            verification_candidates = context.candidate_focus[: min(limits.max_verification_candidates, limits.max_queries_per_round)]
            queries = tuple(
                f"{context.task.target} {candidate} job requirements verification"
                for candidate in verification_candidates
            )
        requests = tuple(
            SearchRequest(
                query=query,
                max_results=limits.max_results_per_query,
                time_range=context.task.time_range,
                allowed_domains=policy.allowed_domains,
                blocked_domains=policy.blocked_domains,
                metadata={
                    "task_id": context.task_id,
                    "search_round": context.search_round,
                    "purpose": purpose,
                    "query_family": families[index % len(families)],
                    "target_role": context.task.target,
                    "expected_knowledge_types": tuple(item.value for item in context.task.knowledge_types),
                    **(
                        {
                            "candidate_id": f"candidate_focus_{index}",
                            "candidate_name": context.candidate_focus[index % len(context.candidate_focus)],
                        }
                        if context.search_round == 2
                        else {}
                    ),
                    "preferred_source_types": policy.preferred_source_types,
                    "allowed_source_types": policy.allowed_source_types,
                    "blocked_source_types": policy.blocked_source_types,
                    "preferred_domains": policy.preferred_domains,
                },
            )
            for index, query in enumerate(queries)
        )
        return requests, usage.snapshot()


class KnowledgePersistence(Protocol):
    async def persist(self, *, workspace_id: str, candidate: KnowledgeCandidate, evidence: tuple[EvidenceSpan, ...]) -> Any: ...


class KnowledgeDiscoveryService:
    """自然语言入口；复用 Search/FetchedDocument/Evidence/Gate/Store 边界。"""

    def __init__(self, interpreter: KnowledgeTaskInterpreter, planner: DiscoveryPlanner, search: SearchOrchestrator, fetcher: Any, extractor: Any, store: KnowledgePersistence | None = None, embedding_provider: Any | None = None, gate_config: KnowledgeGateConfig | None = None) -> None:
        self._interpreter = interpreter
        self._planner = planner
        self._search = search
        self._fetcher = fetcher
        self._extractor = extractor
        self._store = store
        self._embedding_provider = embedding_provider
        self._gate_config = gate_config or KnowledgeGateConfig.from_env()

    async def discover(self, natural_language_task: str, *, workspace_id: str = "default") -> KnowledgeDiscoveryResult:
        from artifex.rag.dynamicknowledge.pipeline import validate_candidate
        from artifex.rag.aggregation import ClaimAggregator

        task, interpreter_usage = await self._interpreter.interpret(natural_language_task)
        task = task.model_copy(update={
            "validation_policy": task.validation_policy.model_copy(update={
                "minimum_evidence_count": self._gate_config.minimum_evidence_count,
                "minimum_independent_source_clusters": self._gate_config.minimum_independent_source_clusters,
            }),
        })
        logger.info(
            "knowledge_gate_started",
            extra={"gate_profile": self._gate_config.name, "workspace_id": workspace_id},
        )
        metrics = SearchMetrics(task.task_id)
        usage = DiscoveryLLMUsage(task_interpreter=interpreter_usage)
        planned: list[SearchRequest] = []
        documents: list[FetchedDocument] = []
        errors: list[str] = []
        accepted: list[KnowledgeCandidate] = []
        review: list[KnowledgeCandidate] = []
        focus: tuple[str, ...] = ()
        seen_urls: set[str] = set()
        processed_document_ids: set[str] = set()
        extracted_claims: list[ClaimCandidate] = []
        claim_aggregator = ClaimAggregator()
        fetch_stats: dict[str, FetchabilityStats] = {}
        evidence_by_document: dict[str, EvidenceSpan] = {}
        limits = task.search_limits
        for round_no in range(1, task.search_limits.max_search_rounds + 1):
            if round_no == 2 and not focus:
                errors.append("Round 2 skipped: no discovered candidate focus")
                break
            if usage.requests >= task.search_limits.max_llm_requests:
                errors.append("达到 max_llm_requests，停止继续规划")
                break
            context = DiscoveryContext(task.task_id, task, round_no, "llm", focus, propagated={"workspace_id": workspace_id})
            requests, planner_usage = await self._planner.plan(context)
            usage.planner = _sum_usage(usage.planner, planner_usage)
            remaining = task.search_limits.max_queries_per_task - len(planned)
            if remaining <= 0:
                break
            requests = requests[:remaining]
            round_result_limit = (
                limits.round1_max_results_per_query
                if round_no == 1
                else limits.round2_max_results_per_query
            )
            requests = tuple(
                replace(request, max_results=min(request.max_results, round_result_limit))
                for request in requests
            )
            planned.extend(requests)
            remaining_results = max(0, task.search_limits.max_total_results - metrics.deduplicated_hits)
            hits = await self._search.search_requests(
                requests,
                metrics=metrics,
                max_total_results=remaining_results,
                relevance={
                    "target_role": task.target,
                    "objective": task.objective,
                    "preferred_source_types": task.source_policy.preferred_source_types,
                    "fetch_stats": fetch_stats,
                    "embedding_provider": self._embedding_provider,
                    "task_text": "\n".join((task.original_request, task.target, task.objective)),
                    "recruitment_task": task.task_type in {
                        DiscoveryTaskType.OCCUPATION_SKILL_DISCOVERY,
                        DiscoveryTaskType.OCCUPATION_CHANGE_DETECTION,
                    },
                },
            )
            for hit in hits:
                round_document_cap = (
                    limits.round1_max_documents
                    if round_no == 1
                    else limits.round2_max_documents
                )
                if hit.canonical_url in seen_urls or len(documents) >= min(limits.max_documents, round_document_cap):
                    continue
                try:
                    document = await self._fetcher.fetch(hit)
                    documents.append(document)
                    seen_urls.add(hit.canonical_url)
                    metrics.fetch_success += 1
                    domain = (urlsplit(hit.url).hostname or "").casefold()
                    old = fetch_stats.get(domain, FetchabilityStats())
                    fetch_stats[domain] = FetchabilityStats(
                        old.success_count + 1, old.failure_count, old.failure_types
                    )
                except FetchError as exc:
                    metrics.fetch_failed += 1
                    errors.append(str(exc))
                    domain = (urlsplit(hit.url).hostname or "").casefold()
                    old = fetch_stats.get(domain, FetchabilityStats())
                    failure_type = type(exc).__name__
                    fetch_stats[domain] = FetchabilityStats(
                        old.success_count, old.failure_count + 1,
                        tuple(dict.fromkeys((*old.failure_types, failure_type))),
                    )
            for doc in documents:
                evidence_by_document.setdefault(
                    doc.document_id,
                    evidence_span(doc, doc.clean_content[: task.search_limits.max_fetch_content_length]),
                )
            round_evidence = tuple(evidence_by_document[doc.document_id] for doc in documents)
            for document, item in zip(documents, round_evidence, strict=True):
                if document.document_id in processed_document_ids:
                    continue
                extraction_document = document
                if self._embedding_provider is not None and self._search.settings.document_gate_enabled:
                    try:
                        gate = await gate_document(
                            document,
                            task_text="\n".join((task.original_request, task.target, task.objective)),
                            embedding_provider=self._embedding_provider,
                            min_score=self._search.settings.document_min_score,
                            top_k=self._search.settings.document_chunks_top_k,
                        )
                    except Exception as exc:
                        errors.append(f"DOCUMENT_RELEVANCE_FAILED: {document.url}: {type(exc).__name__}")
                        processed_document_ids.add(document.document_id)
                        continue
                    if not gate.accepted:
                        metrics.document_gate_rejected += 1
                        errors.append(f"NO_RELEVANT_DOCUMENT_CONTENT: {document.url}")
                        logger.info(
                            "DOCUMENT_RELEVANCE url=%s chunks=%s max_score=%.4f selected=0 decision=REJECT",
                            document.url, gate.chunk_count, gate.max_score,
                        )
                        processed_document_ids.add(document.document_id)
                        continue
                    metrics.document_gate_accepted += 1
                    logger.info(
                        "DOCUMENT_RELEVANCE url=%s chunks=%s max_score=%.4f selected=%s decision=ACCEPT",
                        document.url, gate.chunk_count, gate.max_score, len(gate.chunks),
                    )
                    extraction_document = replace(document, clean_content="\n\n".join(gate.chunks))
                if usage.requests >= task.search_limits.max_llm_requests:
                    errors.append("达到 max_llm_requests，停止继续提取")
                    break
                try:
                    extracted = await self._extractor.extract(
                        extraction_document,
                        (item,),
                        task=task,
                        context=DiscoveryContext(task.task_id, task, round_no, "llm", focus),
                    )
                    usage.extractor = _sum_usage(usage.extractor, _extractor_usage(extracted))
                    raw_claims = getattr(getattr(extracted, "output", None), "claims", None)
                    if raw_claims is not None:
                        raw_claims = tuple(claim for claim in raw_claims if _claim_allowed(task, claim))
                        extracted_claims.extend(_canonicalize_claim_candidates(extracted.to_claim_candidates((item,), raw_claims), task))
                    else:
                        extracted_claims.extend(_canonicalize_claim_candidates(extracted.to_claim_candidates((item,)), task))
                    processed_document_ids.add(document.document_id)
                except Exception as exc:
                    errors.append(f"{document.url}: {type(exc).__name__}")
                    processed_document_ids.add(document.document_id)
            round_candidates = claim_aggregator.aggregate(
                tuple(extracted_claims),
                tuple(evidence_by_document.values()),
                target=task.target,
            )
            focus = tuple(
                dict.fromkeys(
                    item.object
                    for item in round_candidates
                    if item.object.casefold() != task.target.casefold()
                )
            )[:3]
            if not focus:
                focus = tuple(dict.fromkeys(f"{doc.title}" for doc in documents[-5:]))
            if round_no >= task.search_limits.max_search_rounds:
                break
        duplicate_info = cluster_documents(documents)
        source_clusters = independent_source_clusters(documents, duplicate_info)
        evidence = tuple(evidence_by_document[doc.document_id] for doc in documents)
        metrics.evidence_count = len(evidence)
        for document, item in zip(documents, evidence, strict=True):
            if document.document_id in processed_document_ids:
                continue
            if usage.requests >= task.search_limits.max_llm_requests:
                errors.append("达到 max_llm_requests，停止继续提取")
                break
            context = DiscoveryContext(task.task_id, task, 1, "llm", propagated={"workspace_id": workspace_id})
            try:
                extracted = await self._extractor.extract(document, (item,), task=task, context=context)
                usage.extractor = _sum_usage(usage.extractor, _extractor_usage(extracted))
                raw_claims = getattr(getattr(extracted, "output", None), "claims", None)
                if raw_claims is not None:
                    raw_claims = tuple(claim for claim in raw_claims if _claim_allowed(task, claim))
                    extracted_claims.extend(_canonicalize_claim_candidates(extracted.to_claim_candidates((item,), raw_claims), task))
                else:
                    extracted_claims.extend(_canonicalize_claim_candidates(extracted.to_claim_candidates((item,)), task))
            except Exception as exc:
                errors.append(f"{document.url}: {type(exc).__name__}")
        candidates = tuple(
            _apply_temporal_semantics(candidate, task)
            for candidate in derive_added_skill_candidates(
                claim_aggregator.aggregate(tuple(extracted_claims), evidence, target=task.target),
                task.metadata.get("historical_skill_source_counts"),
            )
        )
        metrics.candidate_count = len(candidates)
        for candidate in candidates:
            validation = validate_candidate(
                candidate,
                evidence,
                source_clusters,
                minimum_evidence_count=task.validation_policy.minimum_evidence_count,
                minimum_independent_source_clusters=task.validation_policy.minimum_independent_source_clusters,
            )
            if validation.candidate.status is KnowledgeStatus.ACCEPTED:
                metrics.accepted_count += 1
                accepted_candidate = replace(
                    validation.candidate,
                    metadata={**validation.candidate.metadata, "gate_profile": self._gate_config.name},
                )
                accepted.append(accepted_candidate)
                if self._store:
                    selected = tuple(item for item in evidence if item.evidence_id in validation.candidate.evidence_ids)
                    await self._store.persist(workspace_id=workspace_id, candidate=accepted_candidate, evidence=selected)
            elif validation.candidate.status is KnowledgeStatus.REVIEW_REQUIRED:
                metrics.review_required_count += 1
                review.append(validation.candidate)
            else:
                metrics.rejected_count += 1
        metrics.validated_count = metrics.accepted_count + metrics.review_required_count
        logger.info(
            "knowledge_gate_completed",
            extra={
                "gate_profile": self._gate_config.name,
                "accepted_count": metrics.accepted_count,
                "review_required_count": metrics.review_required_count,
                "rejected_count": metrics.rejected_count,
            },
        )
        return KnowledgeDiscoveryResult(task, tuple(planned), min(task.search_limits.max_search_rounds, 2), metrics, tuple(documents), len(evidence), metrics.candidate_count, metrics.validated_count, metrics.accepted_count, metrics.review_required_count, metrics.rejected_count, tuple(accepted), tuple(review), tuple(errors), usage)


def _sum_usage(left: LLMUsage, right: LLMUsage) -> LLMUsage:
    return LLMUsage(requests=left.requests + right.requests, input_tokens=left.input_tokens + right.input_tokens, output_tokens=left.output_tokens + right.output_tokens, cache_read_tokens=left.cache_read_tokens + right.cache_read_tokens, cache_write_tokens=left.cache_write_tokens + right.cache_write_tokens)


def _extractor_usage(result: Any) -> LLMUsage:
    return LLMUsage(requests=result.requests, input_tokens=result.input_tokens, output_tokens=result.output_tokens)


def _claim_allowed(task: KnowledgeDiscoveryTask, claim: Any) -> bool:
    """Reject unrelated extraction before it enters CandidatePool."""
    if task.task_type not in {
        DiscoveryTaskType.OCCUPATION_SKILL_DISCOVERY,
        DiscoveryTaskType.OCCUPATION_CHANGE_DETECTION,
    }:
        return True
    allowed_predicates = {"REQUIRES", "PREFERS", "MENTIONS", "USES"}
    predicate = getattr(claim, "predicate", None)
    predicate_value = getattr(predicate, "value", predicate)
    if predicate_value not in allowed_predicates:
        return False
    return getattr(claim, "object_type", "SKILL") in {"SKILL", "TECHNOLOGY", "CAPABILITY"}


def _canonicalize_claim_candidates(
    claims: tuple[ClaimCandidate, ...], task: KnowledgeDiscoveryTask
) -> tuple[ClaimCandidate, ...]:
    if task.task_type not in {
        DiscoveryTaskType.OCCUPATION_SKILL_DISCOVERY,
        DiscoveryTaskType.OCCUPATION_CHANGE_DETECTION,
    }:
        return claims
    return tuple(
        replace(claim, subject=task.target, metadata={**claim.metadata, "subject_canonicalized": True})
        for claim in claims
    )


def _apply_temporal_semantics(
    candidate: KnowledgeCandidate, task: KnowledgeDiscoveryTask
) -> KnowledgeCandidate:
    window = task.time_range or candidate.observation_window
    metadata = dict(candidate.metadata)
    if task.task_type is DiscoveryTaskType.OCCUPATION_CHANGE_DETECTION and not task.metadata.get("historical_baseline"):
        metadata.update({"temporal_semantics": "FIRST_SEEN", "baseline_required_for_added": True})
        return replace(candidate, observation_window=window, change_type=ChangeType.FIRST_SEEN, metadata=metadata)
    return replace(candidate, observation_window=window, metadata=metadata)


__all__ = [name for name in globals() if not name.startswith("_")]
