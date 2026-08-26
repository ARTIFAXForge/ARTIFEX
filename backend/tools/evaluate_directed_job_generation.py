"""Evaluate directed Job generation on real Jobs without leaving database writes.

The target must be a local, non-production PostgreSQL database whose name
contains ``test``. Every case runs inside an outer rollback-only transaction.

Example from ``backend/``::

    ARTIFEX_POSTGRES_HOST='' ARTIFEX_POSTGRES_USER=zyw \
    ARTIFEX_POSTGRES_PASSWORD=unused \
    ARTIFEX_POSTGRES_DB=artifex_directed_job_quality_test_20260826 \
    uv run python tools/evaluate_directed_job_generation.py \
      --case gpu_inference --case missing_evidence --judge \
      --output /tmp/artifex-directed-job-evaluation.json
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
import json
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.reasoning import ReasoningEffort
from artifex.core.settings import Settings
from artifex.discovery.job_generator import (
    MAX_REFERENCE_JOBS,
    DirectedJobGenerationService,
    DirectedJobGenerator,
    JobGenerationEvidenceInsufficientError,
    _allowed_skill_catalog,
    _ensure_requested_technology_evidence,
    _infer_reference_field,
    _match_direction_topics,
    _prioritize_reference_skills,
    _rank_reference_listings,
    _select_reference_listings,
)
from artifex.ingestion.data_source_service import DataSourceService
from artifex.llm import build_llm_model_settings, create_llm_runtime, detect_llm_backend
from artifex.models.enums import JobLevel
from artifex.models.job import Job, JobSkillEvidence, JobVersionSkill
from artifex.ontology.extraction_revision import ExtractionRevisionService
from artifex.ontology.job_service import JobService
from artifex.storage.postgres import create_postgres_engine
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.data_sources import DataSourceRepository
from artifex.storage.postgres.discovery import EmergingRoleDiscoveryRepository
from artifex.storage.postgres.ecosystem_trends import EcosystemTrendRepository
from artifex.storage.postgres.extractions import ExtractionRepository
from artifex.storage.postgres.jobs import JobRepository
from artifex.storage.postgres.job_quality import JobQualityEvaluationRepository
from artifex.storage.postgres.outbox import OutboxRepository
from artifex.storage.postgres.source_discovery import SourceDiscoveryRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


@dataclass(frozen=True, slots=True)
class EvaluationCase:
    case_id: str
    direction: str
    expected_field: str | None = None
    field: str | None = None
    required_skill_terms: tuple[str, ...] = ()
    preferred_reference_terms: tuple[str, ...] = ()
    forbidden_topic_ids: tuple[str, ...] = ()
    should_reject: bool = False


EVALUATION_CASES: tuple[EvaluationCase, ...] = (
    EvaluationCase(
        case_id="agent_rag",
        direction=(
            "生成面向企业知识库 RAG 检索、LangGraph 多智能体 Agent 编排"
            "与 MCP 工具接入的高级岗位"
        ),
        expected_field="artificial_intelligence",
        required_skill_terms=("RAG", "LangGraph", "Agent", "MCP"),
    ),
    EvaluationCase(
        case_id="gpu_inference",
        direction="生成负责 vLLM、Triton、CUDA 推理优化和 GPU 服务部署的高级岗位",
        expected_field="artificial_intelligence",
        required_skill_terms=("vLLM", "Triton", "CUDA", "GPU"),
    ),
    EvaluationCase(
        case_id="robotics_control",
        direction="创建面向 ROS2、视觉感知与机器人运动控制的具身智能算法岗位",
        expected_field="artificial_intelligence",
        required_skill_terms=("ROS2",),
    ),
    EvaluationCase(
        case_id="secure_backend",
        direction=("生成负责 Java 后端、社区内容安全、风险识别和反作弊平台的工程岗位"),
        expected_field="software_development",
        required_skill_terms=("Java",),
    ),
    EvaluationCase(
        case_id="ecommerce_frontend",
        direction="创建结合 Shopify 电商前端、React 用户体验与转化优化的开发岗位",
        expected_field="software_development",
        required_skill_terms=("Shopify", "React"),
    ),
    EvaluationCase(
        case_id="data_pipeline",
        direction="生成负责 Spark、SQL、电商交易数据仓库和实时数据开发的岗位",
        expected_field="data_analytics",
        required_skill_terms=("Spark", "SQL"),
        forbidden_topic_ids=("retrieval_augmented_systems",),
    ),
    EvaluationCase(
        case_id="creator_operations",
        direction="创建面向二次元游戏直播、创作者生态和内容增长运营的新岗位",
        expected_field="content_operations",
        preferred_reference_terms=("创作者",),
    ),
    EvaluationCase(
        case_id="ai_product",
        direction="生成负责 AI 创作者平台、多模态内容工具与商业化策略的产品经理岗位",
        expected_field="product_management",
        preferred_reference_terms=("AI Creator Platform",),
        forbidden_topic_ids=("platform_engineering", "edge_ai"),
    ),
    EvaluationCase(
        case_id="missing_evidence",
        direction="生成量子拓扑纠错芯片制造与核聚变反应堆岗位",
        should_reject=True,
    ),
    EvaluationCase(
        case_id="conflicting_field",
        direction="生成负责 LangGraph Agent 编排与 RAG 知识库开发的岗位",
        field="marketing",
        should_reject=True,
    ),
)


class CaseJudgment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    direction_alignment: int = Field(ge=1, le=5)
    evidence_grounding: int = Field(ge=1, le=5)
    professional_specificity: int = Field(ge=1, le=5)
    hotspot_relevance: int = Field(ge=1, le=5)
    issues: list[str] = Field(default_factory=list, max_length=5)
    reason: str = Field(min_length=1, max_length=600)


class EvaluationJudgments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cases: list[CaseJudgment] = Field(min_length=1, max_length=12)


class CountingRuntime:
    def __init__(self, runtime: Any) -> None:
        self._runtime = runtime
        self.model_name = runtime.model_name
        self.calls = 0

    async def run(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        return await self._runtime.run(*args, **kwargs)


def ensure_safe_database(settings: Settings) -> None:
    if settings.environment.strip().casefold() in {"production", "prod"}:
        raise ValueError("岗位生成评测拒绝生产环境")
    if settings.postgres_host not in {"", "localhost", "127.0.0.1", "::1"}:
        raise ValueError("岗位生成评测拒绝远程 PostgreSQL")
    if "test" not in settings.postgres_db.casefold():
        raise ValueError("岗位生成评测要求数据库名称包含 test")


def select_cases(case_ids: Sequence[str]) -> tuple[EvaluationCase, ...]:
    by_id = {case.case_id: case for case in EVALUATION_CASES}
    if not case_ids:
        return EVALUATION_CASES
    missing = sorted(set(case_ids) - set(by_id))
    if missing:
        raise ValueError("未知评测场景: " + ", ".join(missing))
    return tuple(by_id[case_id] for case_id in dict.fromkeys(case_ids))


async def inspect_reference_selection(
    session: AsyncSession,
    case: EvaluationCase,
) -> dict[str, Any]:
    discovery = EmergingRoleDiscoveryRepository(session)
    listings = await discovery.list_listings(current_only=True)
    signals = await EcosystemTrendRepository(session).load_latest_signals()
    topics = _match_direction_topics(case.direction, signals)
    ranked = _rank_reference_listings(
        case.direction, listings, topics, field=case.field
    )
    resolved_field = (
        case.field or _infer_reference_field(case.direction, ranked) if ranked else None
    )
    field_ranked = (
        _select_reference_listings(case.direction, ranked, field=resolved_field)
        if resolved_field is not None
        else ()
    )
    references = _prioritize_reference_skills(
        case.direction,
        tuple(
            item
            for item in await discovery.list_generation_references(
                tuple(
                    listing.job_version_id
                    for listing in field_ranked[: MAX_REFERENCE_JOBS * 2]
                )
            )
            if item.field == resolved_field
            and any(skill.evidence_ids for skill in item.skills)
        )[:MAX_REFERENCE_JOBS],
    )
    catalog = _allowed_skill_catalog(references)
    allowed_names = tuple(values[0][1].name for values in catalog.values())
    gate_rejection = None
    if not ranked:
        gate_rejection = "岗位库中没有与目标方向匹配的已发布岗位；禁止无证据生成"
    elif not references or len(catalog) < 2:
        gate_rejection = "目标方向缺少至少两项可核验的已发布岗位技能；禁止无证据生成"
    else:
        try:
            _ensure_requested_technology_evidence(
                case.direction,
                listings,
                references,
                field=resolved_field,
            )
        except JobGenerationEvidenceInsufficientError as error:
            gate_rejection = str(error)
    return {
        "available_job_count": len(listings),
        "ranked_job_count": len(ranked),
        "resolved_field": resolved_field,
        "references": [
            {
                "job_id": item.job_id,
                "job_version_id": item.job_version_id,
                "name": item.name,
                "field": item.field,
            }
            for item in references
        ],
        "allowed_skill_count": len(allowed_names),
        "allowed_skills": list(allowed_names),
        "missing_requested_skills": [
            term
            for term in case.required_skill_terms
            if not any(term.casefold() in name.casefold() for name in allowed_names)
        ],
        "topics": [
            {"topic_id": item.topic_id, "topic_name": item.topic_name}
            for item in topics
        ],
        "evidence_gate_rejection": gate_rejection,
    }


def evaluate_reference_selection(
    case: EvaluationCase,
    selection: dict[str, Any],
) -> list[str]:
    """Surface retrieval and evidence-gate defects without spending model tokens."""

    rejection = selection["evidence_gate_rejection"]
    if case.should_reject:
        return [] if rejection is not None else ["预检未能在模型调用前拒绝无证据方向"]
    if rejection is not None:
        return ["真实岗位方向被证据门禁错误拒绝: " + rejection]
    return evaluate_business_result(
        case,
        result={
            "field": selection["resolved_field"],
            "skills": [{"name": name} for name in selection["allowed_skills"]],
            "reference_jobs": selection["references"],
            "matched_topics": selection["topics"],
        },
        rejected=False,
        model_calls=0,
    )


async def verify_generated_evidence(
    session: AsyncSession,
    skills: tuple[dict[str, Any], ...],
) -> list[str]:
    issues: list[str] = []
    for skill in skills:
        sources = tuple(skill["source_job_version_ids"])
        rows = (
            await session.execute(
                select(JobVersionSkill.job_version_id, JobSkillEvidence.evidence_id)
                .outerjoin(
                    JobSkillEvidence,
                    JobSkillEvidence.job_version_skill_id
                    == JobVersionSkill.job_version_skill_id,
                )
                .where(
                    JobVersionSkill.skill_id == skill["skill_id"],
                    JobVersionSkill.job_version_id.in_(sources),
                )
            )
        ).all()
        found_versions = {row.job_version_id for row in rows}
        found_evidence = {
            row.evidence_id for row in rows if row.evidence_id is not None
        }
        if set(sources) != found_versions:
            issues.append(f"技能 {skill['name']} 引用了不存在的来源岗位版本")
        if not set(skill["evidence_ids"]).issubset(found_evidence):
            issues.append(f"技能 {skill['name']} 的证据不属于引用的真实岗位")
        if not skill["evidence_ids"]:
            issues.append(f"技能 {skill['name']} 没有任何原始 JD 证据")
    return issues


def evaluate_business_result(
    case: EvaluationCase,
    *,
    result: dict[str, Any] | None,
    rejected: bool,
    model_calls: int,
) -> list[str]:
    issues: list[str] = []
    if case.should_reject:
        if result is not None:
            issues.append("无充分方向证据却创建了已发布岗位")
        elif not rejected:
            issues.append("无证据方向没有返回明确的证据不足错误")
        if model_calls:
            issues.append("应在模型调用前拒绝无证据方向")
        return issues
    if result is None:
        issues.append("存在真实岗位证据但没有成功生成")
        return issues
    if case.expected_field is not None and result["field"] != case.expected_field:
        issues.append(f"领域误判: 期望 {case.expected_field}，实际 {result['field']}")
    skill_names = tuple(item["name"] for item in result["skills"])
    missing = [
        term
        for term in case.required_skill_terms
        if not any(term.casefold() in name.casefold() for name in skill_names)
    ]
    if missing:
        issues.append("遗漏用户明确要求且真实存在的技能: " + ", ".join(missing))
    reference_names = tuple(item["name"] for item in result["reference_jobs"])
    missing_references = [
        term
        for term in case.preferred_reference_terms
        if not any(term.casefold() in name.casefold() for name in reference_names)
    ]
    if missing_references:
        issues.append("遗漏最直接相关的参考岗位: " + ", ".join(missing_references))
    forbidden = {
        item["topic_id"]
        for item in result["matched_topics"]
        if item["topic_id"] in case.forbidden_topic_ids
    }
    if forbidden:
        issues.append("混入不相关的技术热点: " + ", ".join(sorted(forbidden)))
    return issues


async def run_case(
    *,
    engine: Any,
    settings: Settings,
    case: EvaluationCase,
    runtime: CountingRuntime,
    workspace_id: str,
    dry_run: bool,
) -> dict[str, Any]:
    print(f"[{case.case_id}] 开始: {case.direction}", flush=True)
    async with engine.connect() as connection:
        outer = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            set_workspace_scope(session, workspace_id)
            selection_started_at = perf_counter()
            selection = await inspect_reference_selection(session, case)
            report: dict[str, Any] = {
                "case_id": case.case_id,
                "direction": case.direction,
                "expected_field": case.expected_field,
                "requested_field": case.field,
                "should_reject": case.should_reject,
                "required_skill_terms": list(case.required_skill_terms),
                "selection": selection,
                "selection_latency_ms": round(
                    (perf_counter() - selection_started_at) * 1000, 3
                ),
                "issues": [],
            }
            if dry_run:
                report["issues"] = evaluate_reference_selection(case, selection)
                report["passed"] = not report["issues"]
                print(
                    f"[{case.case_id}] "
                    f"{'预检通过' if report['passed'] else '预检发现问题'}: "
                    f"field={selection['resolved_field']} "
                    f"references={len(selection['references'])} "
                    f"skills={selection['allowed_skill_count']} "
                    f"missing={selection['missing_requested_skills']} "
                    f"rejected={selection['evidence_gate_rejection'] is not None}",
                    flush=True,
                )
                return report

            before_jobs = await session.scalar(select(func.count()).select_from(Job))
            start_calls = runtime.calls
            jobs = JobRepository(session)
            outbox = OutboxRepository(session)
            quality_evaluations = JobQualityEvaluationRepository(session)
            data_sources = DataSourceRepository(session)
            service = DirectedJobGenerationService(
                session=session,
                discovery=EmergingRoleDiscoveryRepository(session),
                jobs=jobs,
                job_service=JobService(
                    jobs,
                    session,
                    outbox,
                    quality_evaluation_repository=quality_evaluations,
                ),
                data_source_service=DataSourceService(
                    data_sources,
                    session,
                    SourceDiscoveryRepository(session),
                    outbox,
                ),
                ecosystem=EcosystemTrendRepository(session),
                revisions=ExtractionRevisionService(
                    session,
                    ExtractionRepository(session),
                    AuditLogRepository(session),
                    outbox,
                ),
                generator=DirectedJobGenerator(
                    runtime,
                    settings.llm_profile("evolution_context"),
                ),
                web_search=SimpleNamespace(search=None),  # type: ignore[arg-type]
                quality_evaluations=quality_evaluations,
            )
            result = None
            rejected = False
            generation_started_at = perf_counter()
            try:
                generated = await service.generate_and_publish(
                    direction=case.direction,
                    field=case.field,
                    level=JobLevel.SENIOR if "高级" in case.direction else None,
                    allow_web_search=False,
                    idempotency_key=f"directed-eval-{case.case_id}-{uuid4().hex}",
                    request_id=f"directed-eval-{case.case_id}",
                )
                result = asdict(generated)
                if generated.generated_quality is not None:
                    result["generated_quality"] = (
                        generated.generated_quality.model_dump(mode="json")
                    )
                report["result"] = result
                report["issues"].extend(
                    await verify_generated_evidence(session, generated.skills)
                )
                after_jobs = await session.scalar(select(func.count()).select_from(Job))
                if after_jobs != before_jobs + 1:
                    report["issues"].append("生成没有落成恰好一个已发布岗位")
            except JobGenerationEvidenceInsufficientError as error:
                rejected = True
                report["rejection"] = str(error)
            except Exception as error:
                report["error"] = f"{type(error).__name__}: {error}"
            report["end_to_end_latency_ms"] = round(
                (perf_counter() - generation_started_at) * 1000, 3
            )
            model_calls = runtime.calls - start_calls
            report["model_calls"] = model_calls
            report["rejected"] = rejected
            report["issues"].extend(
                evaluate_business_result(
                    case,
                    result=result,
                    rejected=rejected,
                    model_calls=model_calls,
                )
            )
            report["passed"] = not report["issues"]
            metrics = (
                f"tokens={result['input_tokens']}+{result['output_tokens']} "
                f"latency={round(result['latency_ms'] / 1000, 2)}s "
                f"total={round(report['end_to_end_latency_ms'] / 1000, 2)}s"
                if result is not None
                else (
                    f"rejected={rejected} calls={model_calls} "
                    f"total={round(report['end_to_end_latency_ms'] / 1000, 2)}s "
                    f"error={report.get('error')}"
                )
            )
            print(
                f"[{case.case_id}] {'通过' if report['passed'] else '发现问题'}: "
                f"{metrics}; issues={report['issues']}",
                flush=True,
            )
            return report
        finally:
            await session.close()
            if outer.is_active:
                await outer.rollback()


def apply_judgments(
    results: list[dict[str, Any]],
    judgments: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Keep absent trends out of scoring instead of trusting the judge blindly."""

    dimensions = (
        "direction_alignment",
        "evidence_grounding",
        "professional_specificity",
        "hotspot_relevance",
    )
    scores: dict[str, list[int]] = {dimension: [] for dimension in dimensions}
    ignored_hotspot_penalties = 0
    applicable_hotspot_cases = 0
    for item in results:
        judgment = judgments.get(item["case_id"])
        if judgment is None:
            continue
        normalized = dict(judgment)
        has_topics = bool(item["result"]["matched_topics"])
        normalized["hotspot_applicable"] = has_topics
        if not has_topics:
            raw_score = normalized["hotspot_relevance"]
            normalized["raw_hotspot_relevance"] = raw_score
            normalized["hotspot_relevance"] = None
            ignored_hotspot_penalties += int(raw_score < 5)
        else:
            applicable_hotspot_cases += 1
        for dimension in dimensions:
            value = normalized[dimension]
            if value is not None:
                scores[dimension].append(value)
        item["judge"] = normalized
    return {
        "average_scores": {
            dimension: round(sum(values) / len(values), 2) if values else None
            for dimension, values in scores.items()
        },
        "hotspot_applicable_cases": applicable_hotspot_cases,
        "ignored_non_applicable_hotspot_penalties": ignored_hotspot_penalties,
    }


