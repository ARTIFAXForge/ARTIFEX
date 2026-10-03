"""新兴岗位发现的服务编排。

流程：读取已发布岗位概念的技能画像 -> 运行确定性算法
(:func:`artifex.discovery.pipeline.run_discovery`) -> 持久化分析运行与候选 ->
返回供 API 响应的只读视图。事务边界交由 Dishka 请求作用域提交。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from artifex.discovery.pipeline import (
    DEFAULT_MIN_CLUSTER_MEMBERS,
    DEFAULT_NOVELTY_THRESHOLD,
    run_discovery,
)
from artifex.discovery.schema import DiscoveryAnalysisResult
from artifex.discovery.service_types import (
    CandidateRecord,
    DiscoveryRunRecord,
    MemberRecord,
    SkillRecord,
)
from artifex.models.emerging_role import EmergingRoleStatus
from artifex.storage.postgres.workspace_scope import get_workspace_scope
from artifex.core.settings import Settings
from artifex.storage.qdrant.catalog import (
    CatalogCorpus,
    CatalogSemanticIndex,
    CatalogSemanticUnavailable,
)


@dataclass(frozen=True, slots=True)
class RunView:
    discovery_run_id: str
    analysis_version: str
    novelty_threshold: float
    min_cluster_members: int
    listed_count: int
    novel_count: int
    cluster_count: int
    candidate_count: int


@dataclass(frozen=True, slots=True)
class MemberView:
    job_id: str
    name: str
    field: str
    novelty: float
    weight: float


@dataclass(frozen=True, slots=True)
class SkillView:
    skill_id: str
    name: str
    requirement_type: str
    weight: float
    member_count: int


@dataclass(frozen=True, slots=True)
class CandidateListView:
    candidate_id: str
    discovery_run_id: str
    name: str
    field_hint: str | None
    summary: str
    novelty: float
    coherence: float
    member_count: int
    status: str
    growing_share: float = 0.0
    dynamic_evaluated_skills: int = 0
    dynamic_sample_available: bool = False


@dataclass(frozen=True, slots=True)
class CandidateDetailView(CandidateListView):
    members: tuple[MemberView, ...] = ()
    skills: tuple[SkillView, ...] = ()
    core_responsibilities: tuple[str, ...] = ()
    application_scenarios: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CandidatePage:
    items: tuple[CandidateListView, ...]
    page: int
    page_size: int
    total: int
    has_next: bool


def _to_decimal(value: float) -> Decimal:
    return Decimal(str(round(value, 4)))


def build_run_record(
    workspace_id: str,
    result: DiscoveryAnalysisResult,
) -> DiscoveryRunRecord:
    run_id = f"run_{uuid4().hex[:16]}"
    candidates: list[CandidateRecord] = []
    for candidate in result.candidates:
        candidates.append(
            CandidateRecord(
                candidate_id=f"emr_{uuid4().hex[:16]}",
                workspace_id=workspace_id,
                discovery_run_id=run_id,
                name=candidate.name,
                field_hint=candidate.field_hint,
                summary=candidate.summary,
                novelty=candidate.novelty,
                coherence=candidate.coherence,
                member_count=len(candidate.members),
                status=EmergingRoleStatus.NEEDS_REVIEW.value,
                created_at=None,
                growing_share=float(candidate.growing_share or 0),
                dynamic_evaluated_skills=int(candidate.dynamic_evaluated_skills or 0),
                dynamic_sample_available=bool(candidate.dynamic_sample_available),
                members=tuple(
                    MemberRecord(
                        job_id=member.job_id,
                        job_version_id=member.job_version_id,
                        name=member.name,
                        field=member.field,
                        novelty=member.novelty,
                        weight=member.weight,
                        sort_order=member.sort_order,
                    )
                    for member in candidate.members
                ),
                skills=tuple(
                    SkillRecord(
                        skill_id=skill.skill_id,
                        name=skill.name,
                        requirement_type=skill.requirement_type,
                        weight=skill.weight,
                        member_count=skill.member_count,
                    )
                    for skill in candidate.skills
                ),
                core_responsibilities=tuple(candidate.core_responsibilities),
                application_scenarios=tuple(candidate.application_scenarios),
            )
        )
    return DiscoveryRunRecord(
        discovery_run_id=run_id,
        workspace_id=workspace_id,
        analysis_version=result.analysis_version,
        novelty_threshold=_to_decimal(result.novelty_threshold),
        min_cluster_members=result.min_cluster_members,
        listed_count=result.listed_count,
        novel_count=result.novel_count,
        cluster_count=result.cluster_count,
        candidate_count=result.candidate_count,
        candidates=tuple(candidates),
    )


class EmergingRoleService:
    def __init__(
        self,
        repository,
        session: AsyncSession,
        settings: Settings | None = None,
        semantic_index: CatalogSemanticIndex | None = None,
    ) -> None:
        self._repository = repository
        self._session = session
        self._semantic_index = semantic_index
        self._semantic_mode = (
            settings.emerging_role_semantic_mode
            if settings is not None and settings.embedding_enabled
            else "off"
        )
        self._semantic_top_k = (
            settings.emerging_role_semantic_top_k if settings is not None else 20
        )

    async def analyze(
        self,
        *,
        novelty_threshold: float | None = None,
        min_cluster_members: int | None = None,
    ) -> RunView:
        workspace_id = get_workspace_scope(self._session)
        listings = await self._repository.list_listings()
        # 动态能力信号：语料级技能需求趋势（可选；无时间数据时为 None，动态中性）
        skill_trends = await self._repository.list_skill_demand_trends()
        # Repository 返回的均为不可变 DTO；在 O(n^2) 计算前结束只读事务，
        # 避免 CPU 阶段长期占用 PostgreSQL 连接和 MVCC 快照。
        await self._session.rollback()
        semantic_pairs: frozenset[tuple[str, str]] | None = None
        if self._semantic_index is not None and self._semantic_mode != "off":
            try:
                recalled = await self._semantic_index.neighbor_pairs(
                    corpus=CatalogCorpus.JOB,
                    workspace_id=workspace_id,
                    document_ids=tuple(item.job_id for item in listings),
                    top_k=self._semantic_top_k,
                )
            except CatalogSemanticUnavailable as error:
                logger.warning(
                    "Emerging-role semantic recall unavailable; using skill blocking: {}",
                    type(error).__name__,
                )
            else:
                logger.info(
                    "Emerging-role semantic recall: mode={} listings={} pairs={}",
                    self._semantic_mode,
                    len(listings),
                    len(recalled),
                )
                if self._semantic_mode == "active":
                    semantic_pairs = frozenset(recalled)
        # 聚类为 O(n^2) CPU 密集计算（含 n^2/2 对的相似度与标题编辑距离），
        # 放线程池执行避免阻塞事件循环（千级 listing 时可达数十秒）
        result = await asyncio.to_thread(
            run_discovery,
            listings,
            novelty_threshold=(
                novelty_threshold if novelty_threshold is not None else DEFAULT_NOVELTY_THRESHOLD
            ),
            min_cluster_members=(
                min_cluster_members
                if min_cluster_members is not None
                else DEFAULT_MIN_CLUSTER_MEMBERS
            ),
            skill_trends=skill_trends,
            semantic_candidate_pairs=semantic_pairs,
        )
        record = build_run_record(workspace_id, result)
        await self._repository.add_run(record)
        await self._repository.flush()
        return RunView(
            discovery_run_id=record.discovery_run_id,
            analysis_version=result.analysis_version,
            novelty_threshold=float(record.novelty_threshold),
            min_cluster_members=result.min_cluster_members,
            listed_count=result.listed_count,
            novel_count=result.novel_count,
            cluster_count=result.cluster_count,
            candidate_count=result.candidate_count,
        )

    async def list_candidates(
        self,
        *,
        page: int,
        page_size: int,
    ) -> CandidatePage:
        records, total = await self._repository.list_candidates(
            page=page,
            page_size=page_size,
        )
        items = tuple(
            CandidateListView(
                candidate_id=record.candidate_id,
                discovery_run_id=record.discovery_run_id,
                name=record.name,
                field_hint=record.field_hint,
                summary=record.summary,
                novelty=record.novelty,
                coherence=record.coherence,
                member_count=record.member_count,
                status=record.status,
                growing_share=float(record.growing_share or 0),
                dynamic_evaluated_skills=int(record.dynamic_evaluated_skills or 0),
                dynamic_sample_available=bool(record.dynamic_sample_available),
            )
            for record in records
        )
        return CandidatePage(
            items=items,
            page=page,
            page_size=page_size,
            total=total,
            has_next=page * page_size < total,
        )

    async def get_candidate(
        self,
        candidate_id: str,
    ) -> CandidateDetailView | None:
        record = await self._repository.get_candidate(
            candidate_id,
        )
        if record is None:
            return None
        return self._candidate_detail(record)

    async def update_candidate(
        self,
        candidate_id: str,
        *,
        name: str | None = None,
        summary: str | None = None,
        status: str | None = None,
    ) -> CandidateDetailView | None:
        """编辑既有候选（名称/摘要/状态），返回更新后的完整候选；不存在返回 None。"""
        record = await self._repository.update_candidate(
            candidate_id,
            name=name,
            summary=summary,
            status=status,
        )
        if record is None:
            return None
        return self._candidate_detail(record)

    def _candidate_detail(self, record) -> CandidateDetailView:
        return CandidateDetailView(
            candidate_id=record.candidate_id,
            discovery_run_id=record.discovery_run_id,
            name=record.name,
            field_hint=record.field_hint,
            summary=record.summary,
            novelty=record.novelty,
            coherence=record.coherence,
            member_count=record.member_count,
            status=record.status,
            growing_share=float(record.growing_share or 0),
            dynamic_evaluated_skills=int(record.dynamic_evaluated_skills or 0),
            dynamic_sample_available=bool(record.dynamic_sample_available),
            members=tuple(
                MemberView(
                    job_id=member.job_id,
                    name=member.name,
                    field=member.field,
                    novelty=member.novelty,
                    weight=member.weight,
                )
                for member in record.members
            ),
            skills=tuple(
                SkillView(
                    skill_id=skill.skill_id,
                    name=skill.name,
                    requirement_type=skill.requirement_type,
                    weight=skill.weight,
                    member_count=skill.member_count,
                )
                for skill in record.skills
            ),
            core_responsibilities=tuple(record.core_responsibilities),
            application_scenarios=tuple(record.application_scenarios),
        )


__all__ = [
    "CandidateDetailView",
    "CandidateListView",
    "CandidatePage",
    "EmergingRoleService",
    "MemberView",
    "RunView",
    "SkillView",
    "build_run_record",
]
