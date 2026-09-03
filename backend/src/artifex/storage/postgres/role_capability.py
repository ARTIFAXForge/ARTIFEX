"""PostgreSQL boundary for deterministic role-capability evolution.

The read path attributes a Skill to a posting only through
``JobVersionSkill -> JobSkillEvidence -> Evidence`` for the exact successful
extraction run.  This avoids the legacy Cartesian attribution bug while keeping
zero-skill postings in the denominator.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime
from hashlib import sha256
import json
from typing import Any, Iterable

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from artifex.evolution.capability_schema import (
    CapabilityEvolutionConfig,
    CapabilityProfileAnalysis,
    ExtractionCohort,
    PostingObservation,
    PreviousProfileItem,
    SkillObservation,
    SkillProfilePolicy as SkillProfilePolicyValue,
)
from artifex.evolution.errors import (
    JobEvolutionApprovalConflictError,
    JobEvolutionJobNotFoundError,
    JobEvolutionRunNotFoundError,
)
from artifex.evolution.service_types import (
    CapabilityAnalysisInput,
    CapabilityCandidateRecord,
    CapabilityProfileItemRecord,
    CapabilityProfileRecord,
    CapabilityRunRecord,
    CapabilitySupplementRecord,
    CapabilityWebRetrievalRecord,
)
from artifex.models.data_source import DataSource
from artifex.models.enums import ReviewStatus
from artifex.models.evolution import (
    CapabilitySupplementStatus,
    EvolutionDecision,
    JobEvolutionRun,
    RoleCapabilityCandidate,
    RoleCapabilityProfileItem,
    RoleCapabilityProfileVersion,
    RoleCapabilitySupplementRun,
    RoleTaxonomyRelation,
    RoleCapabilityWebRetrieval,
    SkillProfilePolicy,
)
from artifex.models.extraction import Evidence, ExtractionRun, ExtractionStatus
from artifex.models.job import Job, JobSkillEvidence, JobVersion, JobVersionSkill
from artifex.models.raw_job_posting import RawJobPosting
from artifex.models.skill import Skill


_CURATED_STATUSES = (
    ReviewStatus.PUBLISHED.value,
    ReviewStatus.APPROVED.value,
)
_SOURCE_WEIGHTS = {"high": 1.0, "medium": 0.8, "low": 0.5}


def _stable_id(prefix: str, *parts: str) -> str:
    digest = sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:32]
    return f"{prefix}_{digest}"


def _analysis_input_digest(
    *,
    source_ids: Iterable[str],
    base_job_version: int,
    analysis: CapabilityProfileAnalysis,
    config: CapabilityEvolutionConfig,
) -> str:
    payload = {
        "job_id": analysis.role_id,
        "base_job_version": base_job_version,
        "source_ids": sorted(set(source_ids)),
        "analysis_config": asdict(config),
        # The profile hash includes both requested windows, selected cohort,
        # diagnostics, candidate items and events.  Replays of the exact same
        # effective input therefore share one durable run.
        "profile_hash": analysis.profile_hash,
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


class RoleCapabilityRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def load_analysis_input(
        self,
        *,
        job_id: str,
        baseline_start: datetime,
        current_end: datetime,
        source_ids: Iterable[str] | None,
    ) -> CapabilityAnalysisInput | None:
        job = await self._session.scalar(
            select(Job).where(Job.job_id == job_id)
        )
        if job is None:
            return None

        child_rows = (
            await self._session.execute(
                select(RoleTaxonomyRelation.child_job_id).where(
                    RoleTaxonomyRelation.parent_job_id == job_id,
                    RoleTaxonomyRelation.relation_type == "specialization",
                    RoleTaxonomyRelation.confidence >= 0.75,
                )
            )
        ).scalars()
        child_ids = tuple(sorted(set(child_rows)))
        is_leaf_role = not child_ids
        role_ids = (job_id, *child_ids)
        earliest = baseline_start
        eligible = self._eligible_runs_subquery(
            role_ids=role_ids,
            earliest=earliest,
            current_end=current_end,
            source_ids=source_ids,
            target_job_name=job.normalized_name,
            target_field=job.field,
            target_level=job.level,
            include_logical_leaf=is_leaf_role,
        )
        posting_rows = (await self._session.execute(select(eligible))).mappings().all()

        skill_rows = (
            (
                await self._session.execute(
                    select(
                        eligible.c.extraction_id,
                        JobVersionSkill.skill_id,
                        Skill.name.label("skill_name"),
                        JobVersionSkill.confidence.label("skill_confidence"),
                        JobVersionSkill.requirement_type,
                        Evidence.evidence_id,
                        Evidence.text_span,
                    )
                    .select_from(eligible)
                    .join(
                        JobVersionSkill,
                        JobVersionSkill.job_version_id == eligible.c.job_version_id,
                    )
                    .join(Skill, Skill.skill_id == JobVersionSkill.skill_id)
                    .join(
                        JobSkillEvidence,
                        JobSkillEvidence.job_version_skill_id
                        == JobVersionSkill.job_version_skill_id,
                    )
                    .join(
                        Evidence,
                        and_(
                            Evidence.evidence_id == JobSkillEvidence.evidence_id,
                            Evidence.extraction_id == eligible.c.extraction_id,
                            Evidence.raw_posting_id == eligible.c.raw_posting_id,
                        ),
                    )
                )
            )
            .mappings()
            .all()
        )
        skills_by_run = _group_skills(skill_rows)
        observations = tuple(
            _posting_observation(
                row,
                role_id=(
                    str(row["job_id"]) if str(row["job_id"]) in child_ids else job_id
                ),
                role_name=(
                    str(row["job_name"])
                    if str(row["job_id"]) in child_ids
                    else job.normalized_name
                ),
                parent_job_id=(job_id if str(row["job_id"]) in child_ids else None),
                skills=skills_by_run.get(str(row["extraction_id"]), ()),
            )
            for row in posting_rows
        )

        policies = await self._read_policies()
        previous_items = await self._read_previous_items(job_id)
        return CapabilityAnalysisInput(
            job_id=job_id,
            job_name=job.normalized_name,
            base_job_version=job.current_version,
            observations=observations,
            role_field=job.field,
            role_level=job.level,
            is_leaf_role=is_leaf_role,
            policies=policies,
            previous_items=previous_items,
        )

    async def lock_job_for_analysis(
        self,
        *,
        job_id: str,
        expected_version: int,
    ) -> bool:
        """Fence persistence after expensive analysis without holding the lock during it."""

        job = await self._session.scalar(
            select(Job).where(Job.job_id == job_id).with_for_update()
        )
        return job is not None and job.current_version == expected_version

    def _eligible_runs_subquery(
        self,
        *,
        role_ids: tuple[str, ...],
        earliest: datetime,
        current_end: datetime,
        source_ids: Iterable[str] | None,
        target_job_name: str,
        target_field: str,
        target_level: str,
        include_logical_leaf: bool,
    ):
        role_filters = [JobVersion.job_id.in_(role_ids)]
        if include_logical_leaf:
            role_filters.append(
                and_(
                    Job.identity_type == "source_posting",
                    Job.normalized_name == target_job_name,
                    Job.field == target_field,
                    Job.level == target_level,
                )
            )
        statement = (
            select(
                ExtractionRun.extraction_id.label("extraction_id"),
                ExtractionRun.raw_posting_id.label("raw_posting_id"),
                ExtractionRun.job_version_id.label("job_version_id"),
                ExtractionRun.model_name.label("model_name"),
                ExtractionRun.prompt_version.label("prompt_version"),
                ExtractionRun.schema_version.label("schema_version"),
                ExtractionRun.normalizer_version.label("normalizer_version"),
                JobVersion.job_id.label("job_id"),
                Job.normalized_name.label("job_name"),
                JobVersion.confidence.label("role_confidence"),
                RawJobPosting.published_at.label("published_at"),
                RawJobPosting.collected_at.label("collected_at"),
                RawJobPosting.source_id.label("source_id"),
                DataSource.trust_level.label("trust_level"),
                RawJobPosting.company.label("company"),
                RawJobPosting.content_hash.label("content_hash"),
                RawJobPosting.title.label("title"),
            )
            .select_from(ExtractionRun)
            .join(
                JobVersion,
                JobVersion.job_version_id == ExtractionRun.job_version_id,
            )
            .join(Job, Job.job_id == JobVersion.job_id)
            .join(
                RawJobPosting,
                RawJobPosting.raw_posting_id == ExtractionRun.raw_posting_id,
            )
            .join(DataSource, DataSource.source_id == RawJobPosting.source_id)
            .where(
                ExtractionRun.status == ExtractionStatus.SUCCEEDED.value,
                JobVersion.review_status.in_(_CURATED_STATUSES),
                or_(*role_filters),
                func.coalesce(
                    RawJobPosting.published_at,
                    RawJobPosting.collected_at,
                ).between(earliest, current_end),
            )
        )
        normalized_sources = tuple(sorted(set(source_ids or ())))
        if normalized_sources:
            statement = statement.where(RawJobPosting.source_id.in_(normalized_sources))
        return statement.subquery("eligible_role_capability_runs")

    async def _read_policies(self) -> tuple[SkillProfilePolicyValue, ...]:
        rows = (
            await self._session.execute(
                select(SkillProfilePolicy).order_by(SkillProfilePolicy.skill_id)
            )
        ).scalars()
        return tuple(
            SkillProfilePolicyValue(
                skill_id=row.skill_id,
                semantic_class=row.semantic_class,  # type: ignore[arg-type]
                generic_context=row.generic_context,
                profile_eligible=row.profile_eligible,
                requires_context_resolution=row.requires_context_resolution,
                context_family=row.context_family,
                rule_version=row.rule_version,
            )
            for row in rows
        )

    async def _read_previous_items(
        self, job_id: str
    ) -> tuple[PreviousProfileItem, ...]:
        profile = await self._session.scalar(
            select(RoleCapabilityProfileVersion)
            .where(RoleCapabilityProfileVersion.job_id == job_id)
            .order_by(RoleCapabilityProfileVersion.version.desc())
            .limit(1)
            .options(selectinload(RoleCapabilityProfileVersion.items))
        )
        if profile is None:
            return ()
        return tuple(
            PreviousProfileItem(
                item_type=item.item_type,  # type: ignore[arg-type]
                item_id=item.item_id,
                requirement_level=item.requirement_level,  # type: ignore[arg-type]
                trend_state=item.trend_state,  # type: ignore[arg-type]
                scope=item.scope,  # type: ignore[arg-type]
                name=item.name,
            )
            for item in profile.items
        )

    async def save_analysis(
        self,
        *,
        evolution_id: str,
        workspace_id: str,
        source_ids: Iterable[str],
        base_job_version: int,
        min_confidence: float,
        analysis: CapabilityProfileAnalysis,
        config: CapabilityEvolutionConfig,
    ) -> None:
        diagnostics = analysis.diagnostics
        input_digest = _analysis_input_digest(
            source_ids=source_ids,
            base_job_version=base_job_version,
            analysis=analysis,
            config=config,
        )
        run = JobEvolutionRun(
            evolution_id=evolution_id,
            workspace_id=workspace_id,
            job_id=analysis.role_id,
            job_name=analysis.role_name,
            base_job_version=base_job_version,
            source_ids=sorted(set(source_ids)),
            baseline_start=analysis.baseline_start.date(),
            baseline_end=analysis.baseline_end.date(),
            current_start=analysis.current_start.date(),
            current_end=analysis.current_end.date(),
            confidence_min=min_confidence,
            status="needs_review" if diagnostics.ready else "blocked",
            baseline_posting_count=diagnostics.baseline_selected_count,
            current_posting_count=diagnostics.current_selected_count,
            skills_evaluated=len(analysis.items),
            change_count=len(analysis.events),
            applied_job_version=None,
            analysis_version=analysis.algorithm_version,
            input_digest=input_digest,
            readiness=diagnostics.to_dict(),
            analysis_config=asdict(config),
            analysis_diagnostics=diagnostics.to_dict(),
            analysis_events=[event.to_dict() for event in analysis.events],
            analysis_profile_hash=analysis.profile_hash,
            ready=diagnostics.ready,
            applied_profile_version_id=None,
            reviewer=None,
            review_note=None,
        )
        for item in analysis.items:
            payload = item.to_dict()
            run.candidates.append(
                RoleCapabilityCandidate(
                    candidate_id=_stable_id(
                        "capcand", evolution_id, item.item_type, item.item_id
                    ),
                    workspace_id=workspace_id,
                    item_type=item.item_type,
                    item_id=item.item_id,
                    name=item.name,
                    requirement_level=item.requirement_level,
                    trend_state=item.trend_state,
                    scope=item.scope,
                    confidence=item.confidence,
                    publishable=item.publishable,
                    decision=EvolutionDecision.PENDING.value,
                    payload=payload,
                )
            )
        self._session.add(run)
        await self._session.flush()

    async def get_run_for_analysis(
        self,
        *,
        source_ids: Iterable[str],
        base_job_version: int,
        analysis: CapabilityProfileAnalysis,
        config: CapabilityEvolutionConfig,
    ) -> CapabilityRunRecord | None:
        input_digest = _analysis_input_digest(
            source_ids=source_ids,
            base_job_version=base_job_version,
            analysis=analysis,
            config=config,
        )
        run = await self._session.scalar(
            select(JobEvolutionRun)
            .where(
                JobEvolutionRun.job_id == analysis.role_id,
                JobEvolutionRun.input_digest == input_digest,
            )
            .options(selectinload(JobEvolutionRun.candidates))
        )
        return _run_record(run) if run is not None else None

    async def enqueue_supplement(
        self,
        *,
        workspace_id: str,
        source_evolution_id: str,
        job_id: str,
        job_name: str,
        role_field: str,
        role_level: str,
        baseline_start: datetime,
        baseline_end: datetime,
        current_start: datetime,
        current_end: datetime,
        min_confidence: float,
        target_cohort: ExtractionCohort,
        dedupe_key: str,
        trigger_reason_codes: Iterable[str],
        trigger_diagnostics: dict[str, Any],
        now: datetime,
    ) -> CapabilitySupplementRecord:
        supplement_run_id = _stable_id("capsup", workspace_id, dedupe_key)
        await self._session.execute(
            postgres_insert(RoleCapabilitySupplementRun)
            .values(
                supplement_run_id=supplement_run_id,
                workspace_id=workspace_id,
                source_evolution_id=source_evolution_id,
                job_id=job_id,
                job_name=job_name,
                role_field=role_field,
                role_level=role_level,
                baseline_start=baseline_start.date(),
                baseline_end=baseline_end.date(),
                current_start=current_start.date(),
                current_end=current_end.date(),
                min_confidence=min_confidence,
                target_cohort=target_cohort.to_dict(),
                status=CapabilitySupplementStatus.PENDING.value,
                dedupe_key=dedupe_key,
                trigger_reason_codes=sorted(set(trigger_reason_codes)),
                trigger_diagnostics=trigger_diagnostics,
                search_log=[],
                result_ready=False,
                next_check_at=now,
                attempt_count=0,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(
                constraint="uq_role_capability_supplement_runs_dedupe"
            )
        )
        run = await self._session.scalar(
            select(RoleCapabilitySupplementRun).where(
                RoleCapabilitySupplementRun.dedupe_key == dedupe_key
            )
        )
        if run is None:
            raise RuntimeError("岗位能力 WebSearch 补齐任务创建失败")
        return await self._supplement_record(run)

    async def get_supplement(
        self,
        *,
        job_id: str,
        supplement_run_id: str,
    ) -> CapabilitySupplementRecord | None:
        run = await self._session.scalar(
            select(RoleCapabilitySupplementRun).where(
                RoleCapabilitySupplementRun.supplement_run_id == supplement_run_id,
                RoleCapabilitySupplementRun.job_id == job_id,
            )
        )
        return await self._supplement_record(run) if run is not None else None

    async def _supplement_record(
        self,
        run: RoleCapabilitySupplementRun,
    ) -> CapabilitySupplementRecord:
        retrievals = list(
            (
                await self._session.scalars(
                    select(RoleCapabilityWebRetrieval)
                    .where(
                        RoleCapabilityWebRetrieval.supplement_run_id
                        == run.supplement_run_id
                    )
                    .order_by(
                        RoleCapabilityWebRetrieval.target_window.asc(),
                        RoleCapabilityWebRetrieval.query.asc(),
                        RoleCapabilityWebRetrieval.search_rank.asc(),
                        RoleCapabilityWebRetrieval.retrieval_id.asc(),
                    )
                )
            ).all()
        )
        return _supplement_record(run, retrievals)

    async def get_latest_run(self, job_id: str) -> CapabilityRunRecord | None:
        run = await self._session.scalar(
            select(JobEvolutionRun)
            .where(JobEvolutionRun.job_id == job_id)
            .order_by(JobEvolutionRun.created_at.desc())
            .limit(1)
            .options(selectinload(JobEvolutionRun.candidates))
        )
        return _run_record(run) if run is not None else None

    async def publish_profile(
        self,
        *,
        job_id: str,
        evolution_id: str,
        reviewer: str,
        approved_candidate_ids: Iterable[str],
        rejected_candidate_ids: Iterable[str],
        review_note: str | None,
    ) -> CapabilityProfileRecord | None:
        # The Job row is the aggregate lock for profile version allocation.
        job = await self._session.scalar(
            select(Job).where(Job.job_id == job_id).with_for_update()
        )
        if job is None:
            raise JobEvolutionJobNotFoundError(job_id)
        run = await self._session.scalar(
            select(JobEvolutionRun)
            .where(
                JobEvolutionRun.evolution_id == evolution_id,
                JobEvolutionRun.job_id == job_id,
            )
            .with_for_update()
            .options(selectinload(JobEvolutionRun.candidates))
        )
        if run is None:
            raise JobEvolutionRunNotFoundError(evolution_id)
        if run.applied_profile_version_id is not None:
            existing = await self._read_profile(run.applied_profile_version_id)
            if existing is None:
                raise JobEvolutionApprovalConflictError(
                    "演化运行已关联的能力画像不存在"
                )
            return _profile_record(existing)
        if not run.ready or run.status != "needs_review":
            raise JobEvolutionApprovalConflictError(
                f"状态为 {run.status!r} 的演化运行不能审批"
            )

        approved = set(approved_candidate_ids)
        rejected = set(rejected_candidate_ids)
        all_ids = {item.candidate_id for item in run.candidates}
        # Review is an explicit partition.  This also permits a deliberately
        # empty published profile when every candidate is rejected (or the
        # analysis has no current items), which is necessary to represent real
        # removals without mutating prior snapshots.
        if approved & rejected:
            raise JobEvolutionApprovalConflictError("同一候选不能同时通过和拒绝")
        if approved | rejected != all_ids:
            missing = sorted(all_ids - (approved | rejected))
            unknown = sorted((approved | rejected) - all_ids)
            raise JobEvolutionApprovalConflictError(
                "审批必须完整覆盖本次运行的候选；"
                f"missing={missing!r}, unknown={unknown!r}"
            )
        selected = [item for item in run.candidates if item.candidate_id in approved]
        if any(
            not item.publishable
            or item.requirement_level == "excluded"
            or item.scope not in {"exact_role", "parent_generalized"}
            for item in selected
        ):
            raise JobEvolutionApprovalConflictError(
                "审批集包含不可发布或非本岗位范围的候选"
            )

        previous = await self._session.scalar(
            select(RoleCapabilityProfileVersion)
            .where(RoleCapabilityProfileVersion.job_id == job_id)
            .order_by(RoleCapabilityProfileVersion.version.desc())
            .limit(1)
        )
        version = (previous.version if previous is not None else 0) + 1
        profile_hash = _published_profile_hash(run, selected)
        profile_id = _stable_id("capprof", job_id, evolution_id, profile_hash)
        profile = RoleCapabilityProfileVersion(
            profile_version_id=profile_id,
            workspace_id=run.workspace_id,
            job_id=job_id,
            source_evolution_id=evolution_id,
            previous_profile_version_id=(
                previous.profile_version_id if previous is not None else None
            ),
            version=version,
            profile_hash=profile_hash,
            algorithm_version=run.analysis_version,
            status="published",
            published_by=reviewer,
            publish_note=review_note,
        )
        for candidate in sorted(
            selected, key=lambda item: (item.item_type, item.item_id)
        ):
            profile.items.append(
                RoleCapabilityProfileItem(
                    profile_item_id=_stable_id(
                        "capitem", profile_id, candidate.item_type, candidate.item_id
                    ),
                    workspace_id=run.workspace_id,
                    item_type=candidate.item_type,
                    item_id=candidate.item_id,
                    name=candidate.name,
                    requirement_level=candidate.requirement_level,
                    trend_state=candidate.trend_state,
                    scope=candidate.scope,
                    confidence=candidate.confidence,
                    payload=candidate.payload,
                )
            )
        # ``JobEvolutionRun.applied_profile_version_id`` uses an ALTER-created
        # FK and has no ORM relationship dependency.  Materialize the immutable
        # snapshot first, then point the run at it; both flushes remain inside
        # the caller's single transaction and roll back together on failure.
        self._session.add(profile)
        await self._session.flush()
        for candidate in run.candidates:
            candidate.decision = (
                EvolutionDecision.APPROVED.value
                if candidate.candidate_id in approved
                else EvolutionDecision.REJECTED.value
            )
        run.status = ReviewStatus.APPROVED.value
        run.reviewer = reviewer
        run.review_note = review_note
        run.approved_at = datetime.now(UTC)
        run.applied_profile_version_id = profile_id
        await self._session.flush()
        return _profile_record(profile)

    async def get_latest_profile(self, job_id: str) -> CapabilityProfileRecord | None:
        profile = await self._session.scalar(
            select(RoleCapabilityProfileVersion)
            .where(RoleCapabilityProfileVersion.job_id == job_id)
            .order_by(RoleCapabilityProfileVersion.version.desc())
            .limit(1)
            .options(selectinload(RoleCapabilityProfileVersion.items))
        )
        return _profile_record(profile) if profile is not None else None

    async def _read_profile(
        self, profile_version_id: str
    ) -> RoleCapabilityProfileVersion | None:
        return await self._session.scalar(
            select(RoleCapabilityProfileVersion)
            .where(
                RoleCapabilityProfileVersion.profile_version_id == profile_version_id
            )
            .options(selectinload(RoleCapabilityProfileVersion.items))
        )


def _group_skills(rows) -> dict[str, tuple[SkillObservation, ...]]:
    values: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (str(row["extraction_id"]), str(row["skill_id"]))
        item = values.setdefault(
            key,
            {
                "skill_name": str(row["skill_name"]),
                "confidence": float(row["skill_confidence"]),
                "requirement_type": str(row["requirement_type"]),
                "evidence_ids": set(),
                "evidence_texts": set(),
            },
        )
        item["confidence"] = max(item["confidence"], float(row["skill_confidence"]))
        item["evidence_ids"].add(str(row["evidence_id"]))
        if row["text_span"]:
            item["evidence_texts"].add(str(row["text_span"]))
    by_run: dict[str, list[SkillObservation]] = defaultdict(list)
    for (extraction_id, skill_id), item in sorted(values.items()):
        by_run[extraction_id].append(
            SkillObservation(
                skill_id=skill_id,
                skill_name=item["skill_name"],
                confidence=item["confidence"],
                requirement_type=item["requirement_type"],  # type: ignore[arg-type]
                evidence_ids=tuple(sorted(item["evidence_ids"])),
                evidence_texts=tuple(sorted(item["evidence_texts"])),
            )
        )
    return {key: tuple(items) for key, items in by_run.items()}


def _posting_observation(
    row,
    *,
    role_id: str,
    role_name: str,
    parent_job_id: str | None,
    skills: tuple[SkillObservation, ...],
) -> PostingObservation:
    return PostingObservation(
        posting_id=str(row["raw_posting_id"]),
        role_id=role_id,
        role_name=role_name,
        parent_role_id=parent_job_id,
        published_at=row["published_at"],
        collected_at=row["collected_at"],
        source_id=str(row["source_id"]),
        source_weight=_SOURCE_WEIGHTS.get(str(row["trust_level"]), 0.5),
        company=row["company"],
        content_hash=str(row["content_hash"]),
        role_confidence=float(row["role_confidence"]),
        cohort=ExtractionCohort(
            model_name=str(row["model_name"]),
            prompt_version=str(row["prompt_version"]),
            schema_version=str(row["schema_version"]),
            normalizer_version=(
                str(row["normalizer_version"])
                if row["normalizer_version"] is not None
                else None
            ),
        ),
        skills=skills,
        title=str(row["title"]),
    )


def _run_record(run: JobEvolutionRun) -> CapabilityRunRecord:
    return CapabilityRunRecord(
        evolution_id=run.evolution_id,
        job_id=run.job_id,
        job_name=run.job_name,
        baseline_start=run.baseline_start,
        baseline_end=run.baseline_end,
        current_start=run.current_start,
        current_end=run.current_end,
        status=run.status,
        ready=run.ready,
        analysis_version=run.analysis_version,
        profile_hash=run.analysis_profile_hash,
        diagnostics=dict(run.analysis_diagnostics),
        events=tuple(dict(item) for item in run.analysis_events),
        candidates=tuple(
            CapabilityCandidateRecord(
                candidate_id=item.candidate_id,
                item_type=item.item_type,
                item_id=item.item_id,
                name=item.name,
                requirement_level=item.requirement_level,
                trend_state=item.trend_state,
                scope=item.scope,
                confidence=float(item.confidence),
                publishable=item.publishable,
                decision=item.decision,
                payload=dict(item.payload),
            )
            for item in run.candidates
        ),
        applied_profile_version_id=run.applied_profile_version_id,
        created_at=run.created_at,
    )


def _profile_record(
    profile: RoleCapabilityProfileVersion,
) -> CapabilityProfileRecord:
    return CapabilityProfileRecord(
        profile_version_id=profile.profile_version_id,
        job_id=profile.job_id,
        version=profile.version,
        profile_hash=profile.profile_hash,
        algorithm_version=profile.algorithm_version,
        source_evolution_id=profile.source_evolution_id,
        previous_profile_version_id=profile.previous_profile_version_id,
        published_by=profile.published_by,
        publish_note=profile.publish_note,
        published_at=profile.published_at,
        items=tuple(
            CapabilityProfileItemRecord(
                item_type=item.item_type,
                item_id=item.item_id,
                name=item.name,
                requirement_level=item.requirement_level,
                trend_state=item.trend_state,
                scope=item.scope,
                confidence=float(item.confidence),
                payload=dict(item.payload),
            )
            for item in profile.items
        ),
    )


def _supplement_record(
    run: RoleCapabilitySupplementRun,
    retrievals: Iterable[RoleCapabilityWebRetrieval],
) -> CapabilitySupplementRecord:
    return CapabilitySupplementRecord(
        supplement_run_id=run.supplement_run_id,
        source_evolution_id=run.source_evolution_id,
        result_evolution_id=run.result_evolution_id,
        job_id=run.job_id,
        job_name=run.job_name,
        role_field=run.role_field,
        role_level=run.role_level,
        baseline_start=run.baseline_start,
        baseline_end=run.baseline_end,
        current_start=run.current_start,
        current_end=run.current_end,
        min_confidence=float(run.min_confidence),
        target_cohort=dict(run.target_cohort),
        status=run.status,
        trigger_reason_codes=tuple(run.trigger_reason_codes),
        trigger_diagnostics=dict(run.trigger_diagnostics),
        search_log=tuple(dict(item) for item in run.search_log),
        result_ready=run.result_ready,
        error_code=run.error_code,
        error_message=run.error_message,
        attempt_count=run.attempt_count,
        failure_count=run.failure_count,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
        retrievals=tuple(
            CapabilityWebRetrievalRecord(
                retrieval_id=item.retrieval_id,
                target_window=item.target_window,
                observed_window=item.observed_window,
                origin=item.origin,
                query=item.query,
                provider=item.provider,
                search_rank=item.search_rank,
                result_title=item.result_title,
                result_snippet=item.result_snippet,
                result_source=item.result_source,
                requested_url=item.requested_url,
                final_url=item.final_url,
                source_domain=item.source_domain,
                status=item.status,
                http_status_code=item.http_status_code,
                content_type=item.content_type,
                content_digest=item.content_digest,
                content_bytes=item.content_bytes,
                observed_title=item.observed_title,
                observed_company=item.observed_company,
                observed_location=item.observed_location,
                observed_published_at=item.observed_published_at,
                source_id=item.source_id,
                import_task_id=item.import_task_id,
                import_retry_count=item.import_retry_count,
                import_attempts=tuple(dict(value) for value in item.import_attempts),
                next_import_retry_at=item.next_import_retry_at,
                raw_posting_id=item.raw_posting_id,
                extraction_id=item.extraction_id,
                matched_job_id=item.matched_job_id,
                job_version_id=item.job_version_id,
                fetch_mode=item.fetch_mode,
                crawl4ai_used=item.crawl4ai_used,
                duplicate_content=item.duplicate_content,
                role_match_confidence=(
                    float(item.role_match_confidence)
                    if item.role_match_confidence is not None
                    else None
                ),
                extraction_cohort=(
                    dict(item.extraction_cohort)
                    if item.extraction_cohort is not None
                    else None
                ),
                decision_reason_codes=tuple(item.decision_reason_codes),
                error_code=item.error_code,
                error_message=item.error_message,
                searched_at=item.searched_at,
                fetched_at=item.fetched_at,
            )
            for item in retrievals
        ),
    )


def _published_profile_hash(
    run: JobEvolutionRun,
    candidates: list[RoleCapabilityCandidate],
) -> str:
    value = {
        "algorithm_version": run.analysis_version,
        "source_analysis_hash": run.analysis_profile_hash,
        "items": [
            item.payload
            for item in sorted(
                candidates, key=lambda item: (item.item_type, item.item_id)
            )
        ],
    }
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


__all__ = ["RoleCapabilityRepository"]
