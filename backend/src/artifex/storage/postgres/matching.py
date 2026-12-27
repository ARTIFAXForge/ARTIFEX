from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from typing import TYPE_CHECKING

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from artifex.models.job import Job, JobVersion
from artifex.models.matching import (
    LearningPath,
    LearningPathProgressEvent,
    LearningPathStep,
    MatchResult,
    Recommendation,
    RecommendationItem,
)

if TYPE_CHECKING:
    from artifex.matching.evidence_engine import EvidenceMatchReport
from artifex.storage.postgres.sql_dialect import is_mysql
from artifex.models.matching_evidence import (
    EvidenceBuildStatus,
    JobMatchRequirement,
    JobSuccessProfileBuildRun,
    MatchRequirementAssessment,
)


_EVIDENCE_REPORT_CHILD_BATCH_SIZE = 500


@dataclass(frozen=True, slots=True)
class MatchListItemRow:
    match: MatchResult
    job_title: str | None


@dataclass(frozen=True, slots=True)
class MatchListResult:
    items: list[MatchListItemRow]
    total: int
    page: int
    page_size: int


@dataclass(frozen=True, slots=True)
class RecommendationRow:
    recommendation_id: str
    match_id: str
    created_at: datetime
    items: list[RecommendationItem]
    planning_metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LearningPathRow:
    learning_path_id: str
    match_id: str
    created_at: datetime
    steps: list[LearningPathStep]
    planning_metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LearningPathProgressEventRow:
    event: LearningPathProgressEvent
    assessment_match: MatchResult | None


class MatchingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_match_result(self, match: MatchResult) -> None:
        self._session.add(match)

    def add_recommendation(self, recommendation: Recommendation) -> None:
        self._session.add(recommendation)

    def add_recommendation_items(self, items: list[RecommendationItem]) -> None:
        self._session.add_all(items)

    def add_learning_path(self, learning_path: LearningPath) -> None:
        self._session.add(learning_path)

    def add_learning_path_steps(self, steps: list[LearningPathStep]) -> None:
        self._session.add_all(steps)

    def add_learning_path_progress_event(
        self,
        event: LearningPathProgressEvent,
    ) -> None:
        self._session.add(event)

    async def flush(self) -> None:
        await self._session.flush()

    async def get_job_success_profile(
        self,
        *,
        workspace_id: str,
        job_version_id: str,
        builder_version: str,
    ) -> dict[str, object] | None:
        profile = await self._session.scalar(
            select(JobSuccessProfileBuildRun.profile).where(
                JobSuccessProfileBuildRun.workspace_id == workspace_id,
                JobSuccessProfileBuildRun.job_version_id == job_version_id,
                JobSuccessProfileBuildRun.builder_version == builder_version,
                JobSuccessProfileBuildRun.status == EvidenceBuildStatus.SUCCEEDED.value,
            )
        )
        return dict(profile) if isinstance(profile, dict) else None

    async def persist_evidence_report(
        self,
        *,
        workspace_id: str,
        match_id: str,
        report: EvidenceMatchReport,
        evidence_run_id: str | None,
    ) -> None:
        profile = report.job_profile
        profile_values = {
            "workspace_id": workspace_id,
            "job_profile_run_id": profile.job_profile_run_id,
            "job_id": profile.job_id,
            "job_version_id": profile.job_version_id,
            "status": EvidenceBuildStatus.SUCCEEDED.value,
            "builder_version": profile.builder_version,
            "profile": profile.model_dump(mode="json"),
            "finished_at": datetime.now(UTC),
        }
        mysql = is_mysql(self._session)
        if mysql:
            profile_insert = mysql_insert(JobSuccessProfileBuildRun).values(
                **profile_values
            )
            if getattr(profile, "skill_group_prompt_version", None):
                profile_statement = profile_insert.on_duplicate_key_update(
                    status=profile_insert.inserted.status,
                    profile=profile_insert.inserted.profile,
                    finished_at=profile_insert.inserted.finished_at,
                )
            else:
                profile_statement = profile_insert.prefix_with("IGNORE")
        else:
            profile_insert = postgresql_insert(JobSuccessProfileBuildRun).values(
                **profile_values
            )
            if getattr(profile, "skill_group_prompt_version", None):
                profile_statement = profile_insert.on_conflict_do_update(
                    index_elements=[JobSuccessProfileBuildRun.job_profile_run_id],
                    set_={
                        "status": profile_insert.excluded.status,
                        "profile": profile_insert.excluded.profile,
                        "finished_at": profile_insert.excluded.finished_at,
                    },
                )
            else:
                # A temporary grouping failure is still persisted so requirement and
                # assessment foreign keys remain auditable, but it must never replace
                # an already enriched profile. A later successful build upgrades it.
                profile_statement = profile_insert.on_conflict_do_nothing(
                    index_elements=[JobSuccessProfileBuildRun.job_profile_run_id]
                )
        await self._session.execute(profile_statement)
        requirement_values: dict[str, dict[str, object]] = {
            requirement.requirement_id: {
                "workspace_id": workspace_id,
                "requirement_id": requirement.requirement_id,
                "job_profile_run_id": profile.job_profile_run_id,
                "category": requirement.category.value,
                "necessity": requirement.necessity.value,
                "priority": requirement.priority,
                "statement": requirement.statement,
                "canonical_skill_id": requirement.canonical_skill_id,
                "requirement_data": requirement.model_dump(mode="json"),
            }
            for requirement in profile.requirements
        }
        for batch in _batches(
            tuple(requirement_values.values()),
            _EVIDENCE_REPORT_CHILD_BATCH_SIZE,
        ):
            if mysql:
                statement = mysql_insert(JobMatchRequirement).prefix_with("IGNORE").values(batch)
            else:
                statement = (
                    postgresql_insert(JobMatchRequirement)
                    .values(batch)
                    .on_conflict_do_nothing(
                        index_elements=[JobMatchRequirement.requirement_id]
                    )
                )
            await self._session.execute(statement)
        assessment_values: dict[str, dict[str, object]] = {}
        for assessment in report.assessments:
            assessment_id = (
                "assessment_"
                + sha256(
                    (match_id + "\x1f" + assessment.requirement_id).encode("utf-8")
                ).hexdigest()[:24]
            )
            assessment_values[assessment_id] = {
                "workspace_id": workspace_id,
                "assessment_id": assessment_id,
                "match_id": match_id,
                "requirement_id": assessment.requirement_id,
                "evidence_run_id": evidence_run_id,
                "verdict": assessment.verdict.value,
                "confidence": Decimal(str(assessment.confidence)),
                "assessment_data": assessment.model_dump(mode="json"),
            }
        for batch in _batches(
            tuple(assessment_values.values()),
            _EVIDENCE_REPORT_CHILD_BATCH_SIZE,
        ):
            if mysql:
                statement = mysql_insert(MatchRequirementAssessment).prefix_with("IGNORE").values(batch)
            else:
                statement = (
                    postgresql_insert(MatchRequirementAssessment)
                    .values(batch)
                    .on_conflict_do_nothing(
                        index_elements=[MatchRequirementAssessment.assessment_id]
                    )
                )
            await self._session.execute(statement)

    async def get_match_by_id(
        self, match_id: str, workspace_id: str | None = None
    ) -> MatchResult | None:
        query = select(MatchResult).where(MatchResult.match_id == match_id)
        if workspace_id is not None:
            query = query.where(MatchResult.workspace_id == workspace_id)
        return await self._session.scalar(query)

    async def get_match_by_agent_action(
        self,
        *,
        workspace_id: str,
        agent_action_id: str,
        for_update: bool = False,
    ) -> MatchResult | None:
        statement = select(MatchResult).where(
            MatchResult.workspace_id == workspace_id,
            MatchResult.agent_action_id == agent_action_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def list_matches(
        self,
        *,
        workspace_id: str,
        page: int,
        page_size: int,
        job_id: str | None = None,
        resume_id: str | None = None,
        status_filter: str | None = None,
        archived: bool = False,
    ) -> MatchListResult:
        query = select(MatchResult).where(MatchResult.workspace_id == workspace_id)
        count_query = select(func.count(MatchResult.match_id)).where(
            MatchResult.workspace_id == workspace_id
        )
        archive_filter = (
            MatchResult.archived_at.is_not(None)
            if archived
            else MatchResult.archived_at.is_(None)
        )
        query = query.where(archive_filter)
        count_query = count_query.where(archive_filter)

        if job_id is not None:
            query = query.where(MatchResult.target_job_id == job_id)
            count_query = count_query.where(MatchResult.target_job_id == job_id)
        if resume_id is not None:
            query = query.where(MatchResult.resume_id == resume_id)
            count_query = count_query.where(MatchResult.resume_id == resume_id)
        if status_filter is not None:
            query = query.where(MatchResult.status == status_filter)
            count_query = count_query.where(MatchResult.status == status_filter)

        total = (await self._session.scalar(count_query)) or 0

        matched_version = aliased(JobVersion)
        current_version = aliased(JobVersion)
        query = (
            query.add_columns(
                func.coalesce(
                    matched_version.job_name,
                    current_version.job_name,
                ).label("job_title")
            )
            .outerjoin(
                matched_version,
                and_(
                    matched_version.workspace_id == MatchResult.workspace_id,
                    matched_version.job_id == MatchResult.target_job_id,
                    matched_version.job_version_id == MatchResult.job_version_id,
                ),
            )
            .outerjoin(
                Job,
                and_(
                    Job.workspace_id == MatchResult.workspace_id,
                    Job.job_id == MatchResult.target_job_id,
                ),
            )
            .outerjoin(
                current_version,
                and_(
                    current_version.workspace_id == Job.workspace_id,
                    current_version.job_id == Job.job_id,
                    current_version.version == Job.current_version,
                ),
            )
            .order_by(MatchResult.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await self._session.execute(query)).all()
        items = [
            MatchListItemRow(match=match, job_title=job_title)
            for match, job_title in rows
        ]

        return MatchListResult(items=items, total=total, page=page, page_size=page_size)

    async def latest_matches_by_resume(
        self,
        *,
        workspace_id: str,
        resume_ids: Sequence[str],
        status_filter: str | None = None,
    ) -> dict[str, MatchListItemRow]:
        """Latest non-archived match per resume, in one query.

        The talent aggregates used to page through every match in the workspace
        (100 rows × up to 100 pages) just to find each candidate's most recent
        score. This keys straight off the resume ids already in the snapshot, so
        the cost is bounded by that snapshot instead of by workspace history.
        """

        ids = list(dict.fromkeys(resume_ids))
        if not ids:
            return {}

        ranked = (
            select(
                MatchResult.match_id.label("match_id"),
                func.row_number()
                .over(
                    partition_by=MatchResult.resume_id,
                    order_by=(
                        MatchResult.created_at.desc(),
                        MatchResult.match_id.desc(),
                    ),
                )
                .label("rank"),
            )
            .where(
                MatchResult.workspace_id == workspace_id,
                MatchResult.archived_at.is_(None),
                MatchResult.resume_id.in_(ids),
            )
        )
        if status_filter is not None:
            ranked = ranked.where(MatchResult.status == status_filter)
        latest = ranked.subquery()

        matched_version = aliased(JobVersion)
        current_version = aliased(JobVersion)
        query = (
            select(
                MatchResult,
                func.coalesce(
                    matched_version.job_name,
                    current_version.job_name,
                ).label("job_title"),
            )
            .join(latest, latest.c.match_id == MatchResult.match_id)
            .outerjoin(
                matched_version,
                and_(
                    matched_version.workspace_id == MatchResult.workspace_id,
                    matched_version.job_id == MatchResult.target_job_id,
                    matched_version.job_version_id == MatchResult.job_version_id,
                ),
            )
            .outerjoin(
                Job,
                and_(
                    Job.workspace_id == MatchResult.workspace_id,
                    Job.job_id == MatchResult.target_job_id,
                ),
            )
            .outerjoin(
                current_version,
                and_(
                    current_version.workspace_id == Job.workspace_id,
                    current_version.job_id == Job.job_id,
                    current_version.version == Job.current_version,
                ),
            )
            .where(latest.c.rank == 1)
        )
        rows = (await self._session.execute(query)).all()
        return {
            match.resume_id: MatchListItemRow(match=match, job_title=job_title)
            for match, job_title in rows
            if match.resume_id is not None
        }

    async def get_recommendation_by_id(
        self, recommendation_id: str, workspace_id: str | None = None
    ) -> RecommendationRow | None:
        query = (
            select(Recommendation)
            .where(Recommendation.recommendation_id == recommendation_id)
            .options(selectinload(Recommendation.items))
        )
        if workspace_id is not None:
            query = query.where(Recommendation.workspace_id == workspace_id)
        recommendation = await self._session.scalar(query)
        if recommendation is None:
            return None
        return RecommendationRow(
            recommendation_id=recommendation.recommendation_id,
            match_id=recommendation.match_id,
            created_at=recommendation.created_at,
            items=list(recommendation.items),
            planning_metadata=dict(recommendation.planning_metadata or {}),
        )

    async def get_latest_recommendation_by_match(
        self, match_id: str, *, workspace_id: str
    ) -> RecommendationRow | None:
        query = (
            select(Recommendation)
            .where(
                Recommendation.match_id == match_id,
                Recommendation.workspace_id == workspace_id,
            )
            .options(selectinload(Recommendation.items))
            .order_by(
                Recommendation.created_at.desc(),
                Recommendation.recommendation_id.desc(),
            )
            .limit(1)
        )
        recommendation = await self._session.scalar(query)
        if recommendation is None:
            return None
        return RecommendationRow(
            recommendation_id=recommendation.recommendation_id,
            match_id=recommendation.match_id,
            created_at=recommendation.created_at,
            items=list(recommendation.items),
            planning_metadata=dict(recommendation.planning_metadata or {}),
        )

    async def get_learning_path_by_id(
        self, learning_path_id: str, workspace_id: str | None = None
    ) -> LearningPathRow | None:
        query = (
            select(LearningPath)
            .where(LearningPath.learning_path_id == learning_path_id)
            .options(selectinload(LearningPath.steps))
        )
        if workspace_id is not None:
            query = query.where(LearningPath.workspace_id == workspace_id)
        learning_path = await self._session.scalar(query)
        if learning_path is None:
            return None
        return LearningPathRow(
            learning_path_id=learning_path.learning_path_id,
            match_id=learning_path.match_id,
            created_at=learning_path.created_at,
            steps=list(learning_path.steps),
            planning_metadata=dict(learning_path.planning_metadata or {}),
        )

    async def get_latest_learning_path_by_match(
        self, match_id: str, *, workspace_id: str
    ) -> LearningPathRow | None:
        query = (
            select(LearningPath)
            .where(
                LearningPath.match_id == match_id,
                LearningPath.workspace_id == workspace_id,
            )
            .options(selectinload(LearningPath.steps))
            .order_by(
                LearningPath.created_at.desc(), LearningPath.learning_path_id.desc()
            )
            .limit(1)
        )
        learning_path = await self._session.scalar(query)
        if learning_path is None:
            return None
        return LearningPathRow(
            learning_path_id=learning_path.learning_path_id,
            match_id=learning_path.match_id,
            created_at=learning_path.created_at,
            steps=list(learning_path.steps),
            planning_metadata=dict(learning_path.planning_metadata or {}),
        )

    async def list_learning_path_progress_events(
        self,
        *,
        workspace_id: str,
        learning_path_id: str,
    ) -> list[LearningPathProgressEventRow]:
        statement = (
            select(LearningPathProgressEvent, MatchResult)
            .outerjoin(
                MatchResult,
                (MatchResult.workspace_id == LearningPathProgressEvent.workspace_id)
                & (
                    MatchResult.match_id
                    == LearningPathProgressEvent.assessment_match_id
                ),
            )
            .where(
                LearningPathProgressEvent.workspace_id == workspace_id,
                LearningPathProgressEvent.learning_path_id == learning_path_id,
            )
            .order_by(
                LearningPathProgressEvent.observed_at.asc(),
                LearningPathProgressEvent.created_at.asc(),
                LearningPathProgressEvent.event_id.asc(),
            )
        )
        rows = (await self._session.execute(statement)).all()
        return [
            LearningPathProgressEventRow(
                event=row.LearningPathProgressEvent,
                assessment_match=row.MatchResult,
            )
            for row in rows
        ]


def _batches(
    values: tuple[dict[str, object], ...],
    size: int,
) -> tuple[tuple[dict[str, object], ...], ...]:
    return tuple(
        values[offset : offset + size] for offset in range(0, len(values), size)
    )


__all__ = [
    "LearningPathRow",
    "LearningPathProgressEventRow",
    "MatchListItemRow",
    "MatchListResult",
    "MatchingRepository",
    "RecommendationRow",
]
