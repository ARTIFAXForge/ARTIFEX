"""LLM-reviewed, directly published revisions of an existing Job."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from hashlib import sha256
import re
from time import perf_counter
from typing import Annotated, Any, Iterable, Literal, Mapping

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.settings import LLMProfileSettings
from artifex.evolution.errors import (
    JobOptimizationLLMUnavailableError,
    JobOptimizationNotFoundError,
)
from artifex.evolution.ecosystem_schema import EcosystemEvidence, TrendTopicSignal
from artifex.evolution.ecosystem_skill_candidates import (
    EcosystemSkillCandidateRecord,
    build_ecosystem_skill_candidates,
)
from artifex.evolution.ecosystem_topics import (
    TOPIC_DEFINITIONS,
    RoleImpactRule,
    TopicDefinition,
    lifecycle_at_least,
    resolve_role_family,
)
from artifex.extraction.revisions import normalize_payload
from artifex.llm import LLMCapacityLimiter, StructuredLLMRuntime
from artifex.llm.model import build_llm_model_settings, llm_request_max_output_tokens
from artifex.llm.prompts.job_optimization import (
    JOB_OPTIMIZATION_INSTRUCTIONS,
    JOB_OPTIMIZATION_PROMPT_VERSION,
    render_job_optimization_prompt,
)
from artifex.llm.runtime import StructuredOutputRetry
from artifex.models.enums import RequirementType, SkillCategory
from artifex.models.base import DEFAULT_WORKSPACE_ID
from artifex.ontology import normalize_ontology_name
from artifex.ontology.extraction_revision import (
    ExtractionNotFoundError,
    ExtractionRevisionService,
)
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository
from artifex.storage.postgres.ecosystem_skill_candidates import (
    EcosystemSkillCandidateRepository,
)
from artifex.storage.postgres.jobs import JobRepository


_MAX_OUTPUT_TOKENS = 4096
_MAX_ECOSYSTEM_SIGNALS = 12
_MAX_SIGNAL_ENTITIES = 12
_MAX_EVIDENCE_PER_SIGNAL = 4
_MAX_ECOSYSTEM_EVIDENCE = 32
_MAX_JOB_EVIDENCE = 16
_MAX_EVIDENCE_TEXT = 500
_MAX_CONTEXT_TEXT = 300
_MAX_DIRECTION_IN_REASON = 4000
_GENERIC_CHILD_IDENTITY_TOKENS = frozenset(
    {
        "agent",
        "agents",
        "application",
        "architecture",
        "cloud",
        "context",
        "deployment",
        "developer",
        "development",
        "engineering",
        "harness",
        "inference",
        "infrastructure",
        "integration",
        "language",
        "large",
        "model",
        "models",
        "platform",
        "programming",
        "protocol",
        "sdk",
        "security",
        "system",
        "systems",
        "tool",
        "tooling",
        "tools",
    }
)

_TOPIC_CONTEXT_TERMS: dict[str, tuple[str, ...]] = {
    "agent_interoperability": (
        "智能体",
        "agent",
        "工具调用",
        "工作流编排",
        "mcp",
        "langgraph",
    ),
    "ai_coding_workflows": (
        "ai辅助",
        "ai 辅助",
        "智能编程",
        "代码助手",
        "辅助编程",
        "copilot",
        "claude code",
        "cursor",
        "代码生成",
    ),
    "edge_ai": (
        "端侧",
        "边缘",
        "模型量化",
        "模型部署",
        "推理",
        "tinyml",
        "嵌入式",
        "固件",
        "芯片",
        "单片机",
        "ecu",
    ),
    "frontend_application_architecture": (
        "前端",
        "react",
        "vue",
        "组件",
        "渲染",
        "javascript",
        "typescript",
        "页面",
        "交互",
    ),
    "llm_inference_infrastructure": (
        "大模型",
        "llm",
        "模型推理",
        "推理服务",
        "模型部署",
        "gpu",
        "显存",
        "模型服务",
        "vllm",
        "ollama",
    ),
    "modern_data_processing": (
        "湖仓",
        "数仓",
        "数据管线",
        "批流",
        "spark",
        "flink",
        "数据处理",
        "数据平台",
        "etl",
        "iceberg",
    ),
    "modern_observability": (
        "可观测",
        "监控",
        "日志",
        "追踪",
        "遥测",
        "告警",
        "故障",
        "slo",
        "prometheus",
        "grafana",
        "opentelemetry",
    ),
    "platform_engineering": (
        "平台工程",
        "交付",
        "devops",
        "运维",
        "部署",
        "云原生",
        "容器",
        "kubernetes",
        "gitops",
        "流水线",
        "ci/cd",
    ),
    "retrieval_augmented_systems": (
        "rag",
        "检索增强",
        "向量",
        "知识库",
        "语义检索",
        "embedding",
        "文档召回",
        "混合搜索",
    ),
    "rust_systems_engineering": (
        "rust",
        "内存安全",
        "系统编程",
        "驱动",
        "嵌入式",
        "固件",
        "并发",
    ),
    "software_supply_chain_security": (
        "供应链安全",
        "制品",
        "依赖安全",
        "漏洞",
        "签名",
        "sbom",
        "slsa",
        "安全交付",
        "构建安全",
    ),
}

_RESTRICTED_TOPIC_SKILL_TERMS: dict[str, tuple[str, ...]] = {
    "agent_interoperability": (
        "agent",
        "智能体",
        "langgraph",
        "autogen",
        "mcp",
        "a2a",
    ),
    "edge_ai": (
        "tinyml",
        "edge ai",
        "边缘ai",
        "端侧模型",
        "模型量化",
    ),
    "llm_inference_infrastructure": (
        "vllm",
        "sglang",
        "tensorrt-llm",
        "模型推理",
        "推理服务",
        "推理部署",
        "模型服务部署",
    ),
    "modern_data_processing": (
        "flink",
        "spark",
        "iceberg",
        "lakehouse",
        "湖仓一体",
    ),
    "platform_engineering": (
        "kubernetes",
        "gitops",
        "argocd",
        "平台工程",
        "内部开发者平台",
    ),
    "retrieval_augmented_systems": (
        "rag",
        "检索增强",
        "向量数据库",
        "向量检索",
        "pgvector",
        "qdrant",
        "milvus",
    ),
    "rust_systems_engineering": ("rust",),
}

ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]
LongText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2000),
]


class JobOptimizationSkillDecision(BaseModel):
    """One member of the complete skill set proposed for the new version."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]
    category: SkillCategory
    requirement_type: RequirementType
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    action: Literal["retain", "add"]
    reason: ShortText
    ecosystem_evidence_ids: list[ShortText] = Field(default_factory=list, max_length=8)
    ecosystem_skill_candidate_ids: list[ShortText] = Field(
        default_factory=list,
        max_length=1,
    )