async def judge_results(
    settings: Settings,
    results: list[dict[str, Any]],
) -> dict[str, Any] | None:
    generated = [item for item in results if "result" in item]
    if not generated:
        return None
    package = [
        {
            "case_id": item["case_id"],
            "direction": item["direction"],
            "should_reject": item["should_reject"],
            "expected_field": item["expected_field"],
            "required_skill_terms": item["required_skill_terms"],
            "reference_jobs": [
                reference["name"] for reference in item["result"]["reference_jobs"]
            ],
            "allowed_skill_names": item["selection"]["allowed_skills"],
            "generated": {
                "job_name": item["result"]["job_name"],
                "field": item["result"]["field"],
                "definition": item["result"]["definition"],
                "responsibilities": item["result"]["responsibilities"][:5],
                "skills": [
                    {
                        "name": skill["name"],
                        "evidence_count": len(skill["evidence_ids"]),
                    }
                    for skill in item["result"]["skills"]
                ],
                "topics": [
                    topic["topic_name"] for topic in item["result"]["matched_topics"]
                ],
            },
            "deterministic_issues": item["issues"],
        }
        for item in generated
    ]
    failures: list[str] = []
    for scenario in ("agent_eval_judge", "evolution_context"):
        runtime = create_llm_runtime(settings, scenario=scenario)
        profile = settings.llm_profile(scenario)
        reasoning_effort = (
            ReasoningEffort.OFF
            if detect_llm_backend(profile.base_url) == "alibaba"
            else (
                ReasoningEffort.LOW
                if profile.supported_reasoning_efforts
                and ReasoningEffort.LOW in profile.supported_reasoning_efforts
                else profile.reasoning_effort
            )
        )
        model_settings = build_llm_model_settings(
            profile,
            temperature=0,
            reasoning_effort=reasoning_effort,
        )
        model_settings["max_tokens"] = 2000
        try:
            print(
                f"[judge] {runtime.model_name} 批量评审 {len(package)} 个真实生成样本",
                flush=True,
            )
            response = await runtime.run(
                output_type=EvaluationJudgments,
                instructions=(
                    "你是独立的岗位生成质量审计员。只根据给定方向、真实参考岗位、"
                    "允许技能、证据数量和已有确定性问题评分，不得补充外部事实。"
                    "分别按方向匹配、证据可信、专业具体度和热点相关性给 1-5 分。"
                    "对本应拒绝却生成的样本，方向和证据可信均不得高于 2 分；"
                    "对用户明确要求但遗漏的真实技能，方向匹配不得高于 2 分。"
                    "没有热点时不要扣分。每个 case_id 必须恰好出现一次。"
                ),
                prompt=json.dumps(
                    {"cases": package}, ensure_ascii=False, separators=(",", ":")
                ),
                retries=1,
                model_settings=model_settings,
            )
            judged = {item.case_id: item.model_dump() for item in response.output.cases}
            if set(judged) != {item["case_id"] for item in generated}:
                raise ValueError("独立评审返回了缺失或多余的 case_id")
            return {
                "model": response.model_name,
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens,
                "requests": response.usage.requests,
                "fallback_reasons": failures,
                "independent_from_generation": scenario != "evolution_context",
                **apply_judgments(results, judged),
            }
        except Exception as error:
            failure = f"{scenario}: {type(error).__name__}"
            failures.append(failure)
            print(f"[judge] {failure}，尝试备用评审模型", flush=True)
        finally:
            await runtime.close()
    return {"error": "; ".join(failures)}


