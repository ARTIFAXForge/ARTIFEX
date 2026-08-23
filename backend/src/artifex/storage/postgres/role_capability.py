"""PostgreSQL boundary for deterministic role-capability evolution.

The read path attributes a Skill to a posting only through
``JobVersionSkill -> JobSkillEvidence -> Evidence`` for the exact successful
extraction run.  This avoids the legacy Cartesian attribution bug while keeping
zero-skill postings in the denominator.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from typing import Any, Iterable

from sqlalchemy import and_, or_, select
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
from artifex.evolution.service_types import (
    CapabilityAnalysisInput,
    CapabilityCandidateRecord,
    CapabilityProfileItemRecord,
    CapabilityProfileRecord,
    CapabilityRunRecord,
)
from artifex.models.data_source import DataSource
from artifex.models.enums import ReviewStatus
from artifex.models.evolution import (
    EvolutionDecision,
    JobEvolutionRun,
    RoleCapabilityCandidate,
    RoleCapabilityProfileItem,
    RoleCapabilityProfileVersion,
    RoleTaxonomyRelation,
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
        job = await self._session.scalar(select(Job).where(Job.job_id == job_id))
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
        role_ids = (job_id, *child_ids)
        earliest = min(baseline_start, current_end - timedelta(days=365))
        eligible = self._eligible_runs_subquery(
            role_ids=role_ids,
            earliest=earliest,
            current_end=current_end,
            source_ids=source_ids,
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
                parent_job_id=(job_id if row["job_id"] != job_id else None),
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
            policies=policies,
            previous_items=previous_items,
        )

    def _eligible_runs_subquery(
        self,
        *,
        role_ids: tuple[str, ...],
        earliest: datetime,
        current_end: datetime,
        source_ids: Iterable[str] | None,
    ):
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
                JobVersion.job_id.in_(role_ids),
                or_(
                    RawJobPosting.published_at.is_(None),
                    and_(
                        RawJobPosting.published_at >= earliest,
                        RawJobPosting.published_at <= current_end,
                    ),
                ),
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
        input_digest = sha256(
            json.dumps(
                {
                    "job_id": analysis.role_id,
                    "base_job_version": base_job_version,
                    "source_ids": sorted(set(source_ids)),
                    "analysis_config": asdict(config),
                    "profile_hash": analysis.profile_hash,
                },
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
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
            return None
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
            return None
        if run.applied_profile_version_id is not None:
            existing = await self._read_profile(run.applied_profile_version_id)
            return _profile_record(existing) if existing is not None else None
        if not run.ready or run.status != "needs_review":
            return None

        approved = set(approved_candidate_ids)
        rejected = set(rejected_candidate_ids)
        all_ids = {item.candidate_id for item in run.candidates}
        # Review is an explicit partition.  This also permits a deliberately
        # empty published profile when every candidate is rejected (or the
        # analysis has no current items), which is necessary to represent real
        # removals without mutating prior snapshots.
        if approved & rejected or approved | rejected != all_ids:
            return None
        selected = [item for item in run.candidates if item.candidate_id in approved]
        if any(
            not item.publishable
            or item.requirement_level == "excluded"
            or item.scope not in {"exact_role", "parent_generalized"}
            for item in selected
        ):
            return None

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
    parent_job_id: str | None,
    skills: tuple[SkillObservation, ...],
) -> PostingObservation:
    return PostingObservation(
        posting_id=str(row["raw_posting_id"]),
        role_id=str(row["job_id"]),
        role_name=str(row["job_name"]),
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
