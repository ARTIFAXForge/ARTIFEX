"""Generate directly published Jobs from bounded, auditable internal evidence."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
import json
from math import ceil
import re
from time import perf_counter
from typing import Annotated, Any, Literal
from uuid import uuid4

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.settings import LLMProfileSettings
from artifex.discovery.pipeline import run_discovery
from artifex.discovery.schema import DiscoveryAnalysisResult, JobListing
from artifex.discovery.service_types import (
    GenerationReferenceJob,
    GenerationReferenceSkill,
    GenerationReplayRecord,
)
from artifex.evaluation.generated_job_quality import (
    GeneratedJobGenerationBasis,
    GeneratedJobQualityAssessment,
    GeneratedJobQualitySkillInput,
    GeneratedJobQualitySummary,
    GeneratedJobSkillRationale,
    MIN_GENERATED_JOB_DIRECTION_ALIGNMENT_SCORE,
    MIN_GENERATED_JOB_DIRECTION_ALIGNED_SKILL_RATIO,
    TARGET_GENERATED_JOB_DIRECTION_TERM_COVERAGE,
    evaluate_generated_job_quality,
    generated_job_direction_anchors,
    generated_job_direction_concepts,
    generated_job_direction_technology_terms,
    generated_job_quality_gate_failures,
    generated_job_skill_is_direction_aligned,
    generated_job_text_is_direction_aligned,
    summarize_generated_job_quality,
)
from artifex.evolution.ecosystem_schema import EcosystemEvidence, TrendTopicSignal
from artifex.evolution.ecosystem_skill_candidates import (
    EcosystemSkillCandidateRecord,
    build_ecosystem_skill_candidates,
)
from artifex.evolution.ecosystem_topics import TOPIC_DEFINITIONS
from artifex.extraction.revisions import normalize_payload
from artifex.ingestion.data_source_service import (
    CreateDataSourceCommand,
    DataSourceResult,
    DataSourceService,
)
from artifex.llm import (
    LLMCapacityLimiter,
    StructuredLLMRuntime,
    StructuredOutputError,
    StructuredOutputRetry,
    build_llm_model_settings,
    llm_request_max_output_tokens,
)
from artifex.llm.prompts.job_generation import (
    JOB_GENERATION_INSTRUCTIONS,
    JOB_GENERATION_PROMPT_VERSION,
    render_job_generation_prompt,
)
from artifex.models.data_source import SourceType, TrustLevel
from artifex.models.enums import JobLevel, RequirementType
from artifex.models.job_quality import GeneratedJobQualityEvaluation
from artifex.models.source_discovery import JobSourceBinding
from artifex.ontology.extraction_revision import ExtractionRevisionService
from artifex.ontology.job_service import JobService
from artifex.storage.postgres.discovery import EmergingRoleDiscoveryRepository
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository
from artifex.storage.postgres.ecosystem_skill_candidates import (
    EcosystemSkillCandidateRepository,
)
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.job_skills import JobSkillRepository, SkillProposal
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.sql_dialect import acquire_transaction_locks, is_mysql
from artifex.storage.postgres.workspace_scope import get_workspace_scope
from artifex.websearch import WebSearchService


MAX_REFERENCE_JOBS = 6
MAX_REFERENCE_POOL = 30
MAX_SKILLS_PER_REFERENCE = 16
MAX_ALLOWED_SKILLS = 40
MIN_GENERATED_SKILLS = 8
MAX_RELEVANT_TOPICS = 3
MAX_EVIDENCE_PER_TOPIC = 2
MAX_WEB_RESULTS = 3
MAX_OUTPUT_TOKENS = 4000
GENERATION_IDEMPOTENCY_PREFIX = "jobgen:"
GENERATION_SOURCE_NAME = "AI 新岗位发现"
GENERATION_SOURCE_DESCRIPTION = (
    "自然语言定向生成与热点发现形成的已发布岗位；岗位能力仅使用岗位证据或已验证生态证据。"
)

_LATIN_TOKEN = re.compile(r"[a-zA-Z][a-zA-Z0-9+#./-]{1,}")
_CHINESE_RUN = re.compile(r"[\u4e00-\u9fff]+")
_GENERIC_TERMS = frozenset(
    {
        "一个",
        "一种",
        "希望",
        "生成",
        "创建",
        "岗位",
        "职业",
        "面向",
        "负责",
        "方向",
        "能力",
        "相关",
        "结合",
        "进行",
        "可以",
        "能够",
        "需要",
        "要求",
        "以及",
        "包括",
        "工作",
        "工程",
        "开发",
        "技术",
        "系统",
        "应用",
        "平台",
        "设计",
        "实现",
        "业务",
        "建设",
        "岗位生成",
    }
)
_WEAK_TOPIC_TERMS = frozenset(
    {
        "ai",
        "llm",
        "data",
        "model",
        "platform",
        "智能",
        "数据",
        "平台",
        "模型",
        "服务",
        "优化",
        "部署",
        "工具",
        "内容",
        "产品",
        "策略",
        "商业",
        "企业",
        "用户",
        "运营",
        "增长",
        "生态",
        "者平",
        "者平台",
    }
)
_WEAK_JOB_NAME_PHRASES = frozenset(
    {
        "垂类",
        "产品落地",
        "业务落地",
        "工作流交付",
        "能力交付",
        "端到端交付",
        "赋能",
        "一站式",
        "全链路",
    }
)
_JOB_NAME_SUFFIXES = (
    "工程师",
    "架构师",
    "科学家",
    "设计师",
    "研究员",
    "分析师",
    "产品经理",
    "技术经理",
    "专家",
)
_PARENTHETICAL_ENUMERATION = re.compile(
    r"[（(][^）)]*(?:[/、,，|][^）)]*)+[）)]"
)
_CONVENTIONAL_SLASH_TERMS = re.compile(r"(?i)\b(?:ci/cd|tcp/ip|i/o|a/b)\b")

ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]
LongText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=1600),
]
DefinitionText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=180, max_length=2000),
]
ResponsibilityText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=32, max_length=600),
]
ScenarioText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=28, max_length=600),
]
SkillReasonText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=12, max_length=300),
]
GenerationSummaryText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=40, max_length=1600),
]


class JobGenerationEvidenceInsufficientError(ValueError):
    """No published reference Job can support the requested direction."""


class JobGenerationConflictError(ValueError):
    """A reference changed or an idempotency key belongs to another request."""


class JobGenerationLLMUnavailableError(RuntimeError):
    """The real LLM failed or did not produce an evidence-valid proposal."""


class GeneratedSkillProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill_id: ShortText
    name: ShortText
    requirement_type: RequirementType
    weight: float = Field(ge=0.05, le=1)
    confidence: float = Field(ge=0.05, le=1)
    source_job_version_ids: list[ShortText] = Field(default_factory=list, max_length=4)
    source_skill_candidate_ids: list[ShortText] = Field(
        default_factory=list,
        max_length=4,
    )
    source_topic_ids: list[ShortText] = Field(default_factory=list, max_length=3)
    reason: SkillReasonText

    @model_validator(mode="after")
    def _unique_sources(self) -> GeneratedSkillProposal:
        if len(set(self.source_job_version_ids)) != len(self.source_job_version_ids):
            raise ValueError("source_job_version_ids 不得重复")
        if (
            len(set(self.source_skill_candidate_ids))
            != len(self.source_skill_candidate_ids)
        ):
            raise ValueError("source_skill_candidate_ids 不得重复")
        if len(self.source_skill_candidate_ids) > 1:
            raise ValueError("每项技能最多绑定一个生态技能候选")
        if not self.source_job_version_ids and not self.source_skill_candidate_ids:
            raise ValueError(
                "每项技能至少需要一个岗位版本证据来源或已验证生态技能候选来源"
            )
        if len(set(self.source_topic_ids)) != len(self.source_topic_ids):
            raise ValueError("source_topic_ids 不得重复")
        return self


class DirectedJobProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_name: ShortText
    field: Annotated[
        str,
        StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=64),
    ]
    level: JobLevel
    definition: DefinitionText
    responsibilities: list[ResponsibilityText] = Field(min_length=5, max_length=8)
    application_scenarios: list[ScenarioText] = Field(min_length=3, max_length=5)
    skills: list[GeneratedSkillProposal] = Field(min_length=8, max_length=14)
    overall_confidence: float = Field(ge=0.05, le=1)
    generation_summary: GenerationSummaryText

    @model_validator(mode="after")
    def _validate_structure(self) -> DirectedJobProposal:
        ids = [item.skill_id for item in self.skills]
        names = [_normalize(item.name) for item in self.skills]
        if len(set(ids)) != len(ids) or len(set(names)) != len(names):
            raise ValueError("生成岗位不能包含重复技能")
        required_count = sum(
            item.requirement_type == RequirementType.REQUIRED for item in self.skills
        )
        preferred_count = len(self.skills) - required_count
        if required_count < 6:
            raise ValueError("生成岗位至少需要六项必备技能")
        if preferred_count < 2:
            raise ValueError("生成岗位至少需要两项加分技能")
        if _duplicates(self.responsibilities):
            raise ValueError("岗位职责不得重复")
        if _duplicates(self.application_scenarios):
            raise ValueError("岗位应用场景不得重复")
        return self


@dataclass(frozen=True, slots=True)
class DirectedJobContext:
    direction: str
    field: str
    level: JobLevel
    references: tuple[GenerationReferenceJob, ...]
    topics: tuple[TrendTopicSignal, ...]
    topic_evidence: dict[str, tuple[EcosystemEvidence, ...]]
    web_sources: tuple[dict[str, str], ...]
    discovery: DiscoveryAnalysisResult
    skill_candidates: tuple[EcosystemSkillCandidateRecord, ...] = ()


AllowedSkillSource = GenerationReferenceSkill | EcosystemSkillCandidateRecord
AllowedSkillCatalog = dict[str, tuple[tuple[str, AllowedSkillSource], ...]]


@dataclass(frozen=True, slots=True)
class _GenerationSkillPlan:
    target_skill_count: int
    feasible_skill_counts: tuple[int, ...]
    direction_aligned_skill_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DirectedJobProposalResult:
    proposal: DirectedJobProposal
    quality: GeneratedJobQualityAssessment
    model_name: str
    prompt_version: str
    llm_requests: int
    input_tokens: int
    output_tokens: int
    latency_ms: float
    estimated_cost_cny: float | None


@dataclass(frozen=True, slots=True)
class DirectedJobPublishResult:
    job_id: str
    job_number: str
    job_name: str
    field: str
    level: str
    status: Literal["published"]
    source_id: str
    source_name: str
    job_version_id: str
    version: int
    extraction_revision_id: str
    extraction_revision_no: int
    definition: str
    responsibilities: tuple[str, ...]
    application_scenarios: tuple[str, ...]
    skills: tuple[dict[str, Any], ...]
    direction: str
    generation_summary: str
    generated_quality: GeneratedJobQualitySummary | None
    reference_jobs: tuple[dict[str, str], ...]
    matched_topics: tuple[dict[str, Any], ...]
    web_sources: tuple[dict[str, str], ...]
    discovery_candidate_count: int
    model_name: str
    prompt_version: str
    llm_requests: int
    input_tokens: int
    output_tokens: int
    latency_ms: float
    estimated_cost_cny: float | None
    idempotent_replay: bool = False


class DirectedJobGenerator:
    """Perform one deterministic structured LLM call with semantic fail-closure."""

    def __init__(
        self,
        runtime: StructuredLLMRuntime,
        profile: LLMProfileSettings,
        capacity_limiter: LLMCapacityLimiter | None = None,
    ) -> None:
        self._runtime = runtime
        self._profile = profile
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
            MAX_OUTPUT_TOKENS,
        )

    async def propose(self, context: DirectedJobContext) -> DirectedJobProposalResult:
        allowed_skills = _allowed_skill_catalog(
            context.references,
            context.skill_candidates,
        )
        _ensure_catalog_quality_capacity(allowed_skills)
        skill_plan = _build_generation_skill_plan(context.direction, allowed_skills)
        package = _build_prompt_package(context, allowed_skills, skill_plan)

        def validate(proposal: DirectedJobProposal) -> DirectedJobProposal:
            return _validate_proposal(
                proposal,
                context=context,
                allowed_skills=allowed_skills,
                skill_plan=skill_plan,
            )

        async def invoke():
            async with asyncio.timeout(self._timeout_seconds):
                return await self._runtime.run(
                    output_type=DirectedJobProposal,
                    instructions=JOB_GENERATION_INSTRUCTIONS,
                    prompt=render_job_generation_prompt(package),
                    output_validator=validate,
                    retries=self._retries,
                    model_settings=self._model_settings,
                )

        started_at = perf_counter()
        try:
            if self._semaphore is None:
                response = await invoke()
            else:
                async with self._semaphore:
                    response = await invoke()
        except StructuredOutputError as error:
            reason = _structured_output_failure_reason(error)
            logger.warning(
                "岗位生成模型输出未通过发布校验: model={}, prompt_version={}, reason={}",
                self._profile.model,
                JOB_GENERATION_PROMPT_VERSION,
                reason,
            )
            raise JobGenerationLLMUnavailableError(
                f"岗位生成输出未通过发布校验：{reason}；未创建岗位"
            ) from error
        except Exception as error:
            logger.warning(
                "岗位生成模型调用失败: model={}, prompt_version={}, error_type={}",
                self._profile.model,
                JOB_GENERATION_PROMPT_VERSION,
                type(error).__name__,
            )
            raise JobGenerationLLMUnavailableError(
                "岗位生成 LLM 暂时不可用；未创建岗位"
            ) from error

        cost = None
        if self._profile.cost is not None:
            cost = float(
                (
                    Decimal(response.usage.input_tokens)
                    * self._profile.cost.input_per_million
                    + Decimal(response.usage.output_tokens)
                    * self._profile.cost.output_per_million
                )
                / Decimal(1_000_000)
            )
        quality = _evaluate_proposal_quality(
            response.output,
            context=context,
            allowed_skills=allowed_skills,
        )
        return DirectedJobProposalResult(
            proposal=response.output,
            quality=quality,
            model_name=response.model_name,
            prompt_version=JOB_GENERATION_PROMPT_VERSION,
            llm_requests=response.usage.requests,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            latency_ms=round((perf_counter() - started_at) * 1000, 3),
            estimated_cost_cny=round(cost, 8) if cost is not None else None,
        )


class DirectedJobGenerationService:
    """Bind user intent to real Jobs, cached trends, and one atomic publication."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        discovery: EmergingRoleDiscoveryRepository,
        jobs: JobRepository,
        job_service: JobService,
        data_source_service: DataSourceService,
        ecosystem: EcosystemTrendRepository,
        revisions: ExtractionRevisionService,
        generator: DirectedJobGenerator,
        web_search: WebSearchService,
        quality_evaluations: JobQualityEvaluationRepository,
        skill_candidates: EcosystemSkillCandidateRepository | None = None,
        job_skills: JobSkillRepository | None = None,
    ) -> None:
        self._session = session
        self._discovery = discovery
        self._jobs = jobs
        self._job_service = job_service
        self._data_source_service = data_source_service
        self._ecosystem = ecosystem
        self._revisions = revisions
        self._generator = generator
        self._web_search = web_search
        self._quality_evaluations = quality_evaluations
        self._skill_candidates = skill_candidates
        self._job_skills = job_skills

    async def generate_and_publish(
        self,
        *,
        direction: str,
        field: str | None,
        level: JobLevel | None,
        allow_web_search: bool,
        idempotency_key: str,
        request_id: str | None = None,
    ) -> DirectedJobPublishResult:
        normalized_direction = " ".join(direction.split())
        prefixed_key = f"{GENERATION_IDEMPOTENCY_PREFIX}{idempotency_key}"
        request_digest = _request_digest(
            direction=normalized_direction,
            field=field,
            level=level,
            allow_web_search=allow_web_search,
        )
        existing = await self._discovery.find_generation_replay(prefixed_key)
        if existing is not None:
            return _replay_result(
                existing,
                request_digest,
                workspace_id=get_workspace_scope(self._session),
            )

        listings = await self._discovery.list_listings()
        signals = await self._ecosystem.load_latest_signals()
        topics = _match_direction_topics(normalized_direction, signals)
        ranked = _rank_reference_listings(
            normalized_direction,
            listings,
            topics,
            field=field,
        )
        if not ranked:
            raise JobGenerationEvidenceInsufficientError(
                "岗位库中没有与目标方向匹配的已发布岗位；禁止无证据生成"
            )

        resolved_field = field or _infer_reference_field(normalized_direction, ranked)
        field_ranked = _select_reference_listings(
            normalized_direction,
            ranked,
            field=resolved_field,
        )
        reference_versions = tuple(
            item.job_version_id for item in field_ranked[: MAX_REFERENCE_JOBS * 2]
        )
        loaded_references = await self._discovery.list_generation_references(
            reference_versions
        )
        references = _prioritize_reference_skills(
            normalized_direction,
            tuple(
                reference
                for reference in loaded_references
                if reference.field == resolved_field
                and any(skill.evidence_ids for skill in reference.skills)
            )[:MAX_REFERENCE_JOBS],
        )
        if not references:
            raise JobGenerationEvidenceInsufficientError(
                "目标方向没有可核验的已发布岗位技能；禁止无证据生成"
            )
        resolved_level = level or _infer_level(normalized_direction, references)
        topics_with_evidence = await self._load_grounded_topics(topics)
        filtered_topics = tuple(topic for topic, _ in topics_with_evidence)
        topic_evidence = {
            topic.topic_id: evidence for topic, evidence in topics_with_evidence
        }
        grounded_topics_for_candidates = tuple(
            replace(
                topic,
                evidence_ids=tuple(
                    evidence.evidence_id
                    for evidence in topic_evidence[topic.topic_id]
                ),
            )
            for topic in filtered_topics
        )
        skill_candidates = _novel_ecosystem_skill_candidates(
            grounded_topics_for_candidates,
            references=references,
        )
        allowed_skill_catalog = _allowed_skill_catalog(references, skill_candidates)
        _ensure_catalog_quality_capacity(allowed_skill_catalog)
        _ensure_requested_technology_evidence(
            normalized_direction,
            listings,
            references,
            field=resolved_field,
            skill_candidates=skill_candidates,
        )
        _build_generation_skill_plan(normalized_direction, allowed_skill_catalog)

        discovery_pool = tuple(field_ranked[:MAX_REFERENCE_POOL])
        # All inputs below are immutable DTO snapshots. Release the connection
        # before CPU clustering, public search and model inference; reference
        # heads are checked again after acquiring the write lock.
        await self._session.rollback()
        discovery_result = await asyncio.to_thread(run_discovery, discovery_pool)
        web_sources: tuple[dict[str, str], ...] = ()
        if allow_web_search and not any(
            signal.robust_cross_source for signal in filtered_topics
        ):
            web_sources = await self._supplement_public_context(normalized_direction)

        context = DirectedJobContext(
            direction=normalized_direction,
            field=resolved_field,
            level=resolved_level,
            references=references,
            topics=filtered_topics,
            topic_evidence=topic_evidence,
            web_sources=web_sources,
            discovery=discovery_result,
            skill_candidates=skill_candidates,
        )
        llm_result = await self._generator.propose(context)

        try:
            await self._lock_generation_request(prefixed_key)
            existing = await self._discovery.find_generation_replay(prefixed_key)
            if existing is not None:
                return _replay_result(
                    existing,
                    request_digest,
                    workspace_id=get_workspace_scope(self._session),
                )
            current_references = await self._discovery.list_generation_references(
                tuple(item.job_version_id for item in references)
            )
            if {item.job_version_id for item in current_references} != {
                item.job_version_id for item in references
            }:
                raise JobGenerationConflictError(
                    "生成期间参考岗位版本发生变化，请重新生成"
                )
            return await self._publish(
                context=context,
                result=llm_result,
                request_digest=request_digest,
                prefixed_key=prefixed_key,
                request_id=request_id,
            )
        except BaseException:
            # The HTTP router maps domain errors to responses. Without explicit
            # rollback its successful request scope could commit a partial Job.
            await self._session.rollback()
            raise

    async def _load_grounded_topics(
        self,
        topics: tuple[TrendTopicSignal, ...],
    ) -> tuple[tuple[TrendTopicSignal, tuple[EcosystemEvidence, ...]], ...]:
        requested_ids = tuple(
            dict.fromkeys(
                evidence_id
                for topic in topics
                for evidence_id in topic.evidence_ids[:MAX_EVIDENCE_PER_TOPIC]
            )
        )
        evidence_by_id = {
            item.evidence_id: item
            for item in await self._ecosystem.get_evidence_batch(requested_ids)
        }
        grounded: list[tuple[TrendTopicSignal, tuple[EcosystemEvidence, ...]]] = []
        for topic in topics:
            evidence = tuple(
                evidence_by_id[evidence_id]
                for evidence_id in topic.evidence_ids
                if evidence_id in evidence_by_id
            )[:MAX_EVIDENCE_PER_TOPIC]
            if evidence:
                grounded.append((topic, evidence))
        return tuple(grounded)

    async def _supplement_public_context(
        self,
        direction: str,
    ) -> tuple[dict[str, str], ...]:
        try:
            async with asyncio.timeout(9):
                response = await self._web_search.search(
                    f"{direction[:180]} 技术职责 工程实践",
                    max_results=MAX_WEB_RESULTS,
                )
        except Exception as error:
            logger.warning("岗位生成公开资料补充不可用，继续使用内部证据: {}", error)
            return ()
        return tuple(
            {
                "title": item.title[:180],
                "url": item.url,
                "snippet": item.snippet[:280],
                "source": item.source,
            }
            for item in response.results[:MAX_WEB_RESULTS]
        )

    async def _lock_generation_request(self, key: str) -> None:
        workspace_id = get_workspace_scope(self._session)
        lock_key = f"{workspace_id}:{key}"
        if is_mysql(self._session):
            await acquire_transaction_locks(self._session, [lock_key])
            return
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": lock_key},
        )

    async def _ensure_generation_source(self) -> DataSourceResult:
        workspace_id = get_workspace_scope(self._session)
        lock_key = f"{workspace_id}:directed-job-generation-source"
        if is_mysql(self._session):
            await acquire_transaction_locks(self._session, [lock_key])
        else:
            await self._session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                {"key": lock_key},
            )
        return await self._data_source_service.ensure_available_in_transaction(
            CreateDataSourceCommand(
                name=GENERATION_SOURCE_NAME,
                source_type=SourceType.MANUAL,
                base_url=None,
                license=None,
                trust_level=TrustLevel.MEDIUM,
                description=GENERATION_SOURCE_DESCRIPTION,
                crawl_enabled=False,
            ),
            source_id=_generation_source_id(workspace_id),
        )

    async def _publish(
        self,
        *,
        context: DirectedJobContext,
        result: DirectedJobProposalResult,
        request_digest: str,
        prefixed_key: str,
        request_id: str | None,
    ) -> DirectedJobPublishResult:
        proposal = result.proposal
        catalog = _allowed_skill_catalog(context.references, context.skill_candidates)
        candidate_by_id = {
            item.candidate_id: item for item in context.skill_candidates
        }
        selected_candidate_ids = {
            candidate_id
            for item in proposal.skills
            for candidate_id in item.source_skill_candidate_ids
        }
        if selected_candidate_ids:
            missing_candidates = selected_candidate_ids - candidate_by_id.keys()
            if missing_candidates:
                raise JobGenerationEvidenceInsufficientError(
                    "生成结果引用了当前候选包之外的生态技能候选: "
                    + ", ".join(sorted(missing_candidates))
                )
            if self._skill_candidates is None or self._job_skills is None:
                raise JobGenerationEvidenceInsufficientError(
                    "生态技能候选无法绑定当前工作区技能目录；未创建岗位"
                )
            await self._skill_candidates.upsert(
                candidate_by_id[candidate_id]
                for candidate_id in sorted(selected_candidate_ids)
            )

        workspace_id = get_workspace_scope(self._session)
        candidate_skill_ids: dict[str, str] = {}
        if self._job_skills is not None:
            skill_proposals: list[SkillProposal] = []
            candidate_normalized_names: dict[str, str] = {}
            for proposed in proposal.skills:
                if proposed.skill_id not in candidate_by_id:
                    continue
                candidate = candidate_by_id[proposed.skill_id]
                candidate_normalized_names[proposed.skill_id] = candidate.normalized_name
                skill_proposals.append(
                    SkillProposal(
                        proposed_skill_id=_stable_generated_id(
                            "skill",
                            workspace_id,
                            candidate.normalized_name,
                        ),
                        name=candidate.name,
                        normalized_name=candidate.normalized_name,
                        category=candidate.category,
                    )
                )
            if skill_proposals:
                resolved = await self._job_skills.ensure_skills(skill_proposals)
                candidate_skill_ids.update(
                    {
                        candidate_id: resolved[normalized_name].skill_id
                        for candidate_id, normalized_name in candidate_normalized_names.items()
                    }
                )
        decisions = []
        required_skills: list[dict[str, Any]] = []
        preferred_skills: list[dict[str, Any]] = []
        for proposed in proposal.skills:
            skill_sources = catalog[proposed.skill_id]
            source_map = {version_id: skill for version_id, skill in skill_sources}
            evidence_ids = tuple(
                dict.fromkeys(
                    evidence_id
                    for version_id in proposed.source_job_version_ids
                    for evidence_id in source_map[version_id].evidence_ids
                )
            )[:8]
            ecosystem_evidence_ids = tuple(
                dict.fromkeys(
                    evidence_id
                    for candidate_id in proposed.source_skill_candidate_ids
                    for evidence_id in source_map[candidate_id].ecosystem_evidence_ids
                )
            )[:8]
            source_id = (
                proposed.source_job_version_ids[0]
                if proposed.source_job_version_ids
                else proposed.source_skill_candidate_ids[0]
            )
            source_skill = source_map[source_id]
            final_skill_id = candidate_skill_ids.get(
                proposed.skill_id,
                proposed.skill_id,
            )
            item = {
                "skill_id": final_skill_id,
                "name": source_skill.name,
                "category": source_skill.category,
                "requirement_type": proposed.requirement_type.value,
                "weight": proposed.weight,
                "confidence": proposed.confidence,
                "evidence_ids": list(evidence_ids),
                "ecosystem_evidence_ids": list(ecosystem_evidence_ids),
                "ecosystem_skill_candidate_ids": list(
                    proposed.source_skill_candidate_ids
                ),
                "source_job_version_ids": list(proposed.source_job_version_ids),
                "source_skill_candidate_ids": list(
                    proposed.source_skill_candidate_ids
                ),
                "source_topic_ids": list(proposed.source_topic_ids),
                "reason": proposed.reason,
            }
            decisions.append(item)
            target = (
                required_skills
                if proposed.requirement_type == RequirementType.REQUIRED
                else preferred_skills
            )
            target.append(
                {
                    "skill_id": final_skill_id,
                    "weight": proposed.weight,
                    "confidence": proposed.confidence,
                    "evidence_ids": list(evidence_ids),
                    "ecosystem_evidence_ids": list(ecosystem_evidence_ids),
                    "ecosystem_skill_candidate_ids": list(
                        proposed.source_skill_candidate_ids
                    ),
                }
            )

        generation_source = await self._ensure_generation_source()
        created = await self._job_service.create_draft(
            job_name=proposal.job_name,
            field=context.field,
            level=context.level,
            definition=proposal.definition,
            required_skills=required_skills,
            preferred_skills=preferred_skills,
            core_responsibilities=list(proposal.responsibilities),
            application_scenarios=list(proposal.application_scenarios),
            note="根据自然语言方向生成，来源岗位与热点见抽取修订记录。",
            confidence=proposal.overall_confidence,
        )
        detail = await self._jobs.get_by_id_with_version(created.job_id)
        if detail is None:
            raise RuntimeError("已创建岗位但无法读取初始发布版本")

        workspace_id = get_workspace_scope(self._session)
        self._session.add(
            JobSourceBinding(
                workspace_id=workspace_id,
                binding_id=_stable_generated_id(
                    "binding",
                    workspace_id,
                    generation_source.source_id,
                    created.job_id,
                ),
                job_id=created.job_id,
                source_id=generation_source.source_id,
                source_job_key=f"generated:{created.job_id}",
                external_job_id=None,
                first_discovered_at=datetime.now(UTC),
            )
        )
        await self._session.flush()

        warnings = [
            f"generation_request_digest={request_digest}",
            f"generation_direction={context.direction}",
            f"generation_model={result.model_name}",
            f"generation_prompt_version={result.prompt_version}",
            "generation_reference_versions="
            + ",".join(item.job_version_id for item in context.references),
            "generation_topics=" + ",".join(item.topic_id for item in context.topics),
            "generation_skill_candidates="
            + ",".join(sorted(selected_candidate_ids)),
            f"generation_web_sources={len(context.web_sources)}",
            f"generation_discovery_candidates={context.discovery.candidate_count}",
            f"generation_summary={proposal.generation_summary}",
            f"generation_source_id={generation_source.source_id}",
            f"generation_source_name={generation_source.name}",
        ]
        if context.web_sources:
            warnings.append(
                "公开搜索摘要仅作为背景信息，不构成岗位证据或招聘真实性证明"
            )

        payload = normalize_payload(
            {
                "title": proposal.job_name,
                "field": context.field,
                "level": context.level.value,
                "definition": {
                    "text": proposal.definition,
                    "confidence": proposal.overall_confidence,
                    "evidence_ids": [],
                },
                "responsibilities": [
                    {"text": item, "confidence": proposal.overall_confidence}
                    for item in proposal.responsibilities
                ],
                "application_scenarios": [
                    {"text": item, "confidence": proposal.overall_confidence}
                    for item in proposal.application_scenarios
                ],
                "skills": [
                    {
                        "skill_id": item["skill_id"],
                        "name": item["name"],
                        "category": item["category"],
                        "required": item["requirement_type"] == "required",
                        "weight": item["weight"],
                        "confidence": item["confidence"],
                        "evidence_ids": item["evidence_ids"],
                        "ecosystem_evidence_ids": item["ecosystem_evidence_ids"],
                        "ecosystem_skill_candidate_ids": item[
                            "ecosystem_skill_candidate_ids"
                        ],
                    }
                    for item in decisions
                ],
                "overall_confidence": proposal.overall_confidence,
                "warnings": warnings,
            }
        )
        mutation = await self._revisions.create_ai_revision(
            job_id=created.job_id,
            payload=payload,
            base_revision_id=None,
            run_id=None,
            source_revision_id=None,
            source_content_digest=None,
            job_version_id=detail.version.job_version_id,
            idempotency_key=prefixed_key,
            change_reason=(
                f"自然语言岗位生成直接发布 [{result.prompt_version}; "
                f"model={result.model_name}]: {context.direction[:500]}"
            ),
            request_id=request_id,
        )
        revision = mutation.revision or mutation.current
        if revision is None or mutation.job_version_id != detail.version.job_version_id:
            raise RuntimeError("岗位生成修订未绑定初始发布版本")

        quality_evaluation_id = f"gjqe_{uuid4().hex}"
        quality_with_basis = result.quality.model_copy(
            update={
                "generation_basis": GeneratedJobGenerationBasis(
                    direction=context.direction,
                    summary=proposal.generation_summary,
                    reference_job_names=tuple(
                        item.name for item in context.references[:4]
                    ),
                    skill_rationales=tuple(
                        GeneratedJobSkillRationale(
                            name=item["name"],
                            requirement_type=item["requirement_type"],
                            reason=item["reason"],
                        )
                        for item in decisions
                    ),
                )
            }
        )
        self._quality_evaluations.add_generated(
            GeneratedJobQualityEvaluation(
                workspace_id=workspace_id,
                evaluation_id=quality_evaluation_id,
                job_version_id=detail.version.job_version_id,
                revision_id=revision.revision_id,
                rubric_version=quality_with_basis.rubric_version,
                schema_version=quality_with_basis.schema_version,
                evaluator_version=quality_with_basis.evaluator_version,
                score_scope=quality_with_basis.score_scope,
                score_status=quality_with_basis.score_status,
                overall_score=Decimal(str(quality_with_basis.overall_score)),
                content_detail_score=Decimal(
                    str(quality_with_basis.content_detail_score)
                ),
                skill_profile_score=Decimal(
                    str(quality_with_basis.skill_profile_score)
                ),
                direction_alignment_score=Decimal(
                    str(quality_with_basis.direction_alignment_score)
                ),
                evaluation_result=quality_with_basis.model_dump(mode="json"),
            )
        )
        await self._session.flush()
        generated_quality = summarize_generated_job_quality(
            evaluation_id=quality_evaluation_id,
            assessment=quality_with_basis,
        )

        return DirectedJobPublishResult(
            job_id=created.job_id,
            job_number=created.job_number,
            job_name=proposal.job_name,
            field=context.field,
            level=context.level.value,
            status="published",
            source_id=generation_source.source_id,
            source_name=generation_source.name,
            job_version_id=detail.version.job_version_id,
            version=1,
            extraction_revision_id=revision.revision_id,
            extraction_revision_no=revision.revision_no,
            definition=proposal.definition,
            responsibilities=tuple(proposal.responsibilities),
            application_scenarios=tuple(proposal.application_scenarios),
            skills=tuple(decisions),
            direction=context.direction,
            generation_summary=proposal.generation_summary,
            generated_quality=generated_quality,
            reference_jobs=tuple(
                {
                    "job_id": item.job_id,
                    "job_version_id": item.job_version_id,
                    "name": item.name,
                    "field": item.field,
                }
                for item in context.references
            ),
            matched_topics=tuple(
                {
                    "topic_id": item.topic_id,
                    "topic_name": item.topic_name,
                    "capability_name": item.capability_name,
                    "robust_cross_source": item.robust_cross_source,
                    "evidence_count": len(context.topic_evidence[item.topic_id]),
                }
                for item in context.topics
            ),
            web_sources=context.web_sources,
            discovery_candidate_count=context.discovery.candidate_count,
            model_name=result.model_name,
            prompt_version=result.prompt_version,
            llm_requests=result.llm_requests,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            latency_ms=result.latency_ms,
            estimated_cost_cny=result.estimated_cost_cny,
        )