async def run_evaluation(
    *,
    cases: tuple[EvaluationCase, ...],
    workspace_id: str,
    dry_run: bool,
    judge: bool,
    checkpoint: Path | None = None,
) -> dict[str, Any]:
    settings = Settings()
    ensure_safe_database(settings)
    engine = create_postgres_engine(settings)
    raw_runtime = create_llm_runtime(settings, scenario="evolution_context")
    runtime = CountingRuntime(raw_runtime)
    results: list[dict[str, Any]] = []
    judge_summary = None
    try:
        for case in cases:
            results.append(
                await run_case(
                    engine=engine,
                    settings=settings,
                    case=case,
                    runtime=runtime,
                    workspace_id=workspace_id,
                    dry_run=dry_run,
                )
            )
            if checkpoint is not None:
                checkpoint.parent.mkdir(parents=True, exist_ok=True)
                checkpoint.write_text(
                    json.dumps(
                        {"status": "running", "results": results},
                        ensure_ascii=False,
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
        if judge and not dry_run:
            judge_summary = await judge_results(settings, results)
        async with AsyncSession(engine) as verification:
            set_workspace_scope(verification, workspace_id)
            remaining = await verification.scalar(select(func.count()).select_from(Job))
        generated = [item["result"] for item in results if "result" in item]
        generated_reports = [item for item in results if "result" in item]
        rejected_reports = [item for item in results if item.get("rejected")]
        return {
            "generated_at": datetime.now(UTC).isoformat(),
            "database": settings.postgres_db,
            "workspace_id": workspace_id,
            "model": runtime.model_name,
            "dry_run": dry_run,
            "total_cases": len(results),
            "passed_cases": sum(item.get("passed", False) for item in results),
            "failed_cases": sum(bool(item.get("issues")) for item in results),
            "model_calls": runtime.calls,
            "input_tokens": sum(item["input_tokens"] for item in generated),
            "output_tokens": sum(item["output_tokens"] for item in generated),
            "average_latency_ms": (
                round(
                    sum(item["latency_ms"] for item in generated) / len(generated),
                    2,
                )
                if generated
                else None
            ),
            "average_selection_latency_ms": (
                round(
                    sum(item["selection_latency_ms"] for item in results)
                    / len(results),
                    2,
                )
                if results
                else None
            ),
            "average_end_to_end_latency_ms": (
                round(
                    sum(item["end_to_end_latency_ms"] for item in generated_reports)
                    / len(generated_reports),
                    2,
                )
                if generated_reports
                else None
            ),
            "evidence_gate_average_latency_ms": (
                round(
                    sum(item["end_to_end_latency_ms"] for item in rejected_reports)
                    / len(rejected_reports),
                    2,
                )
                if rejected_reports
                else None
            ),
            "job_count_after_rollback": remaining,
            "judge": judge_summary,
            "results": results,
        }
    finally:
        await raw_runtime.close()
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="真实岗位生成效果与防幻觉评测")
    parser.add_argument("--case", action="append", default=[], dest="case_ids")
    parser.add_argument("--workspace", default="ws_default")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--judge", action="store_true")
    parser.add_argument("--output", type=Path)
    options = parser.parse_args()
    report = asyncio.run(
        run_evaluation(
            cases=select_cases(options.case_ids),
            workspace_id=options.workspace,
            dry_run=options.dry_run,
            judge=options.judge,
            checkpoint=options.output,
        )
    )
    if options.output is not None:
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"[report] {options.output}", flush=True)
    print(
        json.dumps(
            {
                key: report[key]
                for key in (
                    "total_cases",
                    "passed_cases",
                    "failed_cases",
                    "model_calls",
                    "input_tokens",
                    "output_tokens",
                    "average_latency_ms",
                    "average_end_to_end_latency_ms",
                    "evidence_gate_average_latency_ms",
                    "job_count_after_rollback",
                )
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    return 1 if report["failed_cases"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
