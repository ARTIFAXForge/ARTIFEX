"""Real PostgreSQL closure for evidence-bounded directed Job generation."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.core.settings import LLMProfileSettings, Settings
from artifex.discovery.job_generator import (
    DirectedJobGenerationService,
    DirectedJobGenerator,
    GENERATION_SOURCE_NAME,
    JobGenerationLLMUnavailableError,
)
from artifex.ingestion.data_source_service import DataSourceService
from artifex.llm import create_llm_runtime
from artifex.models.audit import AuditLog
from artifex.models.data_source import DataSource
from artifex.models.enums import JobLevel
from artifex.models.extraction import Evidence, ExtractionRevision, ExtractionRun
from artifex.models.graph_projection import GraphProjectionState
from artifex.models.identity import Organization, Workspace
from artifex.models.import_task import CleanedJobPosting
from artifex.models.job import (
    Job,
    JobResponsibility,
    JobScenario,
    JobSkillEvidence,
    JobVersion,
    JobVersionSkill,
)
from artifex.models.job_quality import GeneratedJobQualityEvaluation
from artifex.models.occupation_field import OccupationField
from artifex.models.outbox import OutboxEvent
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.skill import Skill
from artifex.models.source_discovery import JobSourceBinding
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
from tests.fakes import FakeStructuredLLMRuntime


NOW = datetime(2026, 8, 26, 8, tzinfo=UTC)
RUN_POSTGRES_INTEGRATION = "ARTIFEX_RUN_POSTGRES_INTEGRATION"
RUN_REAL_LLM = "ARTIFEX_RUN_REAL_LLM"


def _settings() -> Settings:
    if os.environ.get(RUN_POSTGRES_INTEGRATION) != "1":
        pytest.skip(
            f"set {RUN_POSTGRES_INTEGRATION}=1 with an isolated local test database"
        )
    settings = Settings()
    if settings.environment.casefold() in {"prod", "production"}:
        pytest.fail("岗位生成集成测试拒绝生产环境")
    if settings.postgres_host not in {"", "localhost", "127.0.0.1", "::1"}:
        pytest.fail("岗位生成集成测试拒绝远程 PostgreSQL")
    if "test" not in settings.postgres_db.casefold():
        pytest.fail("岗位生成集成测试要求数据库名称包含 test")
    return settings


def _profile() -> LLMProfileSettings:
    return LLMProfileSettings(
        base_url="https://llm.example.test/v1",
        api_key="integration-test",
        model="grounded-generation-test",
        timeout_seconds=10,
        max_retries=0,
        temperature=0,
    )


async def _seed_reference_corpus(
    session: AsyncSession,
    *,
    suffix: str,
    workspace_id: str,
) -> dict[str, str]:
    organization_id = f"org_jobgen_{suffix}"
    session.add_all(
        (
            Organization(
                organization_id=organization_id,
                name="岗位生成事务测试",
                slug=f"jobgen-{suffix}",
            ),
            Workspace(
                workspace_id=workspace_id,
                organization_id=organization_id,
                name="岗位生成事务测试",
                slug="jobgen",
            ),
        )
    )
    await session.flush()
    field_code = "artificial_intelligence"
    source_id = f"src_jobgen_{suffix}"
    session.add(
        OccupationField(
            workspace_id=workspace_id,
            code=field_code,
            display_name="人工智能",
            status="published",
        )
    )
    session.add(
        DataSource(
            source_id=source_id,
            name="岗位生成真实 JD 测试来源",
            source_type="public_dataset",
            trust_level="high",
            status="active",
        )
    )
    skill_names = {
        "python": ("Python", "software_development"),
        "agent": ("Agent 工作流编排", "data_ai"),
        "rag": ("RAG 检索增强生成", "data_ai"),
        "evaluation": ("大模型应用评测", "quality_safety"),
        "langgraph": ("LangGraph", "data_ai"),
        "tools": ("智能体工具调用", "data_ai"),
        "state": ("智能体状态与记忆管理", "data_ai"),
        "vector": ("向量检索", "data_ai"),
        "access": ("知识库访问控制", "cybersecurity_privacy"),
        "observability": ("可观测性工程", "software_development"),
        "api": ("API 设计", "software_development"),
    }
    skill_ids = {key: f"skill_jobgen_{key}_{suffix}" for key in skill_names}
    for key, (name, category) in skill_names.items():
        session.add(
            Skill(
                skill_id=skill_ids[key],
                name=name,
                normalized_name=name.casefold(),
                category=category,
                status="published",
            )
        )
    await session.flush()

    for position, (key, title, job_skills) in enumerate(
        (
            (
                "agent",
                "企业智能体应用工程师",
                (
                    "python",
                    "agent",
                    "evaluation",
                    "langgraph",
                    "tools",
                    "state",
                    "observability",
                    "api",
                ),
            ),
            (
                "rag",
                "企业知识库 RAG 检索工程师",
                ("python", "rag", "evaluation", "vector", "access"),
            ),
        )
    ):
        job_id = f"job_jobgen_{key}_{suffix}"
        version_id = f"jv_jobgen_{key}_{suffix}"
        raw_id = f"raw_jobgen_{key}_{suffix}"
        cleaned_id = f"clean_jobgen_{key}_{suffix}"
        extraction_id = f"extract_jobgen_{key}_{suffix}"
        content_hash = sha256(raw_id.encode()).hexdigest()
        session.add_all(
            (
                Job(
                    job_id=job_id,
                    job_number=f"JOB-JG-{suffix[:8]}-{position}",
                    identity_type="concept",
                    normalized_name=title.casefold(),
                    field=field_code,
                    level="senior",
                    status="published",
                    current_version=1,
                    published_version=1,
                ),
                RawJobPosting(
                    raw_posting_id=raw_id,
                    source_id=source_id,
                    external_id=f"jobgen-{suffix}-{key}",
                    title=title,
                    raw_text=f"岗位职责：{title}；技能：{'、'.join(job_skills)}",
                    content_hash=content_hash,
                    collected_at=NOW,
                    published_at=NOW,
                    processing_status="completed",
                ),
            )
        )
        await session.flush()
        session.add_all(
            (
                JobVersion(
                    job_version_id=version_id,
                    job_id=job_id,
                    version=1,
                    job_name=title,
                    definition=f"负责{title}的生产交付和质量验证。",
                    confidence=0.94,
                    review_status="published",
                    published_at=NOW,
                ),
                CleanedJobPosting(
                    cleaned_posting_id=cleaned_id,
                    raw_posting_id=raw_id,
                    content_hash=content_hash,
                    canonical_raw_posting_id=None,
                    dedup_status="canonical",
                    cleaning_result={},
                ),
            )
        )
        await session.flush()
        session.add(
            ExtractionRun(
                extraction_id=extraction_id,
                raw_posting_id=raw_id,
                cleaned_posting_id=cleaned_id,
                job_version_id=version_id,
                model_name="reference-extractor",
                prompt_version="reference/1.0",
                schema_version="reference/1.0",
                extraction_fingerprint=sha256(extraction_id.encode()).hexdigest(),
                status="succeeded",
            )
        )
        session.add(
            JobResponsibility(
                responsibility_id=f"responsibility_{key}_{suffix}",
                job_version_id=version_id,
                content=f"设计并验证{title}相关生产链路。",
                confidence=0.95,
            )
        )
        session.add(
            JobScenario(
                scenario_id=f"scenario_{key}_{suffix}",
                job_version_id=version_id,
                content="企业知识库问答和业务自动化。",
            )
        )
        await session.flush()
        for order, skill_key in enumerate(job_skills):
            relation_id = f"jvs_jobgen_{key}_{skill_key}_{suffix}"
            evidence_id = f"ev_jobgen_{key}_{skill_key}_{suffix}"
            name = skill_names[skill_key][0]
            session.add_all(
                (
                    JobVersionSkill(
                        job_version_skill_id=relation_id,
                        job_version_id=version_id,
                        skill_id=skill_ids[skill_key],
                        requirement_type="required",
                        weight=0.9,
                        confidence=0.95,
                    ),
                    Evidence(
                        evidence_id=evidence_id,
                        extraction_id=extraction_id,
                        raw_posting_id=raw_id,
                        cleaned_posting_id=cleaned_id,
                        segment_id=f"segment-{skill_key}",
                        text_span=name,
                        source_text=f"候选人应具备{name}实践能力。",
                        source_order=order,
                        confidence=0.95,
                        extractor_version="reference/1.0",
                    ),
                )
            )
            await session.flush()
            session.add(
                JobSkillEvidence(
                    job_version_skill_id=relation_id,
                    evidence_id=evidence_id,
                )
            )
    await session.flush()
    return {
        **skill_ids,
        "agent_version": f"jv_jobgen_agent_{suffix}",
        "rag_version": f"jv_jobgen_rag_{suffix}",
    }


def _proposal(ids: dict[str, str]) -> dict[str, object]:
    return {
        "job_name": "企业知识与多智能体协同工程师",
        "field": "artificial_intelligence",
        "level": "senior",
        "definition": (
            "负责面向企业知识库场景设计、建设并持续演进可信的知识智能体平台，统一规划 RAG "
            "检索、多智能体协作、工具调用、权限控制和服务治理边界。岗位需要把分散知识转化为可追踪、"
            "可评估且可维护的问答与任务执行能力，与算法、后端、安全、数据治理及业务团队共同定义接口和"
            "验收标准；通过离线评测、链路观测、故障演练和人工复核验证检索相关性、回答可靠性、执行安全"
            "与系统稳定性，并沉淀可复用的架构规范、运行手册和质量基线。"
        ),
        "responsibilities": [
            "设计企业知识采集、切分、索引、召回与重排链路，明确数据更新策略并交付可复现的检索质量基线。",
            "实现多智能体任务编排、状态管理和失败恢复机制，为每类工具调用定义输入输出契约、权限与超时边界。",
            "建设覆盖检索相关性、回答忠实度、任务完成率和拒答安全性的离线评测集，并持续分析失败样本。",
            "与安全和数据治理团队落地租户隔离、知识访问控制、审计日志及敏感信息处理规则，完成上线验收。",
            "建立延迟、成本、模型调用、检索命中和工作流异常的可观测指标，通过压测与故障演练保障稳定运行。",
        ],
        "application_scenarios": [
            "在企业内部制度、产品和技术文档持续更新的环境中，为员工提供带引用且受权限约束的知识问答服务。",
            "在客服、运维或合规流程中编排多个智能体和受控工具，要求任务中断后可恢复且全过程能够审计。",
            "在模型、向量库或知识源频繁变更的生产环境中，通过回归评测与链路观测控制质量、延迟和调用成本。",
        ],
        "skills": [
            {
                "skill_id": ids["python"],
                "name": "Python",
                "requirement_type": "required",
                "weight": 0.91,
                "confidence": 0.96,
                "source_job_version_ids": [ids["agent_version"], ids["rag_version"]],
                "source_topic_ids": [],
                "reason": "两个真实参考岗位都要求使用 Python 实现核心服务。",
            },
            {
                "skill_id": ids["agent"],
                "name": "Agent 工作流编排",
                "requirement_type": "required",
                "weight": 0.88,
                "confidence": 0.94,
                "source_job_version_ids": [ids["agent_version"]],
                "source_topic_ids": [],
                "reason": "智能体参考岗位存在可核验的原始 JD 技能证据。",
            },
            {
                "skill_id": ids["rag"],
                "name": "RAG 检索增强生成",
                "requirement_type": "required",
                "weight": 0.86,
                "confidence": 0.93,
                "source_job_version_ids": [ids["rag_version"]],
                "source_topic_ids": [],
                "reason": "知识库参考岗位存在可核验的检索增强证据。",
            },
            {
                "skill_id": ids["langgraph"],
                "name": "LangGraph",
                "requirement_type": "required",
                "weight": 0.84,
                "confidence": 0.92,
                "source_job_version_ids": [ids["agent_version"]],
                "source_topic_ids": [],
                "reason": "真实智能体参考岗位使用该框架构建有状态工作流。",
            },
            {
                "skill_id": ids["tools"],
                "name": "智能体工具调用",
                "requirement_type": "required",
                "weight": 0.83,
                "confidence": 0.92,
                "source_job_version_ids": [ids["agent_version"]],
                "source_topic_ids": [],
                "reason": "真实智能体参考岗位要求建立可审计的工具调用边界。",
            },
            {
                "skill_id": ids["vector"],
                "name": "向量检索",
                "requirement_type": "required",
                "weight": 0.82,
                "confidence": 0.91,
                "source_job_version_ids": [ids["rag_version"]],
                "source_topic_ids": [],
                "reason": "真实知识库参考岗位使用向量检索完成候选知识召回。",
            },
            {
                "skill_id": ids["evaluation"],
                "name": "大模型应用评测",
                "requirement_type": "preferred",
                "weight": 0.72,
                "confidence": 0.9,
                "source_job_version_ids": [ids["agent_version"]],
                "source_topic_ids": [],
                "reason": "生产岗位需要已有证据支持的模型评测能力。",
            },
            {
                "skill_id": ids["access"],
                "name": "知识库访问控制",
                "requirement_type": "preferred",
                "weight": 0.74,
                "confidence": 0.9,
                "source_job_version_ids": [ids["rag_version"]],
                "source_topic_ids": [],
                "reason": "真实知识库参考岗位要求检索结果遵守数据访问权限。",
            },
            {
                "skill_id": ids["observability"],
                "name": "可观测性工程",
                "requirement_type": "preferred",
                "weight": 0.73,
                "confidence": 0.89,
                "source_job_version_ids": [ids["agent_version"]],
                "source_topic_ids": [],
                "reason": "真实智能体参考岗位使用链路指标定位运行异常。",
            },
            {
                "skill_id": ids["api"],
                "name": "API 设计",
                "requirement_type": "preferred",
                "weight": 0.72,
                "confidence": 0.89,
                "source_job_version_ids": [ids["agent_version"]],
                "source_topic_ids": [],
                "reason": "真实智能体参考岗位以稳定接口承载工具服务契约。",
            },
        ],
        "overall_confidence": 0.92,
        "generation_summary": "基于真实智能体编排、检索增强、权限治理与运行保障岗位证据，形成边界清晰且能够直接验收的企业知识智能体职业定义。",
    }


async def _exercise(*, hallucinate: bool, real_llm: bool = False) -> None:
    settings = _settings()
    engine = create_postgres_engine(settings)
    runtime = None
    suffix = uuid4().hex[:14]
    workspace_id = f"ws_jobgen_{suffix}"
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            session = AsyncSession(
                bind=connection,
                expire_on_commit=False,
                join_transaction_mode="create_savepoint",
            )
            try:
                set_workspace_scope(session, workspace_id)
                ids = await _seed_reference_corpus(
                    session,
                    suffix=suffix,
                    workspace_id=workspace_id,
                )
                # Keep the reference corpus in the outer rollback-only
                # transaction when generation releases its read savepoint.
                await session.commit()
                output = _proposal(ids)
                if hallucinate:
                    output = deepcopy(output)
                    output["skills"][1]["skill_id"] = "skill_invented_by_model"
                second_output = deepcopy(output)
                second_output["job_name"] = "企业智能体可靠性工程师"
                second_output["generation_summary"] = (
                    "基于真实智能体编排、检索增强、应用评测和运行保障证据，形成边界清晰且可持续验收的企业智能体可靠性岗位。"
                )
                runtime = (
                    create_llm_runtime(settings, scenario="evolution_context")
                    if real_llm
                    else FakeStructuredLLMRuntime(
                        responses=(output,) if hallucinate else (output, second_output)
                    )
                )
                jobs = JobRepository(session)
                outbox = OutboxRepository(session)
                quality_evaluations = JobQualityEvaluationRepository(session)
                discovery = EmergingRoleDiscoveryRepository(session)
                data_sources = DataSourceRepository(session)
                data_source_service = DataSourceService(
                    data_sources,
                    session,
                    SourceDiscoveryRepository(session),
                    outbox,
                )
                service = DirectedJobGenerationService(
                    session=session,
                    discovery=discovery,
                    jobs=jobs,
                    job_service=JobService(
                        jobs,
                        session,
                        outbox,
                        quality_evaluation_repository=quality_evaluations,
                    ),
                    data_source_service=data_source_service,
                    ecosystem=EcosystemTrendRepository(session),
                    revisions=ExtractionRevisionService(
                        session,
                        ExtractionRepository(session),
                        AuditLogRepository(session),
                        outbox,
                    ),
                    generator=DirectedJobGenerator(
                        runtime,
                        settings.llm_profile("evolution_context")
                        if real_llm
                        else _profile(),
                    ),
                    web_search=SimpleNamespace(search=None),  # type: ignore[arg-type]
                    quality_evaluations=quality_evaluations,
                )
                params = {
                    "direction": "生成企业知识库 RAG 检索和多智能体 Agent 编排岗位",
                    "field": "artificial_intelligence",
                    "level": JobLevel.SENIOR,
                    "allow_web_search": False,
                    "idempotency_key": f"generation_{suffix}",
                    "request_id": f"request_{suffix}",
                }

                if hallucinate:
                    with pytest.raises(JobGenerationLLMUnavailableError):
                        await service.generate_and_publish(**params)
                    assert (
                        await session.scalar(select(func.count()).select_from(Job)) == 2
                    )
                    assert (
                        await session.scalar(
                            select(func.count()).select_from(ExtractionRevision)
                        )
                        == 0
                    )
                    assert (
                        await session.scalar(
                            select(func.count()).select_from(DataSource)
                        )
                        == 1
                    )
                    return

                result = await service.generate_and_publish(**params)
                await session.commit()

                job = await session.scalar(
                    select(Job).where(Job.job_id == result.job_id)
                )
                versions = (
                    await session.scalars(
                        select(JobVersion).where(JobVersion.job_id == result.job_id)
                    )
                ).all()
                revision = await session.scalar(
                    select(ExtractionRevision).where(
                        ExtractionRevision.job_id == result.job_id
                    )
                )
                graph = await session.scalar(
                    select(GraphProjectionState).where(
                        GraphProjectionState.resource_id == result.job_id
                    )
                )
                events = (
                    await session.scalars(
                        select(OutboxEvent).where(
                            OutboxEvent.aggregate_id == result.job_id
                        )
                    )
                ).all()
                audit = await session.scalar(
                    select(AuditLog).where(
                        AuditLog.resource_id == result.extraction_revision_id
                    )
                )
                generation_source = await session.scalar(
                    select(DataSource).where(DataSource.source_id == result.source_id)
                )
                source_binding = await session.scalar(
                    select(JobSourceBinding).where(
                        JobSourceBinding.job_id == result.job_id,
                        JobSourceBinding.source_id == result.source_id,
                    )
                )
                generated_quality = await session.scalar(
                    select(GeneratedJobQualityEvaluation).where(
                        GeneratedJobQualityEvaluation.job_version_id
                        == result.job_version_id
                    )
                )

                assert job is not None
                assert job.job_id.isascii()
                assert job.job_id.startswith("job_")
                assert job.status == "published"
                assert len(versions) == 1
                assert versions[0].job_version_id == result.job_version_id
                assert revision is not None
                assert revision.revision_no == 1
                assert job.current_extraction_revision_id == revision.revision_id
                assert graph is not None
                assert graph.desired_revision_no == 1
                assert {event.event_type for event in events} == {
                    "job.published",
                    "extraction.revision.changed",
                    "job.retrieval.updated",
                }
                assert audit is not None
                assert audit.action == "extraction_revision.created"
                assert audit.after_data["job_id"] == result.job_id
                assert audit.after_data["source"] == "ai"
                assert generation_source is not None
                assert generation_source.name == GENERATION_SOURCE_NAME
                assert generation_source.source_type == "manual"
                assert generation_source.status == "active"
                assert source_binding is not None
                assert source_binding.external_job_id is None
                assert generated_quality is not None
                assert generated_quality.revision_id == result.extraction_revision_id
                assert generated_quality.evaluation_result["excluded_dimensions"] == [
                    "temporal",
                    "extraction_evidence",
                ]
                assert result.generated_quality is not None
                assert result.generated_quality.overall_score >= 82
                assert result.source_name == GENERATION_SOURCE_NAME
                python_skill = next(
                    item for item in result.skills if item["skill_id"] == ids["python"]
                )
                assert len(python_skill["evidence_ids"]) >= 1
                assert result.reference_jobs
                # A fresh isolated database has no cached ecosystem scan.  The
                # generation remains grounded by the seeded source JDs.
                assert result.matched_topics == ()
                if real_llm:
                    result_payload = asdict(result)
                    if result.generated_quality is not None:
                        result_payload["generated_quality"] = (
                            result.generated_quality.model_dump(mode="json")
                        )
                    print(
                        "\n真实岗位生成结果="
                        + json.dumps(
                            result_payload,
                            ensure_ascii=False,
                            sort_keys=True,
                        )
                    )
                else:
                    assert len(python_skill["evidence_ids"]) == 2

                replay = await service.generate_and_publish(**params)
                assert replay.job_id == result.job_id
                assert replay.idempotent_replay
                assert replay.llm_requests == 0
                assert replay.generated_quality == result.generated_quality
                if not real_llm:
                    assert len(runtime.calls) == 1
                assert await session.scalar(select(func.count()).select_from(Job)) == 3
                assert (
                    await session.scalar(
                        select(func.count())
                        .select_from(DataSource)
                        .where(DataSource.name == GENERATION_SOURCE_NAME)
                    )
                    == 1
                )

                if not real_llm:
                    archived = await data_source_service.archive(result.source_id)
                    await session.commit()
                    assert archived.status == "archived"
                    await session.refresh(job)
                    assert job.status == "archived"

                    second_params = {
                        **params,
                        "direction": (
                            "生成企业知识库 RAG、多智能体 Agent 编排与可靠性治理岗位"
                        ),
                        "idempotency_key": f"generation_second_{suffix}",
                        "request_id": f"request_second_{suffix}",
                    }
                    second = await service.generate_and_publish(**second_params)
                    await session.commit()
                    await session.refresh(job)

                    assert second.job_id != result.job_id
                    assert second.source_id == result.source_id
                    assert job.status == "published"
                    assert len(runtime.calls) == 2
                    assert (
                        await session.scalar(
                            select(func.count())
                            .select_from(JobSourceBinding)
                            .where(JobSourceBinding.source_id == result.source_id)
                        )
                        == 2
                    )
                    assert (
                        await session.scalar(
                            select(func.count())
                            .select_from(DataSource)
                            .where(DataSource.name == GENERATION_SOURCE_NAME)
                        )
                        == 1
                    )

                await session.rollback()
                set_workspace_scope(session, "ws_default")
                assert (
                    await session.scalar(select(Job).where(Job.job_id == result.job_id))
                    is None
                )
            finally:
                await session.close()
                if outer.is_active:
                    await outer.rollback()
    finally:
        if real_llm and runtime is not None:
            await runtime.close()
        await engine.dispose()


def test_generation_publishes_job_revision_graph_audit_and_outbox_atomically() -> None:
    asyncio.run(_exercise(hallucinate=False))


def test_hallucinated_skill_creates_no_job_or_revision_in_real_postgres() -> None:
    asyncio.run(_exercise(hallucinate=True))


def test_real_llm_publishes_grounded_job_from_cached_open_world_hotspots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.environ.get(RUN_REAL_LLM) != "1":
        pytest.skip(f"set {RUN_REAL_LLM}=1 to invoke the configured real LLM")
    environment_file = Path(__file__).resolve().parents[2] / ".env"
    if not environment_file.is_file():
        pytest.skip("real LLM evaluation requires the developer's backend/.env")
    for name, value in dotenv_values(environment_file).items():
        if not name.startswith("ARTIFEX_LLM_") or value is None:
            continue
        if not (
            name.endswith("_PROFILE")
            or name in {"ARTIFEX_LLM_CONFIG_FILE", "ARTIFEX_LLM_TRUST_ENV_PROXY"}
        ):
            continue
        if name == "ARTIFEX_LLM_CONFIG_FILE":
            value = str((environment_file.parent / value).resolve())
        monkeypatch.setenv(name, value)
    asyncio.run(_exercise(hallucinate=False, real_llm=True))