def _request_digest(
    *,
    direction: str,
    field: str | None,
    level: JobLevel | None,
    allow_web_search: bool,
) -> str:
    return sha256(
        json.dumps(
            {
                "direction": direction,
                "field": field,
                "level": level.value if level is not None else None,
                "allow_web_search": allow_web_search,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def _generation_source_id(workspace_id: str) -> str:
    return _stable_generated_id("src_ai_job_discovery", workspace_id)


def _stable_generated_id(prefix: str, *parts: str) -> str:
    digest = sha256("\x1f".join(parts).encode()).hexdigest()[:32]
    return f"{prefix}_{digest}"


def _warning_value(payload: dict[str, object], name: str) -> str:
    warnings = payload.get("warnings")
    if not isinstance(warnings, list):
        return ""
    return next(
        (
            warning.removeprefix(f"{name}=")
            for warning in warnings
            if isinstance(warning, str) and warning.startswith(f"{name}=")
        ),
        "",
    )


def _replay_result(
    record: GenerationReplayRecord,
    expected_digest: str,
    *,
    workspace_id: str,
) -> DirectedJobPublishResult:
    if _warning_value(record.payload, "generation_request_digest") != expected_digest:
        raise JobGenerationConflictError("Idempotency-Key 已用于另一个岗位生成请求")
    payload = normalize_payload(record.payload)
    generated_quality = None
    if (
        record.generated_quality_evaluation_id is not None
        and record.generated_quality is not None
    ):
        generated_quality = summarize_generated_job_quality(
            evaluation_id=record.generated_quality_evaluation_id,
            assessment=GeneratedJobQualityAssessment.model_validate(
                record.generated_quality
            ),
        )
    return DirectedJobPublishResult(
        job_id=record.job_id,
        job_number=record.job_number,
        job_name=payload["title"],
        field=payload["field"],
        level=payload["level"],
        status="published",
        source_id=(
            _warning_value(payload, "generation_source_id")
            or _generation_source_id(workspace_id)
        ),
        source_name=(
            _warning_value(payload, "generation_source_name")
            or GENERATION_SOURCE_NAME
        ),
        job_version_id=record.job_version_id,
        version=1,
        extraction_revision_id=record.revision_id,
        extraction_revision_no=record.revision_no,
        definition=payload["definition"]["text"],
        responsibilities=tuple(item["text"] for item in payload["responsibilities"]),
        application_scenarios=tuple(
            item["text"] for item in payload["application_scenarios"]
        ),
        skills=tuple(
            {
                "skill_id": item["skill_id"],
                "name": item["name"],
                "category": item.get("category") or "domain_knowledge",
                "requirement_type": "required" if item["required"] else "preferred",
                "weight": item["weight"],
                "confidence": item["confidence"],
                "evidence_ids": item.get("evidence_ids", []),
                "ecosystem_evidence_ids": item.get("ecosystem_evidence_ids", []),
                "source_job_version_ids": item.get("source_job_version_ids", []),
                "source_skill_candidate_ids": item.get(
                    "ecosystem_skill_candidate_ids", []
                ),
                "source_topic_ids": [],
                "reason": "幂等重放已发布岗位",
            }
            for item in payload["skills"]
        ),
        direction=_warning_value(payload, "generation_direction"),
        generation_summary=_warning_value(payload, "generation_summary"),
        generated_quality=generated_quality,
        reference_jobs=(),
        matched_topics=(),
        web_sources=(),
        discovery_candidate_count=int(
            _warning_value(payload, "generation_discovery_candidates") or "0"
        ),
        model_name=_warning_value(payload, "generation_model"),
        prompt_version=_warning_value(payload, "generation_prompt_version"),
        llm_requests=0,
        input_tokens=0,
        output_tokens=0,
        latency_ms=0,
        estimated_cost_cny=0,
        idempotent_replay=True,
    )


def _allowed_skill_catalog(
    references: tuple[GenerationReferenceJob, ...],
    candidates: tuple[EcosystemSkillCandidateRecord, ...] = (),
) -> dict[
    str,
    tuple[
        tuple[str, GenerationReferenceSkill | EcosystemSkillCandidateRecord], ...
    ],
]:
    selected_ids: dict[str, None] = {}
    for position in range(MAX_SKILLS_PER_REFERENCE):
        for reference in references:
            if position >= len(reference.skills):
                continue
            skill = reference.skills[position]
            if skill.evidence_ids and _is_atomic_generation_skill_name(skill.name):
                selected_ids.setdefault(skill.skill_id, None)
            if len(selected_ids) >= MAX_ALLOWED_SKILLS:
                break
        if len(selected_ids) >= MAX_ALLOWED_SKILLS:
            break

    grouped: dict[
        str,
        list[tuple[str, GenerationReferenceSkill | EcosystemSkillCandidateRecord]],
    ] = {
        skill_id: [] for skill_id in selected_ids
    }
    skill_ids_by_name = {
        _normalize(skill.name): skill.skill_id
        for reference in references
        for skill in reference.skills[:MAX_SKILLS_PER_REFERENCE]
        if skill.skill_id in selected_ids
    }
    for reference in references:
        for skill in reference.skills[:MAX_SKILLS_PER_REFERENCE]:
            if (
                skill.skill_id in selected_ids
                and skill.evidence_ids
                and _is_atomic_generation_skill_name(skill.name)
            ):
                grouped[skill.skill_id].append((reference.job_version_id, skill))
    for candidate in candidates:
        if (
            candidate.status != "verified"
            or not candidate.evidence_ids
            # 生态候选与岗位库技能过同一道原子技能名门禁：复合名（"A/B/C 等"）
            # 不能作为可生成的正式技能进入目录，更不能被发布进技能库。
            or not _is_atomic_generation_skill_name(candidate.name)
        ):
            continue
        skill_id = skill_ids_by_name.get(candidate.normalized_name)
        if skill_id is None:
            if len(grouped) >= MAX_ALLOWED_SKILLS:
                continue
            skill_id = candidate.candidate_id
            grouped.setdefault(skill_id, [])
        grouped[skill_id].append((candidate.candidate_id, candidate))
    return {skill_id: tuple(values) for skill_id, values in grouped.items()}


def _novel_ecosystem_skill_candidates(
    topics: tuple[TrendTopicSignal, ...],
    *,
    references: tuple[GenerationReferenceJob, ...],
) -> tuple[EcosystemSkillCandidateRecord, ...]:
    """Keep verified ecosystem capabilities for the formal-skill catalog.

    Whether a candidate is *new* is decided by the catalog: an exact
    normalized-name match is merged into the existing canonical skill, while
    every other verified candidate remains eligible as a new skill.  Do not
    use token overlap here—shared words such as ``LLM`` or ``Agent`` are not
    evidence that a newly named capability is already represented by an old
    JD.

    Candidate names pass the same atomic-skill-name gate as catalog skills:
    a compound label such as ``Agent框架(LangChain/LangGraph 等)`` is rejected
    here exactly as it is for a JobVersion skill, so it can neither ground a
    generated skill nor be published into the workspace catalog.
    """

    candidates = build_ecosystem_skill_candidates(topics)
    return tuple(
        candidate
        for candidate in candidates
        if candidate.status == "verified"
        and _is_atomic_generation_skill_name(candidate.name)
    )


def _ensure_catalog_quality_capacity(
    catalog: dict[
        str,
        tuple[
            tuple[str, GenerationReferenceSkill | EcosystemSkillCandidateRecord], ...
        ],
    ],
) -> None:
    if len(catalog) < MIN_GENERATED_SKILLS:
        raise JobGenerationEvidenceInsufficientError(
            "目标方向缺少至少八项可核验的原子技能；请先拆分复合技能并完成技能治理"
        )
    categories = {sources[0][1].category for sources in catalog.values()}
    if len(categories) < 3:
        raise JobGenerationEvidenceInsufficientError(
            "目标方向的原子技能不足三个技能类别，无法形成完整岗位画像"
        )


def _build_prompt_package(
    context: DirectedJobContext,
    catalog: dict[
        str,
        tuple[
            tuple[str, GenerationReferenceSkill | EcosystemSkillCandidateRecord], ...
        ],
    ],
    skill_plan: _GenerationSkillPlan,
) -> dict[str, Any]:
    direction_aligned_skill_ids = skill_plan.direction_aligned_skill_ids
    return {
        "user_direction": context.direction,
        "required_technology_terms": sorted(
            _explicit_technology_terms(context.direction)
            & _technology_terms(" ".join(item[0][1].name for item in catalog.values()))
        ),
        "target_identity": {"field": context.field, "level": context.level.value},
        "reference_jobs": [
            {
                "job_version_id": item.job_version_id,
                "name": item.name,
                "definition": item.definition[:220],
                "responsibilities": [
                    responsibility[:160] for responsibility in item.responsibilities[:2]
                ],
                "application_scenarios": [
                    scenario[:160] for scenario in item.application_scenarios[:1]
                ],
                "skills": [
                    {
                        "skill_id": skill.skill_id,
                        "name": skill.name,
                        "category": skill.category,
                        "requirement_type": skill.requirement_type,
                    }
                    for skill in item.skills[:MAX_SKILLS_PER_REFERENCE]
                    if skill.skill_id in catalog
                ],
            }
            for item in context.references
        ],
        "allowed_skills": [
            {
                "skill_id": skill_id,
                "name": values[0][1].name,
                "category": values[0][1].category,
                "source_job_version_ids": [
                    source_id
                    for source_id, source in values
                    if isinstance(source, GenerationReferenceSkill)
                ],
                "source_skill_candidate_ids": [
                    source_id
                    for source_id, source in values
                    if isinstance(source, EcosystemSkillCandidateRecord)
                ],
                "ecosystem_evidence_ids": sorted(
                    {
                        evidence_id
                        for _, source in values
                        if isinstance(source, EcosystemSkillCandidateRecord)
                        for evidence_id in source.ecosystem_evidence_ids
                    }
                ),
                "source_topic_ids": sorted(
                    {
                        topic_id
                        for _, source in values
                        if isinstance(source, EcosystemSkillCandidateRecord)
                        for topic_id in source.topic_ids
                    }
                ),
                "verification_metrics": _candidate_verification_metrics(values),
                "source_types": sorted(
                    {
                        "job_version_evidence"
                        if isinstance(source, GenerationReferenceSkill)
                        else "verified_ecosystem_skill_candidate"
                        for _, source in values
                    }
                ),
                "direction_aligned": skill_id in direction_aligned_skill_ids,
            }
            for skill_id, values in catalog.items()
        ],
        "publication_quality_gate": {
            "target_skill_count": skill_plan.target_skill_count,
            "feasible_skill_counts": list(skill_plan.feasible_skill_counts),
            "minimum_direction_alignment_score": (
                MIN_GENERATED_JOB_DIRECTION_ALIGNMENT_SCORE
            ),
            "target_direction_term_coverage": (
                TARGET_GENERATED_JOB_DIRECTION_TERM_COVERAGE
            ),
            "direction_alignment_anchors": sorted(
                generated_job_direction_anchors(context.direction)
            ),
            "minimum_direction_aligned_skill_ratio": (
                MIN_GENERATED_JOB_DIRECTION_ALIGNED_SKILL_RATIO
            ),
            "minimum_direction_aligned_skill_counts": {
                str(skill_count): _minimum_direction_aligned_skill_count(skill_count)
                for skill_count in range(MIN_GENERATED_SKILLS, 15)
            },
            "direction_aligned_allowed_skill_ids": list(direction_aligned_skill_ids),
        },
        "direction_relevant_topics": [
            {
                "topic_id": topic.topic_id,
                "topic_name": topic.topic_name,
                "capability_name": topic.capability_name,
                "description": topic.description[:180],
                "aliases": list(topic.aliases[:3]),
                "concepts": list(topic.concepts[:3]),
                "use_cases": list(topic.use_cases[:2]),
                "lifecycle_state": topic.lifecycle_state,
                "robust_cross_source": topic.robust_cross_source,
                "ecosystem_evidence": [
                    {
                        "source_type": evidence.source_type,
                        "title": evidence.title[:120],
                        "raw_text": evidence.raw_text[:200],
                        "url": evidence.url,
                    }
                    for evidence in context.topic_evidence[topic.topic_id]
                ],
            }
            for topic in context.topics
        ],
        "existing_discovery_candidates": [
            {
                "name": candidate.name,
                "summary": candidate.summary[:140],
                "coherence": round(candidate.coherence, 4),
                "skills": [skill.name for skill in candidate.skills[:4]],
            }
            for candidate in context.discovery.candidates[:1]
        ],
        "unverified_public_search_metadata": list(context.web_sources),
    }


def _candidate_verification_metrics(
    values: tuple[tuple[str, AllowedSkillSource], ...],
) -> dict[str, Any] | None:
    candidate = next(
        (
            source
            for _, source in values
            if isinstance(source, EcosystemSkillCandidateRecord)
        ),
        None,
    )
    if candidate is None:
        return None
    return {
        "confidence": candidate.confidence,
        "independent_event_count": candidate.independent_event_count,
        "source_count": candidate.source_count,
        "source_role_count": candidate.source_role_count,
        "entity_count": candidate.entity_count,
        "practice_source_count": candidate.practice_source_count,
        "lifecycle_state": candidate.lifecycle_state,
    }


def _validate_proposal(
    proposal: DirectedJobProposal,
    *,
    context: DirectedJobContext,
    allowed_skills: dict[
        str,
        tuple[
            tuple[str, GenerationReferenceSkill | EcosystemSkillCandidateRecord], ...
        ],
    ],
    skill_plan: _GenerationSkillPlan,
) -> DirectedJobProposal:
    if proposal.field != context.field or proposal.level != context.level:
        raise StructuredOutputRetry("field 和 level 必须严格匹配 target_identity")
    if len(proposal.skills) != skill_plan.target_skill_count:
        raise StructuredOutputRetry(
            f"skills 必须严格选择 {skill_plan.target_skill_count} 项，"
            f"当前为 {len(proposal.skills)} 项"
        )
    _validate_generated_job_name(proposal.job_name)
    if _normalize(proposal.job_name) in {
        _normalize(item.name) for item in context.references
    }:
        raise StructuredOutputRetry("新岗位名称不得重复参考岗位")
    if not generated_job_text_is_direction_aligned(
        direction=context.direction,
        text=proposal.job_name,
    ):
        raise StructuredOutputRetry("新岗位名称必须直接体现用户描述的目标方向")
    topic_ids = {item.topic_id for item in context.topics}
    for skill in proposal.skills:
        sources = allowed_skills.get(skill.skill_id)
        if not sources:
            raise StructuredOutputRetry(f"技能 {skill.name!r} 不在真实技能白名单中")
        expected_name = sources[0][1].name
        if skill.name != expected_name:
            raise StructuredOutputRetry(
                f"技能 {skill.skill_id!r} 的名称必须逐字等于 {expected_name!r}"
            )
        supported_versions = {
            source_id
            for source_id, source in sources
            if isinstance(source, GenerationReferenceSkill)
        }
        if not set(skill.source_job_version_ids).issubset(supported_versions):
            raise StructuredOutputRetry(
                f"技能 {skill.name!r} 引用了不含该技能的岗位版本"
            )
        supported_candidates = {
            source_id
            for source_id, source in sources
            if isinstance(source, EcosystemSkillCandidateRecord)
        }
        if not set(skill.source_skill_candidate_ids).issubset(
            supported_candidates
        ):
            raise StructuredOutputRetry(
                f"技能 {skill.name!r} 引用了不在允许候选包中的生态技能候选"
            )
        if not set(skill.source_topic_ids).issubset(topic_ids):
            raise StructuredOutputRetry(f"技能 {skill.name!r} 引用了不存在的热点主题")
        for candidate_id in skill.source_skill_candidate_ids:
            candidate = next(
                source
                for source_id, source in sources
                if source_id == candidate_id
            )
            if not set(skill.source_topic_ids).intersection(candidate.topic_ids):
                raise StructuredOutputRetry(
                    f"技能 {skill.name!r} 的生态候选必须绑定其真实主题来源"
                )

    selected_skills = {skill.skill_id for skill in proposal.skills}
    if not selected_skills.intersection(skill_plan.direction_aligned_skill_ids):
        raise StructuredOutputRetry("生成岗位至少需要一项直接对应目标方向的真实技能")

    explicit_technologies = _explicit_technology_terms(context.direction)
    available_technologies = _technology_terms(
        " ".join(sources[0][1].name for sources in allowed_skills.values())
    )
    selected_technologies = _technology_terms(
        " ".join(skill.name for skill in proposal.skills)
    )
    missing_technologies = (
        explicit_technologies.intersection(available_technologies)
        - selected_technologies
    )
    if missing_technologies:
        raise StructuredOutputRetry(
            "生成岗位遗漏用户明确要求且真实岗位已支持的技术: "
            + ", ".join(sorted(missing_technologies))
        )
    assessment = _evaluate_proposal_quality(
        proposal,
        context=context,
        allowed_skills=allowed_skills,
    )
    quality_failures = generated_job_quality_gate_failures(assessment)
    if quality_failures:
        alignment_guidance = _direction_alignment_repair_guidance(
            proposal,
            direction=context.direction,
            allowed_skills=allowed_skills,
        )
        raise StructuredOutputRetry(
            "生成岗位未达到发布质量门槛："
            + "；".join(quality_failures)
            + (f"；{alignment_guidance}" if alignment_guidance else "")
        )
    return proposal


def _direction_aligned_skill_ids(
    direction: str,
    catalog: AllowedSkillCatalog,
) -> tuple[str, ...]:
    return tuple(
        skill_id
        for skill_id, sources in catalog.items()
        if generated_job_skill_is_direction_aligned(
            direction=direction,
            skill_name=sources[0][1].name,
        )
    )


def _build_generation_skill_plan(
    direction: str,
    catalog: AllowedSkillCatalog,
) -> _GenerationSkillPlan:
    aligned_ids = _direction_aligned_skill_ids(direction, catalog)
    feasible_counts = tuple(
        skill_count
        for skill_count in range(
            MIN_GENERATED_SKILLS,
            min(14, len(catalog)) + 1,
        )
        if _minimum_direction_aligned_skill_count(skill_count) <= len(aligned_ids)
    )
    if not feasible_counts:
        minimum_count = _minimum_direction_aligned_skill_count(MIN_GENERATED_SKILLS)
        raise JobGenerationEvidenceInsufficientError(
            f"目标方向只有 {len(aligned_ids)} 项可核验的方向相关原子技能，"
            f"发布至少需要 {minimum_count} 项；请先补充或治理真实技能证据"
        )
    target_count = min(
        feasible_counts,
        key=lambda skill_count: (abs(skill_count - 10), -skill_count),
    )
    return _GenerationSkillPlan(
        target_skill_count=target_count,
        feasible_skill_counts=feasible_counts,
        direction_aligned_skill_ids=aligned_ids,
    )


def _minimum_direction_aligned_skill_count(skill_count: int) -> int:
    return ceil(skill_count * MIN_GENERATED_JOB_DIRECTION_ALIGNED_SKILL_RATIO)


def _direction_alignment_repair_guidance(
    proposal: DirectedJobProposal,
    *,
    direction: str,
    allowed_skills: AllowedSkillCatalog,
) -> str | None:
    aligned_ids = _direction_aligned_skill_ids(direction, allowed_skills)
    selected_ids = {skill.skill_id for skill in proposal.skills}
    selected_aligned_ids = selected_ids.intersection(aligned_ids)
    minimum_count = _minimum_direction_aligned_skill_count(len(proposal.skills))
    if len(selected_aligned_ids) >= minimum_count:
        return None
    candidates = [
        f"{skill_id}({allowed_skills[skill_id][0][1].name})"
        for skill_id in aligned_ids
        if skill_id not in selected_ids
    ][:12]
    if not candidates:
        reducible_counts = tuple(
            skill_count
            for skill_count in range(MIN_GENERATED_SKILLS, len(proposal.skills))
            if _minimum_direction_aligned_skill_count(skill_count)
            <= len(selected_aligned_ids)
        )
        if reducible_counts:
            target_count = max(reducible_counts)
            return (
                f"当前 {len(proposal.skills)} 项技能中只有 "
                f"{len(selected_aligned_ids)} 项直接对应用户方向，且方向候选已全部选中；"
                f"请删除 {len(proposal.skills) - target_count} 项非方向技能，"
                f"将 skills 调整为 {target_count} 项"
            )
        return (
            f"当前真实技能池只有 {len(aligned_ids)} 项方向相关技能，"
            "无法满足最低发布比例；请先补充或治理真实技能证据"
        )
    candidate_text = "、".join(candidates)
    return (
        f"当前 {len(proposal.skills)} 项技能中只有 {len(selected_aligned_ids)} 项直接对应"
        f"用户方向，至少需要 {minimum_count} 项；请从 direction_aligned=true 的真实技能"
        f"中增选或替换，候选：{candidate_text}"
    )


def _structured_output_failure_reason(error: StructuredOutputError) -> str:
    cause = error.__cause__
    if isinstance(cause, StructuredOutputRetry):
        return " ".join(str(cause).split())[:800]
    return "结构化内容不符合岗位生成契约"


def _validate_generated_job_name(job_name: str) -> None:
    normalized = "".join(job_name.split())
    if any(phrase in normalized for phrase in _WEAK_JOB_NAME_PHRASES):
        raise StructuredOutputRetry(
            "岗位名必须是稳定、简洁的职业身份，不能使用垂类、落地或工作流交付等过程性表述"
        )
    chinese_count = len(re.findall(r"[\u4e00-\u9fff]", normalized))
    if chinese_count and re.search(r"(?i)agent", normalized):
        raise StructuredOutputRetry(
            "中文岗位名不得夹用泛化 Agent，请根据职责使用“智能体”等准确中文职业名称"
        )
    if chinese_count >= max(len(normalized) // 2, 1) and len(normalized) > 22:
        raise StructuredOutputRetry("中文岗位名应保持在 22 个字符以内")
    if _PARENTHETICAL_ENUMERATION.search(normalized):
        raise StructuredOutputRetry("岗位名不能枚举工具、框架或职责清单")
    if not normalized.endswith(_JOB_NAME_SUFFIXES) and not normalized.casefold().endswith(
        ("engineer", "architect", "scientist", "designer", "researcher", "analyst")
    ):
        raise StructuredOutputRetry("岗位名必须以明确、稳定的职业身份结尾")


def _evaluate_proposal_quality(
    proposal: DirectedJobProposal,
    *,
    context: DirectedJobContext,
    allowed_skills: AllowedSkillCatalog,
) -> GeneratedJobQualityAssessment:
    quality_skills = tuple(
        GeneratedJobQualitySkillInput(
            name=skill.name,
            category=allowed_skills[skill.skill_id][0][1].category,
            requirement_type=skill.requirement_type.value,
        )
        for skill in proposal.skills
    )
    return evaluate_generated_job_quality(
        direction=context.direction,
        job_name=proposal.job_name,
        definition=proposal.definition,
        responsibilities=proposal.responsibilities,
        application_scenarios=proposal.application_scenarios,
        skills=quality_skills,
    )


def _is_atomic_generation_skill_name(name: str) -> bool:
    """Reject skill labels that bundle a taxonomy node with a tool list."""

    normalized = " ".join(name.casefold().split())
    if "等" in normalized or _PARENTHETICAL_ENUMERATION.search(normalized):
        return False
    without_conventional_slashes = _CONVENTIONAL_SLASH_TERMS.sub(
        "", normalized
    )
    return not any(
        separator in without_conventional_slashes
        for separator in ("/", "、", "，", ",", "|")
    )


def _technology_terms(value: str) -> frozenset[str]:
    tokens: set[str] = set()
    for match in _LATIN_TOKEN.finditer(_normalize(value)):
        token = match.group(0)
        tokens.add(token)
        tokens.update(part for part in re.split(r"[./-]", token) if len(part) >= 2)
    return frozenset(tokens)


def _explicit_technology_terms(direction: str) -> frozenset[str]:
    return generated_job_direction_technology_terms(direction)


def _intent_concepts(value: str) -> frozenset[str]:
    return generated_job_direction_concepts(value)


def _meaningful_terms(values: Iterable[str]) -> frozenset[str]:
    return frozenset(
        value
        for value in values
        if value not in _WEAK_TOPIC_TERMS
        and not (len(value) <= 3 and value.endswith("平台"))
    )


def _prioritize_reference_skills(
    direction: str,
    references: tuple[GenerationReferenceJob, ...],
) -> tuple[GenerationReferenceJob, ...]:
    requested = _explicit_technology_terms(direction)
    direction_terms = _meaningful_terms(_direction_terms(direction))
    direction_concepts = _intent_concepts(direction)
    shared = Counter(
        skill.skill_id
        for reference in references
        for skill in reference.skills
        if skill.evidence_ids
    )

    def score(skill: GenerationReferenceSkill) -> tuple[float, str]:
        if not _is_atomic_generation_skill_name(skill.name):
            return (float("inf"), _normalize(skill.name))
        skill_technologies = _technology_terms(skill.name)
        skill_terms = _meaningful_terms(_direction_terms(skill.name))
        overlap = direction_terms & skill_terms
        concepts = direction_concepts & _intent_concepts(skill.name)
        value = (
            30 * len(requested & skill_technologies)
            + 3 * len(overlap)
            + 5 * len(concepts)
            + 2 * min(len(skill.evidence_ids), 2)
            + 0.7 * shared[skill.skill_id]
            + (0.5 if skill.requirement_type == "required" else 0)
            + skill.weight
        )
        if skill.category in {"interpersonal", "language_communication"}:
            value -= 2
        return (-value, _normalize(skill.name))

    return tuple(
        replace(reference, skills=tuple(sorted(reference.skills, key=score)))
        for reference in references
    )


def _infer_reference_field(
    direction: str,
    ranked: tuple[JobListing, ...],
) -> str:
    if not ranked:
        raise JobGenerationEvidenceInsufficientError("不存在可推断所属领域的真实岗位")
    requested = _explicit_technology_terms(direction)
    if not requested:
        return ranked[0].field

    direction_concepts = _intent_concepts(direction)
    grouped: dict[str, list[tuple[int, JobListing]]] = {}
    for position, listing in enumerate(ranked[:MAX_REFERENCE_POOL]):
        grouped.setdefault(listing.field, []).append((position, listing))

    def score(
        item: tuple[str, list[tuple[int, JobListing]]],
    ) -> tuple[int, float, int]:
        _, listings = item
        technology_coverage: set[str] = set()
        confidence = 0.0
        for position, listing in listings[:MAX_REFERENCE_JOBS]:
            skill_text = " ".join(skill.name for skill in listing.skills)
            matched = requested & _technology_terms(skill_text)
            technology_coverage.update(matched)
            concepts = direction_concepts & _intent_concepts(
                f"{listing.name} {skill_text}"
            )
            confidence += (3 * len(matched) + len(concepts) + 1) / (position + 1)
        return len(technology_coverage), confidence, -listings[0][0]

    return max(grouped.items(), key=score)[0]


def _select_reference_listings(
    direction: str,
    ranked: tuple[JobListing, ...],
    *,
    field: str,
) -> tuple[JobListing, ...]:
    candidates = [listing for listing in ranked if listing.field == field]
    if not candidates:
        return ()
    requested = _explicit_technology_terms(direction)
    concepts = _intent_concepts(direction)
    selected: list[JobListing] = []
    pending = list(enumerate(candidates[:MAX_REFERENCE_POOL]))
    covered_technologies: set[str] = set()
    covered_concepts: set[str] = set()
    while pending and len(selected) < MAX_REFERENCE_JOBS * 2:

        def score(item: tuple[int, JobListing]) -> tuple[float, int]:
            position, listing = item
            skill_text = " ".join(skill.name for skill in listing.skills)
            technologies = requested & _technology_terms(skill_text)
            identity_concepts = concepts & _intent_concepts(
                f"{listing.name} {skill_text}"
            )
            value = (
                18 * len(technologies - covered_technologies)
                + 7 * len(identity_concepts - covered_concepts)
                + max(12 - position, 0)
            )
            return value, -position

        position, listing = max(pending, key=score)
        pending.remove((position, listing))
        selected.append(listing)
        skill_text = " ".join(skill.name for skill in listing.skills)
        covered_technologies.update(requested & _technology_terms(skill_text))
        covered_concepts.update(
            concepts & _intent_concepts(f"{listing.name} {skill_text}")
        )
    selected_ids = {item.job_id for item in selected}
    return tuple(selected) + tuple(
        listing for listing in candidates if listing.job_id not in selected_ids
    )


def _ensure_requested_technology_evidence(
    direction: str,
    listings: tuple[JobListing, ...],
    references: tuple[GenerationReferenceJob, ...],
    *,
    field: str,
    skill_candidates: tuple[EcosystemSkillCandidateRecord, ...] = (),
) -> None:
    requested = _explicit_technology_terms(direction)
    if not requested:
        return
    all_skill_names = tuple(
        skill.name for listing in listings for skill in listing.skills
    )
    atomic_skill_names = tuple(
        name for name in all_skill_names if _is_atomic_generation_skill_name(name)
    )
    verified_candidate_names = tuple(
        candidate.name
        for candidate in skill_candidates
        if candidate.status == "verified"
        and candidate.evidence_ids
        and _is_atomic_generation_skill_name(candidate.name)
    )
    mentioned_anywhere = requested & _technology_terms(
        " ".join((*all_skill_names, *verified_candidate_names))
    )
    globally_supported = requested & _technology_terms(
        " ".join((*atomic_skill_names, *verified_candidate_names))
    )
    composite_only = mentioned_anywhere - globally_supported
    if composite_only:
        raise JobGenerationEvidenceInsufficientError(
            "以下技术仅存在于不可用于生成的复合技能中，请先拆分为原子技能: "
            + ", ".join(sorted(composite_only))
        )
    unsupported = requested - globally_supported
    if unsupported:
        raise JobGenerationEvidenceInsufficientError(
            "岗位库或已验证生态技能候选缺少用户明确要求的原子技能证据: "
            + ", ".join(sorted(unsupported))
        )
    selected = _technology_terms(
        " ".join(
            values[0][1].name
            for values in _allowed_skill_catalog(references, skill_candidates).values()
        )
    )
    missing = globally_supported - selected
    if missing:
        raise JobGenerationEvidenceInsufficientError(
            f"领域 {field} 缺少用户明确要求的真实技能证据: "
            + ", ".join(sorted(missing))
        )


def _direction_terms(value: str) -> frozenset[str]:
    lowered = _normalize(value)
    tokens = {match.group(0) for match in _LATIN_TOKEN.finditer(lowered)}
    for match in _CHINESE_RUN.finditer(lowered):
        text_value = match.group(0)
        tokens.update(
            text_value[index : index + length]
            for length in (2, 3)
            for index in range(max(len(text_value) - length + 1, 0))
        )
    return frozenset(item for item in tokens if item not in _GENERIC_TERMS)


def _match_direction_topics(
    direction: str,
    signals: tuple[TrendTopicSignal, ...],
) -> tuple[TrendTopicSignal, ...]:
    direction_terms = _direction_terms(direction)
    seed_aliases = {item.topic_id: item.aliases for item in TOPIC_DEFINITIONS}
    ranked: list[tuple[float, TrendTopicSignal]] = []
    for signal in signals:
        if not signal.evidence_ids or signal.lifecycle_state in {
            "declining",
            "dormant",
            "obsolete",
        }:
            continue
        identity = " ".join(
            (
                signal.topic_name,
                signal.capability_name,
                signal.canonical_name,
                signal.description,
                *signal.aliases,
                *signal.concepts,
                *signal.use_cases,
                *signal.entities,
                *seed_aliases.get(signal.topic_id, ()),
            )
        )
        matches = _meaningful_terms(direction_terms & _direction_terms(identity))
        if not matches:
            continue
        specificity = sum(2.0 if len(item) >= 3 else 1.0 for item in matches)
        robustness = 1.4 if signal.robust_cross_source else 0.7
        ranked.append((specificity * robustness + signal.confidence, signal))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return tuple(signal for _, signal in ranked[:MAX_RELEVANT_TOPICS])


def _rank_reference_listings(
    direction: str,
    listings: tuple[JobListing, ...],
    topics: tuple[TrendTopicSignal, ...],
    *,
    field: str | None,
) -> tuple[JobListing, ...]:
    direction_terms = _direction_terms(direction)
    requested_technologies = _explicit_technology_terms(direction)
    direction_concepts = _intent_concepts(direction)
    topic_terms = _direction_terms(
        " ".join(
            f"{topic.topic_name} {topic.capability_name} "
            f"{' '.join(topic.aliases[:4])} {' '.join(topic.concepts[:4])}"
            for topic in topics
        )
    )
    scored: list[tuple[float, JobListing]] = []
    for listing in listings:
        if field is not None and listing.field != field:
            continue
        title_terms = _direction_terms(listing.name)
        skill_terms = _direction_terms(" ".join(item.name for item in listing.skills))
        direct_title = direction_terms & title_terms
        direct_skills = direction_terms & skill_terms
        meaningful_title = _meaningful_terms(direct_title)
        meaningful_skills = _meaningful_terms(direct_skills)
        supported_technologies = requested_technologies & _technology_terms(
            " ".join(item.name for item in listing.skills)
        )
        contextual = _meaningful_terms(topic_terms & (title_terms | skill_terms))
        if (
            not meaningful_title
            and not meaningful_skills
            and not (len(contextual) >= 2 and topics)
        ):
            continue
        if (
            not meaningful_title
            and not supported_technologies
            and len(meaningful_skills) == 1
            and all(len(value) == 2 for value in meaningful_skills)
            and not contextual
        ):
            continue
        title_concepts = direction_concepts & _intent_concepts(listing.name)
        skill_concepts = direction_concepts & _intent_concepts(
            " ".join(item.name for item in listing.skills)
        )
        score = (
            4 * len(meaningful_title)
            + 2.2 * len(meaningful_skills)
            + 8 * len(supported_technologies)
            + 10 * len(title_concepts)
            + 3 * len(skill_concepts)
            + 0.55 * len(contextual)
            + min(len(listing.skills), 12) * 0.03
        )
        scored.append((score, listing))
    scored.sort(key=lambda item: item[0], reverse=True)
    seen_jobs: set[str] = set()
    ranked: list[JobListing] = []
    for _, listing in scored:
        if listing.job_id not in seen_jobs:
            seen_jobs.add(listing.job_id)
            ranked.append(listing)
    return tuple(ranked)


def _infer_level(
    direction: str, references: tuple[GenerationReferenceJob, ...]
) -> JobLevel:
    lowered = _normalize(direction)
    for words, level in (
        (("专家", "架构师", "principal", "expert"), JobLevel.EXPERT),
        (("资深", "高级", "senior"), JobLevel.SENIOR),
        (("实习", "intern"), JobLevel.INTERN),
        (("初级", "junior"), JobLevel.JUNIOR),
    ):
        if any(word in lowered for word in words):
            return level
    counts = Counter(item.level for item in references)
    most_common = counts.most_common(1)
    if most_common:
        try:
            return JobLevel(most_common[0][0])
        except ValueError:
            pass
    return JobLevel.INTERMEDIATE


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _duplicates(values: Iterable[str]) -> bool:
    items = [_normalize(item) for item in values]
    return len(items) != len(set(items))


__all__ = [
    "DirectedJobContext",
    "DirectedJobGenerationService",
    "DirectedJobGenerator",
    "DirectedJobProposal",
    "DirectedJobProposalResult",
    "DirectedJobPublishResult",
    "GeneratedSkillProposal",
    "JobGenerationConflictError",
    "JobGenerationEvidenceInsufficientError",
    "JobGenerationLLMUnavailableError",
]