class JobOptimizationRemovalDecision(BaseModel):
    """An explicit LLM decision to remove one current skill."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]
    reason: ShortText


class JobOptimizationProposal(BaseModel):
    """Complete LLM-authored content for one immutable JobVersion."""

    model_config = ConfigDict(extra="forbid")

    definition: LongText
    responsibilities: list[LongText] = Field(min_length=3, max_length=12)
    application_scenarios: list[LongText] = Field(min_length=2, max_length=10)
    skills: list[JobOptimizationSkillDecision] = Field(
        min_length=5,
        max_length=40,
    )
    removed_skills: list[JobOptimizationRemovalDecision] = Field(
        default_factory=list,
        max_length=40,
    )
    overall_confidence: float = Field(ge=0, le=1)
    change_summary: LongText

    @model_validator(mode="after")
    def _unique_content(self) -> JobOptimizationProposal:
        skill_names = [_normalize(item.name) for item in self.skills]
        removed_names = [_normalize(item.name) for item in self.removed_skills]
        if len(skill_names) != len(set(skill_names)):
            raise ValueError("skills 不得包含重复技能名")
        if len(removed_names) != len(set(removed_names)):
            raise ValueError("removed_skills 不得包含重复技能名")
        if set(skill_names) & set(removed_names):
            raise ValueError("同一技能不得同时保留和删除")
        if _has_duplicates(self.responsibilities):
            raise ValueError("responsibilities 不得重复")
        if _has_duplicates(self.application_scenarios):
            raise ValueError("application_scenarios 不得重复")
        return self


@dataclass(frozen=True, slots=True)
class JobOptimizationLLMMetrics:
    requests: int
    input_tokens: int
    output_tokens: int
    latency_ms: float


@dataclass(frozen=True, slots=True)
class JobOptimizationProposalResult:
    proposal: JobOptimizationProposal
    model_name: str
    prompt_version: str
    metrics: JobOptimizationLLMMetrics


@dataclass(frozen=True, slots=True)
class JobOptimizationPublishResult:
    changed: bool
    job_id: str
    job_name: str
    previous_job_version_id: str
    previous_version: int
    job_version_id: str
    version: int
    extraction_revision_id: str | None
    extraction_revision_no: int | None
    definition: str
    responsibilities: tuple[str, ...]
    application_scenarios: tuple[str, ...]
    skills: tuple[dict[str, Any], ...]
    removed_skills: tuple[dict[str, Any], ...]
    direction: str
    change_summary: str
    model_name: str
    prompt_version: str
    llm_requests: int
    input_tokens: int
    output_tokens: int
    latency_ms: float


@dataclass(frozen=True, slots=True)
class JobRelevantTrend:
    """One global trend connected through an approved role-family transfer rule."""

    signal: TrendTopicSignal
    role_family: str
    capability_id: str
    capability_name: str
    role_relation: str
    usage_scenario: str
    responsibility: str
    relevance_score: float
    matched_skills: tuple[str, ...]
    matched_responsibilities: tuple[str, ...]
    matched_scenarios: tuple[str, ...]
    matches_definition: bool
    evidence: tuple[dict[str, Any], ...] = ()

    def relevance_payload(self) -> dict[str, Any]:
        return {
            "role_family": self.role_family,
            "capability_id": self.capability_id,
            "capability_name": self.capability_name,
            "role_relation": self.role_relation,
            "usage_scenario": self.usage_scenario,
            "responsibility": self.responsibility,
            "relevance_score": round(self.relevance_score, 6),
            "matched_skills": list(self.matched_skills),
            "matched_responsibilities": list(self.matched_responsibilities),
            "matched_scenarios": list(self.matched_scenarios),
            "matches_definition": self.matches_definition,
            "evidence": list(self.evidence),
        }

    def optimization_payload(
        self,
        *,
        skill_candidate: EcosystemSkillCandidateRecord | None = None,
    ) -> dict[str, Any]:
        payload = {
            "topic_id": self.signal.topic_id,
            "topic_name": self.signal.topic_name,
            "global_capability_name": self.signal.capability_name,
            "role_capability": {
                "capability_id": self.capability_id,
                "capability_name": self.capability_name,
            },
            "role_relation": self.role_relation,
            "usage_scenario": self.usage_scenario,
            "responsibility": self.responsibility,
            "relevance_score": round(self.relevance_score, 6),
            "matched_job_context": {
                "skills": list(self.matched_skills),
                "responsibilities": list(self.matched_responsibilities),
                "application_scenarios": list(self.matched_scenarios),
                "matches_definition": self.matches_definition,
            },
            "lifecycle_state": self.signal.lifecycle_state,
            "weekly_score": self.signal.weekly_score,
            "monthly_score": self.signal.monthly_score,
            "quarterly_score": self.signal.quarterly_score,
            "momentum": self.signal.momentum,
            "confidence": self.signal.confidence,
            "source_count": self.signal.source_count,
            "source_role_count": self.signal.source_role_count,
            "practice_source_count": self.signal.practice_source_count,
            "independent_event_count": self.signal.independent_event_count,
            "robust_cross_source": self.signal.robust_cross_source,
            "entities": list(self.signal.entities[:_MAX_SIGNAL_ENTITIES]),
            "reason_codes": list(self.signal.reason_codes),
            "ecosystem_evidence": list(self.evidence),
        }
        if skill_candidate is not None:
            payload["ecosystem_skill_candidate"] = {
                "candidate_id": skill_candidate.candidate_id,
                "name": skill_candidate.name,
                "category": skill_candidate.category,
                "confidence": skill_candidate.confidence,
                "independent_event_count": skill_candidate.independent_event_count,
                "source_count": skill_candidate.source_count,
                "source_role_count": skill_candidate.source_role_count,
                "entity_count": skill_candidate.entity_count,
                "practice_source_count": skill_candidate.practice_source_count,
                "lifecycle_state": skill_candidate.lifecycle_state,
                "ecosystem_evidence_ids": list(skill_candidate.evidence_ids),
                "source_topic_ids": list(skill_candidate.topic_ids),
                "verification_reasons": list(skill_candidate.verification_reasons),
            }
        return payload


JobTrendMatchStatus = Literal[
    "matched",
    "no_relevant_topics",
    "unsupported_role",
]


@dataclass(frozen=True, slots=True)
class JobTrendMatchResult:
    """Explain whether a job can safely consume the current trend snapshot."""

    status: JobTrendMatchStatus
    role_family: str | None
    trends: tuple[JobRelevantTrend, ...]


@dataclass(frozen=True, slots=True)
class _JobSnapshot:
    job_id: str
    job_name: str
    job_version_id: str
    version: int
    field: str
    level: str
    payload: dict[str, Any]
    revision_id: str | None
    revision_no: int | None
    source_revision_id: str | None
    source_content_digest: str | None
    ecosystem_signals: tuple[dict[str, Any], ...]
    workspace_id: str = DEFAULT_WORKSPACE_ID
    job_evidence: tuple[dict[str, str], ...] = ()
    relevant_trends: tuple[JobRelevantTrend, ...] = ()
    skill_candidates: tuple[EcosystemSkillCandidateRecord, ...] = ()


class JobOptimizer:
    """Obtain one complete proposal from the configured LLM, with no fallback."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        profile: LLMProfileSettings,
        capacity_limiter: LLMCapacityLimiter | None = None,
    ) -> None:
        self._runtime = runtime
        self._retries = profile.max_retries
        self._semaphore = (
            capacity_limiter.semaphore if capacity_limiter is not None else None
        )
        self._timeout_seconds = profile.timeout_seconds * max(
            profile.max_retries + 1,
            1,
        )
        self._model_settings = build_llm_model_settings(profile)
        self._model_settings["max_tokens"] = llm_request_max_output_tokens(
            profile,
            _MAX_OUTPUT_TOKENS,
        )

    async def propose(
        self,
        *,
        direction: str,
        snapshot: _JobSnapshot,
    ) -> JobOptimizationProposalResult:
        current_skills = {
            _normalize(str(item["name"])): str(item["name"])
            for item in snapshot.payload.get("skills", [])
        }
        package = {
            "optimization_direction": direction,
            "immutable_identity": {
                "job_id": snapshot.job_id,
                "job_name": snapshot.job_name,
                "field": snapshot.field,
                "level": snapshot.level,
                "current_version": snapshot.version,
            },
            "current_job": {
                "definition": snapshot.payload["definition"]["text"],
                "responsibilities": [
                    item["text"]
                    for item in snapshot.payload.get("responsibilities", [])
                ],
                "application_scenarios": [
                    item["text"]
                    for item in snapshot.payload.get("application_scenarios", [])
                ],
                "skills": [
                    {
                        "name": item["name"],
                        "category": item.get("category") or "domain_knowledge",
                        "requirement_type": (
                            RequirementType.REQUIRED.value
                            if item.get("required", True)
                            else RequirementType.PREFERRED.value
                        ),
                        "weight": item.get("weight", 1.0),
                        "confidence": item.get("confidence", 1.0),
                    }
                    for item in snapshot.payload.get("skills", [])
                ],
                "evidence": list(snapshot.job_evidence),
            },
            "latest_ecosystem_signals": list(snapshot.ecosystem_signals),
            "verified_ecosystem_skill_candidates": [
                {
                    "candidate_id": item.candidate_id,
                    "name": item.name,
                    "category": item.category,
                    "confidence": item.confidence,
                    "independent_event_count": item.independent_event_count,
                    "source_count": item.source_count,
                    "source_role_count": item.source_role_count,
                    "entity_count": item.entity_count,
                    "practice_source_count": item.practice_source_count,
                    "lifecycle_state": item.lifecycle_state,
                    "ecosystem_evidence_ids": list(item.evidence_ids),
                    "source_topic_ids": list(item.topic_ids),
                    "verification_reasons": list(item.verification_reasons),
                }
                for item in snapshot.skill_candidates
            ],
            "allowed_skill_categories": [item.value for item in SkillCategory],
        }
        prompt = render_job_optimization_prompt(package)

        def validate(output: JobOptimizationProposal) -> JobOptimizationProposal:
            return _validate_proposal(
                output,
                current_skills=current_skills,
                relevant_trends=snapshot.relevant_trends,
                skill_candidates=snapshot.skill_candidates,
            )

        async def invoke():
            async with asyncio.timeout(self._timeout_seconds):
                return await self._runtime.run(
                    output_type=JobOptimizationProposal,
                    instructions=JOB_OPTIMIZATION_INSTRUCTIONS,
                    prompt=prompt,
                    output_validator=validate,
                    retries=self._retries,
                    model_settings=self._model_settings,
                )

        started_at = perf_counter()
        try:
            if self._semaphore is None:
                result = await invoke()
            else:
                async with self._semaphore:
                    result = await invoke()
        except Exception as error:
            raise JobOptimizationLLMUnavailableError(
                "岗位优化 LLM 未能生成通过约束的完整版本，未发布任何变更"
            ) from error
        latency_ms = (perf_counter() - started_at) * 1000
        return JobOptimizationProposalResult(
            proposal=result.output,
            model_name=result.model_name,
            prompt_version=JOB_OPTIMIZATION_PROMPT_VERSION,
            metrics=JobOptimizationLLMMetrics(
                requests=result.usage.requests,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                latency_ms=round(latency_ms, 3),
            ),
        )


class JobOptimizationService:
    """Snapshot, ask the LLM, and atomically publish through revision history."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        jobs: JobRepository,
        ecosystem: EcosystemTrendRepository,
        revisions: ExtractionRevisionService,
        optimizer: JobOptimizer,
        skill_candidates: EcosystemSkillCandidateRepository | None = None,
    ) -> None:
        self._session = session
        self._jobs = jobs
        self._ecosystem = ecosystem
        self._revisions = revisions
        self._optimizer = optimizer
        self._skill_candidates = skill_candidates

    async def optimize_and_publish(
        self,
        *,
        job_id: str,
        idempotency_key: str,
        request_id: str | None = None,
    ) -> JobOptimizationPublishResult:
        snapshot = await self._snapshot(job_id)
        direction = _automatic_optimization_direction(snapshot)

        # Release the read transaction before an external model call.  The
        # revision write later checks snapshot.revision_id under a row lock.
        await self._session.rollback()
        llm_result = await self._optimizer.propose(
            direction=direction,
            snapshot=snapshot,
        )

        payload, decisions, removals = await self._build_payload(
            snapshot=snapshot,
            proposal=llm_result.proposal,
            model_name=llm_result.model_name,
            direction=direction,
        )
        selected_candidate_ids = tuple(
            dict.fromkeys(
                str(candidate_id)
                for skill in payload.get("skills", [])
                for candidate_id in skill.get(
                    "ecosystem_skill_candidate_ids", []
                )
            )
        )
        if selected_candidate_ids:
            if self._skill_candidates is None:
                raise JobOptimizationLLMUnavailableError(
                    "生态技能候选无法绑定正式岗位；未发布任何变更"
                )
            candidates_by_id = {
                item.candidate_id: item for item in snapshot.skill_candidates
            }
            materialized = tuple(
                candidates_by_id[candidate_id]
                for candidate_id in selected_candidate_ids
                if candidate_id in candidates_by_id
            )
            if materialized:
                await self._skill_candidates.upsert(materialized)
        change_reason = (
            "LLM 岗位优化直接发布 "
            f"[{llm_result.prompt_version}; model={llm_result.model_name}]: "
            f"{direction[:_MAX_DIRECTION_IN_REASON]}"
        )
        mutation = await self._revisions.create_ai_revision(
            job_id=job_id,
            payload=payload,
            base_revision_id=snapshot.revision_id,
            run_id=None,
            source_revision_id=snapshot.source_revision_id,
            source_content_digest=snapshot.source_content_digest,
            idempotency_key=idempotency_key,
            change_reason=change_reason,
            request_id=request_id,
        )
        if mutation.job_version_id is None:
            raise RuntimeError("岗位优化修订未返回 JobVersion")

        published = await self._jobs.get_exact_version_detail(
            job_id,
            mutation.job_version_id,
        )
        if published is None:
            raise RuntimeError("岗位优化已写入但无法读取发布版本")
        published_skills = await self._jobs.get_version_skills(mutation.job_version_id)
        responsibilities = await self._jobs.get_responsibilities(
            mutation.job_version_id
        )
        scenarios = await self._jobs.get_scenarios(mutation.job_version_id)

        decisions_by_id = {item["skill_id"]: item for item in decisions}
        skill_rows: list[dict[str, Any]] = []
        for row in published_skills:
            decision = decisions_by_id.get(row.skill_id, {})
            skill_rows.append(
                {
                    "skill_id": row.skill_id,
                    "name": row.skill_name,
                    "category": row.category,
                    "requirement_type": row.requirement_type,
                    "weight": float(row.weight),
                    "confidence": float(row.confidence),
                    "action": decision.get("action", "retain"),
                    "reason": decision.get("reason", "保留当前岗位能力"),
                    "ecosystem_evidence_ids": row.ecosystem_evidence_ids,
                    "ecosystem_skill_candidate_ids": row.ecosystem_skill_candidate_ids,
                }
            )

        revision = mutation.revision or mutation.current
        return JobOptimizationPublishResult(
            changed=mutation.changed,
            job_id=job_id,
            job_name=published.version.job_name,
            previous_job_version_id=snapshot.job_version_id,
            previous_version=snapshot.version,
            job_version_id=published.version.job_version_id,
            version=published.version.version,
            extraction_revision_id=(
                revision.revision_id if revision is not None else None
            ),
            extraction_revision_no=(
                revision.revision_no if revision is not None else None
            ),
            definition=published.version.definition,
            responsibilities=tuple(responsibilities),
            application_scenarios=tuple(scenarios),
            skills=tuple(skill_rows),
            removed_skills=tuple(removals),
            direction=direction,
            change_summary=llm_result.proposal.change_summary,
            model_name=llm_result.model_name,
            prompt_version=llm_result.prompt_version,
            llm_requests=llm_result.metrics.requests,
            input_tokens=llm_result.metrics.input_tokens,
            output_tokens=llm_result.metrics.output_tokens,
            latency_ms=llm_result.metrics.latency_ms,
        )

    async def get_relevant_trends(
        self,
        *,
        job_id: str,
        signals: tuple[TrendTopicSignal, ...] | None = None,
    ) -> tuple[JobRelevantTrend, ...]:
        """Return cached topics after role-transfer and ecosystem-quality checks."""

        return (
            await self.get_relevant_trend_match(job_id=job_id, signals=signals)
        ).trends

    async def get_relevant_trend_match(
        self,
        *,
        job_id: str,
        signals: tuple[TrendTopicSignal, ...] | None = None,
    ) -> JobTrendMatchResult:
        """Return grounded matches plus a stable empty-result explanation."""

        snapshot = await self._snapshot(job_id, signals=signals)
        role_family = resolve_role_family(
            snapshot.job_name,
            snapshot.field,
            role_context=_job_role_context(snapshot.payload),
        )
        if snapshot.relevant_trends:
            status: JobTrendMatchStatus = "matched"
        elif role_family == "unknown":
            status = "unsupported_role"
        else:
            status = "no_relevant_topics"
        return JobTrendMatchResult(
            status=status,
            role_family=None if role_family == "unknown" else role_family,
            trends=snapshot.relevant_trends,
        )

    async def _snapshot(
        self,
        job_id: str,
        *,
        signals: tuple[TrendTopicSignal, ...] | None = None,
    ) -> _JobSnapshot:
        detail = await self._jobs.get_by_id_with_version(job_id)
        if detail is None:
            raise JobOptimizationNotFoundError(job_id)
        version = detail.version
        relational_skills = await self._jobs.get_version_skills(version.job_version_id)
        responsibilities = await self._jobs.get_responsibilities(version.job_version_id)
        scenarios = await self._jobs.get_scenarios(version.job_version_id)

        revision = None
        try:
            revision = await self._revisions.get_current(job_id)
        except ExtractionNotFoundError:
            pass
        if revision is not None:
            payload = normalize_payload(revision.payload)
        else:
            payload = normalize_payload(
                {
                    "title": version.job_name,
                    "field": detail.job.field,
                    "level": detail.job.level,
                    "definition": {
                        "text": version.definition,
                        "confidence": float(version.confidence),
                        "evidence_ids": [],
                    },
                    "responsibilities": [
                        {
                            "text": item,
                            "confidence": float(version.confidence),
                            "evidence_ids": [],
                        }
                        for item in responsibilities
                    ],
                    "application_scenarios": [
                        {
                            "text": item,
                            "confidence": float(version.confidence),
                            "evidence_ids": [],
                        }
                        for item in scenarios
                    ],
                    "skills": [
                        {
                            "skill_id": item.skill_id,
                            "name": item.skill_name,
                            "required": item.requirement_type
                            == RequirementType.REQUIRED.value,
                            "weight": float(item.weight),
                            "confidence": float(item.confidence),
                            "evidence_ids": list(item.evidence_ids),
                            "ecosystem_evidence_ids": list(
                                getattr(item, "ecosystem_evidence_ids", ())
                            ),
                            "ecosystem_skill_candidate_ids": list(
                                getattr(item, "ecosystem_skill_candidate_ids", ())
                            ),
                            "category": item.category,
                        }
                        for item in relational_skills
                    ],
                    "overall_confidence": float(version.confidence),
                    "warnings": [],
                }
            )

        # The published relational head is authoritative for skill membership.
        # Reconcile a legacy revision payload before asking the model to make an
        # explicit retain/remove decision for every current relation.
        payload_skills = {
            _normalize(str(item["name"])): item for item in payload["skills"]
        }
        payload["skills"] = [
            {
                "skill_id": item.skill_id,
                "name": item.skill_name,
                "required": item.requirement_type == RequirementType.REQUIRED.value,
                "weight": float(item.weight),
                "confidence": float(item.confidence),
                "evidence_ids": list(item.evidence_ids),
                "evidence_texts": list(
                    payload_skills.get(_normalize(item.skill_name), {}).get(
                        "evidence_texts", []
                    )
                ),
                "ecosystem_evidence_ids": list(
                    getattr(item, "ecosystem_evidence_ids", ())
                ),
                "ecosystem_skill_candidate_ids": list(
                    getattr(item, "ecosystem_skill_candidate_ids", ())
                    or payload_skills.get(_normalize(item.skill_name), {}).get(
                        "ecosystem_skill_candidate_ids", []
                    )
                ),
                "category": item.category,
            }
            for item in relational_skills
        ]
        payload = normalize_payload(payload)

        available_signals = (
            signals
            if signals is not None
            else await self._ecosystem.load_latest_signals()
        )
        available_definitions = await self._ecosystem.load_topic_definitions()
        relevant = match_job_trends(
            role_name=version.job_name,
            role_field=detail.job.field,
            payload=payload,
            signals=available_signals,
            definitions=available_definitions,
        )[:_MAX_ECOSYSTEM_SIGNALS]
        ecosystem_evidence_ids = tuple(
            dict.fromkeys(
                evidence_id
                for item in relevant
                for evidence_id in item.signal.evidence_ids[:_MAX_EVIDENCE_PER_SIGNAL]
            )
        )[:_MAX_ECOSYSTEM_EVIDENCE]
        evidence_by_id = {
            item.evidence_id: item
            for item in await self._ecosystem.get_evidence_batch(ecosystem_evidence_ids)
        }
        candidates_with_evidence = tuple(
            replace(
                item,
                evidence=tuple(
                    _ecosystem_evidence_excerpt(evidence_by_id[evidence_id])
                    for evidence_id in item.signal.evidence_ids
                    if evidence_id in evidence_by_id
                )[:_MAX_EVIDENCE_PER_SIGNAL],
            )
            for item in relevant
        )
        relevant = tuple(item for item in candidates_with_evidence if item.evidence)
        built_candidates = build_ecosystem_skill_candidates(
            (item.signal for item in relevant),
            definitions=available_definitions,
        )
        if self._skill_candidates is not None and built_candidates:
            candidate_statuses = await self._skill_candidates.get_statuses(
                item.candidate_id for item in built_candidates
            )
            skill_candidates = tuple(
                item
                for item in built_candidates
                if item.status == "verified"
                and candidate_statuses.get(item.candidate_id, "verified")
                not in {"rejected", "merged"}
            )
        else:
            skill_candidates = tuple(
                item for item in built_candidates if item.status == "verified"
            )
        candidate_by_topic = {
            topic_id: candidate
            for candidate in skill_candidates
            for topic_id in candidate.topic_ids
        }
        job_evidence_ids = _job_evidence_ids(payload)
        job_evidence = (
            await self._ecosystem.get_job_evidence_batch(job_evidence_ids)
            if job_evidence_ids
            else {}
        )
        signal_payloads = tuple(
            item.optimization_payload(
                skill_candidate=candidate_by_topic.get(item.signal.topic_id)
            )
            for item in relevant
        )
        return _JobSnapshot(
            job_id=job_id,
            workspace_id=(
                getattr(detail.job, "workspace_id", None) or DEFAULT_WORKSPACE_ID
            ),
            job_name=version.job_name,
            job_version_id=version.job_version_id,
            version=version.version,
            field=detail.job.field,
            level=detail.job.level,
            payload=payload,
            revision_id=revision.revision_id if revision is not None else None,
            revision_no=revision.revision_no if revision is not None else None,
            source_revision_id=(
                revision.source_revision_id if revision is not None else None
            ),
            source_content_digest=(
                revision.source_content_digest if revision is not None else None
            ),
            ecosystem_signals=signal_payloads,
            job_evidence=tuple(
                {
                    "evidence_id": evidence_id,
                    "text": _bounded_text(text, _MAX_EVIDENCE_TEXT),
                }
                for evidence_id, text in job_evidence.items()
            ),
            relevant_trends=relevant,
            skill_candidates=skill_candidates,
        )

    async def _build_payload(
        self,
        *,
        snapshot: _JobSnapshot,
        proposal: JobOptimizationProposal,
        model_name: str,
        direction: str,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        current_by_name = {
            _normalize(str(item["name"])): item
            for item in snapshot.payload.get("skills", [])
        }
        proposed_names = [_normalize(item.name) for item in proposal.skills]
        catalog = await self._jobs.get_skills_by_normalized_names(proposed_names)

        skills: list[dict[str, Any]] = []
        decisions: list[dict[str, Any]] = []
        for item in proposal.skills:
            normalized_name = _normalize(item.name)
            current = current_by_name.get(normalized_name)
            resolved = catalog.get(normalized_name)
            skill_id = (
                resolved.skill_id
                if resolved is not None
                else str(current["skill_id"])
                if current is not None
                else _stable_skill_id(snapshot.workspace_id, normalized_name)
            )
            category = (
                resolved.category if resolved is not None else item.category.value
            )
            if current is not None:
                ecosystem_evidence_ids = tuple(
                    dict.fromkeys(
                        str(evidence_id)
                        for evidence_id in current.get("ecosystem_evidence_ids", [])
                    )
                )
                ecosystem_candidate_ids = tuple(
                    dict.fromkeys(
                        str(candidate_id)
                        for candidate_id in current.get(
                            "ecosystem_skill_candidate_ids", []
                        )
                    )
                )
            else:
                candidate = _resolve_optimization_candidate(
                    item.name,
                    snapshot.skill_candidates,
                    explicit_candidate_ids=item.ecosystem_skill_candidate_ids,
                )
                if candidate is None:
                    raise JobOptimizationLLMUnavailableError(
                        f"岗位优化新增技能 {item.name!r} 没有唯一、已验证的生态技能候选；未发布任何变更"
                    )
                if item.ecosystem_evidence_ids and not set(
                    item.ecosystem_evidence_ids
                ).issubset(candidate.evidence_ids):
                    raise JobOptimizationLLMUnavailableError(
                        f"岗位优化新增技能 {item.name!r} 引用了候选之外的生态证据；未发布任何变更"
                    )
                ecosystem_evidence_ids = tuple(candidate.evidence_ids[:8])
                ecosystem_candidate_ids = (candidate.candidate_id,)
            skills.append(
                {
                    "skill_id": skill_id,
                    "name": item.name,
                    "required": item.requirement_type == RequirementType.REQUIRED,
                    "weight": item.weight,
                    "confidence": item.confidence,
                    "evidence_ids": list(current.get("evidence_ids", []))
                    if current is not None
                    else [],
                    "evidence_texts": list(current.get("evidence_texts", []))
                    if current is not None
                    else [],
                    "ecosystem_evidence_ids": list(ecosystem_evidence_ids),
                    "ecosystem_skill_candidate_ids": list(ecosystem_candidate_ids),
                    "category": category,
                }
            )
            decisions.append(
                {
                    "skill_id": skill_id,
                    "action": item.action,
                    "reason": item.reason,
                    "ecosystem_evidence_ids": list(ecosystem_evidence_ids),
                    "ecosystem_skill_candidate_ids": list(ecosystem_candidate_ids),
                }
            )

        removals = []
        for item in proposal.removed_skills:
            current = current_by_name[_normalize(item.name)]
            removals.append(
                {
                    "skill_id": str(current["skill_id"]),
                    "name": str(current["name"]),
                    "reason": item.reason,
                }
            )

        payload = {
            "title": snapshot.job_name,
            "field": snapshot.field,
            "level": snapshot.level,
            "definition": _text_payload(
                proposal.definition,
                current_items=[snapshot.payload["definition"]],
                confidence=proposal.overall_confidence,
            ),
            "responsibilities": [
                _text_payload(
                    text,
                    current_items=snapshot.payload.get("responsibilities", []),
                    confidence=proposal.overall_confidence,
                )
                for text in proposal.responsibilities
            ],
            "application_scenarios": [
                _text_payload(
                    text,
                    current_items=snapshot.payload.get("application_scenarios", []),
                    confidence=proposal.overall_confidence,
                )
                for text in proposal.application_scenarios
            ],
            "skills": skills,
            "overall_confidence": proposal.overall_confidence,
            "warnings": sorted(
                set(snapshot.payload.get("warnings", []))
                | {
                    "岗位内容由岗位相关趋势和原始证据驱动的 LLM 优化直接发布",
                    f"prompt_version={JOB_OPTIMIZATION_PROMPT_VERSION}",
                    f"model_name={model_name}",
                    f"direction_digest={sha256(direction.encode()).hexdigest()}",
                }
            ),
        }
        return normalize_payload(payload), decisions, removals


def match_job_trends(
    *,
    role_name: str,
    role_field: str,
    payload: Mapping[str, Any],
    signals: Iterable[TrendTopicSignal],
    definitions: tuple[TopicDefinition, ...] = TOPIC_DEFINITIONS,
) -> tuple[JobRelevantTrend, ...]:
    """Map cached topics through reviewed role-family transfer rules.

    Current Job text is an explanation and ranking signal, not a prerequisite.
    A mature, independently supported topic may transfer through an approved
    role relation even when the older JobVersion predates that technology.
    """

    definition_text = str(payload.get("definition", {}).get("text", ""))
    skill_names = tuple(str(item.get("name", "")) for item in payload.get("skills", []))
    responsibilities = tuple(
        str(item.get("text", "")) for item in payload.get("responsibilities", [])
    )
    scenarios = tuple(
        str(item.get("text", "")) for item in payload.get("application_scenarios", [])
    )
    all_context = " ".join(
        (role_name, definition_text, *skill_names, *responsibilities, *scenarios)
    )
    role_family = resolve_role_family(
        role_name,
        role_field,
        role_context=all_context,
    )
    if role_family == "unknown":
        return ()

    definitions_by_id = {item.topic_id: item for item in definitions}
    matches: list[JobRelevantTrend] = []

    for signal in signals:
        if signal.lifecycle_state in {"discovered", "dormant"}:
            continue
        definition = definitions_by_id.get(signal.topic_id)
        if definition is None and signal.parent_topic_id is not None:
            definition = definitions_by_id.get(signal.parent_topic_id)
        if definition is None:
            continue
        impact = definition.impact_for(role_family)
        if impact is None or impact.relation == "IRRELEVANT":
            continue
        context_definition = definition
        while context_definition.parent_topic_id is not None:
            inherited = definitions_by_id.get(context_definition.parent_topic_id)
            inherited_impact = (
                inherited.impact_for(role_family) if inherited is not None else None
            )
            if (
                inherited is None
                or inherited_impact is None
                or inherited_impact.capability_id != impact.capability_id
            ):
                break
            context_definition = inherited
        context_topic_id = context_definition.topic_id

        terms = tuple(
            dict.fromkeys(
                (
                    *_TOPIC_CONTEXT_TERMS.get(context_topic_id, ()),
                    *signal.aliases,
                    *signal.concepts,
                    *signal.use_cases,
                    *definition.aliases,
                    *context_definition.aliases,
                    definition.capability_name,
                    context_definition.capability_name,
                    impact.capability_name,
                )
            )
        )
        matched_skills = _matching_context(skill_names, terms)
        matched_responsibilities = _matching_context(responsibilities, terms)
        matched_scenarios = _matching_context(scenarios, terms)
        matches_definition = _matches_any_term(definition_text, terms)
        has_concrete_context = bool(
            matched_skills
            or matched_responsibilities
            or matched_scenarios
            or matches_definition
        )
        transfer_ready = _role_transfer_ready(signal, impact)
        if definition.topic_id != context_topic_id:
            identity_terms = _child_topic_identity_terms(signal)
            child_context_matches = not identity_terms or _matches_any_term(
                all_context,
                identity_terms,
            )
            if not child_context_matches and not transfer_ready:
                continue
        if not has_concrete_context and not transfer_ready:
            continue
        if impact.relation == "TOOL" and not has_concrete_context:
            continue
        if signal.lifecycle_state in {"declining", "obsolete"} and not matched_skills:
            continue

        context_score = min(
            1.0,
            0.42 * bool(matched_skills)
            + 0.26 * bool(matched_responsibilities)
            + 0.20 * bool(matched_scenarios)
            + 0.12 * matches_definition,
        )
        relevance_score = min(
            1.0,
            0.65 * impact.relevance_score
            + 0.25 * max(context_score, 0.20 if impact.relation == "DIRECT" else 0)
            + 0.10 * signal.confidence,
        )
        matches.append(
            JobRelevantTrend(
                signal=signal,
                role_family=role_family,
                capability_id=impact.capability_id,
                capability_name=impact.capability_name,
                role_relation=impact.relation,
                usage_scenario=impact.usage_scenario,
                responsibility=impact.responsibility,
                relevance_score=relevance_score,
                matched_skills=matched_skills,
                matched_responsibilities=matched_responsibilities,
                matched_scenarios=matched_scenarios,
                matches_definition=matches_definition,
            )
        )

    return tuple(
        sorted(
            matches,
            key=lambda item: (
                item.relevance_score,
                bool(item.matched_skills),
                item.signal.confidence,
            ),
            reverse=True,
        )
    )


def _role_transfer_ready(
    signal: TrendTopicSignal,
    impact: RoleImpactRule,
) -> bool:
    """Allow transfer without requiring the old JobVersion to name the trend."""

    if signal.lifecycle_state in {"discovered", "dormant", "declining", "obsolete"}:
        return False
    if impact.relation == "TOOL":
        return False
    return bool(
        lifecycle_at_least(signal.lifecycle_state, impact.minimum_publish_state)
        and signal.robust_cross_source
        and (not impact.requires_practice_signal or signal.practice_source_count > 0)
        and signal.confidence >= 0.65
    )


def _job_role_context(payload: Mapping[str, Any]) -> str:
    definition = str(payload.get("definition", {}).get("text", ""))
    skills = (str(item.get("name", "")) for item in payload.get("skills", []))
    responsibilities = (
        str(item.get("text", "")) for item in payload.get("responsibilities", [])
    )
    scenarios = (
        str(item.get("text", "")) for item in payload.get("application_scenarios", [])
    )
    return " ".join((definition, *skills, *responsibilities, *scenarios))


def _matching_context(values: Iterable[str], terms: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        _bounded_text(value, _MAX_CONTEXT_TEXT)
        for value in values
        if value and _matches_any_term(value, terms)
    )[:4]


def _child_topic_identity_terms(signal: TrendTopicSignal) -> tuple[str, ...]:
    tokens = tuple(
        value
        for value in re.findall(r"[a-z0-9][a-z0-9.+_-]*", signal.topic_name.casefold())
        if len(value) >= 3 and value not in _GENERIC_CHILD_IDENTITY_TOKENS
    )
    if not tokens:
        return ()
    aliases = tuple(
        alias
        for alias in signal.aliases
        if any(token in alias.casefold() for token in tokens)
    )
    return tuple(dict.fromkeys((signal.topic_name, *aliases, *tokens)))


def _matches_any_term(value: str, terms: tuple[str, ...]) -> bool:
    normalized = " ".join(value.casefold().split())
    compact = normalized.replace(" ", "")
    for term in terms:
        candidate = " ".join(str(term).casefold().split())
        if not candidate:
            continue
        if candidate.isascii():
            phrase = r"\s*".join(re.escape(part) for part in candidate.split())
            if re.search(rf"(?<![a-z0-9]){phrase}(?![a-z0-9])", normalized):
                return True
        elif candidate.replace(" ", "") in compact:
            return True
    return False


def _ecosystem_evidence_excerpt(item: EcosystemEvidence) -> dict[str, Any]:
    return {
        "evidence_id": item.evidence_id,
        "source_type": item.source_type,
        "source_role": item.source_role,
        "title": _bounded_text(item.title, 220),
        "raw_text": _bounded_text(item.raw_text, _MAX_EVIDENCE_TEXT),
        "url": item.url,
        "published_at": (
            item.published_at.isoformat() if item.published_at is not None else None
        ),
    }


def _job_evidence_ids(payload: Mapping[str, Any]) -> tuple[str, ...]:
    items: list[Mapping[str, Any]] = [payload.get("definition", {})]
    for key in ("responsibilities", "application_scenarios", "skills"):
        items.extend(payload.get(key, []))
    return tuple(
        dict.fromkeys(
            str(evidence_id)
            for item in items
            for evidence_id in item.get("evidence_ids", [])
            if str(evidence_id).startswith("ev_")
        )
    )[:_MAX_JOB_EVIDENCE]


def _automatic_optimization_direction(snapshot: _JobSnapshot) -> str:
    if not snapshot.relevant_trends:
        return (
            f"基于岗位“{snapshot.job_name}”现有定义、职责、应用场景、技能和原始证据，"
            "优化能力表达、权重和职责边界；当前没有通过岗位相关性校验的生态热点，"
            "因此只能补充现有岗位事实已经明确支持的能力，不得引入新的热门技术方向，"
            "也不得改变岗位本质。"
        )[:_MAX_DIRECTION_IN_REASON]
    capabilities = "、".join(item.capability_name for item in snapshot.relevant_trends)
    return (
        f"基于岗位“{snapshot.job_name}”现有职责、应用场景、技能和原始证据，"
        f"审慎评估“{capabilities}”对该岗位的实际影响；"
        "仅在真实工作场景成立时更新对应能力、职责和应用场景，"
        "不得引入无关热门技能或改变岗位本质。"
    )[:_MAX_DIRECTION_IN_REASON]


def _bounded_text(value: str, limit: int) -> str:
    return " ".join(str(value).split())[:limit]


def _validate_proposal(
    proposal: JobOptimizationProposal,
    *,
    current_skills: Mapping[str, str],
    relevant_trends: tuple[JobRelevantTrend, ...] = (),
    skill_candidates: tuple[EcosystemSkillCandidateRecord, ...] = (),
) -> JobOptimizationProposal:
    proposed = {_normalize(item.name): item for item in proposal.skills}
    removed = {_normalize(item.name): item for item in proposal.removed_skills}
    current = set(current_skills)
    unknown_removals = set(removed) - current
    if unknown_removals:
        raise StructuredOutputRetry(
            "removed_skills 只能引用 current_job.skills 中的原名"
        )
    covered = (set(proposed) & current) | set(removed)
    missing = current - covered
    if missing:
        names = ", ".join(current_skills[item] for item in sorted(missing))
        raise StructuredOutputRetry(f"以下旧技能必须明确 retain 或 remove: {names}")
    allowed_topic_ids = {
        topic_id
        for trend in relevant_trends
        for topic_id in (trend.signal.topic_id, trend.signal.parent_topic_id)
        if topic_id is not None
    }
    candidate_by_id = {item.candidate_id: item for item in skill_candidates}
    for normalized_name, item in proposed.items():
        expected = "retain" if normalized_name in current else "add"
        if item.action != expected:
            raise StructuredOutputRetry(f"技能 {item.name!r} 的 action 应为 {expected}")
        if expected == "add":
            unsupported_topics = {
                topic_id
                for topic_id, terms in _RESTRICTED_TOPIC_SKILL_TERMS.items()
                if topic_id not in allowed_topic_ids
                and _matches_any_term(item.name, terms)
            }
            if unsupported_topics:
                raise StructuredOutputRetry(
                    f"新增技能 {item.name!r} 缺少与当前岗位匹配的趋势证据，"
                    "不得引入其他职业的热门技术"
                )
        if item.ecosystem_skill_candidate_ids:
            if len(item.ecosystem_skill_candidate_ids) != 1:
                raise StructuredOutputRetry(
                    f"技能 {item.name!r} 最多绑定一个生态技能候选"
                )
            candidate = candidate_by_id.get(item.ecosystem_skill_candidate_ids[0])
            if candidate is None or candidate.status != "verified":
                raise StructuredOutputRetry(
                    f"技能 {item.name!r} 引用了不存在或未验证的生态技能候选"
                )
            if item.ecosystem_evidence_ids and not set(
                item.ecosystem_evidence_ids
            ).issubset(candidate.evidence_ids):
                raise StructuredOutputRetry(
                    f"技能 {item.name!r} 引用了不属于候选的生态证据"
                )
    return proposal


def _resolve_optimization_candidate(
    skill_name: str,
    candidates: tuple[EcosystemSkillCandidateRecord, ...],
    *,
    explicit_candidate_ids: list[str],
) -> EcosystemSkillCandidateRecord | None:
    candidate_ids = tuple(dict.fromkeys(explicit_candidate_ids))
    if len(candidate_ids) > 1:
        return None
    by_id = {item.candidate_id: item for item in candidates}
    if candidate_ids:
        candidate = by_id.get(candidate_ids[0])
        return (
            candidate
            if candidate is not None and candidate.status == "verified"
            else None
        )

    normalized_name = _normalize(skill_name)
    exact = [
        candidate
        for candidate in candidates
        if candidate.status == "verified"
        and normalized_name
        in {
            _normalize(candidate.name),
            *(_normalize(alias) for alias in candidate.aliases),
        }
    ]
    if len(exact) == 1:
        return exact[0]

    scored = sorted(
        (
            (
                _shared_capability_phrase_score(normalized_name, _normalize(value)),
                candidate,
            )
            for candidate in candidates
            if candidate.status == "verified"
            for value in (candidate.name, *candidate.aliases)
        ),
        key=lambda item: item[0],
        reverse=True,
    )
    if not scored or scored[0][0] < 4:
        return None
    top_score = scored[0][0]
    top_candidates = {
        candidate.candidate_id for score, candidate in scored if score == top_score
    }
    if len(top_candidates) != 1:
        return None
    return by_id[next(iter(top_candidates))]


def _shared_capability_phrase_score(left: str, right: str) -> int:
    """Score a non-trivial shared phrase without treating generic Agent as proof."""

    if not left or not right:
        return 0
    best = 0
    for start in range(len(left)):
        for end in range(start + 4, len(left) + 1):
            phrase = left[start:end]
            if phrase in right:
                cjk_count = len(re.findall(r"[\u3400-\u9fff]", phrase))
                ascii_tokens = re.findall(r"[a-z0-9]{4,}", phrase)
                if cjk_count >= 2 or ascii_tokens:
                    best = max(best, len(phrase))
    return best


def _text_payload(
    text: str,
    *,
    current_items: list[Mapping[str, Any]],
    confidence: float,
) -> dict[str, Any]:
    current = next(
        (
            item
            for item in current_items
            if _normalize(str(item.get("text", ""))) == _normalize(text)
        ),
        None,
    )
    return {
        "text": text,
        "confidence": confidence,
        "evidence_ids": list(current.get("evidence_ids", []))
        if current is not None
        else [],
        "evidence_texts": list(current.get("evidence_texts", []))
        if current is not None
        else [],
    }


def _stable_skill_id(workspace_id: str, normalized_name: str) -> str:
    identity = f"{workspace_id}\x1f{normalized_name}".encode()
    return f"skill_{sha256(identity).hexdigest()[:32]}"


def _normalize(value: str) -> str:
    return normalize_ontology_name(value)


def _has_duplicates(values: list[str]) -> bool:
    normalized = [_normalize(value) for value in values]
    return len(normalized) != len(set(normalized))


__all__ = [
    "JobOptimizationLLMMetrics",
    "JobOptimizationProposal",
    "JobOptimizationProposalResult",
    "JobOptimizationPublishResult",
    "JobOptimizationRemovalDecision",
    "JobOptimizationService",
    "JobOptimizationSkillDecision",
    "JobOptimizer",
    "JobRelevantTrend",
    "JobTrendMatchResult",
    "match_job_trends",
]
